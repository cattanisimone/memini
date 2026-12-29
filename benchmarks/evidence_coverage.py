"""Offline multi-evidence retrieval stress test on fictional Wiki revisions.

Compare Memini's existing page and passage grouping with an isolated refill prototype.
No models, account settings, database or production notes are used.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from secondbrain.dreamer_policy import render
from secondbrain.local_gateway import lexical
from secondbrain.local_store import LocalStore
from secondbrain.wiki_index import Forget, LEDGER_PATH

LIMITS = (1, 3, 5)
BYTE_BUDGETS = (160, 640)


@dataclass(frozen=True)
class Case:
    name: str
    pages: dict[str, bytes]
    query: str
    # Each required fragment belongs to a specific page, not just anywhere in the context.
    required: tuple[tuple[str, str], ...] = ()
    forbidden: tuple[str, ...] = ()
    context: str | None = None
    withdraw: str | None = None
    answerable: bool = True


def path(name):
    return f"wiki/{name}.md"


def page(name, *sections, context="station", depends=()):
    body = "\n\n".join(f"## Note {i}\n\n{text}" for i, text in enumerate(sections, 1))
    return render({"id": name, "title": name, "context": context,
                   "type": "note", "depends_on": list(depends)}, body)


def fixture():
    return (
        Case("two-pages", {path("radio"): page("radio", "Radio schedule reserves sunset for weather alerts."),
                            path("buoy"): page("buoy", "Buoy schedule requires an empty radio slot at dawn."),
                            path("weather"): page("weather", "A spare weather antenna is stored indoors.")},
             "buoy radio schedule", ((path("radio"), "sunset for weather alerts"),
                                      (path("buoy"), "empty radio slot at dawn"))),
        Case("two-sections", {path("relay"): page("relay", "Relay check requires a ceramic fuse.",
                                                   "Relay check must occur before departure.")},
             "relay check", ((path("relay"), "ceramic fuse"), (path("relay"), "before departure"))),
        Case("crowding", {path("a-dispatch"): page("a-dispatch", *(
                f"Dispatch ferry cold cargo log entry {i}." for i in range(5))),
            path("b-ferry"): page("b-ferry", "Dispatch ferry sails on Fridays."),
            path("c-cargo"): page("c-cargo", "Dispatch cargo needs an ice chest.")},
             "dispatch ferry cold cargo", ((path("b-ferry"), "sails on Fridays"),
                                           (path("c-cargo"), "needs an ice chest"))),
        Case("budget", {path("a-log"): page("a-log", "Control pressure inspection. " +
                    "The crew counted the samples on deck. " * 11),
                         path("b-valve"): page("b-valve", "Control pressure uses a blue valve."),
                         path("c-timing"): page("c-timing", "Pressure inspection occurs before sunrise.")},
             "control pressure inspection", ((path("b-valve"), "blue valve"),
                                              (path("c-timing"), "before sunrise"))),
        Case("wrong-page-copy", {path("a-archive"): page("a-archive", "Archive crate sample: amber label."),
                                   path("b-crate"): page("b-crate", "Crate sample awaits a label."),
                                   path("c-ship"): page("c-ship", "Crate ships next Tuesday.")},
             "crate sample label ships", ((path("b-crate"), "amber label"),
                                         (path("c-ship"), "next Tuesday")), answerable=False),
        Case("scope", {path("schedule"): page("schedule", "Flight launches on Monday."),
                        path("old"): page("old", "Flight launches on Sunday. SCOPE-CANARY", context="other")},
             "flight launches", ((path("schedule"), "on Monday"),), ("SCOPE-CANARY",), context="station"),
        Case("withdrawal", {path("primary"): page("primary", "Flight launch uses RETIRED-CANARY."),
                             path("summary"): page("summary", "Flight launch uses RETIRED-CANARY.", depends=("primary",)),
                             path("weather"): page("weather", "Flight launch requires clear skies.")},
             "flight launch", ((path("weather"), "clear skies"),), ("RETIRED-CANARY",), withdraw="primary"),
        Case("no-match", {path("map"): page("map", "Station paper charts remain dry.")}, "xylophone", answerable=False),
    )


def prefix(hits, budget):
    """Keep the original order; count UTF-8 excerpt bytes and newline separators.

    This is not a token budget or the size of a serialized MCP response.
    Never join excerpts before matching markers.
    """
    result = []
    for hit in hits:
        if result:
            budget -= 1
        if budget <= 0:
            break
        excerpt = hit["excerpt"].encode("utf-8")
        result.append({**hit, "excerpt": excerpt[:budget].decode("utf-8", errors="ignore")})
        budget -= len(excerpt)
    return result


def covered(hits, required):
    return bool(required) and all(any(hit["path"] == wanted and marker.casefold() in hit["excerpt"].casefold()
                                      for hit in hits) for wanted, marker in required)


def refill(page_hits, passage_hits, limit):
    """Preserve page diversity; fill only unused slots with distinct passages.

    This is deliberately not wired into the gateway. The two inputs must come
    from the same authorized snapshot and query.
    """
    seen, result = set(), []
    for hit in (*page_hits, *passage_hits):
        identity = (hit["path"], hit["anchor"], hit["excerpt"])
        if identity not in seen and len(result) < limit:
            seen.add(identity)
            result.append(hit)
    return result


def score(hits, case):
    hits = hits[:LIMITS[-1]]
    paths = {wanted for wanted, _ in case.required}
    # Count a forbidden marker even when it would be beyond the byte budget.
    violation = any(marker.casefold() in hit["excerpt"].casefold()
                    for hit in hits for marker in case.forbidden)
    return {"any_page": [int(any(hit["path"] in paths for hit in hits[:k])) for k in LIMITS],
            "all_evidence": [int(covered(hits[:k], case.required)) for k in LIMITS],
            "budgeted": [int(covered(prefix(hits, size), case.required)) for size in BYTE_BUDGETS],
            "violation": int(violation), "abstained": int(not hits),
            "joint": int(covered(hits, case.required) and not violation)}


def measure():
    cases = fixture()
    results = {mode: {} for mode in ("page", "passage", "refill")}
    with TemporaryDirectory(prefix="memini-evidence-") as temp:
        for case in cases:
            root = Path(temp) / case.name
            root.mkdir(mode=0o700)
            wiki = LocalStore.create(root, "wiki", case.pages)
            ledger = None
            if case.withdraw:
                # Verify both the direct and derived marker really were searchable before withdrawal.
                initial = lexical(wiki, {"p_query": case.query, "p_limit": LIMITS[-1],
                                         "p_context": case.context, "p_filters": {"group_by": "passage"},
                                         "p_forget_hash": Forget.parse(None).hash})["results"]
                if not covered(initial, tuple((target, marker)
                               for target in (path(case.withdraw), path("summary"))
                               for marker in case.forbidden)):
                    raise RuntimeError("Withdrawal control was not searchable before withdrawal")
                ledger = json.dumps({"version": 1, "entries": [{"id": "fixture-withdrawal",
                                      "page_ids": [case.withdraw]}]}).encode()
                wiki.commit(wiki.head(), {LEDGER_PATH: ledger}, "Withdraw fictional observation")
            if case.context:
                unscoped = lexical(wiki, {"p_query": case.query, "p_limit": LIMITS[-1],
                                          "p_context": None, "p_filters": {"group_by": "passage"},
                                          "p_forget_hash": Forget.parse(ledger).hash})["results"]
                if not score(unscoped, case)["violation"]:
                    raise RuntimeError("Scope control was not searchable before applying the filter")
            revision = wiki.head()
            ranked_modes = {}
            for mode in ("page", "passage"):
                ranked = lexical(wiki, {"p_query": case.query, "p_limit": LIMITS[-1],
                                        "p_context": case.context, "p_filters": {"group_by": mode},
                                        "p_forget_hash": Forget.parse(ledger).hash})
                if ranked["wiki_sha"] != revision:
                    raise RuntimeError("Inconsistent fictional revision")
                ranked_modes[mode] = ranked["results"]
                results[mode][case.name] = score(ranked_modes[mode], case)
            results["refill"][case.name] = score(refill(ranked_modes["page"], ranked_modes["passage"],
                                                       LIMITS[-1]), case)
    return results


def summarize(results):
    positive = [c.name for c in fixture() if c.required and c.answerable]
    unsupported = [c.name for c in fixture() if c.required and not c.answerable]
    controls = [c.name for c in fixture() if c.forbidden]
    abstentions = [c.name for c in fixture() if not c.required]
    return {mode: {**{field: [sum(cases[name][field][i] for name in positive) for i in range(n)]
                      for field, n in (("any_page", len(LIMITS)), ("all_evidence", len(LIMITS)),
                                       ("budgeted", len(BYTE_BUDGETS)))},
                   "joint": sum(cases[name]["joint"] for name in positive),
                   "violations": sum(cases[name]["violation"] for name in controls),
                   "abstentions": sum(cases[name]["abstained"] for name in abstentions),
                   "unsupported_page_hits": sum(cases[name]["any_page"][-1] for name in unsupported),
                   "unsupported_complete": sum(cases[name]["all_evidence"][-1] for name in unsupported)}
            for mode, cases in results.items()}


if __name__ == "__main__":
    results = measure()
    print(json.dumps({"limits": LIMITS, "excerpt_byte_budgets": BYTE_BUDGETS,
                      "denominators": {"answerable": sum(c.answerable for c in fixture()),
                                       "forbidden": sum(bool(c.forbidden) for c in fixture()),
                                       "unsupported": sum(bool(c.required) and not c.answerable for c in fixture()),
                                       "no_match": sum(not c.required for c in fixture())},
                      "rank_calls_per_query": {"page": 1, "passage": 1, "refill": 2},
                      "summary": summarize(results), "cases": results}, indent=2))
