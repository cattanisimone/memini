"""Weekly paired retrieval evaluation. Only paths and counters leave Postgres."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
import time

LANGUAGES = ("it", "en", "es", "pt")
MODES = ("lexical", "baseline", "hybrid")
SUITE = Path(__file__).resolve().parents[1] / "benchmarks/retrieval.json"
OUTPUT = Path.home() / "Library/Application Support/Memini/control-ui/retrieval-quality.json"
RANK = """
SELECT result->>'wiki_sha', result->>'metadata_ready',
       ARRAY(SELECT item->>'path' FROM jsonb_array_elements(result->'results') item)
FROM (SELECT brain_index.rank_passages(%s,%s,5,NULL,%s,%s,%s::jsonb,%s) result OFFSET 0) ranked
"""


# Score a single excerpt at a time inside the snapshot. Only ranks and flags cross the wire.
PASSAGES = """
WITH ranked AS MATERIALIZED (
  SELECT brain_index.cited_results(brain_index.rank_passages(%s,%s,3,NULL,%s,%s,'{}'::jsonb,true),'{}') AS result
), hits AS (
  SELECT ord, NOT EXISTS (
      SELECT FROM unnest(%s::text[]) marker
      WHERE strpos(lower(item->>'excerpt'), lower(marker))=0
  ) AS marked,
  (item ? 'direct_refs' AND NOT EXISTS (
     SELECT FROM jsonb_array_elements(item->'direct_refs') ref
     WHERE NOT starts_with(ref->>'resource',%s)
  )) AS cited
  FROM ranked, jsonb_array_elements(result->'results') WITH ORDINALITY AS r(item,ord)
  WHERE item->>'path'=%s
)
SELECT result->>'wiki_sha', result->>'metadata_ready', result->>'relaxed',
       (SELECT min(ord) FROM hits), (SELECT min(ord) FROM hits WHERE marked),
       (SELECT min(ord) FROM hits WHERE marked AND cited)
FROM ranked
"""


def load_questions(raw):
    suite = json.loads(raw)
    cases = suite["cases"]
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", suite["raw_repo"]) or not 1 <= len(cases) <= 40:
        raise ValueError("invalid passage suite")
    seen = set()
    for c in cases:
        markers = c["markers"]
        if not c["short"].strip() or len(c["short"]) > 160:
            raise ValueError("invalid short query")
        if (not c["query"].strip() or len(c["query"]) > 500 or c["query"] in seen or
                not c["path"].startswith("wiki/") or not c["path"].endswith(".md") or
                type(c["simple"]) is not bool or not isinstance(markers, list) or
                len(markers) > 8 or any(not t.strip() or len(t) > 160 for t in markers) or
                (c["simple"] and not markers)):
            raise ValueError("invalid passage case")
        seen.add(c["query"])
    return suite


def needs_vector(query):
    return not re.search('[0-9"“”]', query)


def score_passages(cur, questions, available, vectors, profile, policy, sha, field='query'):
    cases = questions["cases"]
    out = dict(n=len(cases), marked=0, simple=0, missing=0,
               page=[0, 0], markers=[0, 0], cited=[0, 0], strict=[0, 0])
    prefix = "https://github.com/" + questions["raw_repo"] + "/blob/"
    for case in cases:
        q, path, markers = case[field], case["path"], case["markers"]
        out["marked"] += bool(markers)
        out["simple"] += case["simple"]
        if path not in available:
            out["missing"] += 1
            continue
        vector = vectors[q] if needs_vector(q) else None
        cur.execute(PASSAGES, (q, vector, policy, profile if vector else None, markers, prefix, path))
        revision, ready, relaxed, page, marked, cited = cur.fetchone()
        if revision != sha or ready != "true":
            raise ValueError("inconsistent passage sample")
        for i, k in enumerate((1, 3)):
            out["page"][i] += bool(page and page <= k)
            out["markers"][i] += bool(markers and marked and marked <= k)
            linked = bool(markers and cited and cited <= k)
            out["cited"][i] += linked
            out["strict"][i] += linked and case["simple"] and vector is not None and relaxed == "false"
    return out


def position(paths, accepted):
    return next((i for i, path in enumerate(paths[:5], 1) if path in accepted), 0)


def scores(ranks):
    return {"n": len(ranks), "first": ranks.count(1), "five": sum(bool(r) for r in ranks),
            "mrr": round(sum(1 / r for r in ranks if r) / len(ranks), 5) if ranks else None}


def evaluate(suite, available, lookup):
    ranks = {mode: {lang: [] for lang in LANGUAGES} for mode in MODES}
    improved = regressed = missing = 0
    for topic in suite["topics"]:
        accepted = available.intersection(topic["expected"])
        if not accepted:
            missing += len(LANGUAGES)
            continue
        for lang in LANGUAGES:
            q = topic["questions"][lang]
            for mode in MODES:
                ranks[mode][lang].append(position(lookup(q, mode, {}), accepted))
            old, new = (ranks[m][lang][-1] or 6 for m in ("baseline", "hybrid"))
            improved += new < old
            regressed += new > old
    groups = {mode: {lang: scores(group) for lang, group in by_lang.items()}
              for mode, by_lang in ranks.items()}
    for mode, by_lang in ranks.items():
        groups[mode]["all"] = scores(sum(by_lang.values(), []))
    negatives = sum(not lookup(q, "lexical", {}) for q in suite["negative"])
    boundaries = 0
    for case in suite["temporal"]:
        day = date.fromisoformat(case["start"])
        for d in (day - timedelta(days=1), day):
            found = lookup(case["query"], "lexical", {"kind": case["kind"], "valid_at": str(d)})
            boundaries += case["path"] in available and ((case["path"] in found) == (d == day))
    return {"groups": groups, "missing": missing, "improved": improved, "regressed": regressed,
            "negative": [negatives, len(suite["negative"])], "temporal": [boundaries, len(suite["temporal"]) * 2]}


def sample(conn, suite, vectors, profile, questions=None):
    # One immutable generation for every variant. Never hold the snapshot during inference.
    started = time.monotonic()
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '10s'")
        cur.execute("""SELECT g.wiki_sha, g.profile, g.forget_hash FROM brain_index.generations g
                    JOIN brain_index.state s ON s.generation=g.id WHERE s.singleton""")
        sha, trained, policy = cur.fetchone()
        cur.execute("""SELECT left(md5(prosrc),12) FROM pg_catalog.pg_proc WHERE oid =
                    'brain_index.rank_passages(text,text,integer,text,text,text,jsonb,boolean)'::regprocedure""")
        ranker = cur.fetchone()[0]
        if profile != trained:
            raise ValueError("encoder mismatch")
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE n>0), coalesce(sum(n),0)
                       FROM (SELECT jsonb_array_length(parsed->'facts') n FROM brain_index.documents) d""")
        pages, dated, facts = map(int, cur.fetchone())
        refs = {p for t in suite["topics"] for p in t["expected"]} | {t["path"] for t in suite["temporal"]}
        if questions:
            refs.update(c["path"] for c in questions["cases"])
        cur.execute("""SELECT DISTINCT path FROM brain_index.chunks c JOIN brain_index.state s
                       ON s.generation=c.generation WHERE s.singleton AND path=ANY(%s::text[])""", (sorted(refs),))
        available = {r[0] for r in cur}

        def lookup(q, mode, filters):
            vector = None if mode == "lexical" else vectors[q]
            cur.execute(RANK, (q, vector, policy, profile if vector else None, json.dumps(filters), mode == "hybrid"))
            revision, ready, paths = cur.fetchone()
            if revision != sha or ready != "true":
                raise ValueError("inconsistent sample")
            return paths

        result = evaluate(suite, available, lookup)
        if questions:
            result["passages"] = score_passages(cur, questions, available, vectors, profile, policy, sha)
            short = score_passages(cur, questions, available, vectors, profile, policy, sha, "short")
            result["passages"]["short"] = {k: short[k] for k in ("page", "markers", "cited", "strict")}
        return dict(result, sha=sha, ranker=ranker, pages=pages, dated=dated, facts=facts,
                    at=int(time.time()), elapsed=round(time.monotonic() - started))


def save(result, path=OUTPUT):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    history = json.loads(path.read_text()) if path.exists() else []
    if not isinstance(history, list):
        raise ValueError("invalid history")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        json.dump(history[-11:] + [result], handle, allow_nan=False)
    os.replace(handle.name, path)


def main():
    os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_PROGRESS_BARS="1")
    import psycopg
    from secondbrain.embeddings import Encoder, vector_text
    from secondbrain.supervisor import private_settings

    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True, help="Local questions and expected paths")
    parser.add_argument("--questions", type=Path, help="Optional local passage cases")
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/memini/indexer.json")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    raw = args.suite.read_bytes()
    extra = args.questions.read_bytes() if args.questions else None
    suite = json.loads(raw)
    encoder = Encoder()
    vectors = {q: vector_text(encoder.query(q)) for t in suite["topics"] for q in t["questions"].values()}
    questions = load_questions(extra) if extra is not None else None
    if questions:
        for case in questions["cases"]:
            for q in (case["query"], case["short"]):
                if q not in vectors and needs_vector(q):
                    vectors[q] = vector_text(encoder.query(q))
    settings = private_settings(args.config)
    with psycopg.connect(settings["BRAIN_DATABASE_URL"], autocommit=True, prepare_threshold=None,
                         connect_timeout=15) as conn:
        result = sample(conn, suite, vectors, encoder.profile, questions)
    if questions:
        result["passages"]["suite"] = hashlib.sha256(extra).hexdigest()[:12]
    result["suite"] = hashlib.sha256(raw).hexdigest()[:12]
    save(result, args.output)
    print("Quality summary", json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Database exceptions can include query arguments and connection details.
        print("Retrieval evaluation failed", type(exc).__name__)
        raise SystemExit(1) from None
