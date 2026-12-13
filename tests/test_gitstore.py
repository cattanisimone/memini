import base64
import json
import unittest
from unittest.mock import patch

import httpx

from secondbrain.gitstore import Conflict, GitError, GitStore, git_blob_id


HEAD = "1" * 40
MOVED = "2" * 40
TREE = "3" * 40
SUBTREE = "4" * 40
CONTENTS = b"# Example\n"
BLOB = git_blob_id(CONTENTS)


class GitStoreTests(unittest.TestCase):
    def make_store(self, additions=None):
        def handler(req):
            key = (req.method, req.url.path)
            if additions and key in additions:
                return additions[key](req)
            routes = {
                ("GET", "/repos/me/data"): {"private": True},
                ("GET", "/repos/me/data/git/ref/heads/main"): {"object": {"sha": HEAD}},
                ("GET", f"/repos/me/data/git/commits/{HEAD}"): {"tree": {"sha": TREE}},
                ("GET", f"/repos/me/data/git/trees/{TREE}"): {"truncated": False, "tree": [
                    {"type": "blob", "mode": "100644", "path": "wiki/readme.md", "sha": BLOB},
                    {"type": "blob", "mode": "120000", "path": "link", "sha": BLOB}]},
                ("GET", f"/repos/me/data/git/blobs/{BLOB}"): {
                    "encoding": "base64", "size": len(CONTENTS),
                    "content": base64.b64encode(CONTENTS).decode()},
            }
            self.assertIn(key, routes)
            return httpx.Response(200, json=routes[key])

        client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        git = GitStore("me/data", "main", "123", "456", "/unused", client=client)
        git._token, git._expires = "mock-installation", 10 ** 12
        return git

    def test_worker_retries_a_rate_limited_read_only_at_advertised_reset(self):
        replies = iter([httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "105"}),
                        httpx.Response(200, json={"private": True})])
        git = self.make_store({("GET", "/repos/me/data"): lambda req: next(replies)})
        git._wait_for_rate_limit = True
        with (patch("secondbrain.gitstore.time.time", return_value=100),
              patch("secondbrain.gitstore.time.sleep") as sleep):
            self.assertEqual(git.head(), HEAD)
            sleep.assert_called_once_with(6)
        self.assertIsNone(git._rate_wait(httpx.Response(403, headers={"x-ratelimit-remaining": "99"})))
        self.assertIsNone(git._rate_wait(httpx.Response(429, headers={"retry-after": "999999"})))
        self.assertEqual(git._rate_wait(httpx.Response(429, headers={"retry-after": "5"})), 6)

    def test_compares_immutable_revisions_before_allowing_a_lagging_publish(self):
        key = ("GET", f"/repos/me/data/compare/{HEAD}...{MOVED}")
        for status in ("ahead", "identical", "diverged", "behind"):
            with self.subTest(status=status):
                git = self.make_store({key: lambda req: httpx.Response(200, json={"status": status})})
                self.assertEqual(status in {"ahead", "identical"}, git.is_ancestor(HEAD, MOVED))

    def test_reads_pinned_regular_file_and_rejects_symlink(self):
        git = self.make_store()
        self.assertEqual(git.files(HEAD), {"wiki/readme.md": BLOB})
        self.assertEqual(git.read("wiki/readme.md", HEAD), CONTENTS)
        with self.assertRaises(GitError):
            git.read("link", HEAD)
        with self.assertRaises(FileNotFoundError):
            git.read("wiki/missing.md", HEAD)
        with self.assertRaises(ValueError):
            git.read("../readme.md", HEAD)
        with self.assertRaises(ValueError):
            git.read("wiki/readme.md", "main")

    def test_true_expected_head_and_noop(self):
        seen = []

        def commit(req):
            payload = json.loads(req.content)["variables"]["input"]
            seen.append(payload)
            return httpx.Response(200, json={"data": {"createCommitOnBranch": {"commit": {"oid": MOVED}}}})

        git = self.make_store({("POST", "/graphql"): commit})
        self.assertEqual(git.commit(HEAD, {"wiki/readme.md": CONTENTS}, "Unchanged"), HEAD)
        self.assertEqual(seen, [])
        self.assertEqual(git.commit(HEAD, {"wiki/readme.md": None, "wiki/new.md": b"New"}, "Rename"),
                         MOVED)
        self.assertEqual(seen[0]["expectedHeadOid"], HEAD)
        self.assertEqual(seen[0]["fileChanges"]["deletions"], [{"path": "wiki/readme.md"}])
        self.assertEqual(seen[0]["fileChanges"]["additions"][0]["contents"], "TmV3")
        with self.assertRaises(GitError):
            git.commit(HEAD, {"link/child.md": b"x"}, "Unsafe")

    def test_concurrent_update_during_mutation(self):
        heads = iter((HEAD, MOVED))
        git = self.make_store({
            ("GET", "/repos/me/data/git/ref/heads/main"):
                lambda req: httpx.Response(200, json={"object": {"sha": next(heads)}}),
            ("POST", "/graphql"): lambda req: httpx.Response(200, json={"errors": [{"type": "STALE_DATA"}]}),
        })
        with self.assertRaises(Conflict):
            git.commit(HEAD, {"new.md": b"New"}, "Write")

    def test_refuses_public_repository(self):
        git = self.make_store({("GET", "/repos/me/data"):
                               lambda req: httpx.Response(200, json={"private": False})})
        with self.assertRaises(GitError):
            git.head()

    def test_truncation_uses_directory_walk(self):
        def root(req):
            if req.url.params.get("recursive"):
                return httpx.Response(200, json={"truncated": True, "tree": []})
            return httpx.Response(200, json={"tree": [
                {"type": "tree", "mode": "040000", "path": "wiki", "sha": SUBTREE}]})
        git = self.make_store({
            ("GET", f"/repos/me/data/git/trees/{TREE}"): root,
            ("GET", f"/repos/me/data/git/trees/{SUBTREE}"): lambda req: httpx.Response(200, json={
                "tree": [{"type": "blob", "mode": "100644", "path": "readme.md", "sha": BLOB}]}),
        })
        self.assertEqual(git.files(HEAD), {"wiki/readme.md": BLOB})

    def test_blob_integrity_and_rate_limit_errors(self):
        git = self.make_store({("GET", f"/repos/me/data/git/blobs/{BLOB}"):
                               lambda req: httpx.Response(200, json={
                                   "size": len(CONTENTS), "encoding": "base64", "content": "eA=="})})
        with self.assertRaises(GitError):
            git.read("wiki/readme.md", HEAD)
        git = self.make_store({("GET", "/repos/me/data"): lambda req: httpx.Response(
            429, headers={"retry-after": "5"}, text="Do not echo this response")})
        with self.assertRaisesRegex(GitError, "retry hint 5") as error:
            git.head()
        self.assertNotIn("Do not echo", str(error.exception))


if __name__ == "__main__":
    unittest.main()
