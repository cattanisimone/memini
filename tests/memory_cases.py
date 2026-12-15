"""Fixed, fictional inputs. Only stores and model responses are test doubles."""
from unittest.mock import patch

from secondbrain.control_graph import build_graph, citation_ref
from secondbrain.control_relational import prepare, relations
from secondbrain.dreamer import run_once
from secondbrain.dreamer_inputs import collect_evidence, context_pages
from secondbrain.dreamer_policy import FORGET, markdown, packed, render
from secondbrain.dreamer_publish import ProposalRejected
from secondbrain.ideator import GATES, generate
from secondbrain.wiki_index import Forget, chunks, parse_page, visible_pages
from test_dreamer import MemoryGit, capture, write

# Position of the current rule. Some rules start just before a budget boundary.
POSITIONS = {
    "early": 240, "middle": 950, "generation-reason-cut": 1310, "generation-cut": 1360,
    "later": 2150, "review-reason-cut": 3410, "review-cut": 3460, "appendix": 4300,
}
LIMITS = {"generation": 1400, "review": 3500}


def decision_page(offset):
    old = "## Old\n- [decision] @valid[2025-01-01,2025-02-01) Ship daily. [^a]\n\n"
    current = "- [decision] @valid[2025-02-01,) @supersedes[#old] Ship weekly. [^b]"
    reason = "The ferry only sails on Fridays."
    filler = "".join(f"Observation {n}. The crew counted the samples on deck.\n\n" for n in range(90))
    heading = "\n\n## Current\n"
    room = offset - len(old) - len(heading)
    before = old + filler[:room].rsplit(" ", 1)[0].rstrip().ljust(room)
    page = (before + heading + current + "\n\n" + reason
            + "\n\n[^a]: <https://example.test/a>\n[^b]: <https://example.test/b>\n")
    return page, current, reason


def ideation(checks, counts):
    pair = ("wiki/dispatch.md", "wiki/station.md")
    peer = "## Cooler\nSamples must remain refrigerated."
    idea = dict(title="Cold storage", proposal="Reserve a cooler", first_step="Count crates",
                category="synergy", value="Protect the samples", sources=list(pair))
    for label, offset in POSITIONS.items():
        page, decision, reason = decision_page(offset)
        calls = []

        def model(prompt):
            calls.append(prompt)
            if prompt["stage"] == "generation":
                return {"actions": [idea, dict(idea, title="Already booked"),
                                    dict(idea, title="Invalid", sources=["wiki/absent.md", pair[1]])]}
            review = {gate: {"pass": True, "reason": "Fixture"} for gate in GATES}
            return {"actions": [{"index": 0, "checks": review}]}

        pages = {pair[0]: ({"id": "dispatch"}, page), pair[1]: ({"id": "station"}, peer)}
        output = list(generate([pair], pages, [{"title": "Already booked"}], model))
        checks["ideator.flow"][label] = (
            [call["stage"] for call in calls] == ["generation", "review"]
            and [row["title"] for row in output] == [idea["title"]]
            and len(calls[-1]["candidates"]) == 1
        )
        for stage, limit in LIMITS.items():
            batch = [call["pages"] for call in calls if call["stage"] == stage]
            sent = batch[0].get(pair[0], "") if batch else ""
            checks[stage + ".decision"][label] = decision in sent
            checks[stage + ".reason"][label] = reason in sent
            checks[stage + ".peer"][label] = bool(batch) and "remain refrigerated" in batch[0].get(pair[1], "")
            checks[stage + ".budget"][label] = (
                len(batch) == 1 and set(batch[0]) == set(pair)
                and max(map(len, batch[0].values())) <= limit
            )
            counts[stage + ".calls"] += len(batch)
            counts[stage + ".page_chars"] += sum(len(s) for group in batch for s in group.values())


def intake(checks, counts):
    def collect(raw, state, limit=8, size=5500):
        return collect_evidence(raw, raw.head(), raw.files(raw.head()), state, [], limit, size)

    raw = MemoryGit(dict([capture("north", "a", "Fog"), capture("north", "b", "Fog"),
                          capture("south", "c", "Fog"), capture("north", "d", "Fog cleared")]), "raw")
    seen = [row["source"]["evidence_id"] for row in collect(raw, {})]
    checks["origins"].update(
        duplicate=sum(item in {"mcp/north/a", "mcp/north/b"} for item in seen) == 1,
        distinct_writer="mcp/south/c" in seen, correction="mcp/north/d" in seen)
    path = "extractors/log/day.md"
    raw = MemoryGit({path: ("## C01\nFog at the harbour.\n## C02\nWind in the east.\n"
                             "## M01\nsource_reference: log#C01\nFog disrupted shipping.\n").encode(),
                     "extractors/log/manifest.json": packed({"export_id": "log"})}, "raw")
    rows = collect(raw, {})
    refs = {r["source"]["evidence_id"]: r["source"]["evidence_ids"] for r in rows}
    checks["origins"]["explicit"] = "log#C01" in refs["log#M01"]
    checks["origins"]["same-file"] = "log#C02" not in refs["log#M01"]

    state, fragments = {}, []
    for _ in range(30):
        batch = collect(raw, state, 1, 13)
        if not batch:
            break
        fragments.extend(batch)
    counts["intake.fragments"] = len(fragments)
    checks["checkpoint"]["spans"] = all(
        row["text"] == raw.read(path, raw.head()).decode()[slice(*row["source"]["span"])]
        and row["source"]["sha"] == raw.head() for row in fragments
    )
    checks["checkpoint"]["resume"] = "".join(r["text"] for r in fragments) == raw.read(path, raw.head()).decode()
    checks["checkpoint"]["drained"] = not collect(raw, state)
    checks["checkpoint"]["bounded"] = all(0 < len(r["text"]) <= 13 for r in fragments)

    # Six busy passes must still rotate over the quiet pages.
    pages = {f"wiki/{i}.md": ({"id": f"p{i}"}, f"Station {i}") for i in range(6)}
    wiki, state, visited = MemoryGit(), {}, []
    for _ in range(6):
        window, _, _ = context_pages(pages, wiki.head(), wiki, state, rows, 2, 200,
                                     candidate_lookup=lambda _: ["wiki/0.md"])
        visited.extend(row["path"] for row in window)
    counts["rotation.pages_read"] = len(visited)
    counts["rotation.unique_pages"] = len(set(visited))
    checks["rotation"]["no-starvation"] = set(visited) == set(pages)
    checks["rotation"]["read-limit"] = len(visited) <= 12


def publication(checks):
    raw = MemoryGit(dict([capture("station", "first", "Night flight. RAW-CANARY")]), "raw")
    path, summary, keep = "wiki/flight.md", "wiki/schedule.md", "wiki/weather.md"
    wiki = MemoryGit({keep: render({"id": "weather", "title": "Weather"}, "Calm skies.")})
    revision = raw.head()

    def publish(payload):
        key = payload["episodes"][0]["source"]["id"]
        return {"actions": [dict(write(key, path, "flight"), title="Flight",
                                body=f"## Departure\nThe flight leaves at dusk. [^{key}]")]}

    def derive(payload):
        key = next(p["source_key"] for p in payload["wiki_pages"] if p["path"] == path)
        return {"actions": [dict(write(key, summary, "schedule"), title="Schedule",
                                body=f"## Planning\nMeet before dusk. [^{key}]")]}

    rejected = False
    try:
        run_once(raw, wiki, model=lambda _: {"actions": [write("invented", path, "flight")]})
    except ProposalRejected as exc:
        rejected = exc.rule == "invalid_citations"
    checks["provenance"]["reject-unknown"] = rejected and len(wiki.snapshots) == 1
    run_once(raw, wiki, model=publish)
    run_once(raw, wiki, model=derive)
    previous = wiki.snapshot(wiki.head())
    meta, body = markdown(previous[path])
    source, = meta["sources"]
    summary_meta, _ = markdown(previous[summary])
    checks["provenance"]["wiki-premise"] = "flight" in summary_meta.get("depends_on", [])
    raw.commit(revision, dict([capture("station", "later", "Morning flight.")]), "New observation")
    pin = citation_ref(source)
    checks["provenance"]["immutable"] = (
        pin == (raw.repo, revision, "mcp/station/first/capture.json", "")
        and source["resource"] in body and b"RAW-CANARY" in raw.read(pin[2], pin[1])
    )
    checks["provenance"]["no-copy"] = all(b"RAW-CANARY" not in data for data in previous.values())
    pages = {p: parse_page(p, previous[p]) for p in (path, summary, keep)}
    embedded = [c.payload for c in chunks(pages)]
    checks["provenance"]["index"] = (
        any("flight leaves" in text for text in embedded)
        and all("RAW-CANARY" not in text and source["resource"] not in text for text in embedded)
    )

    forget = capture("owner", "remove", {"evidence_ids": ["mcp/station/first"]}, "forget")
    raw.commit(raw.head(), dict([forget]), "Withdraw the premise")

    def unexpected(_):
        raise AssertionError("Forgetting must run without a model")

    run_once(raw, wiki, writers={"owner"}, model=unexpected)
    now = wiki.snapshot(wiki.head())
    ledger = Forget.parse(now[FORGET])
    checks["forget"].update(direct=path not in now, transitive=summary not in now, unrelated=keep in now)
    visible = visible_pages(pages, ledger)
    checks["forget"]["historical-index"] = set(visible) == {keep}
    checks["forget"]["chunks"] = {c.path for c in chunks(visible)} == {keep}
    historical = {**previous, FORGET: now[FORGET]}
    graph = build_graph(wiki.repo, raw.repo, wiki.head(), historical, historical.__getitem__)
    paths = {node["path"] for node in graph["nodes"]}
    checks["forget"]["historical-map"] = keep in paths and not paths.intersection({path, summary, source["path"]})


def atlas(checks):
    resource = "https://github.com/example/raw/blob/" + "a" * 40 + "/mcp/station/day/capture.json"
    citation = {"id": "flight", "resource": resource}
    graphs = []
    for sources in ([], [citation]):
        files = {
            "wiki/ice.md": render({"id": "ice", "sources": sources}, "[Ice chart](chart.md)"),
            "wiki/chart.md": render({"id": "chart"}, "Map"),
            "wiki/tide.md": render({"id": "tide", "sources": sources}, "Tides"),
        }
        graphs.append(build_graph("example/wiki", "example/raw", "b" * 40, files, files.__getitem__))
    base, cited = graphs
    identities = {n["id"]: n["pid"] for n in cited["nodes"] if n["kind"] == "page"}
    checks["atlas"]["pages-only"] = len(identities) == len(cited["nodes"]) == 3
    checks["atlas"]["internal-edges"] = all(
        a in identities and b in identities for a, b, _ in cited["edges"]
    )
    checks["atlas"]["wiki-link"] = {(identities[a], identities[b]) for a, b, k in cited["edges"]
                                      if k == "links"} == {("ice", "chart")}
    _, countries, _, membership, _, _, affinity = prepare(cited, "none", (), 2, "uniform")
    graph, _ = relations(cited, countries, membership, affinity)
    tide = next(pid for pid, name in identities.items() if name == "tide")
    checks["atlas"]["shared-source-isolated"] = graph.degree[membership[tide]] == 0
    for metric in ("uniform", "links", "relevance", "cites"):
        before, after = [prepare(g, "none", (), 2, metric)[5] for g in (base, cited)]
        checks["atlas"]["stable-" + metric] = before == after


def replay(checks, counts):
    # A developer shell may be configured to emit run receipts and telemetry.
    with patch.dict("os.environ", {"BRAIN_OTEL_ENABLED": "0", "BRAIN_DREAM_RUN_RECEIPTS": "0"}):
        ideation(checks, counts)
        intake(checks, counts)
        publication(checks)
        atlas(checks)
        page, _, _ = decision_page(240)
        facts = parse_page("wiki/rule.md", page.encode())["facts"]
        checks["dates"]["successor"] = len(facts) == 2 and facts[1]["supersedes"] == facts[0]["anchor"]
        checks["dates"]["boundary"] = (len(facts) == 2 and facts[0]["end"] == facts[1]["start"]
                                        == "2025-02-01" and facts[1]["end"] is None)
