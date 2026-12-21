"""Run with unittest. Database and model checks use explicitly enabled local fixtures."""

import hashlib
import json
import os
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from secondbrain.dreamer_policy import render
from secondbrain.dreamer_publish import apply_actions
from secondbrain.embeddings import Encoder, vector_text
from secondbrain.indexer import install_schema, reconcile, reconcile_latest
from secondbrain.wiki_index import EMPTY_HASH, Forget, chunks, parse_page, visible_pages


class Wiki:
    def __init__(self, data):
        self.data = dict(data)
        self.reads = []
        self.snapshots = {}

    def head(self):
        manifest = json.dumps(self.files(None), sort_keys=True).encode()
        sha = hashlib.sha256(manifest).hexdigest()[:40]
        self.snapshots[sha] = self.data.copy()
        return sha

    def is_ancestor(self, older, newer):
        return True  # the fixture uses a single, fast-forward-only branch

    def files(self, sha):
        data = self.data if sha is None else self.snapshots[sha]
        return {p: hashlib.sha256(text.encode()).hexdigest() for p, text in data.items()}

    def read(self, path, sha):
        self.reads.append(path)
        return self.snapshots[sha][path].encode()


class FixtureEncoder:
    """A fixed vector tests the storage/query contract without downloading weights."""

    profile = "fixture-v1"
    def passages(self, texts):
        return [[1.0] + [0.0] * 383 for _ in texts]


class EncoderBatchTest(unittest.TestCase):
    def assert_batch_invariance(self, encoder):
        passages = [
            "The tide gauge is checked before each sailing trip.",
            " ".join(["A maintenance log records wind speed and wave height alongside the harbor entrance."] * 24),
            "A snow survey.",
        ]
        expected = [encoder.passages([text])[0] for text in passages]
        for order in ([0, 1, 2], [2, 1, 0]):
            actual = encoder.passages([passages[i] for i in order])
            self.assertEqual(len(actual), len(order))
            for vector, original in zip(actual, order):
                with self.subTest(order=order, passage=original):
                    self.assertTrue(vector == expected[original], "Coordinates changed with batch composition")

    @unittest.skipUnless(find_spec("numpy"), "Install the local encoder dependencies")
    def test_padding_sensitive_runtime(self):
        class Model:
            max_seq_length = 96

            def tokenizer(self, text, **kwargs):
                return SimpleNamespace(input_ids=text.split())

            def encode(self, texts, batch_size=32, **kwargs):
                # Simulate padding-sensitive floating point arithmetic in each inference batch.
                vectors = []
                for start in range(0, len(texts), batch_size):
                    group = texts[start:start + batch_size]
                    width = max(len(text) for text in group)
                    for text in group:
                        vectors.append([len(text), 1.0 + width * 1e-6] + [0.0] * 382)
                return vectors

        encoder = Encoder()
        with patch.object(encoder, "_load", return_value=Model()):
            self.assert_batch_invariance(encoder)

    @unittest.skipUnless(os.getenv("BRAIN_TEST_MODEL") == "1", "Opt in to real multilingual model weights")
    def test_e5_mixed_and_reordered_texts_match_singletons(self):
        self.assert_batch_invariance(Encoder())


class WikiTest(unittest.TestCase):
    def test_cited_effective_dates_and_resolved_links(self):
        from secondbrain.wiki_index import parse_page
        from secondbrain.dreamer_publish import dated_fact, ProposalRejected
        page = parse_page("wiki/docs/a.md", b"""---
type: project
classification:
  project: [lunar]
---
# Old
- [preference] @valid[2025-01-01,2025-02-01) Daily [^a]
## New
- [decision] @valid[2025-02-01,) @supersedes[#old] Weekly [^b]
[Next](../b.md#due)
~~~
- [decision] @valid[2025-02-01,) Ignore [^a]
[Hidden](other.md)
~~~
- [decision] @valid[2025-03-01,) Missing definition [^c]
[^a]: <https://example.test/a>
[^b]: <https://example.test/b>
""")
        assert page["projects"] == ["lunar"] and page["links"] == ["wiki/b.md"]
        assert [fact["anchor"] for fact in page["facts"]] == ["old", "new"]
        assert page["facts"][1]["supersedes"] == "old"
        assert page["facts"][1]["end"] is None
        for invalid in ("[2025-02-30,) Text [^a]", "[2025-02-10,2024-12-01) Text [^a]", "[2025-01-01,) Missing"):
            with self.assertRaises(ProposalRejected):
                dated_fact("- [decision] @valid" + invalid, strict=True)

    def test_sentences_and_nested_sections_survive_reordering(self):
        page = parse_page("wiki/public/index.md", "---\nid: atlas\ncontext: work\n---\n# Città\n## Idee\nRoma\n## Idee\nTorino".encode())
        self.assertEqual(["città", "idee", "idee-1"], [part["anchor"] for part in page["parts"]])
        leaf = parse_page("wiki/public/customer/foo.md", b"# A\n~~~\n## literal example\n~~~\nBody")
        passages = list(chunks({"wiki/public/index.md": page, "wiki/public/customer/foo.md": leaf}))
        self.assertEqual({"work"}, {c.context for c in passages})
        self.assertTrue(any("## literal example" in c.excerpt for c in passages))
        self.assertEqual(len(passages), len({c.chunk_id for c in passages}))

    def test_published_footnotes_and_empty_sections_do_not_become_passages(self):
        path, ref = "wiki/topic.md", "src-example"
        url = "https://github.com/example/raw/blob/abc/" + "source/" * 250 + "note.md#L1"
        source = {"id": ref, "resource": url, "evidence_id": "origin-id"}
        manual = "# Notes\nManual paragraph.\n\n[^note]: A hand-written explanation.\n"
        pages = {path: ({"id": "topic"}, manual)}
        action = {"op": "write", "path": path, "id": "topic", "title": "Topic", "type": "topic",
                  "body": "# Topic\n## Empty\n## Decision\nKeep a dated copy. [^src-example]",
                  "source_keys": [ref]}
        apply_actions({"actions": [action]}, pages, {path}, {ref: source}, [], {})
        page = parse_page(path, render(*pages[path]))
        passages = list(chunks({path: page}))
        self.assertEqual(["notes", "decision"], [p.anchor for p in passages])
        self.assertIn("A hand-written explanation", passages[0].excerpt)
        self.assertIn("Keep a dated copy.", passages[1].excerpt)
        self.assertIn("origin-id", page["sources"])
        self.assertIn(url, page["sources"])
        for p in passages:
            self.assertNotIn(url, p.payload)
            self.assertNotIn("<!--", p.payload)
        self.assertEqual({"notes", "topic", "empty", "decision"}, {p["anchor"] for p in page["parts"]})

    def test_manual_footnotes_navigation_and_fenced_code_survive(self):
        path = "wiki/code.md"
        source = "[^example]: <https://example.org/ref>"
        text = ("---\nsources:\n  - id: example\n    resource: https://example.org/ref\n---\n"
                "# Manual\n" + source + "\n<!-- brain:pages -->\n- [Map](map.md)\n<!-- /brain:pages -->\n"
                "## Code\n~~~md\n<!-- dreamer:begin -->\n# literal heading\n" + source + "\n~~~\n"
                "## Empty\n<!-- dreamer:begin -->\n[^example]\n" + source + "\n<!-- dreamer:end -->")
        page = parse_page(path, text.encode())
        parts = list(chunks({path: page}))
        self.assertEqual(["manual", "code"], [p.anchor for p in parts])
        self.assertIn(source, parts[0].excerpt)
        self.assertIn("[Map](map.md)", parts[0].excerpt)
        self.assertNotIn("brain:pages", parts[0].excerpt)
        self.assertIn("<!-- dreamer:begin -->\n# literal heading\n" + source, parts[1].excerpt)

    def test_forget_blocks_derivations_and_invalid_ledgers_fail_closed(self):
        pages = {
            "wiki/original.md": {"id": "p1", "sources": ["raw-id"], "depends_on": []},
            "wiki/other.md": {"id": "p2", "sources": [], "depends_on": ["p1"]},
            "wiki/unrelated.md": {"id": "p3", "sources": [], "depends_on": []},
        }
        ledger = Forget.parse(b'{"version":1,"entries":[{"id":"f","evidence_ids":["raw-id"]}]}')
        self.assertEqual(["wiki/unrelated.md"], list(visible_pages(pages, ledger)))
        self.assertEqual(hashlib.sha256(b"").hexdigest(), Forget.parse(None).hash)
        with self.assertRaises(ValueError):
            Forget.parse(b'{"version":1,"entries":[{"id":"x","bad":"schema"}]}')
        with self.assertRaises(ValueError):
            parse_page("wiki/x.md", b"---\nid: bad\n# Unterminated")

    def test_nested_source_ids_survive_export_overlap(self):
        page = parse_page("wiki/memory.md", (
            "---\nid: retained\nsources:\n"
            "  - path: reused/export.md\n    evidence_ids: [batch-a#C01, batch-b#C01]\n"
            "    origin_ids: [origin:C78]\n    fingerprint: fp:1234\n    resource: session:5678\n---\n# Original"
        ).encode())
        for ref in ("batch-a#C01", "fp:1234", "session:5678", "origin:C78"):
            with self.subTest(reference=ref):
                rule = Forget("hash", set(), set(), {ref})
                self.assertEqual({}, visible_pages({"wiki/memory.md": page}, rule))

    def test_rejects_bad_vectors(self):
        for vec in ([], [0.0] * 384, [float("nan")] * 384, [float("inf")] * 384):
            with self.assertRaises(ValueError):
                vector_text(vec)


@unittest.skipUnless(os.getenv("BRAIN_TEST_DATABASE_URL"), "Provide a disposable PostgreSQL + pgvector database")
class IndexDatabaseTest(unittest.TestCase):
    def setUp(self):
        import psycopg

        self.db = psycopg.connect(os.environ["BRAIN_TEST_DATABASE_URL"])
        self.addCleanup(self.db.close)
        self.db.execute("SELECT 1")  # outer transaction, including DDL, rolled back at close
        install_schema(self.db)
        if self.db.execute("SELECT count(*) FROM brain_index.state").fetchone()[0]:
            self.fail("Use a disposable empty DB for BRAIN_TEST_DATABASE_URL")
        self.git = Wiki({
            "wiki/projects/index.md": "---\nid: root\ncontext: work\n---\n# Active projects",
            "wiki/projects/old.md": "---\nid: app\n---\n# Backup\nKeep an encrypted copy off-site.",
            "wiki/tmp.md": "# Previous note",
        })
        self.encoder = FixtureEncoder()

    def search(self, query, embedding=None, context=None, forget_hash=EMPTY_HASH, limit=10):
        return self.db.execute("""SELECT page_id,path,anchor,excerpt,wiki_sha,context
               FROM public.brain_search(%s,%s,%s,%s,%s,%s)""",
               (query, vector_text(embedding) if embedding is not None else None, limit,
                context, forget_hash, self.encoder.profile if embedding is not None else None)).fetchall()

    @unittest.skipUnless(os.getenv("BRAIN_TEST_MODEL") == "1", "Opt in to real multilingual model weights")
    def test_aurora_retrieval(self):
        """Use a disposable index and real E5 vectors for the four-language suite."""
        import runpy
        quality = runpy.run_path(str(Path(__file__).parents[1] / "scripts/retrieval_quality.py"))
        suite = json.loads(quality["SUITE"].read_text(encoding="utf-8"))
        dates = {case["path"]: case for case in suite["temporal"]}
        pages = {}
        for topic in suite["topics"]:
            path, = topic["expected"]
            text = topic["passage"]
            if path in dates:
                case = dates[path]
                text = (f"- [{case['kind']}] @valid[{case['start']},) {text} [^field]\n\n"
                        "[^field]: <https://example.invalid/aurora/field>")
            pages[path] = f"# {Path(path).stem.title()}\n{text}\n"
        encoder = Encoder()
        reconcile(self.db, Wiki(pages), encoder)
        vectors = {q: vector_text(encoder.query(q))
                   for topic in suite["topics"] for q in topic["questions"].values()}

        def lookup(q, mode, filters):
            vector = None if mode == "lexical" else vectors[q]
            row = self.db.execute(quality["RANK"], (q, vector, EMPTY_HASH, encoder.profile if vector else None,
                                                   json.dumps(filters), mode == "hybrid")).fetchone()
            self.assertEqual(row[1], "true")
            return row[2]

        report = quality["evaluate"](suite, set(pages), lookup)
        self.assertEqual(report["negative"], [4, 4])
        self.assertEqual(report["temporal"], [8, 8])
        for lang in quality["LANGUAGES"]:
            self.assertEqual(report["groups"]["hybrid"][lang]["n"], 25)
            self.assertGreaterEqual(report["groups"]["hybrid"][lang]["five"], 20)
        # Top-five recall alone concealed three losses at rank one.
        self.assertGreaterEqual(report["groups"]["hybrid"]["all"]["first"], 93)
        self.assertGreaterEqual(report["groups"]["hybrid"]["all"]["five"], 99)
        self.assertGreaterEqual(report["groups"]["lexical"]["en"]["first"], 22)
        self.assertEqual(report["regressed"], 0)
        print("Aurora retrieval", json.dumps(report["groups"], sort_keys=True))


        questions = quality["load_questions"](quality["SUITE"].with_name("questions.json").read_bytes())
        for field in ("query", "short"):
            v = {c[field]: vector_text(encoder.query(c[field])) for c in questions["cases"]}
            with self.db.cursor() as cur:
                score = quality["score_passages"](cur, questions, set(pages), v, encoder.profile,
                                                  EMPTY_HASH, Wiki(pages).head(), field)
            self.assertEqual(score["missing"], 0)
            self.assertEqual(score["marked"], 4)
            self.assertGreaterEqual(score["markers"][1], 3)
            self.assertEqual(score["strict"], [0, 0])  # Plain field notes have no immutable Raw pins.
            print("Aurora passages", field, json.dumps(score))

    def test_typed_links_survive_indexing_in_both_directions(self):
        install_schema(self.db)  # Upgrading an existing installation must be safe.

        def page(pid, title, links):
            return render({"id": pid, "title": title, "context": "work", "type": "concept",
                           "semantic_links": links}, f"# {title}\n\nRead the {title} log at dawn.").decode()

        wiki = Wiki({"wiki/dawn.md": page("dawn", "First observation", {"tide": "instance_of"}),
                     "wiki/tide.md": page("tide", "Tidal survey", {})})
        revision = reconcile(self.db, wiki, self.encoder)["wiki_sha"]
        for seed, target, reason in [("dawn", "tide", "links_to"), ("tide", "dawn", "linked_from")]:
            result = self.db.execute("SELECT public.brain_context(%s,%s,%s,10)",
                                     (f"wiki/{seed}.md", revision, EMPTY_HASH)).fetchone()[0]
            self.assertEqual(result["state"], "ready", result)
            link, = result["related"]
            self.assertEqual((link["path"], link["reason"], link["relation"]),
                             (f"wiki/{target}.md", reason, "instance_of"))

    def test_synthesis_enters_search_and_expires_without_removing_history(self):
        from test_dreamer_reflection import records, attempt, review
        pages = records()
        state = {}
        self.assertEqual(attempt(pages, state), {"outcome": "published"})
        path, = [p for p in pages if p.startswith(review.PREFIX)]
        git = Wiki({p: render(*row).decode() for p, row in pages.items()})
        reconcile(self.db, git, self.encoder)
        hits = self.search("When does the restore pass?", context="personal", limit=3)
        self.assertIn(path, [row[1] for row in hits])
        self.assertFalse(self.search("restore", context="work"))
        self.assertIn("mirror-0", [row[0] for row in self.search("July")])
        meta, body = pages["wiki/notes/mirror-1.md"]
        pages["wiki/notes/mirror-1.md"] = meta, body + "\nThe requirements changed."
        self.assertEqual(attempt(pages, state, enabled=False), {"withdrawn": 1})
        git.data = {p: render(*row).decode() for p, row in pages.items()}
        reconcile(self.db, git, self.encoder)
        self.assertFalse(self.search("restore"))
        self.assertIn("mirror-0", [row[0] for row in self.search("July")])

    def test_complete_passage_refs_and_local_metadata_upgrade(self):
        import tempfile
        from secondbrain.gitstore import git_blob_id
        from secondbrain.indexer import refresh_passage_pins

        path = "wiki/relay.md"
        key = "src-" + "a" * 20
        sha = "b" * 40
        resource = f"https://github.com/owner/raw/blob/{sha}/notes/a.md#L1-L2"
        ref = f"[^{key}]"
        body = f"""---
type: concept
sources:
- id: {key}
  resource: {resource}
  path: notes/a.md
  sha: {sha}
---
<!-- dreamer:begin -->
# Aurora relay

The relay moved uphill. {ref}

{ref}: <{resource}>
<!-- dreamer:end -->
"""
        for invalid in [body.replace("concept", "todo"), body.replace("uphill", "@valid[2026-01-01,)"),
                        body.replace("uphill", "\x60uphill\x60"), body.replace("uphill", "x"*1500),
                        body.replace(sha, "main", 1), body.replace("uphill", "[^unknown]"),
                        body.replace("<!-- dreamer:end -->", f"{ref}: <{resource}>\n<!-- dreamer:end -->"),
                        body.replace("The relay", "## History\nThe relay"), body+"A manual correction."]:
            self.assertNotIn("answer_pins", parse_page(path, invalid.encode()))
        self.git = Wiki({path: body})
        reconcile(self.db, self.git, self.encoder)
        expected = [{"key": key, "resource": resource}]
        def refs(filters=None):
            return self.recall("Aurora relay", filters)["results"][0].get("direct_refs")
        self.assertEqual(refs(), expected)
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location("quality", Path(__file__).resolve().parents[1] / "scripts/retrieval_quality.py")
        quality = module_from_spec(spec)
        spec.loader.exec_module(quality)
        result = self.db.execute(quality.PASSAGES, ("Aurora relay", None, EMPTY_HASH, None,
                                 ["moved", "UPHILL"], "https://github.com/owner/raw/blob/", path)).fetchone()
        self.assertEqual(result[1:], ("true", "false", 1, 1, 1))
        for markers, prefix, expected_ranks in [(["moved", "absent"], "owner/raw", (1, None, None)),
                                          (["moved"], "owner/other", (1, 1, None))]:
            result = self.db.execute(quality.PASSAGES, ("Aurora relay", None, EMPTY_HASH, None,
                                     markers, f"https://github.com/{prefix}/blob/", path)).fetchone()
            self.assertEqual(result[3:], expected_ranks)
        self.assertIsNone(refs({"group_by": "passage"}))
        self.assertIsNone(refs({"include_indexes": True}))
        old = self.db.execute("SELECT generation FROM brain_index.state").fetchone()
        self.db.execute("UPDATE brain_index.documents SET parsed=parsed-'answer_pins', blob_sha=%s",
                        (git_blob_id(body.encode()),))
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / path
            file.parent.mkdir()
            file.write_text(body+"changed")
            self.assertEqual(refresh_passage_pins(self.db, Path(root)), 0)
            self.assertIsNone(refs())
            file.write_text(body)
            self.assertEqual(refresh_passage_pins(self.db, Path(root)), 1)
            self.assertEqual(refresh_passage_pins(self.db, Path(root)), 0)
        self.assertEqual(refs(), expected)
        self.assertEqual(self.db.execute("SELECT generation FROM brain_index.state").fetchone(), old)

    def test_recall_and_context_policy_contract(self):
        self.db.execute((Path(__file__).parent / "recall.sql").read_text(encoding="utf-8"))

    def recall(self, query, filters=None, *, hybrid=False, context=None, limit=5):
        vector = vector_text([1.0] + [0.0]*383) if hybrid else None
        return self.db.execute("SELECT public.brain_recall(%s,%s,%s,%s,%s,%s,%s::jsonb)",
                               (query, vector, limit, context, EMPTY_HASH,
                                self.encoder.profile if hybrid else None,
                                json.dumps(filters or {}))).fetchone()[0]

    def test_name_lookup_beats_frequent_mentions_without_widening_scope(self):
        for kind, name, stem, title in (
            ("project", "Aurora Lab", "projects/aurora-lab", "Aurora Lab and the radio team"),
            ("person", "Alix Neve", "people/pilot", "Alix Neve"),
        ):
            with self.subTest(kind=kind):
                target = "wiki/" + stem + ".md"
                pages = {target: f"---\nid: entity\ntype: {kind}\ncontext: work\ntitle: {title}\n---\nRadio tests."}
                for n in range(55):
                    pages[f"wiki/notes/item-{n}.md"] = (
                        f"---\ntype: note\ncontext: work\n---\n# {name} item {n}\n" + (name + " ") * 20 + str(n)
                    )
                reconcile(self.db, Wiki(pages), self.encoder)
                for hybrid in (False, True):
                    found = self.recall(name.upper(), hybrid=hybrid, limit=1)["results"]
                    self.assertEqual(found[0]["path"], target)
                    self.assertEqual(self.recall(name, context="other")["results"], [])
                    for filters in ({"type":"note"}, {"group_by":"passage"}, {"include_indexes":True}):
                        sampled = self.recall(name, filters, hybrid=hybrid)["results"]
                        self.assertTrue(sampled)
                        self.assertNotEqual(sampled[0]["path"], target)
                    self.assertFalse(self.recall(name, {"kind":"decision"}, hybrid=hybrid)["results"])
                    self.assertNotEqual(self.recall(name + " item", hybrid=hybrid)["results"][0]["path"],target)

    def test_natural_questions_recover_without_widening_negative_controls(self):
        fixtures = Path(__file__).parent / "fixtures"
        cases = json.loads((fixtures / "bilingual_search.json").read_text(encoding="utf-8"))
        suite = json.loads((fixtures / "lexical_questions.json").read_text(encoding="utf-8"))
        self.assertEqual(set(suite["questions"]), {case["id"] for case in cases})
        self.assertEqual((len(cases), len(suite["negative"])), (30, 12))
        pages = {f"wiki/{case['id']}.md": f"# {case['title']}\n{case['body']}" for case in cases}
        revision = reconcile(self.db, Wiki(pages), self.encoder)["wiki_sha"]
        hits = set()
        for pid, query in suite["questions"].items():
            data = self.recall(query)
            paths = [r["path"] for r in data["results"]]
            self.assertEqual([r[1] for r in self.search(query, limit=5)], paths, query)
            self.assertEqual(data["wiki_sha"], revision)
            if paths and paths[0] == f"wiki/{pid}.md":
                hits.add(pid)
        self.assertTrue({"orchard", "library", "gallery", "laundry", "archive"} <= hits)
        self.assertGreaterEqual(len(hits), 27, set(suite["questions"]) - hits)
        for query in suite["negative"]:
            self.assertEqual(self.recall(query)["results"], [], query)
            self.assertEqual(self.search(query), [], query)

    def test_stemming_honors_scope_precision_and_existing_matches(self):
        query = "Where can I extend the loan of a book?"
        book = "A library member may renew borrowed books before their loan expires."
        docs = {"wiki/loan.md": "---\nid: loans\ncontext: work\ntype: concept\n---\n# Library\n" + book}
        reconcile(self.db, Wiki(docs), self.encoder)
        result = self.recall(query, context="work")
        self.assertTrue(result["relaxed"])
        self.assertEqual([r["path"] for r in result["results"]], ["wiki/loan.md"])
        self.assertEqual(self.search(query, context="work")[0][0], "loans")
        self.assertFalse(self.search(query, context="other"))
        self.assertFalse(self.recall(query, context="other")["results"])
        for filters in [{"project":"another"}, {"type":"todo"}, {"valid_at":"2026-03-01"}, {"kind":"decision"}]:
            self.assertFalse(self.recall(query, filters)["results"])
        for precise in [f'"{query}"', query + " 42", query + " AND shelf"]:
            self.assertFalse(self.recall(precise)["results"])
            self.assertFalse(self.search(precise))
        docs["wiki/other.md"] = "# Desk\nExtend the loan of a book with your membership card."
        reconcile(self.db, Wiki(docs), self.encoder)
        self.assertEqual([r["path"] for r in self.recall(query)["results"]], ["wiki/other.md"])

    def test_current_claim_precedes_expired_match_without_hiding_history(self):
        def entry(title, interval, claim, ctx="work", kind="decision"):
            return (f"---\ncontext: {ctx}\n---\n# {title}\n- [{kind}] @valid[{interval}) {claim} [^field]\n\n"
                    "[^field]: <https://example.invalid/radio>")
        old = entry("Aurora radio schedule", "2020-01-01,2021-03-01", "Aurora radio schedule starts at sunset")
        def compare(start="2021-03-01", ctx="work", kind="decision", claim="Radio schedule for Aurora starts at dawn"):
            new = entry("Updated field instructions", start + ",", claim, ctx, kind)
            reconcile(self.db, Wiki({"wiki/old.md":old, "wiki/new.md":new}), self.encoder)
        compare()
        query = "Aurora radio schedule"
        for hybrid in (False, True):
            question = "What is the Aurora radio schedule?"
            self.assertEqual(self.recall(question, hybrid=hybrid)["results"][0]["path"], "wiki/new.md")
            rows = self.recall(query, hybrid=hybrid)["results"]
            self.assertEqual([r["path"] for r in rows], ["wiki/new.md", "wiki/old.md"])
            self.assertGreater(rows[0]["score"], rows[1]["score"])
            self.assertEqual(self.recall(query, hybrid=hybrid, limit=1)["results"], rows[:1])
        historical = self.recall("What was the Aurora radio schedule?")
        self.assertEqual(historical["results"][0]["path"], "wiki/old.md")
        for day, path in [("2021-02-28","wiki/old.md"), ("2021-03-01","wiki/new.md")]:
            rows = self.recall(query, {"kind":"decision", "valid_at":day})["results"]
            self.assertEqual([r["path"] for r in rows], [path])
        self.assertEqual(self.recall(query, {"group_by":"passage"})["results"][0]["path"], "wiki/old.md")
        for options in ({"ctx":"other"}, {"kind":"preference"}, {"start":"2021-03-02"},
                        {"start":"2999-01-01"}, {"claim":"Dawn shift starts early"}):
            compare(**options)
            self.assertEqual(self.recall(query)["results"][0]["path"], "wiki/old.md", options)

    def test_question_recovery_and_navigation_on_thirty_titles(self):
        """Lexical regression for questions containing title terms. No translation assumed."""
        cases = json.loads((Path(__file__).parent / "fixtures/bilingual_search.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 30)
        pages = {f"wiki/{case['id']}.md": f"# {case['title']}\n{case['body']}" for case in cases}
        pages["wiki/index.md"] = "# Topics\n" + "\n".join(case["title"] for case in cases)
        revision = reconcile(self.db, Wiki(pages), self.encoder)["wiki_sha"]
        for case in cases:
            title = case["title"]
            query = f"Where can I find {title}?" if case["source_language"] == "en" else f"Come posso vedere {title}?"
            with self.subTest(topic=case["id"]):
                data = self.db.execute(
                    "SELECT public.brain_recall(%s,NULL,5,NULL,%s,NULL,'{}'::jsonb)", (query, EMPTY_HASH)
                ).fetchone()[0]
                self.assertEqual(data["wiki_sha"], revision)
                self.assertTrue(data["relaxed"] and data["metadata_ready"])
                paths = [row["path"] for row in data["results"]]
                self.assertIn(f"wiki/{case['id']}.md", paths)
                self.assertNotIn("wiki/index.md", paths)
                self.assertEqual(len(paths), len(set(paths)))

    def test_dreamer_semantic_neighbors_reuse_pgvector_and_require_current_blobs(self):
        from secondbrain.dreamer_semantic import nearest, seed_vector, current_candidates

        class SemanticFixture:
            profile = "fixture-semantic"
            def passages(self, texts):
                return [[1.0, 0.0] + [0.0]*382 if "encrypted" in text else
                        [0.0, 1.0] + [0.0]*382 for text in texts]

        other = "wiki/recovery.md"
        seed = "wiki/projects/old.md"
        self.git.data[other] = "---\nid: recovery\n---\n# Remote replica\nKeep an encrypted copy."
        profile = SemanticFixture.profile
        result = reconcile(self.db, self.git, SemanticFixture())
        self.db.execute("SET LOCAL search_path = pg_catalog, extensions, public")
        tree = self.git.files(result["wiki_sha"])
        vec = seed_vector(self.db, result["generation"], profile, seed, "app", tree[seed])
        self.assertIsNotNone(vec)
        hits = nearest(self.db, result["generation"], profile, vec, seed)
        self.assertEqual(hits[0][:3], (other, "recovery", tree[other]))
        self.assertNotIn(seed, [row[0] for row in hits])
        self.assertEqual(current_candidates(hits,{other:("recovery",tree[other])}),[other])
        # A stale index can still supply an unchanged page, never a changed one.
        self.git.data[other] += "\nUpdated by owner."
        self.assertEqual(current_candidates(hits,{other:("recovery",self.git.files(None)[other])}),[])
        self.assertIsNone(seed_vector(self.db, result["generation"], profile, seed, "app", "wrong"))

    def test_incremental_rebuild_and_context_updates(self):
        result = reconcile(self.db, self.git, self.encoder)
        self.assertEqual("published", result["status"])
        self.assertEqual("app", self.search("encrypted")[0][0])
        self.assertEqual("current", reconcile(self.db, self.git, self.encoder)["status"])
        self.git.data["wiki/projects/new.md"] = self.git.data.pop("wiki/projects/old.md")
        self.git.data["wiki/projects/index.md"] = self.git.data["wiki/projects/index.md"].replace("work", "archive")
        self.git.data.pop("wiki/tmp.md")
        self.git.reads.clear()
        change = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(0, change["new_vectors"])
        moved = self.search("encrypted", context="archive")
        self.assertEqual([("app", "wiki/projects/new.md")], [(r[0], r[1]) for r in moved])
        self.assertEqual([], self.search("encrypted", context="work"))
        self.assertEqual([], self.search("previous"))
        self.git.data["wiki/projects/index.md"] = self.git.data["wiki/projects/index.md"].replace("archive", "personal")
        self.git.reads.clear()
        reconcile(self.db, self.git, self.encoder)
        self.assertNotIn("wiki/projects/new.md", self.git.reads)
        expected = self.search("encrypted", context="personal")
        self.assertEqual(1, len(expected))
        self.assertEqual(0, reconcile(self.db, self.git, self.encoder, rebuild=True)["new_vectors"])
        self.assertEqual(expected, self.search("encrypted", context="personal"))
        self.assertEqual(1, self.db.execute("SELECT count(*) FROM brain_index.generations").fetchone()[0])

    def test_compact_headers_and_reused_chunks_match_cold_rebuild(self):
        path = "wiki/projects/old.md"
        self.git.data[path] = self.git.data[path].replace("id: app", "id: app\nsources: [never-send-this]")
        reconcile(self.db, self.git, self.encoder)
        from secondbrain.indexer import document_headers
        headers = document_headers(self.db.cursor(), Forget.parse(None))
        self.assertNotIn("never-send-this", repr(headers))
        self.assertNotIn("encrypted", repr(headers))
        self.git.data["wiki/tmp.md"] = "# Updated\nNew content"
        self.git.reads.clear()
        change = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(["wiki/tmp.md"], self.git.reads)
        self.assertEqual((2, 1, 1), (change["reused_pages"], change["copied_chunks"], change["new_vectors"]))
        def contents():
            return [self.db.execute("SELECT * FROM brain_index." + t + " ORDER BY 1,2").fetchall()
                    for t in ("chunks", "documents", "vectors")]
        expected = contents()
        reconcile(self.db, self.git, self.encoder, rebuild=True)
        self.assertEqual(expected, contents())

    def test_ledger_change_while_reusing_pages_rechecks_sources_and_derivations(self):
        self.git.data["wiki/tmp.md"] = "---\nid: a\nsources: [revoked]\n---\n# Original"
        self.git.data["wiki/derived.md"] = "---\nid: b\ndepends_on: [a]\n---\n# Derivative"
        reconcile(self.db, self.git, self.encoder)
        self.git.data["wiki/first.md"] = "# New"
        head, calls = self.git.head, []
        def change():
            if calls:
                self.git.data[".brain/forget.json"] = json.dumps({
                    "version": 1, "entries": [{"id": "request", "evidence_ids": ["revoked"]}]})
            calls.append(head())
            return calls[-1]
        with patch.object(self.git, "head", side_effect=change):
            result = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(1, result["rebases"])
        self.assertEqual(3, result["pages"])
        self.assertEqual(0, self.db.execute(
            "SELECT count(*) FROM brain_index.chunks WHERE page_id IN ('a','b')").fetchone()[0])
        self.assertEqual(0, self.db.execute(
            "SELECT count(*) FROM brain_index.documents WHERE parsed->>'id' IN ('a','b')").fetchone()[0])

    @unittest.skipUnless(find_spec("scipy"), "Install the local atlas dependencies")
    def test_atlas_only_fetches_missing_vectors_and_drops_deleted_entries(self):
        from secondbrain.atlas_clusters import publish_affinity, TOPIC_FILE, _cached_vectors
        self.git.data["wiki/tmp.md"] += "\nA factual note."
        import tempfile
        # Test in the same disposable outer transaction as the index writes.
        from contextlib import contextmanager
        @contextmanager
        def read_cursor():
            with self.db.cursor() as cur:
                execute = cur.execute
                class Reader:
                    def execute(self, sql, *args):
                        if not sql.startswith("SET TRANSACTION"):
                            return execute(sql, *args)
                    fetchone = cur.fetchone
                    fetchall = cur.fetchall
                yield Reader()
        reader = SimpleNamespace(transaction=self.db.transaction, cursor=read_cursor)
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / TOPIC_FILE
            cache = target.with_suffix(".vectors.json")
            def update():
                r = reconcile(self.db, self.git, self.encoder)
                return publish_affinity(reader, r["generation"], target)["fetched_vectors"]
            self.assertEqual(update(), 2)
            self.assertEqual(cache.stat().st_mode & 0o777, 0o600)
            self.assertEqual(_cached_vectors(cache, "different", EMPTY_HASH), {})
            self.assertEqual(_cached_vectors(cache, self.encoder.profile, "different"), {})
            self.git.data["wiki/tmp.md"] = "# Different\nReplacement text."
            self.assertEqual(update(), 1)
            retired = set(json.loads(cache.read_text())["vectors"])
            del self.git.data["wiki/tmp.md"]
            self.assertEqual(update(), 0)
            self.assertEqual(len(retired - json.loads(cache.read_text())["vectors"].keys()), 1)
            self.assertNotIn("vectors", json.loads(target.read_text()))
            cache.write_text("invalid")
            self.git.data["wiki/second.md"] = "# Another\nNew text."
            self.assertEqual(update(), 2)

    def test_parser_upgrade_drops_stale_passages_and_reuses_unchanged_vectors(self):
        def legacy_parse(path, raw):
            page = parse_page(path, raw)
            if path == "wiki/projects/old.md":
                page["parts"].append({"anchor": "", "heading": "", "text": "oldmetadatafooter"})
            return page

        with patch("secondbrain.indexer.CHUNKER", "okf-heading-v2-1100"), \
             patch("secondbrain.indexer.parse_page", side_effect=legacy_parse):
            old = reconcile(self.db, self.git, self.encoder)
            self.assertTrue(self.search("oldmetadatafooter"))
        self.git.reads.clear()
        new = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(old["wiki_sha"], new["wiki_sha"])
        self.assertNotEqual(old["generation"], new["generation"])
        self.assertEqual(set(self.git.data), set(self.git.reads))
        self.assertEqual(old["chunks"] - 1, new["chunks"])
        self.assertEqual(0, new["new_vectors"])
        self.assertEqual([], self.search("oldmetadatafooter"))
        self.assertEqual("app", self.search("encrypted")[0][0])
        self.assertEqual("current", reconcile(self.db, self.git, self.encoder)["status"])

    def test_new_ledger_blocks_stale_results_and_purges_old_cache(self):
        import psycopg

        reconcile(self.db, self.git, self.encoder)
        raw = '{"version":1,"entries":[{"id":"forget-a","page_ids":["app"]}]}'
        self.git.data[".brain/forget.json"] = raw
        current = hashlib.sha256(raw.encode()).hexdigest()
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.search("encrypted", forget_hash=current)
        reconcile(self.db, self.git, self.encoder)
        self.assertEqual([], self.search("encrypted", forget_hash=current))
        self.assertEqual(0, self.db.execute("SELECT count(*) FROM brain_index.documents WHERE path LIKE '%/old.md'").fetchone()[0])
        self.assertEqual(0, self.db.execute("""SELECT count(*) FROM brain_index.vectors v WHERE NOT EXISTS (
            SELECT 1 FROM brain_index.chunks c WHERE (v.profile,v.content_hash)=(c.profile,c.content_hash))""").fetchone()[0])

    def test_hybrid_rpc_binds_profile_and_limits_results(self):
        import psycopg

        reconcile(self.db, self.git, self.encoder)
        embedding = self.encoder.passages(["test"])[0]
        results = self.search("encrypted", embedding=embedding, limit=1)
        self.assertEqual(["app"], [row[0] for row in results])
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.db.execute("""SELECT * FROM public.brain_search(
                %s, %s, %s, %s, %s, %s)""",
                ("encrypted", vector_text(embedding), 3, None, EMPTY_HASH, "obsolete-model")).fetchall()

    def test_indexer_retries_a_moving_wiki_and_publishes_the_newest_snapshot(self):
        self.git.data["wiki/tmp.md"] = "# Log\nPrevious observation."
        head = self.git.head
        reads = 0

        def publish_while_building():
            nonlocal reads
            reads += 1
            if reads == 2:
                self.git.data["wiki/tmp.md"] = "# Log\nUpdated observation while indexing."
            return head()

        with patch.object(self.git, "head", side_effect=publish_while_building):
            result = reconcile_latest(self.db, self.git, self.encoder)
        self.assertEqual("published", result["status"])
        self.assertEqual(head(), result["wiki_sha"])
        self.assertEqual(head(), self.search("updated")[0][4])
        self.assertEqual([], self.search("previous"))

    def test_additive_commits_on_every_head_read_allow_a_pinned_publication(self):
        head = self.git.head
        revisions = []

        def advancing_head():
            number = len(revisions)
            self.git.data[f"wiki/new-{number}.md"] = f"# Entry\nAddition{number}."
            revisions.append(head())
            return revisions[-1]

        with patch.object(self.git, "head", side_effect=advancing_head):
            result = reconcile_latest(self.db, self.git, self.encoder)
        self.assertEqual([result["wiki_sha"], result["observed_wiki_sha"]], revisions)
        self.assertEqual(revisions[0], self.search("addition0")[0][4])
        self.assertEqual([], self.search("addition1"))
        self.assertEqual(revisions[1], reconcile(self.db, self.git, self.encoder)["wiki_sha"])
        self.assertEqual(revisions[1], self.search("addition1")[0][4])

    def test_four_replacements_reuse_vectors_and_purge_withdrawn_passages(self):
        head = self.git.head
        changes = 0
        self.git.data["wiki/tmp.md"] = "# Log\nRetired0."

        def changing_head():
            nonlocal changes
            if 1 <= changes <= 4:
                self.git.data["wiki/tmp.md"] = f"# Log\nRetired{changes}."
            changes += 1
            return head()

        with patch.object(self.git, "head", side_effect=changing_head), \
             patch.object(self.encoder, "passages", wraps=self.encoder.passages) as encode:
            result = reconcile(self.db, self.git, self.encoder)
        payloads = [p for call in encode.call_args_list for p in call.args[0]]
        self.assertEqual(len(set(payloads)), len(payloads))
        self.assertEqual(4, result["rebases"])
        self.assertEqual(head(), self.search("retired4")[0][4])
        self.assertEqual([], self.search("retired0"))
        self.assertEqual((0,), self.db.execute("""SELECT count(*) FROM brain_index.vectors v WHERE NOT EXISTS
            (SELECT 1 FROM brain_index.chunks c WHERE (c.profile,c.content_hash)=(v.profile,v.content_hash))""").fetchone())

    def test_ledger_and_physical_removal_during_build_force_a_fresh_snapshot(self):
        ledger = '{"version":1,"entries":[{"id":"withdraw","page_ids":["app"]}]}'
        self.git.data["wiki/dependent.md"] = "---\nid: derived\ndepends_on: [app]\n---\n# Copy\nDerivative."
        self.git.data["wiki/tmp.md"] = "# Temporary\nWithdrawn."
        head = self.git.head
        reads = 0

        def removal():
            nonlocal reads
            reads += 1
            if reads == 2:
                self.git.data[".brain/forget.json"] = ledger
                del self.git.data["wiki/tmp.md"]
            return head()

        with patch.object(self.git, "head", side_effect=removal):
            result = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(head(), result["wiki_sha"])
        current_hash = hashlib.sha256(ledger.encode()).hexdigest()
        for term in ("encrypted", "derivative", "withdrawn"):
            self.assertEqual([], self.search(term, forget_hash=current_hash))
        self.assertEqual(0, self.db.execute("""SELECT count(*) FROM brain_index.documents
            WHERE path = ANY(%s)""", (["wiki/projects/old.md", "wiki/dependent.md", "wiki/tmp.md"],)).fetchone()[0])

    def test_diverged_history_rebases_even_when_all_old_passages_still_exist(self):
        head = self.git.head
        reads = 0

        def replaced_branch():
            nonlocal reads
            reads += 1
            if reads == 2:
                self.git.data["wiki/new.md"] = "# New\nReplacementbranch."
            return head()

        with patch.object(self.git, "head", side_effect=replaced_branch), \
             patch.object(self.git, "is_ancestor", return_value=False):
            result = reconcile(self.db, self.git, self.encoder)
        self.assertEqual(1, result["rebases"])
        self.assertEqual(head(), self.search("replacementbranch")[0][4])

    def test_partial_build_is_not_published(self):
        reconcile(self.db, self.git, self.encoder)
        sha = self.git.head()
        self.git.data["wiki/projects/invalid.md"] = "---\nid: bad"
        with self.assertRaises(ValueError):
            reconcile(self.db, self.git, self.encoder)
        self.assertEqual(sha, self.search("encrypted")[0][4])

    @unittest.skipUnless(os.getenv("BRAIN_TEST_MODEL") == "1", "Opt in to real multilingual model weights")
    def test_cross_language_queries_in_both_directions(self):
        fixture = Path(__file__).parent / "fixtures" / "bilingual_search.json"
        cases = json.loads(fixture.read_text(encoding="utf-8"))
        self.encoder = Encoder()
        self.git = Wiki({f"wiki/{case['id']}.md": f"# {case['title']}\n{case['body']}"
                         for case in cases})
        self.assertEqual(30, len(cases))
        reconcile(self.db, self.git, self.encoder)
        revision = self.git.head()
        scores = {direction: {"lexical": 0, "hybrid": 0, "queries": 0}
                  for direction in ("it-en", "en-it")}
        misses = []
        for case in cases:
            direction = "it-en" if case["source_language"] == "en" else "en-it"
            score = scores[direction]
            score["queries"] += 1
            query = case["query"]
            expected = f"wiki/{case['id']}.md"
            lexical = self.search(query, limit=5)
            hybrid = self.search(query, self.encoder.query(query), limit=5)
            score["lexical"] += any(r[1] == expected for r in lexical)
            hits = [r for r in hybrid if r[1] == expected]
            score["hybrid"] += bool(hits)
            if not hits:
                misses.append(case["id"])
                continue
            with self.subTest(query=query):
                self.assertEqual(revision, hits[0][4])
                self.assertIn(hits[0][3], self.git.data[expected])
        print("Top-5 bilingual reference retrieval:", json.dumps(scores, sort_keys=True))
        print("Missed reference pages:", ", ".join(misses) or "none")
        minimum = int(os.environ.get("BRAIN_MIN_BILINGUAL_HITS", "29"))
        self.assertIn(minimum, range(1, 31))
        self.assertGreaterEqual(sum(v["hybrid"] for v in scores.values()), minimum, misses)
        self.assertEqual([15, 15], [v["queries"] for v in scores.values()])


if __name__ == "__main__":
    unittest.main()
