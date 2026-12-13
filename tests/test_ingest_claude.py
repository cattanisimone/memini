import copy
import importlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from secondbrain.dreamer_inputs import evidence_units, raw_paths
from secondbrain.gitstore import Conflict, GitError
from secondbrain.ingest_claude import ExportError, conversations, import_export


FIXTURE = Path(__file__).parent / "fixtures/claude_ai_export.json"
MemoryGit = importlib.import_module((__package__ + "." if __package__ else "") + "test_ingest").MemoryGit


class ClaudeImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = json.loads(FIXTURE.read_bytes())
        self.raw = MemoryGit({"extractors/independent/file.txt": b"kept"})

    def write(self, records):
        path = self.root / "export.json"
        path.write_text(json.dumps(records))
        return path

    def test_projection_is_readable_by_dreamer_and_repackaging_is_idempotent(self):
        self.assertEqual(import_export(FIXTURE)["visible_messages"], 2)
        report = import_export(FIXTURE, self.raw)
        self.assertEqual((report["conversations"], report["visible_messages"], report["skipped_messages"],
                          report["commits"]), (1, 2, 1, 1))
        rev = self.raw.head()
        tree = self.raw.files(rev)
        md = raw_paths(tree)
        self.assertEqual(len(md), 3)
        text, records = evidence_units(self.raw, rev, tree, next(p for p in md if "000000000002/" in p))
        self.assertIn("calibration fixture", text)
        self.assertIn("Reply to: " + self.data[0]["chat_messages"][0]["uuid"], text)
        self.assertEqual(records[0][2]["evidence_id"],
                         "claude-ai:" + self.data[0]["uuid"] + ":" + self.data[0]["chat_messages"][1]["uuid"])
        self.assertNotIn(b"omitted", b"".join(self.raw.snapshots[-1].values()))
        self.assertEqual(self.raw.snapshots[-1]["extractors/independent/file.txt"], b"kept")
        bundle = self.root / "account.zip"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("nested/conversations.json", FIXTURE.read_bytes())
            z.writestr("users.json", '{"secret":"never read"}')
        report = import_export(bundle, self.raw)
        self.assertEqual((report["commits"], report["unchanged_records"], rev), (0, 3, self.raw.head()))

    def test_newer_turn_updates_one_pair_and_an_old_export_cannot_roll_it_back(self):
        import_export(FIXTURE, self.raw)
        changed = copy.deepcopy(self.data)
        first = changed[0]["chat_messages"][0]
        first["text"] = "Calibrate both sensors."
        first["updated_at"] = "2026-03-01T10:00:00Z"
        report = import_export(self.write(changed), self.raw)
        self.assertEqual(report["changed_records"], 1)
        self.assertEqual({Path(p).name for p in self.raw.writes[-1]}, {"message.md", "manifest.json"})
        latest = self.raw.head()
        report = import_export(FIXTURE, self.raw)
        self.assertEqual((report["older_records"], report["commits"], self.raw.head()), (1, 0, latest))
        changed[0]["chat_messages"].pop()
        changed[0]["chat_messages"][0]["text"] = "Unordered conflicting edit"
        with self.assertRaisesRegex(ExportError, "indistinguishable"):
            import_export(self.write(changed), self.raw)
        self.assertEqual(self.raw.head(), latest)

    def test_resume_after_partial_commit_and_concurrent_independent_writer(self):
        original = self.raw.commit
        counter = 0
        def interrupted(base, changes, message):
            nonlocal counter
            counter += 1
            if counter == 2:
                raise GitError("offline")
            return original(base, changes, message)
        self.raw.commit = interrupted
        with self.assertRaises(GitError):
            import_export(FIXTURE, self.raw, batch_size=1)
        self.assertEqual(len(self.raw.writes), 1)
        def racing(base, changes, message):
            self.raw.commit = original
            original(base, {"mcp/independent.raw": b"new"}, "another writer")
            raise Conflict("advanced")
        self.raw.commit = racing
        report = import_export(FIXTURE, self.raw, batch_size=1)
        self.assertEqual((report["unchanged_records"], report["changed_records"]), (1, 2))
        self.assertEqual(self.raw.snapshots[-1]["mcp/independent.raw"], b"new")
        self.assertEqual(import_export(FIXTURE, self.raw)["commits"], 0)

    def test_invalid_export_is_rejected_before_publication(self):
        bad = copy.deepcopy(self.data)
        bad.append({**copy.deepcopy(bad[0]), "uuid": "../../wrong"})
        with self.assertRaises(ExportError):
            import_export(self.write(bad), self.raw, batch_size=1)
        with self.assertRaisesRegex(ExportError, "Duplicate"):
            import_export(self.write(self.data * 2), self.raw)
        bundle = self.root / "ambiguous.zip"
        with zipfile.ZipFile(bundle, "w") as z:
            z.writestr("a/conversations.json", "[]")
            z.writestr("b/conversations.json", "[]")
        with self.assertRaisesRegex(ExportError, "single"):
            import_export(bundle, self.raw)
        self.assertEqual(self.raw.writes, [])

    def test_streaming_and_trailing_data(self):
        huge = self.data[0]["chat_messages"][0]
        huge["text"] = "citation 🌊 " * 120000
        self.assertEqual(import_export(self.write(self.data))["visible_messages"], 2)
        self.assertEqual(list(conversations(io.StringIO(" [ ] "))), [])
        for bad in ("{}", "[{},]", "[] {}", "[{", "null"):
            with self.subTest(bad=bad), self.assertRaises(ExportError):
                list(conversations(io.StringIO(bad)))


if __name__ == "__main__":
    unittest.main()
