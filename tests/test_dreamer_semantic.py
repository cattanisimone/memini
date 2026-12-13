"""Replay semantic retrieval through the existing pinned publication boundary."""
import hashlib
import unittest
from unittest.mock import Mock, patch

from secondbrain.dreamer import run_once
from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import FORGET, STATE, render, packed
from secondbrain.dreamer_semantic import SemanticCandidates, current_candidates, query_text
from test_dreamer import MemoryGit, capture


class SemanticContextTests(unittest.TestCase):
    def test_semantic_candidate_gets_full_context_without_displacing_exact_title(self):
        pages = {
            "wiki/a.md": ({"id": "a", "title": "Sweep"}, "Unrelated"),
            "wiki/b.md": ({"id": "b", "title": "Another sweep"}, "Unrelated"),
            "wiki/c.md": ({"id": "c", "title": "Backup"}, "Recovery"),
            "wiki/z.md": ({"id": "z", "title": "Remote replica"}, "Copies are kept off site"),
            "wiki/d.md": ({"id": "d", "title": "Generic"}, "Unrelated"),
        }
        wiki = MemoryGit({path: render(meta, body) for path, (meta, body) in pages.items()})
        evidence = [{"text": "Backup", "source": {"evidence_ids": []}}]
        lookup = Mock(return_value=["wiki/z.md", "wiki/deleted.md"])
        rows, editable, sources = context_pages(
            pages, wiki.head(), wiki, {}, evidence, 4, 16000, candidate_lookup=lookup)
        lookup.assert_called_once_with(["wiki/a.md", "wiki/b.md"])
        self.assertEqual([row["path"] for row in rows],
                         ["wiki/a.md", "wiki/b.md", "wiki/c.md", "wiki/z.md"])
        self.assertIn("wiki/z.md", editable)
        self.assertIn("not confirmed", rows[-1]["retrieval_hint"])
        self.assertIn(rows[-1]["source_key"], sources)
        self.assertEqual(rows[-1]["body"], pages["wiki/z.md"][1])

    def test_idle_review_pass_uses_semantic_neighbors_and_current_git_content(self):
        path = "wiki/z.md"
        wiki = MemoryGit({"wiki/a.md": render({"id":"a"}, "# Existing"),
                          "wiki/b.md": render({"id":"b"}, "# Unrelated"),
                          path: render({"id":"z", "title":"Duplicate candidate"}, "# Current text")})
        raw = MemoryGit({}, "raw")
        semantic = Mock()
        semantic.candidates.return_value = [path]
        before = raw.head()

        def model(payload):
            self.assertEqual(payload["mode"], "periodic-organization")
            self.assertEqual([r["path"] for r in payload["wiki_pages"]], ["wiki/a.md", path])
            self.assertIn("Current text", payload["wiki_pages"][-1]["body"])
            return {"actions":[]}

        result = run_once(raw, wiki, model=model, page_limit=2, semantic=semantic)
        self.assertEqual(result["mode"], "review")
        args = semantic.candidates.call_args.args
        self.assertEqual(args[2], hashlib.sha256(b"").hexdigest())
        self.assertEqual(args[3], [])
        self.assertEqual(args[4], ["wiki/a.md"])
        self.assertEqual(raw.head(), before)
        self.assertIn(path, wiki.files(wiki.head()))

    def test_forget_pass_never_queries_vector_index(self):
        path = "wiki/secret.md"
        wiki = MemoryGit({path: render({"id":"secret"}, "# Owner note")})
        raw = MemoryGit(dict([capture("owner", "forget", {"paths":[path]}, "forget")]), "raw")
        semantic = Mock()
        run_once(raw, wiki, writers={"owner"}, semantic=semantic,
                 model=lambda _: self.fail("model invoked during forget"))
        semantic.candidates.assert_not_called()
        self.assertNotIn(path, wiki.files(wiki.head()))

    def test_only_exact_current_path_id_and_blob_are_eligible(self):
        eligible = {"wiki/good.md": ("good", "1"), "wiki/changed.md": ("changed", "2")}
        hits = [("wiki/forgotten.md","forgotten","1",0.0),
                ("wiki/changed.md","changed","old",0.01),
                ("wiki/good.md","wrong","1",0.02),
                ("wiki/good.md","good","1",0.03),
                ("wiki/good.md","good","1",0.04)]
        self.assertEqual(current_candidates(hits, eligible), ["wiki/good.md"])

    def test_query_is_bounded_and_keeps_context_on_both_sides(self):
        text = query_text({"text":"START" + "a"*8000 + "END",
                           "context_before":"Before", "context_after":"After"})
        self.assertLessEqual(len(text), 4096)
        for word in ("Before", "START", "END", "After"):
            self.assertIn(word, text)

    def test_stale_forget_policy_does_not_consult_encoder_or_return_candidates(self):
        reader = SemanticCandidates("fixture", "fixture")
        db = Mock()
        db.execute.return_value.fetchone.return_value = None
        with patch("secondbrain.dreamer_semantic.psycopg.connect") as connect, \
             patch.object(reader, "encode") as encode:
            connect.return_value.__enter__.return_value = db
            result = reader.candidates({"wiki/page.md":({"id":"page"},"body")},
                                       {"wiki/page.md":"blob"}, "new-forget-hash",
                                       [{"text":"evidence"}], ["wiki/page.md"])
            self.assertEqual(result, [])
            encode.assert_not_called()

    def test_encoder_failure_falls_back_to_stored_vectors(self):
        reader = SemanticCandidates("fixture", "fixture")
        db = Mock()
        db.execute.return_value.fetchone.return_value = ("generation","profile")
        with patch("secondbrain.dreamer_semantic.psycopg.connect") as connect, \
             patch.object(reader, "encode", return_value=None), \
             patch("secondbrain.dreamer_semantic.seed_vector", return_value="vector"), \
             patch("secondbrain.dreamer_semantic.nearest",
                   return_value=[("wiki/z.md","z","blob-z",0.01)]) as nearest:
            connect.return_value.__enter__.return_value = db
            pages = {"wiki/a.md":({"id":"a"},"a"),"wiki/z.md":({"id":"z"},"z")}
            self.assertEqual(reader.candidates(pages, {"wiki/a.md":"blob-a","wiki/z.md":"blob-z"},
                             "hash", [{"text":"query"}], ["wiki/a.md"]), ["wiki/z.md"])
            nearest.assert_called_once_with(db, "generation", "profile", "vector", "wiki/a.md")

    def test_ephemeral_encoder_reuses_process_and_never_inherits_credentials(self):
        import sys
        from secondbrain.dreamer_semantic import LocalEncoder
        program = """
import os,json,sys
assert os.environ.get('BRAIN_DATABASE_URL') is None
assert os.environ.get('GITHUB_TOKEN') is None
assert os.environ['HF_HUB_OFFLINE']=='1'
for line in sys.stdin:
    row=json.loads(line)
    print(json.dumps({'profile':'fixture','embedding':[1.0]+[0.0]*383}),flush=True)
"""
        local = LocalEncoder(sys.executable)
        with patch("secondbrain.dreamer_semantic.LOCAL_WORKER", program), \
             patch.dict("os.environ",{"GITHUB_TOKEN":"fixture","BRAIN_DATABASE_URL":"fixture"}):
            try:
                first = local.query("Un nome trascritto male")
                pid = local.process.pid
                self.assertEqual(local.query("A second query"), first)
                self.assertEqual(local.process.pid,pid)
                self.assertEqual(first["profile"],"fixture")
            finally:
                local.close()
        self.assertIsNone(local.process)

    def test_production_reader_config_cannot_cross_installations(self):
        import os
        import tempfile
        from pathlib import Path
        from secondbrain.dreamer_semantic import installed_settings
        with tempfile.TemporaryDirectory() as home:
            config = Path(home)/".config/memini/semantic-reader.json"
            config.parent.mkdir(parents=True)
            config.write_text('{"BRAIN_WIKI_REPO":"owner/wiki","BRAIN_WIKI_BRANCH":"main","BRAIN_DREAM_SEMANTIC_DSN":"fixture"}')
            config.chmod(0o600)
            with patch("secondbrain.dreamer_semantic.Path.home",return_value=Path(home)), \
                 patch.dict(os.environ, {"BRAIN_WIKI_REPO":"owner/wiki","BRAIN_WIKI_BRANCH":"main"},clear=True):
                self.assertEqual(installed_settings()["BRAIN_DREAM_SEMANTIC_DSN"],"fixture")
                os.environ["BRAIN_WIKI_REPO"]="owner/other"
                self.assertEqual(installed_settings(),{})
                os.environ["BRAIN_WIKI_REPO"]="owner/wiki"
                os.environ["BRAIN_WIKI_BRANCH"]="other"
                self.assertEqual(installed_settings(),{})
                os.environ["BRAIN_WIKI_BRANCH"]="main"
                config.chmod(0o644)
                self.assertEqual(installed_settings(),{})
