"""Exercise the raw importer, Dreamer publisher and wiki index with one export."""
import json
from pathlib import PurePosixPath
from unittest import TestCase

from secondbrain.dreamer import run_once
from secondbrain.dreamer_inputs import evidence_units
from secondbrain.dreamer_policy import markdown
from secondbrain.gitstore import git_blob_id
from secondbrain.ingest import reconcile
from secondbrain.wiki_index import Forget, chunks, parse_page, visible_pages
from test_ingest import MemoryGit


class PipelineTest(TestCase):
    def test_imported_evidence_remains_citable_from_an_indexed_wiki_chunk(self):
        day = "exports/2026/01/03/"
        header = b"---\nexport_id: polar-log\n---\n"
        observation = "The polar buoy samples the tide at dawn."
        source = MemoryGit({
            day + "conversations_a.md": header + b"## C01\n" + observation.encode() + b"\n",
            day + "memories_a.md": header + b"## M01\nSpare instrument: barometer.\n",
        })
        source.repo = "fixture/source"
        raw, wiki = MemoryGit({}), MemoryGit({})
        raw.repo, wiki.repo = "fixture/raw", "fixture/wiki"
        page_path = "wiki/ocean/tide.md"
        source_revision = source.head()
        self.assertEqual(reconcile(source, raw, max_batches=1, dry_run=False)["imported"], 1)
        raw_revision = raw.head()

        def derive(prompt):
            episode = next(row for row in prompt["episodes"] if observation in row["text"])
            key = episode["source"]["id"]
            return {"actions": [{
                "op": "write", "path": page_path, "id": "tidal-buoy", "type": "observation",
                "title": "Tidal buoy", "context": "ocean",
                "body": "## Sampling\n\n" + observation + " [^" + key + "]",
                "source_keys": [key],
            }]}

        wiki_revision = run_once(raw, wiki, model=derive)["wiki_sha"]
        pages = {path: parse_page(path, wiki.read(path, wiki_revision))
                 for path in wiki.files(wiki_revision) if path.startswith("wiki/") and path.endswith(".md")}
        # The paired memories file is raw evidence and was never published as a wiki claim.
        corpus = list(chunks(visible_pages(pages, Forget.parse(None))))
        self.assertFalse(any("barometer" in chunk.payload for chunk in corpus))
        hit = next(chunk for chunk in corpus if observation in chunk.excerpt)
        self.assertEqual((hit.path, hit.page_id, hit.anchor, hit.context),
                         (page_path, "tidal-buoy", "sampling", "ocean"))

        meta, body = markdown(wiki.read(hit.path, wiki_revision))
        citation, = meta["sources"]
        self.assertIn(citation["evidence_id"], pages[hit.path]["sources"])
        self.assertIn(citation["resource"], body)
        self.assertTrue(citation["resource"].startswith(
            f"https://github.com/{raw.repo}/blob/{raw_revision}/{citation['path']}"))
        self.assertEqual(citation["sha"], raw_revision)

        manifest_path = PurePosixPath(citation["path"]).with_name("manifest.json")
        manifest = json.loads(raw.read(str(manifest_path), citation["sha"]))
        document = next(doc for doc in manifest["documents"] if doc["path"] == citation["path"])
        self.assertIn("polar-log#C01", document["evidence_ids"])
        self.assertEqual((manifest["source_repo"], manifest["source_commit"]),
                         (source.repo, source_revision))
        original = source.read(document["source_path"], manifest["source_commit"])
        self.assertEqual(git_blob_id(original), document["sha"])
        self.assertEqual(raw.read(citation["path"], citation["sha"]), original)
        self.assertIn(observation.encode(), original)

    def test_imported_document_observation_times_and_legacy_fallback(self):
        day = "exports/2026/01/03/"
        times = {"conversations": "2026-01-03T08:03:00+01:00",
                 "memories": "2026-01-03T08:07:00+01:00"}
        source = MemoryGit({
            day + kind + "_a.md": (
                f"---\nexport_id: polar-log\nextracted_at: '{when}'\n---\n"
                f"## {episode}\nA synthetic observation.\n"
            ).encode()
            for (kind, when), episode in zip(times.items(), ["C01", "M01"], strict=True)
        })
        raw = MemoryGit({})
        self.assertEqual(reconcile(source, raw, max_batches=1, dry_run=False)["imported"], 1)
        manifest_path, = [p for p in raw.files(raw.head()) if p.endswith("/manifest.json")]
        manifest = json.loads(raw.read(manifest_path, raw.head()))

        def observation_times():
            revision = raw.head()
            files = raw.files(revision)
            by_kind = {}
            for doc in manifest["documents"]:
                _, units = evidence_units(raw, revision, files, doc["path"])
                by_kind[doc["kind"]] = {record.get("observed_at") for _, _, record in units}
            return by_kind

        expected = {kind: {value} for kind, value in times.items()}
        self.assertEqual(observation_times(), expected)

        batch_time = "2026-01-03T08:45:00+01:00"
        manifest["extracted_at"] = batch_time
        legacy = next(doc for doc in manifest["documents"] if doc["kind"] == "memories")
        legacy.pop("metadata")
        raw.commit(raw.head(), {manifest_path: json.dumps(manifest).encode()}, "Legacy batch date")
        self.assertEqual(observation_times(), {"conversations": expected["conversations"],
                                              "memories": {batch_time}})

        del manifest["extracted_at"]
        raw.commit(raw.head(), {manifest_path: json.dumps(manifest).encode()}, "Undated legacy batch")
        self.assertEqual(observation_times(), {"conversations": expected["conversations"],
                                              "memories": {None}})
