"""Opt-in review can challenge a pair, without exposing unscreened pages or an extra turn."""
import json
from types import SimpleNamespace

import pytest

from secondbrain import ideator
from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import digest


def replay(*, proposal="Use the silver beacon", outside="", feedback="", checks=None, verifier=None):
    a, b = "wiki/buoy.md", "wiki/ice.md"
    one, two = "The silver beacon is available.", "Field trips need light."
    pages = {a: ({}, one + "\n" + "Wind observation.\n"*1200), b: ({}, two),
             "wiki/misc.md": ({}, outside)}
    calls = []

    def invoke(payload):
        calls.append(payload)
        if payload["stage"] == "generation":
            return {"actions": [dict(title="Night trips", proposal=proposal, first_step="Prepare supplies",
                                     purpose="practical", category="synergy", value="Light", sources=[a,b])]}
        grades = {k: {"pass": True, "reason": "Simulation"} for k in ideator.GATES}
        record = dict(index=0, purpose="practical", checks=grades, support=[one,two],
                      contradiction=False, jointly_possible=True, combines_events=False, requires_live=False)
        return {"actions": [{**record, **(checks or {})}]}

    history = [{"status": "dismissed", "title": "Lamp", "sources": [b], "feedback": feedback}]
    kwargs = {} if verifier is None else {"probes": verifier}
    result, = ideator.generate([(a, b)], pages, history, invoke, **kwargs)
    assert len(calls) == 2 and "challenges" not in calls[0]
    return calls[1], result["checks"]["feasibility"]["pass"]


def test_independent_counterevidence_is_optional_bounded_and_excludes_code(monkeypatch):
    prior = "The silver beacon was retired."
    example = "The silver beacon was archived."
    payload, ok = replay(outside=prior)
    assert ok and "challenges" not in payload
    monkeypatch.setenv("BRAIN_EXTENDED_REVIEW", "1")
    payload, ok = replay(outside="~~~\n" + example + "\n~~~\n" + prior, feedback="Reason " * 120)
    assert not ok
    evidence = payload["challenges"][0]
    assert prior in json.dumps(evidence) and example not in json.dumps(evidence)
    assert len(evidence["dismissals"][0]["reason"]) == 480
    assert "purpose" not in payload["candidates"][0]
    assert replay(outside=prior, checks={"resolution":"Only the previous deployment was retired."})[1]


def test_external_and_joint_prerequisites_are_fail_closed(monkeypatch):
    monkeypatch.setenv("BRAIN_EXTENDED_REVIEW", "1")
    assert replay()[1]
    assert not replay(proposal="Read the GitHub project")[1]
    assert not replay(checks={"requires_live": True})[1]
    assert not replay(checks={"jointly_possible": False})[1]
    assert not replay(checks={"contradiction": None})[1]
    assert not replay(checks={"combines_events": True, "joint_support": "A made up sentence"})[1]
    verifier = SimpleNamespace(verify=lambda _: [{"provider": "github", "status": "confirmed"}])
    assert replay(proposal="Read the GitHub project", verifier=verifier, checks={"live_sufficient": True})[1]


def test_extended_review_preserves_complete_prose_and_original_sources(monkeypatch):
    path = "wiki/ice.md"
    wiki = SimpleNamespace(repo="demo/store", history=lambda *a, **k: [])
    sources = [{"id": f"k{i}", "resource": "https://example.test/"+"x"*200+str(i)} for i in range(10)]
    prose = "\n".join(f"## Period {i}\n" + "Ocean temperatures. "*25 + f" [^k{i}]" for i in range(10))
    refs = "\n".join(f"[^{s['id']}]: <{s['resource']}>" for s in sources)
    managed = prose + "\n\n" + refs
    body = "<!-- dreamer:begin -->\n" + managed + "\n<!-- dreamer:end -->"
    meta = {"id":"ice", "title":"Ice", "sources":sources, "dreamer_body_sha256":digest(managed)}

    def read(content):
        return context_pages({path:(meta,content)}, "a"*40, wiki, {}, [], 6, 5600)

    assert not read(body)[1]
    monkeypatch.setenv("BRAIN_EXTENDED_REVIEW", "1")
    rows, editable, identities = read(body)
    assert path in editable and prose in rows[0]["body"]
    assert rows[0]["generated_references_omitted"] and len(rows[0]["section_review"]) == 10
    assert len(identities) == len(sources) + 1
    assert not read(body.replace("Ocean", "Manual", 1))[1]
    assert not read(body + "\nOwner annotation")[1]


def test_feedback_is_bounded_and_old_gateway_failure_stops_review(monkeypatch):
    calls = []
    def fetch(method, args):
        calls.append((method, args))
        return {"feedback": "x"*600}
    monkeypatch.setattr(ideator, "api", fetch)
    history = [{"id":str(i), "status":"dismissed"} for i in range(12)]
    ideator.load_feedback(history)
    assert len(calls) == 8 and all(m == "dismissal" for m, _ in calls)
    assert len(history[0]["feedback"]) == 480 and "feedback" not in history[8]
    monkeypatch.setattr(ideator, "api", lambda *_: {})
    with pytest.raises(ValueError):
        ideator.load_feedback(history)
