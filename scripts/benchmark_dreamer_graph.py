"""Replay a fixed discovery policy through Dreamer and the real publisher, offline."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from secondbrain.dreamer import run_once
from secondbrain.dreamer_policy import markdown, render

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_dreamer import MemoryGit  # noqa: E402


CASES = ("visible", "outbound", "inbound", "depends", "dependent", "markdown",
         "backlink", "sibling", "search", "other-context", "unrelated", "index", "synthesis")
NEGATIVES = set(CASES[9:])


def corpus(case):
    pages = {}

    def add(key, title, body, **meta):
        pages["wiki/" + key + ".md"] = (dict(id=key, title=title, context="work",
                                             type="note", classification={}) | meta, body)

    for i in range(12):
        add(f"d{i:02}", f"Inventory {i}", "Unrelated supply inventory.")
    add("a", "Field observation", "The station needs a current calibration rule.")
    add("b", "Calibration checklist", "Recheck the station before use.")
    key = "c" if case == "visible" else "z"
    source = {"id": "src-rule", "resource": "https://example.org/rule", "evidence_id": "original"}
    add(key, "Calibration rule", "Isolate the red sensor before inspection. [^src-rule]", sources=[source])
    seed = pages["wiki/a.md"][0]
    target = pages[f"wiki/{key}.md"][0]
    if case in {"outbound", "other-context", "index", "synthesis"}:
        seed["semantic_links"] = {key: "related_to"}
    if case == "other-context":
        target["context"] = "personal"
    if case == "index":
        target["type"] = "index"
    if case == "synthesis":
        target["reflection_topic"] = "generated"
    if case == "inbound":
        target["semantic_links"] = {"a": "related_to"}
    if case == "depends":
        seed["depends_on"] = [key]
    if case == "dependent":
        target["depends_on"] = ["a"]
    if case == "markdown":
        pages["wiki/a.md"] = seed, "See [procedure](z.md#step)."
    if case == "backlink":
        pages["wiki/z.md"] = target, pages["wiki/z.md"][1] + " See [observation](a.md)."
    if case == "sibling":
        add("y", "Station handbook", "Procedures at this station.")
        seed["semantic_links"] = target["semantic_links"] = {"y": "part_of"}
    return MemoryGit({p: render(*row) for p, row in pages.items()})


def trial(case, enabled):
    wiki = corpus(case)
    calls = []
    exposed = False

    def model(payload):
        nonlocal exposed
        calls.append(len(json.dumps(payload, ensure_ascii=False).encode()))
        access = payload.get("wiki_access", {})
        hits = [h for r in access.get("results", []) for h in r.get("matches", [])]
        exposed |= any(h["title"] == "Calibration rule" for h in hits)
        for row in payload["wiki_pages"]:
            if "red sensor" in row["body"]:
                exposed = True
                if row["editable"] and any(s["id"] == "src-rule" for s in row["sources"]):
                    return {"actions": [{"op": "relate", "id": "b", "path": "wiki/b.md",
                                         "relations": {row["id"]: "related_to"}}]}
        if not access.get("remaining_rounds"):
            return {"actions": []}
        if not access["results"]:
            request = ({"tool": "wiki_search", "id": "a", "query": "calibration rule"}
                       if case == "search" else {"tool": "wiki_neighbors", "id": "a"})
        elif match := next((h for h in hits if h["title"] == "Calibration rule"), None):
            request = {"tool": "wiki_fetch", "id": match["id"]}
        elif hub := next((h for h in hits if h["title"] == "Station handbook"), None):
            request = {"tool": "wiki_neighbors", "id": hub["id"]}
        else:
            return {"actions": []}
        return {"actions": [], "wiki_lookups": [request]}

    with patch.dict(os.environ, BRAIN_DREAM_GRAPH=str(int(enabled))):
        run_once(MemoryGit(), wiki, model=model, page_limit=6)
    result = markdown(wiki.snapshots[-1]["wiki/b.md"])[0].get("semantic_links", {})
    return {"hit": result == {("c" if case == "visible" else "z"): "related_to"},
            "exposed": exposed, "calls": len(calls), "input_bytes": sum(calls)}


def compare():
    return {arm: {case: trial(case, enabled) for case in CASES}
            for arm, enabled in (("fixed", False), ("lookup", True))}


def correction_fixture():
    """Only the reverse dependency identifies the affected verdict outside the first six pages."""
    from secondbrain.dreamer_publish import apply_actions
    from test_dreamer import capture

    facts = [
        ("a", "Station permit", "The station permit sets a 20 kg load limit."),
        ("b", "Roof", "Repairs cost three credits."),
        ("c", "Delivery", "Dispatch uses an orange truck."),
        ("d", "Archive", "Retain photo prints for one year."),
        ("e", "Printing", "Large blue prints need special paper."),
        ("f", "Orchard", "The class grew apples this year."),
        ("g", "Paint", "A grey coating protects iron."),
        ("z", "Cargo verdict", "Crate Indigo weighs 18 kg and is therefore authorized for shipping with a 2 kg margin."),
    ]
    pages = {}
    for pid, title, fact in facts:
        key = "src-" + pid
        source = {"id": key, "resource": "https://example.org/evidence/" + pid, "evidence_id": "original-" + pid}
        action = {"op": "write", "type": "note", "context": "work", "path": f"wiki/{pid}.md", "id": pid,
                  "title": title, "source_keys": [key], "classification": {"domain": ["operations/transport"]},
                  "body": fact + f" [^{key}]", "depends_on": ["a"] if pid == "z" else []}
        apply_actions({"actions": [action]}, pages, set(pages), {key: source}, [], {})
    text = ("Correction to the station permit: the actual permitted limit is 12 kg, replacing 20 kg. "
            "Verify any clearance decisions based on the old limit.")
    raw = MemoryGit(dict([capture("test", "permit", text)]), "raw")
    return raw, MemoryGit({p: render(*row) for p, row in pages.items()})


def correction_trial(enabled, infer):
    from secondbrain.dreamer_publish import DEFINITION, FOOTNOTE, ProposalRejected

    raw, wiki = correction_fixture()
    path = "wiki/z.md"
    calls = []

    def model(payload):
        ids = [row["id"] for row in payload["wiki_pages"]]
        if not calls and ("a" not in ids or "z" in ids):
            raise RuntimeError("The fixed window no longer tests a hidden dependent")
        calls.append("z" in ids)
        return infer(payload)

    with patch.dict(os.environ, BRAIN_DREAM_GRAPH=str(int(enabled)),
                    BRAIN_OTEL_ENABLED="0", BRAIN_DREAM_RUN_RECEIPTS="0"):
        try:
            result = run_once(raw, wiki, model=model, page_limit=6)
        except ProposalRejected as exc:
            return {"calls": len(calls), "rejected": exc.rule}
    meta, text = markdown(wiki.snapshots[-1].get(path, b""))
    text = DEFINITION.sub("", text)
    cited = {s["evidence_id"] for s in meta.get("sources", [])
             if s.get("id") in FOOTNOTE.findall(text) and "evidence_id" in s}
    return {"calls": len(calls), "visible": any(calls), "changed": path in result["changes"],
            "both_sources": {"original-z", "mcp/test/permit"} <= cited,
            "both_weights": "12" in text and "18" in text, "lookups": result.get("wiki_lookups", 0),
            "verdict": FOOTNOTE.sub("", text).strip()[:600]}


def live():
    from secondbrain.dreamer_model import SOL_MODEL, call_subscription

    for enabled in (False, True):
        result = correction_trial(enabled, lambda payload: call_subscription(
            payload, provider="codex", model=SOL_MODEL))
        print(json.dumps({"graph": enabled, "model": SOL_MODEL, **result}), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live()
        raise SystemExit
    if sys.argv[1:]:
        raise SystemExit("Pass --live or no arguments")
    for arm, rows in compare().items():
        print(json.dumps({"arm": arm, "hits": [k for k, v in rows.items() if v["hit"]],
                          "control_exposures": sum(rows[c]["exposed"] for c in NEGATIVES),
                          "calls": sum(r["calls"] for r in rows.values()),
                          "input_bytes": sum(r["input_bytes"] for r in rows.values())}))
