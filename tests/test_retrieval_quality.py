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

    def test_private_bounded_history(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "samples.json"
            for i in range(13):
                quality.save({"at": i}, target)
            data = json.loads(target.read_text())
            self.assertEqual((len(data), data[0]["at"]), (12, 1))
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
