"""Explain a synthetic ranking in a disposable, uncommitted test database."""
import json
from pathlib import Path


def trace_rank(db, query, embedding, policy, profile, filters, limit=5):
    """Instrument the actual SQL locally. Never deploy a debug API or log evidence."""
    schema = (Path(__file__).parents[1] / "src/secondbrain/sql/schema.sql").read_text()
    start = schema.index("CREATE OR REPLACE FUNCTION brain_index.rank_passages(")
    end = schema.index("$recall$;", start) + len("$recall$;")
    sql = schema[start:end].replace("brain_index.rank_passages(", "pg_temp.trace_rank(", 1)
    marker = "'path',path,'title',title,"
    if sql.count(marker) != 1:
        raise ValueError("Check the winner projection before tracing")
    sql = sql.replace(marker, marker + """
        'trace',jsonb_build_object(
            'lexical_rank', CASE WHEN lex IS NOT NULL THEN lr END,
            'vector_rank', CASE WHEN distance IS NOT NULL THEN vr END,
            'cosine', 1-distance, 'margin', next_distance-distance,
            'exact',exact, 'concept_hits',hits, 'title_hits',headline_hits,
            'fused_score',score, 'interval_boost',final_score>score,
            'alternate_excerpt',alt.anchor IS NOT NULL),
    """)
    db.execute(sql)
    return db.execute("SELECT pg_temp.trace_rank(%s,%s,%s,NULL,%s,%s,%s::jsonb,true)",
                      (query, embedding, limit, policy, profile, json.dumps(filters))).fetchone()[0]
