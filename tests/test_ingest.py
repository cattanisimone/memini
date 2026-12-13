import json
import unittest

from secondbrain.gitstore import Conflict, git_blob_id
from secondbrain.ingest import ImportError, STATE, UPSTREAM_STATE, reconcile


PREFIX = "exports/2026/10/22/"
STAMP = "2026-10-22T03-00-00+02-00.md"
CONV = PREFIX + "conversations_" + STAMP
MEM = PREFIX + "memories_" + STAMP
HEADER = b"---\nexport_id: one\ncoverage: partial_unverified\n---\n"
SOURCE = {CONV: HEADER + b"## C01\nProject.\n", MEM: HEADER + b"## M01\nSee C01.\n",
          UPSTREAM_STATE: b'{"last_window_end_at":"2026-10-22","overlap_hours":48}',
          "exports/2026/10/22/slides.pdf": b"attachment"}


class MemoryGit:
    def __init__(self, tree):
        self.repo = "owner/fixture"
        self.snapshots = [tree.copy()]
        self.writes = []

    def head(self):
        return str(len(self.snapshots)).zfill(40)

    def files(self, sha):
        return {key: git_blob_id(value) for key, value in self.snapshots[int(sha)-1].items()}

    def read(self, path, sha):
        try:
            return self.snapshots[int(sha)-1][path]
        except KeyError:
            raise FileNotFoundError(path) from None

    def commit(self, sha, changes, message):
        if sha != self.head():
            raise Conflict("Moved")
        tree = self.snapshots[-1].copy()
        for key, value in changes.items():
            if value is None:
                tree.pop(key, None)
            else:
                tree[key] = value
        if tree != self.snapshots[-1]:
            self.snapshots.append(tree)
            self.writes.append(changes.copy())
        return self.head()


class ImportTests(unittest.TestCase):
    def run_import(self, source, raw, dry=False, limit=10):
        return reconcile(source, raw, max_batches=limit, dry_run=dry)

    def test_batch_is_complete_atomic_and_idempotent(self):
        source, raw = MemoryGit(SOURCE), MemoryGit({})
        status = self.run_import(source, raw)
        self.assertEqual(status["imported"], 1)
        batch_commit = raw.writes[0]
        self.assertIn(STATE, batch_commit)
        manifest_path = next(p for p in batch_commit if p.endswith("manifest.json"))
        meta = json.loads(batch_commit[manifest_path])
        self.assertEqual(meta["source_commit"], source.head())
        self.assertEqual(meta["coverage"], "partial_unverified")
        self.assertEqual(meta["documents"][0]["evidence_ids"], ["one#C01"])
        self.assertEqual(meta["documents"][1]["evidence_ids"], ["one#M01"])
        for entry in meta["documents"]:
            self.assertEqual(batch_commit[entry["path"]], SOURCE[entry["source_path"]])
        self.assertFalse(any(path.endswith(".pdf") for path in raw.files(raw.head())))
        state = json.loads(raw.read(STATE, raw.head()))
        self.assertEqual(state["source_watermark"]["overlap_hours"], 48)
        last_head = raw.head()
        self.assertEqual(self.run_import(source, raw)["imported"], 0)
        self.assertEqual(raw.head(), last_head)

    def test_corrected_export_preserves_original_and_lineage(self):
        source, raw = MemoryGit(SOURCE), MemoryGit({})
        self.run_import(source, raw)
        original = next(p for p in raw.files(raw.head()) if p.endswith("manifest.json"))
        source.commit(source.head(), {CONV: SOURCE[CONV] + b"Amended\n"}, "Update")
        self.assertEqual(self.run_import(source, raw)["imported"], 1)
        manifests = [p for p in raw.files(raw.head()) if p.endswith("manifest.json")]
        self.assertEqual(len(manifests), 2)
        latest = next(p for p in manifests if p != original)
        self.assertEqual(json.loads(raw.read(latest, raw.head()))["supersedes"], original.rsplit("/", 1)[0])
        source.commit(source.head(), {CONV: SOURCE[CONV]}, "Restore")
        self.assertEqual(self.run_import(source, raw)["imported"], 1)
        self.assertEqual(len([p for p in raw.files(raw.head()) if p.endswith("manifest.json")]), 2)

    def test_missing_partner_and_dry_run_never_advance(self):
        source, raw = MemoryGit({CONV: SOURCE[CONV]}), MemoryGit({})
        self.assertEqual(self.run_import(source, raw)["pending_pairs"], 1)
        self.assertEqual(raw.writes, [])
        source.commit(source.head(), {MEM: SOURCE[MEM]}, "Pair completed")
        self.assertEqual(self.run_import(source, raw, dry=True)["imported"], 1)
        self.assertEqual(raw.writes, [])
        self.assertEqual(self.run_import(source, raw)["imported"], 1)

    def test_conflicting_frontmatter_stops_before_publication(self):
        source, raw = MemoryGit(dict(SOURCE, **{MEM: SOURCE[MEM].replace(b"one", b"two")})), MemoryGit({})
        with self.assertRaises(ImportError):
            self.run_import(source, raw)
        self.assertEqual(raw.writes, [])

    def test_legacy_and_late_files_are_reconciled(self):
        source, raw = MemoryGit({CONV: b"Legacy C01", MEM: b"Legacy M01"}), MemoryGit({})
        self.run_import(source, raw)
        late = {"exports/2026/10/01/" + kind + "_older.md": b"Older entry"
                for kind in ("conversations", "memories")}
        source.commit(source.head(), late, "Older export arrived")
        self.assertEqual(self.run_import(source, raw)["imported"], 1)
        state = json.loads(raw.read(STATE, raw.head()))
        self.assertEqual(len(state["batches"]), 2)

    def test_race_leaves_no_dangling_state(self):
        class RacingGit(MemoryGit):
            def commit(self, sha, changes, message):
                raise Conflict("Branch moved")
        raw = RacingGit({})
        with self.assertRaises(Conflict):
            self.run_import(MemoryGit(SOURCE), raw)
        self.assertEqual(raw.writes, [])


if __name__ == "__main__":
    unittest.main()
