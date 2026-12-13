"""Synthetic project lookups exercise the same publication boundary as the CLI."""
import json
import unittest

from secondbrain.dreamer import run_once
from secondbrain.dreamer_policy import FORGET, STATE, markdown, packed
from secondbrain.dreamer_projects import project_source
from secondbrain.gitstore import Conflict

from test_dreamer import MemoryGit, capture, write


REPO = "example-owner/example"
SHA = "1" * 40
FILE = "docs/recovery.md"
URL = f"https://github.com/{REPO}/blob/{SHA}/{FILE}#L1-L2"
TEXT = "The replacement controller retains three offline snapshots.\nOnly an operator may confirm the recovery."
READ = {"tool": "project_fetch", "repo": REPO, "sha": SHA, "path": FILE,
        "start_line": 1, "end_line": 2}


class FixtureReader:
    def __init__(self):
        self.lookups = []
        self.checked = 0
        self.conflict = False
        self.result = {"repo": REPO, "sha": SHA, "path": FILE, "start_line": 1,
                       "end_line": 2, "blob_sha": "2" * 40, "url": URL, "text": TEXT}

    def lookup(self, request):
        self.lookups.append(dict(request))
        if request["tool"] == "project_list":
            return {"repositories": [{"repo": REPO, "default_branch": "main"}]}
        if request["tool"] == "project_tree":
            return {"repo": REPO, "sha": SHA, "path": "docs",
                    "entries": [{"name": "recovery.md", "type": "file"}]}
        if request["tool"] == "project_history":
            return {"repo": REPO, "sha": SHA, "path": FILE, "blob_sha": "2" * 40, "commits": [
                {"sha": "3" * 40, "date": "2024-12-01T10:00:00.000Z", "blob_sha":"8" * 40,
                 "url": URL.replace(SHA, "3" * 40).partition("#")[0]},
                {"sha": "4" * 40, "date": "2020-04-04T10:00:00.000Z", "blob_sha":"9" * 40,
                 "url": URL.replace(SHA, "4" * 40).partition("#")[0]}]}
        if request["tool"] == "project_fetch" and request.get("sha") in {"3" * 40, "4" * 40}:
            needed = request["sha"]
            date, blob = (("2024-12-01T10:00:00.000Z", "8" * 40) if needed == "3" * 40
                          else ("2020-04-04T10:00:00.000Z", "9" * 40))
            return {**self.result, "sha": needed, "blob_sha": blob, "git_committer_date": date,
                    "url": URL.replace(SHA, needed)}
        if request["tool"] != "project_fetch":
            raise ValueError("unrecognized fixture request")
        return dict(self.result)

    def verify(self):
        self.checked += 1
        if self.conflict:
            raise Conflict("project advanced")


def look(*requests):
    return {"actions": [], "project_lookups": list(requests)}


class ProjectDreamerTests(unittest.TestCase):
    def setUp(self):
        self.raw = MemoryGit(dict([capture("test", "one", "Review recovery evidence")]), "raw")
        self.wiki = MemoryGit()
        self.reader = FixtureReader()

    def test_on_demand_catalog_tree_read_and_synthesis(self):
        raw_head = self.raw.head()
        row = None

        def model(payload):
            nonlocal row
            results = payload["project_access"]["results"]
            if not results:
                return look({"tool": "project_list"})
            previous = results[-1]
            if previous["tool"] == "project_list":
                self.assertEqual(previous["result"]["repositories"][0]["repo"], REPO)
                return look({"tool": "project_tree", "repo": REPO})
            if previous["tool"] == "project_tree":
                self.assertEqual(previous["result"]["sha"], SHA)
                return look(READ)
            fetch = previous["result"]
            self.assertEqual(fetch["text"], TEXT)
            row = fetch["source"]
            return {"actions": [write(row["id"])]}

        result = run_once(self.raw, self.wiki, projects=self.reader, model=model)
        self.assertEqual((self.reader.checked, len(self.reader.lookups)), (1, 3))
        self.assertEqual(self.raw.head(), raw_head)
        snapshot = self.wiki.snapshot(result["wiki_sha"])
        meta, body = markdown(snapshot["wiki/concepts/backup.md"])
        self.assertEqual([row], meta["sources"])
        self.assertEqual((row["resource"], row["blob_sha"], row["start_line"], row["end_line"]),
                         (URL, self.reader.result["blob_sha"], 1, 2))
        self.assertIn(URL, body)
        self.assertNotIn("text", row)
        for data in snapshot.values():
            self.assertNotIn(b"offline snapshots", data)
        self.assertEqual(json.loads(snapshot[STATE])["last_raw_sha"], raw_head)

    def test_no_project_credential_or_optional_request_preserves_one_call(self):
        for reader in (None, FixtureReader()):
            calls = []
            def model(payload):
                calls.append(payload)
                return {"actions": []}
            run_once(self.raw, MemoryGit(), projects=reader, model=model)
            self.assertEqual(len(calls), 1)
            self.assertEqual("project_access" in calls[0], reader is not None)
            if reader is not None:
                self.assertEqual(reader.lookups, [])
        with self.assertRaisesRegex(ValueError, "read-only project reader"):
            run_once(self.raw, self.wiki, model=lambda _: look(READ))
        self.assertEqual(len(self.wiki.snapshots), 1)

    def test_reject_copied_passages_unknown_citations_and_head_changes(self):
        for case in ("copy", "forgery", "conflict"):
            with self.subTest(case=case):
                wiki = MemoryGit()
                self.reader.conflict = case == "conflict"
                def model(payload):
                    received = payload["project_access"]["results"]
                    if not received:
                        return look(READ)
                    key = received[-1]["result"]["source"]["id"]
                    action = write("project-forged" if case == "forgery" else key)
                    if case == "copy":
                        action["body"] = TEXT.splitlines()[0] + f" [^{key}]"
                    return {"actions": [action]}
                with self.assertRaises((ValueError, Conflict)):
                    run_once(self.raw, wiki, projects=self.reader, model=model)
                self.assertEqual(len(wiki.snapshots), 1)

    def test_history_is_discovery_and_forget_applies_to_each_historical_blob(self):
        old = "3" * 40
        hist = {"tool": "project_history", "repo": REPO, "sha": SHA, "path": FILE}
        forbidden = "project-blob-" + "9" * 40
        ledger = {"version":1,"entries":[{"id":"request","paths":[],"page_ids":[],
                  "evidence_ids":[forbidden],"derived_paths":[]}]}
        wiki = MemoryGit({FORGET: packed(ledger)})
        def model(payload):
            replies = payload["project_access"]["results"]
            if not replies:
                return look(hist)
            row = replies[-1]
            if row["tool"] == "project_history":
                self.assertEqual(row["result"]["commits"], [{"sha":old,"date":"2024-12-01T10:00:00.000Z",
                    "url":URL.replace(SHA, old).partition("#")[0]}])
                self.assertNotIn("blob_sha", row["result"])
                return look({**READ,"sha":old})
            return {"actions":[write(row["result"]["source"]["id"])]}
        run_once(self.raw, wiki, projects=self.reader, model=model)
        meta, body = markdown(wiki.read("wiki/concepts/backup.md", wiki.head()))
        src, = meta["sources"]
        self.assertEqual(src["git_committer_date"], "2024-12-01T10:00:00.000Z")
        self.assertEqual(src["resource"], URL.replace(SHA, old))
        self.assertIn(src["resource"], body)
        self.assertNotIn(forbidden, str(meta))
        wiki = MemoryGit({FORGET: packed(ledger)})
        with self.assertRaisesRegex(ValueError, "forgetting"):
            run_once(self.raw, wiki, projects=self.reader, model=lambda _: look({**READ, "sha":"4" * 40}))
        self.assertEqual(len(wiki.snapshots), 1)
        ledger["entries"][0]["evidence_ids"] = [project_source(self.reader.result)["origin_ids"][0]]
        wiki = MemoryGit({FORGET: packed(ledger)})
        with self.assertRaisesRegex(ValueError, "forgetting"):
            run_once(self.raw, wiki, projects=self.reader, model=lambda _: look(hist))
        self.assertEqual(len(wiki.snapshots), 1)

    def test_project_request_limits_are_atomic(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            run_once(self.raw, self.wiki, projects=self.reader,
                     model=lambda _: look({"tool": "project_list"}, {"tool": "project_list"}))
        self.assertEqual(len(self.reader.lookups), 6)
        self.assertEqual(len(self.wiki.snapshots), 1)
        with self.assertRaisesRegex(ValueError, "budget"):
            run_once(self.raw, self.wiki, projects=self.reader,
                     model=lambda _: {"actions": [write("forged")], "project_lookups": [READ]})
        self.assertEqual(len(self.reader.lookups), 6)
        self.assertEqual(len(self.wiki.snapshots), 1)

    def test_previously_forgotten_project_file_is_suppressed_before_model_sees_it(self):
        origin = project_source(self.reader.result)["origin_ids"][0]
        ledger = {"version": 1, "entries": [{"id": "request", "paths": [], "page_ids": [],
                  "evidence_ids": [origin], "derived_paths": []}]}
        wiki = MemoryGit({FORGET: packed(ledger)})
        def model(payload):
            self.assertFalse(payload["project_access"]["results"])
            return look(READ)
        with self.assertRaisesRegex(ValueError, "forgetting"):
            run_once(self.raw, wiki, projects=self.reader, model=model)
        self.assertEqual(len(wiki.snapshots), 1)

    def test_exact_forgotten_citation_blocks_a_different_range_without_a_prior_wiki_page(self):
        old = {**self.reader.result, "url": URL.replace("#L1-L2", "#L1-L1"), "end_line": 1}
        old_source = project_source(old)
        ledger = {"version": 1, "entries": [{"id": "request", "paths": [], "page_ids": [],
                  "evidence_ids": [old_source["id"]], "derived_paths": []}]}
        wiki = MemoryGit({FORGET: packed(ledger)})
        no_model = lambda _: self.fail("deterministic policy update invoked the model")
        run_once(self.raw, wiki, projects=self.reader, model=no_model)
        policy = json.loads(wiki.read(FORGET, wiki.head()))["entries"][0]
        self.assertTrue(set(old_source["origin_ids"]).issubset(policy["evidence_ids"]))
        head = wiki.head()
        with self.assertRaisesRegex(ValueError, "forgetting"):
            run_once(self.raw, wiki, projects=self.reader, model=lambda _: look(READ))
        self.assertEqual(head, wiki.head())
