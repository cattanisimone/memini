"""Paired, fictional evidence checks. Run unchanged against both revisions."""
import os

import pytest

from secondbrain.ideator import _excerpt, _supported
from secondbrain.indexer import reconcile
import test_indexer as fixtures


@pytest.fixture
def store():
    if not os.getenv("BRAIN_TEST_DATABASE_URL"):
        pytest.skip("Requires an empty disposable pgvector database")
    db = fixtures.IndexDatabaseTest()
    try:
        db.setUp()
        yield db
    finally:
        db.doCleanups()


@pytest.mark.parametrize("hybrid", [False, True], ids=["lexical", "fixed-vector"])
@pytest.mark.parametrize("heading", ["Pagine collegate", "Related pages"])
@pytest.mark.parametrize("links", [1, 4])
def test_prefer_evidence_on_same_page(store, hybrid, heading, links):
    path = "wiki/ferry.md"
    nav = "\n".join(f"- [Aurora ferry {i}](route-{i}.md)" for i in range(links))
    page = f"# Aurora ferry\n## Sailings\nDepart at dawn. [^t]\n## {heading}\n\n{nav}"
    reconcile(store.db, fixtures.Wiki({path: page}), store.encoder)
    result = store.recall("Aurora ferry", hybrid=hybrid)["results"]
    assert [(r["path"], r["anchor"]) for r in result] == [(path, "sailings")]
    assert "Depart at dawn" in result[0]["excerpt"]
    passages = store.recall("Aurora ferry", {"group_by": "passage"}, hybrid=hybrid)["results"]
    assert passages[0]["anchor"] != result[0]["anchor"]
    assert passages[0]["score"] == result[0]["score"]


@pytest.mark.parametrize("hybrid", [False, True])
@pytest.mark.parametrize("case", ["passages", "navigation", "only-hit", "mixed", "quoted", "history"])
def test_preserve_requested_or_unique_links(store, hybrid, case):
    nav = "- [Aurora ferry chart](route.md)"
    if case == "mixed":
        nav += "\nOnly board at high tide. [^s]"
    page = f"# Aurora ferry\n## Sailings\nDepart at dawn.\n## Pagine collegate\n\n{nav}"
    reconcile(store.db, fixtures.Wiki({"wiki/ferry.md": page}), store.encoder)
    query = {"navigation": "pagine collegate", "only-hit": "chart", "quoted": '"Aurora ferry"',
             "history": "Aurora ferry"}.get(case, "Aurora ferry")
    filters = {"group_by": "passage"} if case == "passages" else {}
    if case == "history":
        filters = {"valid_at": "2025-01-01"}
    rows = store.recall(query, filters, hybrid=hybrid)["results"]
    if case == "history":
        assert rows == []
    elif case == "passages":
        assert {r["anchor"] for r in rows} == {"sailings", "pagine-collegate"}
    else:
        assert rows[0]["anchor"] == "pagine-collegate"


PATH = "wiki/ferry.md"
DAY = "2026-03-01"
OLD = "Use the eastern pier."
SIDE = "Travel in the morning."
NEW = "Use the western pier."


def rule(text, start, prior="", kind="decision", end=""):
    link = f" @supersedes[#{prior}]" if prior else ""
    return f"- [{kind}] @valid[{start},{end}){link} {text} [^s]"


def scenario(case):
    old = rule(OLD, "2025-01-01", "new" if case == "reciprocal" else "")
    new = rule(NEW, {"future": "2026-04-01", "tie": "2025-01-01",
                     "backwards": "2024-01-01"}.get(case, DAY), "old")
    side = {
        "parallel": rule(SIDE, "2025-02-01", kind="preference"),
        "ambiguous": rule(SIDE, "2025-02-01"),
        "expired": rule(SIDE, "2025-02-01", end=DAY),
        "later": rule(SIDE, "2026-03-02"),
    }.get(case, "")
    return "\n".join(["## Old", old, side, "## New", new, "Z"*4000, "[^s]: <https://example.test/1>"])


@pytest.mark.parametrize("limit", [1400, 3500])
@pytest.mark.parametrize("case,expected", [
    ("simple", [NEW]), ("parallel", [SIDE, NEW]), ("ambiguous", [OLD, SIDE, NEW]),
    ("expired", [NEW]), ("future", [OLD]), ("later", [NEW]),
    ("reciprocal", [OLD, NEW]), ("tie", [OLD, NEW]), ("backwards", [OLD, NEW]),
])
def test_visible_rules(limit, case, expected):
    excerpt = _excerpt(PATH, scenario(case), limit, DAY, set())
    assert len(excerpt) <= limit
    assert [t for t in (OLD, SIDE, NEW) if t in excerpt] == expected


@pytest.mark.parametrize("case,quote,expected", [
    ("simple", OLD, False), ("parallel", SIDE, True), ("simple", NEW, True),
    ("ambiguous", OLD, False), ("ambiguous", SIDE, False), ("future", NEW, False),
    ("reciprocal", OLD, False), ("tie", OLD, False), ("backwards", OLD, False),
])
def test_practical_support(case, quote, expected):
    body = scenario(case).replace("Z"*4000, "")
    assert _supported(PATH, body, body, quote, DAY) is expected


@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("variation", ["ordinary", "cut", "handwritten", "fenced", "mismatch", "duplicate", "continued"])
def test_prompt_sources(review, variation):
    from secondbrain.ideator import _context
    source = {"id": "sample", "resource": "https://github.com/example/log/blob/"+"a"*40+"/day.md"}
    definition = "[^sample]: <" + source["resource"] + ">"
    text = "Keep the ferry on standby. [^sample]"
    tail = {"handwritten": "[^sample]: Crew log", "fenced": "~~~\n"+definition+"\n~~~",
            "mismatch": definition.replace("day.md", "dusk.md"),
            "continued": definition+"\n\n    Crew log",
            "duplicate": definition+"\n"+definition}.get(variation, definition)
    if variation == "cut":
        text += "x" * ((3500 if review else 1400) - len(text) - 30)
    body = text+"\n"+tail
    pair = [PATH, "wiki/tides.md"]
    pages = {PATH: ({"sources": [source]}, body), pair[1]: ({}, "See tide gauge.")}
    proposal = dict(title="Route", proposal="Monitor wind", first_step="Check gusts", sources=pair)
    result = _context(pages, [pair], DAY, [proposal] if review else [])[PATH]
    if variation in ("ordinary", "cut"):
        assert result.rstrip() == text
    else:
        assert result == body
