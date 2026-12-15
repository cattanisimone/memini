"""Measure review-window coverage using the real publisher and a no-op model."""
import json
import tempfile
import unittest
from pathlib import Path

from secondbrain.dreamer import run_once
from secondbrain.dreamer_policy import render, STATE, FORGET
from test_dreamer import MemoryGit, capture


def fixture(n=30):
    pages = {f"wiki/page-{i:02}.md": render({"id": f"p{i:02}", "classification": {},
             "title": f"Station {i:02}"}, f"Private note number {i:02}") for i in range(n)}
    return MemoryGit({}, "raw"), MemoryGit(pages)


class Ranked:
    def candidates(self, *args):
        return [f"wiki/page-{i:02}.md" for i in range(29, 17, -1)]


def replay(path, semantic=None, *, runs=5, changed=False):
    raw, wiki = fixture()
    calls = []

    def observe(payload):
        calls.append([row["id"] for row in payload["wiki_pages"]])
        return {"actions": []}

    for i in range(runs):
        if changed:
            raw.commit(raw.head(), dict([capture("north", str(i), f"New observation {i}")]), "arrivals")
        run_once(raw, wiki, model=observe, semantic=semantic, review_path=path)
    return calls


class ReviewNotes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "dreamer-notes.json"

    def test_idle_coverage_and_top_hit(self):
        for semantic in [None, Ranked()]:
            with self.subTest(semantic=bool(semantic)):
                old, new = replay(None, semantic), replay(self.path, semantic)
                self.assertEqual(len(old), len(new))
                self.assertEqual([x[:3] for x in old], [x[:3] for x in new])
                self.assertTrue(all(len(set(window)) == len(window) == 6 for window in new))
                if semantic:
                    self.assertTrue(all("p29" in window for window in new))
                    self.assertTrue(all(set(window[3:]) <= {f"p{i:02}" for i in range(18,30)} for window in new))
                self.assertGreater(len(set(sum(new, []))), len(set(sum(old, []))))
                self.path.unlink()

    def test_ingestion_is_identical_including_order(self):
        self.assertEqual(replay(None, Ranked(), changed=True), replay(self.path, Ranked(), changed=True))
        self.assertFalse(self.path.exists())

    def test_no_private_content_or_git_sidecar(self):
        raw, wiki = fixture()
        run_once(raw, wiki, model=lambda _: {"actions": []}, review_path=self.path)
        text = self.path.read_text()
        self.assertLess(len(text), 8192)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for word in ("Private", "Station", "wiki/", "p00", "page-"):
            self.assertNotIn(word, text)
        self.assertNotIn("covered", wiki.read(STATE, wiki.head()).decode())
        self.assertFalse(any("notes.json" in p for p in wiki.files(wiki.head())))

    def test_failed_or_dry_run_never_claims_coverage(self):
        raw, wiki = fixture()
        def fail(_):
            raise RuntimeError("model unavailable")
        with self.assertRaises(RuntimeError):
            run_once(raw, wiki, model=fail, review_path=self.path)
        run_once(raw, wiki, model=lambda _: {"actions": []}, dry_run=True, review_path=self.path)
        self.assertFalse(self.path.exists())

    def test_corruption_and_manual_edits_are_cold_starts(self):
        for mode in ("raw", "owner", "corrupt", "policy"):
            raw, wiki = fixture()
            visits = []
            def model(payload):
                visits.append([row["id"] for row in payload["wiki_pages"]])
                return {"actions": []}
            run_once(raw, wiki, model=model, review_path=self.path)
            run_once(raw, wiki, model=model, review_path=self.path)
            if mode == "owner":
                wiki.commit(wiki.head(), {"wiki/page-00.md":render({"id":"p00","classification":{}},
                            "New content")}, "Owner correction")
            elif mode == "raw":
                raw.commit(raw.head(), {"status.json": b"{}"}, "New snapshot")
            elif mode == "policy":
                wiki.commit(wiki.head(), {FORGET: b'{"version":1,"entries":[]}'}, "Policy revision")
            else:
                self.path.write_text("invalid")
            run_once(raw, wiki, model=model, review_path=self.path)
            self.assertEqual(visits[-1], replay(None, runs=3)[-1], mode)
            self.path.unlink()

    def test_forget_clears_state_without_a_model(self):
        raw, wiki = fixture()
        run_once(raw, wiki, model=lambda _: {"actions": []}, review_path=self.path)
        request = capture("owner", "erase", {"page_ids": ["p00"]}, "forget")
        raw.commit(raw.head(), dict([request]), "Withdraw")
        run_once(raw, wiki, model=lambda _: self.fail("model called"), writers={"owner"}, review_path=self.path)
        self.assertFalse(self.path.exists())

    def test_idle_protects_two_best_matches_and_only_reorders_shortlist(self):
        calls = replay(self.path, Ranked())
        self.assertTrue(all(window[3:5] == ["p29", "p28"] for window in calls))
        self.assertTrue(all(window[-1] in {"p27", "p26", "p25", "p24"} for window in calls))

    def test_wall_clock_expiry_and_successful_pass_limit(self):
        from unittest.mock import patch
        from secondbrain import dreamer_notes
        replay(self.path)
        saved = json.loads(self.path.read_text())
        self.assertEqual(len(saved["covered"]), 3)
        latest = saved["covered"][-1]["at"]
        with patch.object(dreamer_notes.time, "time", return_value=latest + 7 * 86400):
            self.assertEqual(dreamer_notes.read(self.path, saved["scope"]), [])

    def test_failed_publication_does_not_save_a_success(self):
        from secondbrain.gitstore import Conflict
        raw, wiki = fixture()
        wiki.conflict = True
        with self.assertRaises(Conflict):
            run_once(raw, wiki, model=lambda _: {"actions": []}, review_path=self.path)
        self.assertFalse(self.path.exists())

    def test_cache_failure_cannot_repeat_a_successful_publication(self):
        raw, wiki = fixture()
        run_once(raw, wiki, model=lambda _: {"actions": []}, review_path=self.path / "missing")
        self.assertEqual(len(wiki.snapshots), 2)
