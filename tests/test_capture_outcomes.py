"""One accepted citation is different from reading a complete file."""
import json
import unittest

from secondbrain.dreamer import run_once
from secondbrain.dreamer_policy import STATE, packed
from secondbrain.gitstore import Conflict
from test_dreamer import MemoryGit, capture, derivation, write


def ignore(_):
    return {"actions": []}


def state(wiki):
    return json.loads(wiki.read(STATE, wiki.head()))


class CaptureOutcomes(unittest.TestCase):
    def setUp(self):
        self.path, data = capture("alice", "note", "Replicated weekly")
        self.raw = MemoryGit({self.path: data}, "raw")
        self.wiki = MemoryGit()

    def step(self, model=ignore, **kw):
        return run_once(self.raw, self.wiki, model=model, writers={"alice"}, **kw)

    def record(self, path=None):
        return state(self.wiki)["processed"][path or self.path]

    def test_reference_commits_with_page_and_no_text(self):
        result = self.step(derivation)
        self.assertIn("wiki/concepts/backup.md", result["changes"])
        self.assertIn(STATE, result["changes"])
        self.assertEqual(len(self.wiki.snapshots), 2)
        self.assertEqual(self.record()["handling"], "referenced")
        self.assertEqual(set(self.record()), {"version", "offset", "handling"})
        self.assertNotIn(b"Replicated", self.wiki.read(STATE, self.wiki.head()))

    def test_review_and_duplicate_are_distinct_even_in_one_batch(self):
        repeat = capture("alice", "repeat", "Replicated weekly")
        other = capture("bob", "note", "Replicated weekly")
        self.raw.commit(self.raw.head(), dict([repeat, other]), "more")
        result = self.step()
        self.assertEqual(result["episodes_examined"], 2)
        self.assertEqual([self.record(p)["offset"] for p in (self.path, repeat[0], other[0])], [-1]*3)
        self.assertEqual([self.record(p)["handling"] for p in (self.path, repeat[0], other[0])],
                         ["reviewed", "duplicate", "reviewed"])

    def test_same_pass_different_outcomes(self):
        other = capture("alice", "other", "Other topic")
        self.raw.commit(self.raw.head(), dict([other]), "second")
        self.step(derivation)
        self.assertEqual(self.record()["handling"], "referenced")
        self.assertEqual(self.record(other[0])["handling"], "reviewed")

    def test_no_op_or_two_pages_count_each_fragment_once(self):
        def two(payload):
            key = payload["episodes"][0]["source"]["id"]
            other = write(key, "wiki/concepts/other.md", "other")
            other["title"] = "Replication schedule"
            return {"actions": [write(key), other]}
        self.step(two)
        self.assertEqual(self.record()["handling"], "referenced")
        self.step()
        self.assertEqual(self.record()["handling"], "referenced")

    def test_partial_resumes_as_mixed_across_commits(self):
        self.raw.commit(self.raw.head(), dict([capture("alice", "note", "x"*400)]), "long")
        self.step(derivation, batch_size=1, chunk_chars=256)
        self.assertEqual(self.record()["offset"], 256)
        self.assertEqual(self.record()["handling"], "referenced")
        self.step(batch_size=1, chunk_chars=256)
        self.assertEqual(self.record()["offset"], -1)
        self.assertEqual(self.record()["handling"], "mixed")
        self.raw.commit(self.raw.head(), dict([capture("alice", "note", "Changed")]), "new blob")
        self.step()
        self.assertEqual(self.record()["handling"], "reviewed")

    def test_mixed_in_one_pass(self):
        self.raw.commit(self.raw.head(), dict([capture("alice", "note", "y"*400)]), "long")
        self.step(derivation, chunk_chars=256)
        self.assertEqual(self.record()["handling"], "mixed")

    def test_legacy_partial_does_not_invent_prefix(self):
        self.raw.commit(self.raw.head(), dict([capture("alice", "note", "x"*400)]), "long")
        self.step(batch_size=1, chunk_chars=256)
        legacy = state(self.wiki)
        legacy["processed"][self.path].pop("handling", None)
        self.wiki.commit(self.wiki.head(), {STATE: packed(legacy)}, "legacy")
        self.step(derivation)
        self.assertEqual(self.record()["offset"], -1)
        self.assertNotIn("handling", self.record())

    def test_forget_before_processing_leaves_no_outcome(self):
        directive = capture("alice", "withdraw", {"evidence_ids": ["mcp/alice/note"]}, kind="forget")
        self.raw.commit(self.raw.head(), dict([directive]), "withdraw")
        self.step()
        self.step()
        self.assertEqual(self.record()["offset"], -1)
        self.assertNotIn("handling", self.record())
        self.assertNotIn("handling", self.record(directive[0]))

    def test_forget_removes_references_and_repeats_only(self):
        repeat = capture("alice", "repeat", "Replicated weekly")
        other = capture("alice", "z", "Unrelated")
        self.raw.commit(self.raw.head(), dict([repeat, other]), "more")
        self.step(derivation)
        self.assertEqual(self.record(repeat[0])["handling"], "duplicate")
        directive = capture("alice", "withdraw", {"paths": ["wiki/concepts/backup.md"]}, kind="forget")
        self.raw.commit(self.raw.head(), dict([directive]), "withdraw")
        self.step()
        self.assertNotIn("handling", self.record())
        self.assertNotIn("handling", self.record(repeat[0]))
        self.assertEqual(self.record(other[0])["handling"], "reviewed")

    def test_no_commit_on_failure_conflict_or_dry_run(self):
        self.step(derivation, dry_run=True)
        with self.assertRaises(ValueError):
            self.step(lambda _: {"actions": [write("unavailable")]})
        self.wiki.conflict = True
        with self.assertRaises(Conflict):
            self.step(derivation)
        self.assertEqual(self.wiki.snapshot(self.wiki.head()), {})

    def test_no_claim_for_extractors_or_wrong_identity(self):
        bad = capture("bob", "note", "Other writer")
        external = "extractors/example/file.md"
        self.raw.commit(self.raw.head(), {self.path: bad[1], external: b"Replicated weekly"}, "malformed")
        self.step()
        self.assertNotIn("handling", self.record())
        self.assertNotIn("handling", self.record(external))

    def test_batch_cost_and_compact_labels(self):
        writer = "e"*64
        raw = MemoryGit(dict(capture(writer, f"{i:064x}", "Repeated" if i % 5 == 0 else f"Other {i}")
                             for i in range(100)), "raw")
        calls = []

        def model(data):
            calls.append([v["source"]["id"] for v in data["episodes"]])
            return derivation(data) if len(calls) == 1 else ignore(data)

        for _ in range(30):
            result = run_once(raw, self.wiki, model=model, batch_size=8, review_when_idle=False)
            if not result["episodes_examined"]:
                break
        self.assertEqual((len(calls), sum(map(len, calls)), len(self.wiki.snapshots)-1), (11, 81, 11))
        clean = state(self.wiki)
        labels = [r.pop("handling", None) for r in clean["processed"].values()]
        self.assertCountEqual(labels, ["reviewed"]*80 + ["duplicate"]*19 + ["referenced"])
        overhead = len(self.wiki.read(STATE, self.wiki.head())) - len(packed(clean))
        self.assertLessEqual(overhead, 35 * len(labels))
