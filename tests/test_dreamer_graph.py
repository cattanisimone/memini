"""Model-directed discovery never outranks the publisher's scope, budget or evidence checks."""
import json
from unittest.mock import Mock

import pytest

from scripts.benchmark_dreamer_graph import CASES, NEGATIVES, compare, corpus
from secondbrain.dreamer import run_once, run_pending
from secondbrain.dreamer_graph import MAX_BYTES, MAX_HITS, WikiLookups
from secondbrain.dreamer_policy import STATE, FORGET, markdown
from secondbrain.dreamer_publish import ProposalRejected
from test_dreamer import MemoryGit, capture, write

DONE = {"actions": []}


def ask(*requests):
    return {"actions": [], "wiki_lookups": list(requests)}


NEAR = {"tool": "wiki_neighbors", "id": "a"}
FETCH = {"tool": "wiki_fetch", "id": "z"}


def test_replay_preserves_baseline_and_covers_all_graph_cases():
    arms = compare()
    for arm, results in arms.items():
        wanted = {"visible"} if arm == "fixed" else set(CASES) - NEGATIVES
        assert {k for k, v in results.items() if v["hit"]} == wanted
        assert not any(results[k]["exposed"] for k in NEGATIVES)
        assert results["visible"]["calls"] == 1
        assert max(v["calls"] for v in results.values()) <= 4


def test_ingestion_can_cite_pinned_neighbor_and_tracks_dependency_without_moving_cursor():
    wiki = corpus("dependent")
    wiki.history = Mock(return_value=[])
    sha = wiki.head()
    raw = MemoryGit(dict([capture("test", "one", "New observation")]), "raw")
    seen = []

    def model(payload):
        seen.append(payload)
        access = payload["wiki_access"]
        assert payload["wiki_commit"] == sha
        assert access["has_dependents"] == ["a"]
        assert access["remaining_rounds"] == 4 - len(seen)
        if len(seen) == 1:
            return ask(dict(NEAR, direction="in"))
        if len(seen) == 2:
            assert access["results"][0]["matches"] == [
                {"id": "z", "title": "Calibration rule", "direction": "in", "reason": "required_by"}]
            return ask(FETCH)
        row = payload["wiki_pages"][-1]
        assert row["id"] == "z" and not row["history"] and row["editable"]
        assert access["remaining_pages"] == 1 and 0 < access["remaining_bytes"] < MAX_BYTES
        return {"actions": [write(row["source_key"])]}

    result = run_once(raw, wiki, model=model)
    assert result["wiki_lookups"] == 2 and result["wiki_fetched"] == 1
    assert [len(p["wiki_pages"]) for p in seen] == [6, 6, 7]
    assert all(c.args[0] != "wiki/z.md" for c in wiki.history.call_args_list)
    page, _ = markdown(wiki.snapshots[-1]["wiki/concepts/backup.md"])
    assert page["depends_on"] == ["z"]
    assert any(s.get("sha") == sha and s.get("wiki_page_id") == "z" for s in page["sources"])
    assert any(s.get("evidence_id") == "original" for s in page["sources"])
    assert json.loads(wiki.snapshots[-1][STATE])["cursor"] == seen[0]["wiki_pages"][2]["path"]
    assert len(raw.snapshots) == 1 and len(wiki.snapshots) == 2


def test_discovery_alone_never_confers_edit_authority():
    wiki = corpus("dependent")
    actions = [{"op": "relate", "id": "b", "path": "wiki/b.md", "relations": {"z": "related_to"}}]
    steps = iter([ask(NEAR), {"actions": actions}])
    with pytest.raises(ProposalRejected, match="same-context"):
        run_once(MemoryGit(), wiki, model=lambda _: next(steps))
    assert len(wiki.snapshots) == 1


@pytest.mark.parametrize("reqs", [
    [FETCH], [dict(NEAR, id="unknown")], [dict(NEAR, path="wiki/secret.md")],
    [NEAR, FETCH], [NEAR, NEAR], [dict(NEAR, direction="sideways")], [None],
    [dict(NEAR, tool="wiki_search", query=" ")], [dict(NEAR, tool="wiki_search", query="a"*161)],
    [dict(NEAR, tool="wiki_search", query=["notes"])], [dict(NEAR, tool="wiki_write")],
])
def test_bad_requests_cannot_read_arbitrary_pages_or_change_a_checkpoint(reqs):
    wiki = corpus("outbound")
    with pytest.raises(ProposalRejected, match="visible seed"):
        run_once(MemoryGit(), wiki, model=lambda _: ask(*reqs))
    assert len(wiki.snapshots) == 1


def test_multiple_turns_share_project_budget_and_cannot_mix_edits():
    wiki = corpus("sibling")
    reader = Mock()
    first = {"tool": "project_list", "page": 1}
    reader.lookup.return_value = {"repositories": []}
    steps = iter([{**ask(NEAR), "project_lookups": [first]},
                  ask(dict(NEAR, id="y")), ask(FETCH), DONE])

    def model(payload):
        graph, projects = payload["wiki_access"], payload["project_access"]
        assert graph["remaining_requests"] == projects["remaining_requests"]
        assert graph["remaining_requests"] == 6 - len(graph["results"]) - len(projects["results"])
        return next(steps)

    run_once(MemoryGit(), wiki, projects=reader, model=model)
    reader.verify.assert_called_once()
    for bad in [{**ask(NEAR), "actions": [{}]}, {**ask(NEAR, NEAR), "project_lookups": [first]}]:
        with pytest.raises(ValueError, match="budget"):
            run_once(MemoryGit(), corpus("sibling"), projects=reader, model=lambda _: bad)
    assert reader.lookup.call_count == 1


def test_bounded_depth_and_final_round():
    for last, message in [(dict(NEAR, id="z"), "visible seed"), (dict(NEAR, direction="out"), "budget")]:
        steps = [ask(NEAR), ask(dict(NEAR, id="y"))]
        if message == "budget":
            steps.append(ask(FETCH))
        steps.append(ask(last))
        with pytest.raises(ValueError, match=message):
            run_once(MemoryGit(), corpus("sibling"), model=lambda _: steps.pop(0))


@pytest.mark.parametrize("enabled", ["0", "1"])
def test_opt_out_and_zero_extra_calls_when_unused(monkeypatch, enabled):
    monkeypatch.setenv("BRAIN_DREAM_GRAPH", enabled)
    calls = []

    def model(payload):
        calls.append(payload)
        assert ("wiki_access" in payload) == (enabled == "1")
        return DONE

    result = run_once(MemoryGit(), corpus("outbound"), model=model)
    assert len(calls) == 1 and "wiki_lookups" not in result
    if enabled == "0":
        with pytest.raises(ValueError, match="disabled"):
            run_once(MemoryGit(), corpus("outbound"), model=lambda _: ask(NEAR))


def graph_of(pages, limit=16000):
    return WikiLookups(pages, {"wiki_commit": "a"*40, "wiki_pages": [{"id":"a", "path":"wiki/a.md"}]},
                       MemoryGit(), limit)


def test_scoped_search_and_edge_resolution_exclude_ambiguous_and_unsafe_targets():
    def note(i, scope="work", **more):
        return {"id": i, "context": scope, "title": "Alpine", **more}, "café"

    pages = {"wiki/a.md": note("a", semantic_links={x:"part_of" for x in "bfghi"}),
             "wiki/b.md": note("b", "other"), "wiki/c.md": note("c", type="profile"),
             "wiki/d.md": note("d", reflection_topic="old"), "wiki/e/index.md": note("e"),
             "wiki/f.md": note("f"), "wiki/g.md": note("g", type="index"),
             "wiki/h.md": note("h"), "wiki/i.md": note("h", "other")}
    graph = graph_of(pages)
    graph.lookup([NEAR, {"tool":"wiki_search", "id":"a", "query":"ALPINE cafe\u0301"}], {})
    for result in graph.results:
        assert [x["id"] for x in result["matches"]] == ["f"]
    assert graph.results[0]["matches"][0]["relation"] == "part_of"


def test_max_results_pages_and_bytes_and_no_grant_on_partial_read():
    pages = {"wiki/a.md": ({"id":"a"}, "")}
    for i in range(12):
        pages[f"wiki/n{i}.md"] = ({"id":f"n{i}", "depends_on":["a"]}, "é"*100)
    graph = graph_of(pages)
    graph.lookup([NEAR], {})
    hits = graph.results[0]["matches"]
    assert len(hits) == MAX_HITS
    graph.lookup([dict(FETCH, id=h["id"]) for h in hits[:2]], {})
    with pytest.raises(ProposalRejected):
        graph.lookup([dict(FETCH, id=hits[2]["id"])], {})
    for length, limit in [(13000,16000), (1000,256)]:
        pages = {"wiki/a.md": ({"id":"a"}, ""), "wiki/z.md": ({"id":"z", "depends_on":["a"]}, "é"*length)}
        graph = graph_of(pages, limit)
        graph.lookup([NEAR], {})
        graph.lookup([FETCH], {})
        assert graph.results[-1]["status"] == "oversize"
        assert not graph.rows and not graph.sources and graph.remaining == MAX_BYTES


def test_forgetting_before_lookup_drops_reverse_links_and_synthetic_search_matches():
    wiki = corpus("outbound")
    raw = MemoryGit(dict([capture("test", "forget", {"page_ids": ["z"]}, kind="forget")]), "raw")
    result = run_once(raw, wiki, writers=("test",), model=lambda _: pytest.fail())
    assert result["mode"] == "forget" and "wiki/z.md" not in wiki.snapshots[-1]
    assert FORGET in wiki.snapshots[-1]
    steps = iter([ask(NEAR, {"tool":"wiki_search", "id":"a", "query":"red sensor"}), DONE])

    def model(payload):
        assert "red sensor" not in json.dumps(payload["wiki_pages"])
        assert "src-rule" not in json.dumps(payload)
        assert all(not r["matches"] for r in payload["wiki_access"]["results"])
        return next(steps)

    run_once(raw, wiki, writers=("test",), model=model)


def test_retry_resets_discovery_and_preserves_noop_coverage(tmp_path):
    wiki = corpus("outbound")
    calls = []
    steps = iter([ask(NEAR), ask(dict(FETCH, id="guess")), DONE])
    notes = tmp_path / "notes.json"

    def model(payload):
        calls.append(len(payload["wiki_access"]["results"]))
        return next(steps)

    run_pending(MemoryGit(), wiki, model=model, review_path=notes)
    assert calls == [0, 1, 0] and len(wiki.snapshots) == 2
    assert not notes.exists()


def test_correction_trial_hides_verdict_until_the_model_asks_for_it():
    from scripts.benchmark_dreamer_graph import correction_trial
    steps = iter([ask(NEAR), ask(FETCH)])

    def model(payload):
        if not any(row["id"] == "z" for row in payload["wiki_pages"]):
            return next(steps)
        key = payload["episodes"][0]["source"]["id"]
        action = write(key, "wiki/z.md", "z")
        action.update(type="note", context="work", title="Cargo verdict", depends_on=["a"],
                      source_keys=["src-z", key], body=f"18 kg [^src-z] exceeds 12 kg [^{key}].")
        return {"actions": [action]}

    assert not correction_trial(False, lambda _: DONE)["visible"]
    result = correction_trial(True, model)
    assert all(result[k] for k in ("changed", "visible", "both_weights", "both_sources"))
    assert result["calls"] == 3 and result["lookups"] == 2


def test_source_conflict_preserves_initial_evidence():
    pages = {"wiki/a.md": ({"id": "a"}, ""), "wiki/z.md": ({"id": "z", "depends_on": ["a"],
             "sources": [{"id":"shared", "resource":"https://example.org/other"}]}, "unverified")}
    graph = graph_of(pages)
    graph.lookup([NEAR], {})
    graph.lookup([FETCH], {"shared":{"id":"shared", "resource":"https://example.org/first"}})
    assert graph.results[-1]["status"] == "source_conflict" and not graph.rows and not graph.sources
