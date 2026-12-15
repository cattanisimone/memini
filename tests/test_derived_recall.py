"""Revisions of one fictional decision. Use only a disposable pgvector database."""
import json
import os

import pytest

import test_indexer as fixtures
from secondbrain.indexer import reconcile

MASTER = "wiki/field.md"
COPY = "wiki/summary.md"
QUERY = "Aurora radio schedule"
OLD = "- [decision] @valid[2020-01-01,) Aurora radio schedule starts at sunset [^field]"
NEW = OLD.replace(",)", ",2021-03-01)") + (
    "\n\n## Current\n- [decision] @valid[2021-03-01,) @supersedes[#instructions] "
    "Aurora radio schedule starts at dawn [^field]")
NOW = {"kind": "decision", "valid_at": "2021-03-01"}


def page(pid, title, fact, extra=""):
    return (f"---\nid: {pid}\ncontext: work\n{extra}\n---\n# {title}\n{fact}\n\n"
            "[^field]: <https://example.invalid/radio>")


def pages(dep="master"):
    return {MASTER: page("master", "Instructions", OLD),
            COPY: page("report", QUERY, OLD, f"depends_on: [{dep}]")}


@pytest.fixture
def store():
    if not os.getenv("BRAIN_TEST_DATABASE_URL"):
        pytest.skip("Set BRAIN_TEST_DATABASE_URL to an empty disposable database")
    db = fixtures.IndexDatabaseTest()
    try:
        db.setUp()
        yield db
    finally:
        db.doCleanups()


def publish(store, docs):
    wiki = fixtures.Wiki(docs)
    reconcile(store.db, wiki, store.encoder)
    assert store.recall(QUERY)["wiki_sha"] == wiki.head()


@pytest.mark.parametrize("dep", ["master", MASTER])
@pytest.mark.parametrize("mode", ["dated", "lexical", "hybrid"])
@pytest.mark.parametrize("action", ["replace", "delete"])
def test_changed_premise(store, dep, mode, action):
    docs = pages(dep)
    publish(store, docs)
    if action == "delete":
        del docs[MASTER]
    else:
        docs[MASTER] = page("master", "Instructions", NEW)
    publish(store, docs)
    hits = store.recall(QUERY, NOW if mode == "dated" else {}, hybrid=mode == "hybrid",
                        limit=1)["results"]
    assert [r["path"] for r in hits] == ([] if action == "delete" else [MASTER])
    if hits:
        assert "at dawn" in hits[0]["excerpt"]


@pytest.mark.parametrize("case", ["same", "irrelevant", "independent", "different", "history",
                                  "audit", "future", "mixed", "other-kind", "prose", "ambiguous", "unrelated",
                                  "scope", "two-sources", "no-link", "restored", "forget"])
def test_preserve_controls(store, case):
    docs = pages()
    publish(store, docs)
    filters = dict(NOW)
    if case == "irrelevant":
        docs[MASTER] += "\n## Weather\nWindy."
    elif case == "restored":
        publish(store, {COPY: docs[COPY]})
    elif case == "forget":
        docs[".brain/forget.json"] = json.dumps({"version": 1, "entries": [
            {"id": "request", "page_ids": ["master"], "paths": [], "evidence_ids": []}]})
        reconcile(store.db, fixtures.Wiki(docs), store.encoder)
        assert not store.db.execute("SELECT FROM brain_index.documents").fetchall()
        return
    elif case != "same":
        docs[MASTER] = page("master", "Instructions", NEW)
        if case == "independent":
            docs[COPY] = page("report", QUERY, OLD)
        if case == "different":
            docs[COPY] = docs[COPY].replace("sunset", "noon")
        if case == "history":
            filters["valid_at"] = "2021-02-28"
        if case == "audit":
            filters = {"group_by": "passage"}
        if case == "future":
            docs[MASTER] = docs[MASTER].replace("2021-", "2999-")
            filters = {}
        if case == "mixed":
            docs[COPY] = docs[COPY].replace(OLD, OLD + "\n" + OLD.replace("sunset", "noon"))
            filters = {}
        if case == "prose":
            docs[COPY] = docs[COPY].replace(OLD, OLD + "\n[Safety](safety.md) remains mandatory.")
            filters = {}
        if case == "ambiguous":
            docs[MASTER] = docs[MASTER].replace("## Current", OLD.replace("sunset", "noon") + "\n## Current")
        if case == "unrelated":
            docs[COPY] = docs[COPY].replace("sunset", "noon (local) at sunset")
        if case == "scope":
            docs[MASTER] = docs[MASTER].replace("context: work", "context: field")
        if case == "two-sources":
            docs[COPY] = docs[COPY].replace("[master]", "[master, other]")
            docs["wiki/other.md"] = page("other", "Other", OLD)
        if case == "no-link":
            docs[MASTER] = docs[MASTER].replace("@supersedes[#instructions] ", "")
        if case == "other-kind":
            docs[MASTER] = docs[MASTER].replace("[decision]", "[preference]")
    publish(store, docs)
    assert COPY in [r["path"] for r in store.recall(QUERY, filters)["results"]]


@pytest.mark.parametrize("mode", ["dated", "lexical", "hybrid", "navigation", "interval"])
def test_winner_trace(store, mode):
    from rank_trace import trace_rank

    docs = pages()
    if mode == "navigation":
        docs = {MASTER: f"# {QUERY}\n## Timing\nStarts at dawn.\n## Related pages\n- [{QUERY}](a.md)"}
    if mode == "interval":
        docs[COPY] = page("report", QUERY, OLD.replace(",)", ",2021-03-01)"))
        docs[MASTER] = page("master", "Instructions", OLD.replace("2020-01-01", "2021-03-01"))
    publish(store, docs)
    hybrid = mode == "hybrid"
    filters = NOW if mode == "dated" else {}
    expected = store.recall(QUERY, filters, hybrid=hybrid)
    vector = fixtures.vector_text(store.encoder.passages([QUERY])[0]) if hybrid else None
    ranked = trace_rank(store.db, QUERY, vector, fixtures.EMPTY_HASH,
                        store.encoder.profile if hybrid else None, filters)
    details = [row.pop("trace") for row in ranked["results"]]
    assert ranked == expected
    assert details and all(t["exact"] and t["lexical_rank"] >= 1 for t in details)
    assert all(("vector_rank" in t) == hybrid for t in details)
    assert details[0]["alternate_excerpt"] == (mode == "navigation")
    assert details[0]["interval_boost"] == (mode == "interval")
    print(mode, details)
