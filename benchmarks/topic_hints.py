"""Measure optional navigation in a disposable pgvector database with local E5."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import psycopg

from rank_trace import trace_rank
from test_indexer import Wiki
from secondbrain.embeddings import Encoder, vector_text
from secondbrain.indexer import install_schema, reconcile
from secondbrain.wiki_index import EMPTY_HASH

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
DEV_SHA256 = "80a5225e94905956a6446d296ca1093975c4d3b3260f1d6c8f68bc2ab77182d8"


def bilingual():
    cases = json.loads((FIXTURES / "bilingual_search.json").read_text())
    local = json.loads((FIXTURES / "lexical_questions.json").read_text())
    pages, questions = {}, []
    for case in cases:
        key = case["id"]
        path = f"wiki/{key}.md"
        pages[path] = f"# {case['title']}\n{case['body']}"
        questions.extend([("same", local["questions"][key], path),
                          ("cross", case["query"], path), ("title", case["title"], path)])
    questions.extend(("negative", q, None) for q in local["negative"])
    return pages, questions


def squad(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DEV_SHA256:
        raise ValueError("Expected the original SQuAD dev-v2.0.json")
    pages, questions = {}, []
    # The first 18 articles were used for development. Never index the last seven.
    for i, article in enumerate(json.loads(raw)["data"][18:35]):
        count = 0
        for paragraph in article["paragraphs"]:
            text = paragraph["context"]
            if not 150 <= len(text) <= 960:
                continue
            q = next((item["question"] for item in paragraph["qas"]
                      if not item["is_impossible"] and not re.search('[0-9"“”]', item["question"])), None)
            if not q:
                continue
            if i < 10:
                key = f"wiki/samples/p{i}-{count}.md"
                pages[key] = "# " + article["title"].replace("_", " ") + "\n" + text
                questions.append(("present", q, key))
            else:
                questions.append(("absent", q, None))
            count += 1
            if count == (10 if i < 10 else 15):
                break
    if len(pages) != 100 or len(questions) != 205:
        raise ValueError("Unexpected validation split")
    return pages, questions


# Replay the real gateway with the measured RPC responses and a fixed Wiki revision.
# Removing the optional field exercises the legacy strict-only rule on identical rows.
GATEWAY = """
import {brainTools} from "./mcp/service.mjs";
import {readFileSync} from "node:fs";
const flags=[];
for (const [query,data] of JSON.parse(readFileSync(0,"utf8"))) {
  const api=brainTools({
    wiki:{repo:"example/wiki",head:async()=>data.wiki_sha,read:async()=>null},
    embed:async()=>({embedding:[1],profile:"replay"}),searchDB:async()=>data
  });
  const check=async()=>Boolean((await api.search({query,filters:{limit:10}})).results[0]?.recall_hint);
  const current=await check();
  for(const row of data.results)delete row.topic_support;
  flags.push([await check(),current]);
}
console.log(JSON.stringify(flags));
"""


def evaluate(pages, questions):
    encoder = Encoder()
    samples, stats = [], []
    with psycopg.connect(os.environ["BRAIN_TEST_DATABASE_URL"]) as db:
        if db.execute("SELECT to_regnamespace('brain_index')").fetchone()[0]:
            raise ValueError("Select an empty, disposable test database")
        install_schema(db)
        reconcile(db, Wiki(pages), encoder)
        for group, query, expected in questions:
            vector = vector_text(encoder.query(query))
            args = (query, vector, EMPTY_HASH, encoder.profile)
            result = db.execute("SELECT public.brain_recall(%s,%s,10,NULL,%s,%s,'{}'::jsonb)", args).fetchone()[0]
            traced = trace_rank(db, *args, {}, limit=10)["results"][0]
            assert traced["path"] == result["results"][0]["path"]
            trace = traced["trace"]
            outcome = "absent" if expected is None else "correct" if traced["path"] == expected else "wrong"
            samples.append((query, result))
            stats.append((group, outcome, trace))
        db.rollback()
    output = subprocess.run(["node", "--input-type=module", "-e", GATEWAY], cwd=ROOT, check=True,
                            input=json.dumps(samples), text=True, capture_output=True)
    totals, counts = Counter(), Counter()
    for (group, outcome, trace), (old, new) in zip(stats, json.loads(output.stdout), strict=True):
        totals[group] += 1
        cosine = trace["cosine"]
        lead = trace["vector_rank"] == 1 and (trace["margin"] or 0) >= 0.01
        for label, emit in [("first", True), ("strict", old), ("cos44", cosine >= 0.44),
                            ("cos85", cosine >= 0.85), ("lead", cosine >= 0.85 and lead), ("gateway", new)]:
            if emit:
                counts[group, label, outcome] += 1
    print("group,queries,rule,correct,wrong,absent")
    for group, size in totals.items():
        for label in ("first", "strict", "cos44", "cos85", "lead", "gateway"):
            print(group, size, label, *(counts[group, label, k] for k in ("correct", "wrong", "absent")), sep=",")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--squad", type=Path, help="Local copy of SQuAD dev-v2.0.json")
    file = parser.parse_args().squad
    evaluate(*(squad(file) if file else bilingual()))
