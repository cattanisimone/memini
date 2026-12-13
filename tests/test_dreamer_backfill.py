"""Replay the metadata-only backfill with synthetic local wiki snapshots."""
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO

from secondbrain.dreamer_backfill import (PendingForget, classification_bytes, pending,
                                        run_batch, run_backfill)
from secondbrain.dreamer_policy import markdown, classification_digest, FORGET, STATE
from secondbrain.gitstore import Conflict

from test_dreamer import MemoryGit, capture


def document(pid, body, **meta):
    return ("---\n" + json.dumps({"id": pid, **meta}) + "\n---\n").encode() + body


def model(payload):
    assert payload["mode"] == "classification-backfill"
    assert payload["episodes"] == []
    return {"actions": [{"op": "classify", "path": row["path"], "id": row["id"],
                          "classification": {"domain": ["technology/data-engineering"]}}
                         for row in payload["wiki_pages"]]}


class BackfillTests(unittest.TestCase):
    def test_metadata_only_and_resumable(self):
        body = b"\n# Heading\r\n\r\nManual text with spaces  \r\n\r\n"
        already = document("old", body, classification={"domain": ["existing"]},
                           dreamer_classification_sha256=classification_digest({"domain": ["existing"]}))
        manual = document("manual", body, classification={"domain": ["owner"]})
        owner_empty = document("owner-empty", body, dreamer_preserve_fields=["classification"])
        original = {
            "wiki/concepts/a.md": document("a", body, title="Original", sources=[], depends_on=[]),
            "wiki/concepts/b.md": document("b", body),
            "wiki/concepts/c.md": document("c", body),
            "wiki/concepts/old.md": already,
            "wiki/concepts/manual.md": manual,
            "wiki/concepts/owner-empty.md": owner_empty,
            "wiki/index.md": document("index", body, type="index"),
            STATE: b'{"version":1,"cursor":"untouched"}',
        }
        raw, wiki = MemoryGit({}, "raw"), MemoryGit(original)
        calls = []
        def classify(payload):
            calls.append([row["id"] for row in payload["wiki_pages"]])
            return model(payload)
        with redirect_stdout(StringIO()):
            result = run_backfill(raw, wiki, model=classify, batch_size=2)
            again = run_backfill(raw, wiki, model=classify, batch_size=2)
        self.assertEqual(result["published"], 3)
        self.assertEqual(result["batches"], 2)
        self.assertEqual(again["published"], 0)
        self.assertEqual(calls, [["a", "b"], ["c"]])
        self.assertEqual(wiki.head(), result["wiki_sha"])
        current = wiki.snapshot(wiki.head())
        self.assertEqual(set(current), set(original))
        for path, before in original.items():
            if path in {"wiki/concepts/a.md", "wiki/concepts/b.md", "wiki/concepts/c.md"}:
                meta, content = markdown(current[path])
                old_meta, old_content = markdown(before)
                self.assertEqual(content, old_content)
                self.assertEqual(current[path].split(b"---\n", 2)[2], body)
                self.assertEqual(meta["dreamer_classification_sha256"], classification_digest(meta["classification"]))
                self.assertEqual({k:v for k,v in meta.items() if k not in
                                  {"classification","dreamer_classification_sha256"}}, old_meta)
            else:
                self.assertEqual(current[path], before)

    def test_incomplete_or_wrong_operation_cannot_write(self):
        raw, wiki = MemoryGit({}, "raw"), MemoryGit({"wiki/a.md": document("a", b"Original")})
        initial = wiki.head()
        for response in ({"actions": []}, {"actions": [{"op": "write", "path": "wiki/a.md",
                              "id": "a", "classification": {}}]},
                         {"actions": [{"op": "classify", "path": "wiki/a.md", "id": "wrong",
                              "classification": {}}]}):
            with self.assertRaises(ValueError):
                run_batch(raw, wiki, model=lambda _: response)
            self.assertEqual(wiki.head(), initial)

    def test_forget_control_preempts_model(self):
        raw = MemoryGit(dict([capture("owner", "erase", {"paths": ["wiki/a.md"]}, kind="forget")]), "raw")
        wiki = MemoryGit({"wiki/a.md": document("a", b"Never pass to model")})
        before = wiki.head()
        with self.assertRaises(PendingForget):
            run_batch(raw, wiki, model=lambda _: self.fail("model must not run"), writers=("owner",))
        self.assertEqual(wiki.head(), before)

    def test_new_forget_during_model_prevents_publication(self):
        raw, wiki = MemoryGit({}, "raw"), MemoryGit({"wiki/a.md": document("a", b"Original")})
        before = wiki.head()
        def classify(payload):
            raw.commit(raw.head(), dict([capture("owner","erase",{"paths":["wiki/a.md"]},kind="forget")]),"forget")
            return model(payload)
        with self.assertRaises(Conflict):
            run_batch(raw, wiki, model=classify, writers=("owner",))
        self.assertEqual(wiki.head(), before)

    def test_empty_classification_is_reviewed_and_bom_preserved(self):
        original = b"\xef\xbb\xbf" + document("a", b"\r\nBody\r\n")
        classified = classification_bytes(original, {"classification": {}})
        self.assertTrue(classified.startswith(b"\xef\xbb\xbf"))
        meta, body = markdown(classified)
        self.assertEqual(body, "\r\nBody\r\n")
        self.assertEqual(meta["classification"], {})
        self.assertEqual(meta["dreamer_classification_sha256"],classification_digest({}))
        self.assertEqual(pending({"wiki/a.md": (meta, body)}), [])
