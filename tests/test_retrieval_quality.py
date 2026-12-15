from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import tempfile
import unittest

spec = spec_from_file_location("quality", Path(__file__).resolve().parents[1] / "scripts/retrieval_quality.py")
quality = module_from_spec(spec)
spec.loader.exec_module(quality)


class RetrievalQualityTest(unittest.TestCase):
    def test_paired_suite(self):
        suite = json.loads(quality.SUITE.read_text())
        self.assertEqual(len(suite["topics"]), 25)
        queries = {}
        for case in suite["topics"]:
            self.assertEqual(set(case["questions"]), set(quality.LANGUAGES))
            for q in case["questions"].values():
                self.assertNotRegex(q, '[0-9"“”]')
                queries[q] = case["expected"][0]
        self.assertEqual(len(queries), 100)
        available = set(queries.values())

        def lookup(q, mode, filters):
            if filters:
                case = next(t for t in suite["temporal"] if t["query"] == q)
                return [case["path"]] if filters["valid_at"] >= case["start"] else []
            if q in suite["negative"]:
                return []
            return {"hybrid": [queries[q]], "baseline": ["wrong", queries[q]], "lexical": []}[mode]

        result = quality.evaluate(suite, available, lookup)
        self.assertEqual(result["improved"], 100)
        self.assertEqual(result["groups"]["baseline"]["en"]["mrr"], 0.5)
        self.assertEqual(result["groups"]["lexical"]["all"]["five"], 0)
        self.assertEqual(result["negative"], [4, 4])
        self.assertEqual(result["temporal"], [8, 8])
        result = quality.evaluate(suite, set(), lookup)
        self.assertIsNone(result["groups"]["hybrid"]["all"]["mrr"])
        self.assertEqual((result["missing"], result["temporal"]), (100, [0, 8]))
        self.assertEqual(quality.position(["other"] * 5 + ["hit"], {"hit"}), 0)


    def test_questions_stay_separate_and_only_counts_are_reported(self):
        raw = quality.SUITE.with_name("questions.json").read_bytes()
        questions = quality.load_questions(raw)
        self.assertTrue(any(c["simple"] for c in questions["cases"]))
        self.assertTrue(any(not c["markers"] for c in questions["cases"]))
        cases = [{"query": q, "path": "wiki/relay.md", "simple": True, "markers": ["uphill"]}
                 for q in ["relay", "relaxed", "no source", "relay 2026", "missing"]]
        cases[-1]["path"] = "wiki/missing.md"
        cases.append(dict(query="ambiguous", path="wiki/relay.md", simple=False, markers=[]))
        class Cursor:
            def execute(self, sql, args):
                self.q = args[0]
                if self.q == "relay 2026":
                    assert args[1] is None
            def fetchone(self):
                rank = 1 if self.q == "relay" else 3
                return ("sha", "true", "true" if self.q == "relaxed" else "false",
                        rank, rank, None if self.q == "no source" else rank)
        out = quality.score_passages(Cursor(), dict(raw_repo="owner/raw", cases=cases),
                                     {"wiki/relay.md"}, {c["query"]: "vec" for c in cases}, "p", "policy", "sha")
        self.assertEqual(out, dict(n=6, marked=5, simple=5, missing=1, page=[1, 5],
                                   markers=[1, 4], cited=[1, 3], strict=[1, 1]))
        for case in cases:
            case["short"] = "relay"
        cases[0]["markers"] = [""]
        with self.assertRaises(ValueError):
            quality.load_questions(json.dumps(dict(raw_repo="owner/raw", cases=cases)))

    def test_private_bounded_history(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "samples.json"
            for i in range(13):
                quality.save({"at": i}, target)
            data = json.loads(target.read_text())
            self.assertEqual((len(data), data[0]["at"]), (12, 1))
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
