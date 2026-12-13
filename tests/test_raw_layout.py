import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from secondbrain.dreamer_inputs import collect_evidence, evidence_units, raw_paths
from secondbrain.dreamer_policy import references
from secondbrain.ingest import STATE, reconcile
from secondbrain.ingest_claude import import_export
from secondbrain.ingest_dump import import_dump
from secondbrain.raw_layout import (CHATGPT_IMPORT_STATE, LAYOUT, legacy_raw_path,
                                    raw_path_aliases, raw_write_path)

from test_ingest import CONV, SOURCE, MemoryGit


class RawLayoutTests(unittest.TestCase):
    def cutover(self, raw):
        before = raw.snapshots[-1]
        marker = {LAYOUT: b"{}"}
        next_files = {raw_write_path(path, marker): data for path, data in before.items()}
        return MemoryGit({**next_files, **marker})

    def test_paired_export_and_dreamer_resume_after_move(self):
        source, old = MemoryGit(SOURCE), MemoryGit({})
        reconcile(source, old, max_batches=10, dry_run=False)
        old_files = old.files(old.head())
        old_path = next(p for p in raw_paths(old_files) if "conversations_" in p)
        state = {}
        collect_evidence(old, old.head(), old_files, state, [], 10, 4)
        after = self.cutover(old)
        files = after.files(after.head())
        canonical = raw_write_path(old_path, files)
        self.assertIn(canonical, files)
        self.assertNotEqual(canonical, old_path)
        before_reference = evidence_units(old, old.head(), old_files, old_path)[1][1][2]
        after_reference = evidence_units(after, after.head(), files, canonical)[1][1][2]
        for field in ("evidence_id", "evidence_ids", "author", "fingerprint"):
            self.assertEqual(before_reference[field], after_reference[field])
        self.assertIn(canonical, references({"sources": [before_reference]}))
        completed = collect_evidence(after, after.head(), files, state, [], 40, 4)
        offsets = [row["source"]["span"][0] for row in completed if row["source"]["path"] == canonical]
        self.assertTrue(offsets)
        self.assertNotIn(0, offsets)
        excluded = collect_evidence(after, after.head(), files, {}, [{"evidence_ids": [old_path]}], 40, 4)
        self.assertFalse(any(row["source"]["path"] == canonical for row in excluded))
        self.assertEqual(reconcile(source, after, max_batches=10, dry_run=False)["imported"], 0)
        source.commit(source.head(), {CONV: SOURCE[CONV] + b"\nMore text.\n"}, "Revise")
        self.assertEqual(reconcile(source, after, max_batches=10, dry_run=False)["imported"], 1)
        self.assertTrue(all(path.startswith("extractors/chatgpt/") for path in raw_paths(after.files(after.head()))))
        self.assertIn(raw_write_path(STATE, files), after.files(after.head()))

    def test_consolidated_chatgpt_batches_share_a_date_tree_and_keep_their_ids(self):
        source, old = MemoryGit(SOURCE), MemoryGit({})
        reconcile(source, old, max_batches=10, dry_run=False)
        prior = self.cutover(old)
        prior_files = prior.files(prior.head())
        logical = next(p for p in raw_paths(old.files(old.head())) if "conversations_" in p)
        paired = raw_write_path(logical, prior_files)
        marker = {LAYOUT: b"{}", CHATGPT_IMPORT_STATE: b"{}"}
        files = {raw_write_path(path, marker): data for path, data in prior.snapshots[-1].items()}
        scheduled = "extractors/chatgpt/daily/2026/10/22/20261022T070000000000Z/conversations.md"
        after = MemoryGit({**files, scheduled: b"# Transcript"})
        current = raw_write_path(logical, after.files(after.head()))

        self.assertIn(current, files)
        self.assertFalse(any(path.startswith("extractors/chatgpt/paired-export/") for path in files))
        self.assertEqual(raw_path_aliases(current), {logical, paired, current})
        self.assertEqual(raw_path_aliases(paired), {logical, paired, current})
        self.assertEqual(legacy_raw_path(current), logical)
        self.assertEqual(legacy_raw_path(scheduled), scheduled)
        self.assertEqual(raw_path_aliases(scheduled), {scheduled})
        self.assertEqual(raw_write_path(STATE, files), CHATGPT_IMPORT_STATE)

        self.assertEqual(reconcile(source, after, max_batches=10, dry_run=False)["imported"], 0)
        source.commit(source.head(), {CONV: SOURCE[CONV] + b"\nMore text.\n"}, "Revise")
        self.assertEqual(reconcile(source, after, max_batches=10, dry_run=False)["imported"], 1)
        self.assertTrue(all(path.startswith("extractors/chatgpt/daily/")
                            for path in raw_paths(after.files(after.head()))))

    def test_chatgpt_manual_paths_keep_the_original_evidence_identity(self):
        old = "extractors/chatgpt-manual/example.md"
        current = "extractors/chatgpt/manual/example.md"
        self.assertEqual(raw_write_path(old, {LAYOUT: "marker"}), current)
        self.assertEqual(legacy_raw_path(current), old)
        self.assertEqual(raw_path_aliases(current), {old, current})

    def test_claude_personal_paths_keep_both_prior_aliases(self):
        suffix = "memory/example/evidence.md"
        logical = "extractors/account-dumps/claude/" + suffix
        intermediate = "extractors/claude/account-export/" + suffix
        current = "extractors/claude/personal/account-export/" + suffix
        aliases = {logical, intermediate, current}
        for path in aliases:
            self.assertEqual(raw_path_aliases(path), aliases)
            self.assertEqual(legacy_raw_path(path), logical)
            self.assertEqual(raw_write_path(path, {LAYOUT: "marker"}), current)

    def test_claude_exports_use_current_paths_and_retry_without_new_objects(self):
        with tempfile.TemporaryDirectory() as work:
            package = Path(work) / "account.zip"
            with ZipFile(package, "w") as archive:
                archive.writestr("memories.json", json.dumps(["keeps local notes"]))
            old = MemoryGit({})
            first = import_dump(package, "claude", old)
            after = self.cutover(old)
            result = import_dump(package, "claude", after)
            self.assertEqual(first["receipt_path"], result["receipt_path"])
            self.assertEqual(result["commits"], 0)
            paths = raw_paths(after.files(after.head()))
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].startswith("extractors/claude/personal/account-export/"))
        sample = Path(__file__).parent / "fixtures" / "claude_ai_export.json"
        report = import_export(sample, after)
        self.assertGreater(report["commits"], 0)
        self.assertTrue(any(p.startswith("extractors/claude/conversation-export/")
                            for p in raw_paths(after.files(after.head()))))
        self.assertEqual(import_export(sample, after)["commits"], 0)
