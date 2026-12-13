"""Exercise the data handoff through real ZIPs, the private-Git protocol and Dreamer inputs."""
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from secondbrain.dreamer_inputs import evidence_units, raw_paths
from secondbrain.gitstore import Conflict, GitError
from secondbrain.ingest_dump import import_dump

MemoryGit = importlib.import_module((__package__ + "." if __package__ else "") + "test_ingest").MemoryGit
CLAUDE = Path(__file__).parent / "fixtures" / "claude_ai_export.json"


def chatgpt():
    def node(key, role, text, parent):
        return {"parent": parent, "message": {"id": key, "author": {"role": role},
                "content": {"content_type": "text", "parts": [text]}}}
    return [{"conversation_id": "thread1", "current_node": "b",
             "mapping": {"a": node("a", "user", "question", None),
                         "b": node("b", "assistant", "chosen", "a"),
                         "c": node("c", "assistant", "alternate", "a")}}]


class AccountDumpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "account.zip"
        self.raw = MemoryGit({"mcp/keep.txt": b"independent"})

    def archive(self, files):
        with zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, value in files.items():
                z.writestr(name, value if isinstance(value, bytes) else json.dumps(value))

    def published(self):
        return self.raw.snapshots[-1]

    def test_chatgpt_full_zip_native_branches_memory_and_source_roundtrip(self):
        self.archive({"owner/conversations-001.json": chatgpt(),
                      "owner/memories.json": {"saved_memories": [
                          {"id": "m", "text": "works in UTC"},
                          {"id": "x", "memory": "removed", "is_deleted": True}]},
                      "owner/assets/memories.json": ["unrelated attachment"],
                      "owner/users.json": {"email": "fixture@example.invalid"}})
        preview = import_dump(self.path, "chatgpt")
        self.assertFalse(preview["published"])
        report = import_dump(self.path, "chatgpt", self.raw)
        files = self.published()
        receipt = json.loads(files[report["receipt_path"]])
        self.assertEqual(receipt["conversations"], {"members": 1, "records": 3})
        self.assertEqual(receipt["saved_memories"], {"members": 1, "records": 1})
        self.assertEqual(receipt["provider_state_coverage"], "unverified")
        archive = json.loads(files[receipt["archive"]])
        self.assertEqual(archive["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(b"".join(files[p["path"]] for p in archive["parts"]), self.path.read_bytes())
        tree = self.raw.files(self.raw.head())
        paths = raw_paths(tree)
        self.assertEqual(len(paths), 4)
        bodies = []
        for p in paths:
            body, records = evidence_units(self.raw, self.raw.head(), tree, p)
            self.assertTrue(records[0][2]["evidence_id"].startswith("account-dumps:chatgpt:"))
            bodies.append(body)
        content = "\n".join(bodies)
        for t in ["Branch at export: alternate", "Branch at export: current", "works in UTC"]:
            self.assertIn(t, content)
        for t in ["unrelated attachment", "fixture@example.invalid", "removed"]:
            self.assertNotIn(t, content)
        self.assertEqual(import_dump(self.path, "chatgpt", self.raw)["commits"], 0)

    def test_claude_separate_state_and_incremental_zip(self):
        conv = CLAUDE.read_bytes()
        files = {"conversations.json": conv, "memories.json": [{"conversations_memory": "account value",
                 "project_memories": {"project1": "project value"}}]}
        self.archive(files)
        report = import_dump(self.path, "claude", self.raw)
        self.assertEqual(report["conversations"]["records"], 2)
        self.assertEqual(report["saved_memories"]["records"], 2)
        original = set(raw_paths(self.raw.files(self.raw.head())))
        self.archive({**files, "notes.json": {"other": True}})
        self.assertNotEqual(import_dump(self.path, "claude", self.raw)["archive_sha256"], report["archive_sha256"])
        self.assertEqual(set(raw_paths(self.raw.files(self.raw.head()))), original)
        self.archive({**files, "memories.json": [{"conversations_memory": "revised"}]})
        import_dump(self.path, "claude", self.raw)
        current = set(raw_paths(self.raw.files(self.raw.head())))
        self.assertTrue(original < current)
        self.assertEqual(len(current - original), 1)
        self.assertEqual(self.published()["mcp/keep.txt"], b"independent")

    def test_claude_split_account_combines_memory_summaries_and_versioned_named_files(self):
        account = "00000000-0000-4000-8000-000000000001"
        path = f"memories/{account}.json"
        file = {"path": "topics/weekly.md", "content": "first entry", "updated_at": "2026-01-03"}
        data = {"account_uuid": account, "conversations_memory": "summary",
                "project_memories": {"project1": "project summary"}, "memory_files": [file]}
        self.archive({path: data, "attachments/" + path: data, "memories/ordinary.json": data})
        report = import_dump(self.path, "claude", self.raw)
        self.assertIn("/views/v2-", report["receipt_path"])
        self.assertEqual(report["saved_memories"], {"members": 1, "records": 3})
        self.assertEqual(report["archived_only_members"], 2)

        def named_records():
            rows = []
            for name, value in self.published().items():
                if name.startswith("extractors/") and name.endswith("/manifest.json"):
                    manifest = json.loads(value)
                    if "weekly.md" in manifest["native_key"]:
                        body = self.published()[name.removesuffix("manifest.json") + "evidence.md"]
                        rows.append((manifest["logical_id"], body))
            return rows

        original, = named_records()
        self.assertIn(b"Source file: topics/weekly.md", original[1])
        self.assertIn(b"Source time: 2026-01-03", original[1])
        self.assertEqual(import_dump(self.path, "claude", self.raw)["commits"], 0)
        file["content"] = "revised entry"
        self.archive({path: data})
        import_dump(self.path, "claude", self.raw)
        self.assertEqual(len(named_records()), 2)
        self.assertEqual({key for key, _ in named_records()}, {original[0]})

    def test_split_memory_is_scoped_to_claude_and_checks_account_identity(self):
        path = "memories/00000000-0000-4000-8000-000000000001.json"
        self.archive({path: {"account_uuid": "00000000-0000-4000-8000-000000000002",
                             "conversations_memory": "different account"}})
        wrong = import_dump(self.path, "claude", self.raw)
        self.assertEqual(wrong["archived_only_members"], 1)
        self.assertEqual(wrong["saved_memories"]["records"], 0)
        other = import_dump(self.path, "chatgpt", self.raw)
        self.assertEqual(other["saved_memories"]["members"], 0)
        self.assertIn("/views/v1-", other["receipt_path"])

    def test_unknown_shape_is_archived_without_partial_rows_and_size_limit_is_explicit(self):
        self.archive({"memories.json": ["first row", {"unknown": "future shape"}],
                      "conversations.json": chatgpt(), "../memories.json": ["unsafe"]})
        report = import_dump(self.path, "chatgpt", self.raw, member_limit=100)
        self.assertEqual(report["saved_memories"]["records"], 0)
        self.assertEqual(report["archived_only_members"], 3)
        table = json.loads(self.published()[report["receipt_path"]])["inventory"]["members"]
        reasons = {json.loads(line)["projection"] for part in table for line in
                   self.published()[part["path"]].splitlines()}
        self.assertEqual(reasons, {"unrecognized_or_attachment", "unsupported_member_format", "projection_byte_limit"})
        self.assertEqual(raw_paths(self.raw.files(self.raw.head())), [])
        retried = import_dump(self.path, "chatgpt", self.raw)
        self.assertEqual(retried["conversations"]["records"], 3)
        self.assertNotEqual(retried["receipt_path"], report["receipt_path"])

    def test_split_archive_retry_racing_writer_and_tamper_detection(self):
        self.archive({"memories.txt": b"one memory"})
        commit = self.raw.commit
        def fail_receipt(base, changes, message):
            if any(p.endswith("/receipt.json") for p in changes):
                raise GitError("offline")
            return commit(base, changes, message)
        self.raw.commit = fail_receipt
        with patch("secondbrain.ingest_dump.BLOCK", 64):
            with self.assertRaises(GitError):
                import_dump(self.path, "chatgpt", self.raw)
            self.assertFalse(any(p.endswith("/receipt.json") for p in self.published()))
            def race(base, changes, message):
                self.raw.commit = commit
                commit(base, {"mcp/other.txt": b"kept"}, "another writer")
                raise Conflict("raced")
            self.raw.commit = race
            r = import_dump(self.path, "chatgpt", self.raw)
            rec = json.loads(self.published()[r["receipt_path"]])
            parts = json.loads(self.published()[rec["archive"]])["parts"]
            self.assertGreater(len(parts), 1)
            self.assertEqual(b"".join(self.published()[p["path"]] for p in parts), self.path.read_bytes())
            self.assertEqual(self.published()["mcp/other.txt"], b"kept")
            commit(self.raw.head(), {parts[0]["path"]: b"changed"}, "simulate corruption")
            with self.assertRaisesRegex(ValueError, "Immutable"):
                import_dump(self.path, "chatgpt", self.raw)

    def test_invalid_archive_leaves_raw_untouched(self):
        self.path.write_bytes(b"invalid")
        with self.assertRaises(zipfile.BadZipFile):
            import_dump(self.path, "claude", self.raw)
        self.assertEqual(self.raw.writes, [])
