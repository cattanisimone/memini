"""Synthetic GitHub App responses for the read-only project lookup contract."""
import base64
import os
import unittest
from unittest.mock import patch

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from secondbrain.gitstore import Conflict, GitError, git_blob_id
from secondbrain.project_reader import MAX_BLOB, OWNER, ProjectReader, safe_path


class ProjectReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public_key = key.public_key()
        cls.pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())

    def setUp(self):
        stores = patch("secondbrain.project_reader.STORE_IDS", {801, 802, 803})
        stores.start()
        self.addCleanup(stores.stop)
        self.repo = OWNER + "/fixture"
        self.commit = "1" * 40
        self.root = "3" * 40
        self.subdir = "4" * 40
        self.blob = "one\r\ntwo ☀\r\nthree\n".encode()
        self.blob_sha = git_blob_id(self.blob)
        self.paths = []
        self.install_owner = OWNER
        self.permissions = {"metadata": "read", "contents": "read"}
        self.meta = {"owner": {"login": OWNER}, "id": 114, "full_name": self.repo,
                     "default_branch": "main", "fork": False}
        self.root_entries = [self.entry("docs", "tree", "040000", self.subdir),
                             self.entry("alias", "blob", "120000", self.blob_sha, 3),
                             self.entry("private", "commit", "160000", self.commit),
                             self.entry("large.rs", "blob", "100644", self.blob_sha, MAX_BLOB + 10),
                             self.entry("config.token.txt", "blob", "100755", self.blob_sha, 40)]
        self.doc_entries = [self.entry("Road map.md", "blob", "100644", self.blob_sha, len(self.blob))]
        self.error = None
        self.extra = {}
        self.history_rows = []
        self.truncated = False
        self.wire_blob = None
        client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(self.response))
        self.reader = ProjectReader("1234567", "7654", "fixture-key", ["excluded"], client=client)
        self.addCleanup(self.reader.close)
        k = patch("secondbrain.project_reader.Path.read_bytes", return_value=self.pem)
        k.start()
        self.addCleanup(k.stop)

    @staticmethod
    def entry(name, kind, mode, sha, size=None):
        entry = {"path": name, "type": kind, "mode": mode, "sha": sha}
        if size is not None:
            entry["size"] = size
        return entry

    def response(self, request):
        import json
        self.assertEqual(request.url.host, "api.github.com")
        path = request.url.path
        self.paths.append((request.method, path))
        if path.startswith("/app/installations/"):
            assertion = request.headers["Authorization"].removeprefix("Bearer ")
            claims = jwt.decode(assertion, self.public_key, algorithms=["RS256"], issuer="1234567")
            self.assertLessEqual(claims["exp"] - claims["iat"], 600)
            if path == "/app/installations/7654":
                self.assertEqual(request.method, "GET")
                return httpx.Response(200, json={"account": {"login": self.install_owner}})
            self.assertEqual(path, "/app/installations/7654/access_tokens")
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.content), {"permissions": {"contents": "read"}})
            return httpx.Response(201, json={"token": "fixture",
                    "expires_at": "2090-01-03T08:03:00Z", "permissions": self.permissions})
        self.assertEqual(request.headers["Authorization"], "Bearer fixture")
        self.assertEqual(request.method, "GET")
        if self.error:
            return httpx.Response(self.error)
        if path == "/installation/repositories":
            self.assertEqual(request.url.params["per_page"], "50")
            excluded_name = dict(self.meta, full_name=OWNER + "/memini-imports")
            excluded_id = dict(self.meta, id=801, full_name=OWNER + "/renamed")
            return httpx.Response(200, json={"total_count": 3,
                    "repositories": [self.meta, excluded_name, excluded_id]})
        prefix = "/repos/" + self.repo
        if path == prefix + "/commits":
            self.assertEqual(dict(request.url.params), {"path": "docs/Road map.md", "sha": self.commit,
                                                       "per_page": "5"})
            return httpx.Response(200, json=self.history_rows)
        if path.removeprefix(prefix) in self.extra:
            return httpx.Response(200, json=self.extra[path.removeprefix(prefix)])
        if path == prefix:
            result = self.meta
        elif path == prefix + "/git/ref/heads/" + self.meta["default_branch"]:
            result = {"ref": "refs/heads/" + self.meta["default_branch"],
                      "object": {"type": "commit", "sha": self.commit}}
        elif path == prefix + "/git/commits/" + self.commit:
            result = {"sha": self.commit, "tree": {"sha": self.root}}
        elif path == prefix + "/git/trees/" + self.root:
            result = {"sha": self.root, "truncated": self.truncated, "tree": self.root_entries}
        elif path == prefix + "/git/trees/" + self.subdir:
            result = {"sha": self.subdir, "truncated": False, "tree": self.doc_entries}
        elif path == prefix + "/git/blobs/" + self.blob_sha:
            body = self.blob if self.wire_blob is None else self.wire_blob
            result = {"sha": self.blob_sha, "size": len(self.blob), "encoding": "base64",
                      "content": base64.encodebytes(body).decode()}
        else:
            return httpx.Response(404)
        return httpx.Response(200, json=result)

    def fetch(self, **args):
        return self.reader.lookup({"tool": "project_fetch", "repo": self.repo,
                                   "path": "docs/Road map.md", **args})

    def add_revision(self, commit, file_content, mode="100644"):
        root = git_blob_id(("root-" + commit).encode())
        subdir = git_blob_id(("docs-" + commit).encode())
        blob = git_blob_id(file_content)
        date = "2024-08-14T08:13:52Z"
        self.history_rows.append({"sha": commit, "commit": {"message": "private commit message"}})
        self.extra["/git/commits/" + commit] = {"sha": commit, "tree": {"sha": root},
            "committer": {"name": "private author", "email": "private@example.test", "date": date}}
        self.extra["/git/trees/" + root] = {"sha": root, "truncated": False, "tree": [
            self.entry("docs", "tree", "040000", subdir)]}
        self.extra["/git/trees/" + subdir] = {"sha": subdir, "truncated": False, "tree": [
            self.entry("Road map.md", "blob", mode, blob, len(file_content))]}
        self.extra["/git/blobs/" + blob] = {"sha": blob, "size": len(file_content), "encoding": "base64",
                                             "content": base64.b64encode(file_content).decode()}
        return "2024-08-14T08:13:52.000Z"

    def test_bounded_history_only_unlocks_eligible_versions_of_the_same_path(self):
        old = "a" * 40
        date = self.add_revision(old, b"prior prose\nsecond line\n")
        secret, symlink = "b" * 40, "c" * 40
        self.add_revision(secret, b"-----BEGIN OPENSSH PRIVATE KEY-----")
        self.add_revision(symlink, b"../somewhere", "120000")
        req = {"tool": "project_history", "repo": self.repo, "path": "docs/Road map.md"}
        with self.assertRaises(ValueError):
            self.reader.lookup(req)
        with self.assertRaises(ValueError):
            self.fetch(sha=old)
        history = self.reader.lookup({**req, "sha": self.commit})
        self.assertEqual([row["sha"] for row in history["commits"]], [old])
        self.assertNotIn("private", str(history))
        row = history["commits"][0]
        self.assertEqual(row["date"], date)
        self.assertTrue(row["url"].endswith("/docs/Road%20map.md"))
        read = self.fetch(sha=old, start_line=2)
        self.assertEqual((read["text"], read["git_committer_date"], read["url"]),
                         ("second line", date, row["url"] + "#L2-L2"))
        for revision, path in [(secret, req["path"]), (symlink, req["path"]),
                               (old, "docs/Other.md"), ("d" * 40, req["path"])]:
            with self.subTest(revision=revision, path=path), self.assertRaises(ValueError):
                self.fetch(sha=revision, path=path)
        self.commit = "d" * 40
        with self.assertRaises(Conflict):
            self.reader.verify()

    def test_history_refuses_unbounded_or_malformed_metadata(self):
        req = {"tool": "project_history", "repo": self.repo, "path": "docs/Road map.md", "sha": self.commit}
        old = "a" * 40
        self.add_revision(old, b"valid text\n")
        self.extra["/git/commits/" + old]["committer"]["date"] = "2024-99-99T12:00:00Z"
        with self.assertRaisesRegex(GitError, "date"):
            self.reader.lookup(req)
        self.history_rows *= 6
        with self.assertRaisesRegex(GitError, "limit"):
            self.reader.lookup(req)

    def test_project_workflows_and_skills_have_navigable_bounded_roots(self):
        roots = {".github": "workflows", ".agents": "skills", ".claude": "skills", ".codex": "skills"}
        for n, (dot, scope) in enumerate(roots.items()):
            prefix = dot + "/" + scope
            with self.subTest(dot=dot):
                root = git_blob_id(("dot" + str(n)).encode())
                inner = git_blob_id(("scope" + str(n)).encode())
                self.root_entries.append(self.entry(dot, "tree", "040000", root))
                self.extra["/git/trees/" + root] = {"sha":root, "truncated":False,"tree":[
                    self.entry("settings.json","blob","100644",self.blob_sha,len(self.blob)),
                    self.entry(scope,"tree","040000",inner)]}
                leaf = ("ci.yaml" if scope == "workflows" else "explain")
                if scope == "workflows":
                    child = self.entry(leaf,"blob","100644",self.blob_sha,len(self.blob))
                    final_path = prefix + "/" + leaf
                else:
                    child = self.entry(leaf,"tree","040000",self.subdir)
                    final_path = prefix + "/" + leaf + "/Road map.md"
                self.extra["/git/trees/" + inner] = {"sha":inner, "truncated":False,"tree":[child,
                    self.entry("settings.json","blob","100644",self.blob_sha,len(self.blob)),
                    self.entry(".hidden","tree","040000",root)]}
                self.reader.trees.clear()
                tree = lambda path: self.reader.lookup({"tool":"project_tree","repo":self.repo,"path":path})
                self.assertIn(dot, [row["name"] for row in tree("")["entries"]])
                self.assertEqual([row["name"] for row in tree(dot)["entries"]], [scope])
                self.assertEqual([row["name"] for row in tree(prefix)["entries"]], [leaf])
                self.assertEqual(self.fetch(path=final_path)["blob_sha"], self.blob_sha)
                for denied in (dot, prefix, dot + "/settings.json", prefix + "/.hidden/README",
                               prefix + "/settings.json", prefix + "/bad/secret.env", "nested/" + final_path):
                    with self.assertRaises(ValueError):
                        self.fetch(path=denied)

    def test_owner_catalog_directory_and_immutable_lines(self):
        catalog = self.reader.lookup({"tool": "project_list"})
        self.assertEqual(catalog["repositories"], [{"repo": self.repo, "default_branch": "main"}])
        tree = self.reader.lookup({"tool": "project_tree", "repo": self.repo})
        self.assertEqual(tree["entries"], [{"name": "docs", "type": "directory"}])
        result = self.fetch(sha=tree["sha"], start_line=2)
        self.assertEqual((result["text"], result["start_line"], result["end_line"]), ("two ☀\nthree", 2, 3))
        self.assertEqual(result["url"], "https://github.com/" + self.repo + "/blob/"
                         + self.commit + "/docs/Road%20map.md#L2-L3")
        self.assertEqual(result["blob_sha"], git_blob_id(self.blob))
        self.reader.verify()
        self.commit = "2" * 40
        with self.assertRaises(Conflict):
            self.reader.verify()

    def test_rejects_replaced_repository_and_default_branch_rename(self):
        self.fetch()
        self.meta["id"] += 1
        with self.assertRaises(Conflict):
            self.reader.verify()
        self.meta["id"] -= 1
        self.meta["default_branch"] = "new-main"
        with self.assertRaises(Conflict):
            self.reader.verify()

    def test_policy_rejects_unsafe_requests_before_network(self):
        for repo in ["someoneelse/fixture", OWNER + "/memini-raw", OWNER + "/memini-wiki",
                     OWNER + "/memini-imports", OWNER + "/EXCLUDED"]:
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                self.fetch(repo=repo)
        for path in ["/read", "../README", ".env", ".GIT/config", "x\\y", "x:y", "x/./a", "oauth-token.yml",
                     "docs/archives/read.md", "docs/secret-key.json", "docs/node_modules/a.js", "id_ed25519",
                     "backup.p12", "secure.kdbx", "service-account-key.json", "content/\x1fname",
                     "a.md/" * 21 + "b.md", "files/picture.png"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.fetch(path=path)
        with self.assertRaises(ValueError):
            self.reader.lookup({"tool": "project_fetch", "repo": self.repo, "ref": "main"})
        self.assertEqual(self.paths, [])

    def test_nonregular_files_and_overlarge_blobs_are_never_downloaded(self):
        for path in ["alias", "alias/file", "private", "large.rs"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.fetch(path=path)
        self.assertFalse(any("/git/blobs/" in path for _, path in self.paths))
        with self.assertRaises(ValueError):
            self.fetch(sha="9" * 40)
        with self.assertRaises(ValueError):
            self.fetch(start_line=2, end_line=82)

    def test_corrupt_blob_and_truncated_tree_abort_the_pass(self):
        self.wire_blob = b"x" * len(self.blob)
        with self.assertRaises(GitError):
            self.fetch()
        self.truncated = True
        self.reader.trees.clear()
        with self.assertRaises(GitError):
            self.fetch()

    def test_binary_secret_lfs_and_window_limits(self):
        from secondbrain.project_reader import file_window
        for data in [b"hi\x00", b"\xff", b"key below\n-----BEGIN OPENSSH PRIVATE KEY-----",
                     b"github_pat_" + b"A" * 64, b"sk-" + b"Y" * 30, b"ASIA" + b"X" * 16,
                     b"version https://git-lfs.github.com/spec/v1\noid sha256:x"]:
            with self.subTest(example=data[:2]), self.assertRaises(ValueError):
                file_window(data, 1, 80)
        with self.assertRaises(ValueError):
            file_window(b"x" * 8193, 1, 1)
        self.assertEqual(file_window(b"x\n" + b"y" * 8191, 1, 3), ("x", 1))
        with self.assertRaises(ValueError):
            self.fetch(start_line=4)
        self.assertTrue(safe_path("packages/utils/src/parser.rs"))

    def test_forbidden_installation_permissions_and_repo_ancestry(self):
        self.install_owner = "other"
        with self.assertRaises(GitError):
            self.fetch()
        self.assertEqual(self.paths, [("GET", "/app/installations/7654")])
        self.install_owner = OWNER
        self.permissions = {"contents": "write", "metadata": "read"}
        with self.assertRaises(GitError):
            self.fetch()
        self.permissions["contents"] = "read"
        self.meta["fork"] = True
        with self.assertRaises(ValueError):
            self.fetch()
        self.meta["parent"] = self.meta["source"] = {"full_name":"another/root", "id":803}
        with self.assertRaises(ValueError):
            self.fetch()

    def test_read_failures_are_distinguished_from_missing_paths(self):
        self.error = 404
        with self.assertRaises(ValueError):
            self.fetch()
        self.error = 503
        with self.assertRaises(GitError):
            self.fetch()
        self.error = 401
        with self.assertRaises(GitError):
            self.fetch()

    def test_disabled_partial_and_reused_writer_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(ProjectReader.from_env())
            os.environ["BRAIN_PROJECT_GITHUB_APP_ID"] = "22"
            with self.assertRaises(ValueError):
                ProjectReader.from_env()
            os.environ.update(BRAIN_PROJECT_GITHUB_INSTALLATION_ID="44",
                              BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE="project.pem", BRAIN_GITHUB_APP_ID="22")
            with self.assertRaises(ValueError):
                ProjectReader.from_env()
            os.environ["BRAIN_GITHUB_APP_ID"] = "11"
            os.environ["BRAIN_PROJECT_OWNER"] = "someoneelse"
            with self.assertRaises(ValueError):
                ProjectReader.from_env()


if __name__ == "__main__":
    unittest.main()
