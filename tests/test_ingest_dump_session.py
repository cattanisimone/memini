import hashlib
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from secondbrain.gitstore import Conflict
from secondbrain.ingest_dump import import_dump
from secondbrain.ingest_dump_session import import_session

MemoryGit = importlib.import_module((__package__ + "." if __package__ else "") + "test_ingest").MemoryGit


class AccountDumpSessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = MemoryGit({"unrelated/file": b"unchanged"})
        self.first = self.archive("mémoire.zip", "memories.txt", "a memory")
        self.last = self.archive("projects-000.zip", "projects.json", "[{}]")

    def archive(self, filename, member, text):
        path = self.root / filename
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(member, text)
        return path

    def test_preview_and_publish_match_exact_unicode_session_id_and_totals(self):
        ids = [[p.name, hashlib.sha256(p.read_bytes()).hexdigest()] for p in (self.first, self.last)]
        expected = hashlib.sha256(json.dumps(ids, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        preview = import_session([self.last, self.first], "claude", "personal")
        result = import_session([self.first, self.last], "claude", "personal", self.raw)
        receipt = result["receipt"]
        self.assertEqual(preview["receipt"], receipt)
        self.assertFalse(preview["published"])
        self.assertEqual(receipt["session_id"], expected)
        self.assertEqual(result["receipt_path"], f"archives/account-dumps/claude/sessions/{expected}/receipt.json")
        self.assertEqual(receipt["totals"], {"bytes": self.first.stat().st_size + self.last.stat().st_size,
                         "zip_members": 2, "archived_only_members": 1,
                         "conversation_message_records": 0, "saved_memory_records": 1})
        self.assertEqual(receipt["archive_count"], 2)
        files = self.raw.snapshots[-1]
        for archive in receipt["archives"]:
            self.assertIn(archive["archive"], files)
            self.assertEqual(json.loads(files[archive["receipt"]])["archive_sha256"], archive["sha256"])
        self.assertEqual(result["verified_at_commit"], self.raw.head())
        self.assertEqual(list(self.raw.writes[-1]), [result["receipt_path"]])

    def test_historical_receipt_is_verified_semantically_on_retry_and_preserves_its_date(self):
        paths = [self.first, self.last]
        before = import_session(paths, "claude", "personal", self.raw)
        old = {**before["receipt"], "intake_date_utc": "2023-08-03"}
        self.raw.commit(self.raw.head(), {before["receipt_path"]: json.dumps(old).encode()}, "historical receipt")
        head = self.raw.head()
        after = import_session(reversed(paths), "claude", "personal", self.raw)
        self.assertEqual(after["receipt"], old)
        self.assertEqual(self.raw.head(), head)
        with self.assertRaisesRegex(ValueError, "differs"):
            import_session(paths, "claude", "different", self.raw)
        self.assertEqual(self.raw.head(), head)

    def test_input_changes_or_duplicate_filenames_cannot_complete_a_session(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            import_session([self.first, self.root / "other" / self.first.name], "claude", "personal", self.raw)
        self.assertFalse(self.raw.writes)

        def change_after_import(path, provider, raw):
            result = import_dump(path, provider, raw)
            self.archive(path.name, "memories.txt", "changed after import")
            return result

        with patch("secondbrain.ingest_dump_session.import_dump", side_effect=change_after_import):
            with self.assertRaisesRegex(ValueError, "changed"):
                import_session([self.first], "claude", "personal", self.raw)
        self.assertFalse(any("/sessions/" in p for p in self.raw.snapshots[-1]))

    def test_invalid_last_part_resumes_and_race_preserves_first_completed_receipt(self):
        original = self.last.read_bytes()
        self.last.write_bytes(b"partial download")
        with self.assertRaises(zipfile.BadZipFile):
            import_session([self.first, self.last], "claude", "personal", self.raw)
        self.assertFalse(any("/sessions/" in p for p in self.raw.snapshots[-1]))
        self.last.write_bytes(original)
        ordinary_commit = self.raw.commit

        def race(head, changes, message):
            if any("/sessions/" in path for path in changes):
                path, data = next(iter(changes.items()))
                winner = {**json.loads(data), "intake_date_utc": "2023-08-04"}
                ordinary_commit(head, {path: json.dumps(winner).encode()}, "another writer")
                raise Conflict("Branch moved")
            return ordinary_commit(head, changes, message)

        self.raw.commit = race
        report = import_session([self.first, self.last], "claude", "personal", self.raw)
        self.assertEqual(report["receipt"]["intake_date_utc"], "2023-08-04")
        self.assertEqual(self.raw.snapshots[-1]["unrelated/file"], b"unchanged")
