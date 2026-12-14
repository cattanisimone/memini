"""Weekly paired retrieval evaluation. Only paths and counters leave Postgres."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import os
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


def sample(conn, suite, vectors, profile):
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
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/memini/indexer.json")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    raw = args.suite.read_bytes()
    suite = json.loads(raw)
    encoder = Encoder()
    vectors = {q: vector_text(encoder.query(q)) for t in suite["topics"] for q in t["questions"].values()}
    settings = private_settings(args.config)
    with psycopg.connect(settings["BRAIN_DATABASE_URL"], autocommit=True, prepare_threshold=None,
                         connect_timeout=15) as conn:
        result = sample(conn, suite, vectors, encoder.profile)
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
