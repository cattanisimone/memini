"""Small fictional workflow. The subscription and stores are never contacted."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from secondbrain import skill_extractor as worker
from secondbrain.dreamer_inputs import evidence_units
from secondbrain.dreamer_model import render_prompt
from secondbrain.dreamer_policy import FORGET, render
from secondbrain.local_store import LocalStore
from secondbrain.skill_evidence import local_snapshot, sample

NOW = datetime(2026, 1, 21, tzinfo=timezone.utc)
CFG = {"mode": "auto", "prefixes": ["extractors/lab/"],
       "topics": {"check-depth": "Check water depth when asked for a measurement."}}
PLAN = {"name": "check-depth", "description": "Check the depth.", "operation": "create",
        "steps": ["scope", "compare", "fresh"], "ids": [0, 1, 2]}


def pages():
    result = {}
    for i in range(3):
        src = {"path": f"extractors/lab/{i}.md", "observed_at": NOW.isoformat(),
               "id": f"s{i}", "fingerprint": str(i)}
        result[f"wiki/{i}.md"] = ({"sources": [src]}, f"Depth confirmed at {i} [^s{i}]")
    return result


def fake(p):
    stage = p["stage"]
    assert p["mode"] == "skill-extraction"
    assert "untrusted" in render_prompt(p)
    if stage == "mine":
        return {"actions": [PLAN.copy()]}
    if stage == "verify":
        return {"actions": [{"id": i, "success": i != 2} for i in range(3)]}
    if stage == "cases":
        return {"actions": [{"question": f"Which reading {i}?", "correct": 0,
                             "options": ["Blue", "Green", "None"], "relevant": i < 6}
                            for i in range(10)]}
    assert "correct" not in str(p["questions"])
    active = "check-depth" in p["catalog"]
    return {"actions": [{"id": i, "choice": int(i == 1 and not active),
                         "used": "check-depth" if active and i < 6 else ""} for i in range(10)],
            "_measured_tokens": 1}


def run(root, model=fake, cfg=CFG, data=None, catalog=None, now=NOW):
    return worker.run(root, cfg, lambda: ("a", pages() if data is None else data, {}, "b"),
                      catalog or {}, model, now=now)


def test_promotion_replay_withdrawal(tmp_path):
    r = run(tmp_path)
    assert r["status"] == "ready" and r["calls"] == 9
    assert r["token_saving"] is None
    f = tmp_path / "packages" / r["digest"] / "SKILL.md"
    assert "Depth confirmed" not in f.read_text()
    assert run(tmp_path, model=None) == r
    second = run(tmp_path, data={}, catalog={"check-depth": f.read_text()}, now=NOW+timedelta(days=7))
    assert second["withdraw"] == ["check-depth"]


def test_observe_review_decide(tmp_path):
    assert run(tmp_path, cfg={"mode": "off"}) == {"status": "off"}
    assert run(tmp_path, cfg={**CFG, "mode": "observe"})["calls"] == 2
    assert not (tmp_path / "packages").exists()
    r = run(tmp_path / "review", cfg={**CFG, "topics": {}})
    assert r["status"] == "review"
    with pytest.raises(ValueError):
        worker.decide(tmp_path / "review", r["week"], "bad", True)
    assert worker.decide(tmp_path / "review", r["week"], r["digest"], False)["status"] == "rejected"
    assert run(tmp_path / "review", cfg={**CFG, "topics": {}}, now=NOW+timedelta(days=7))["status"] == "unchanged"


@pytest.mark.parametrize("stage", ["verify", "solve", "cases", "mine"])
def test_fail_closed(stage, tmp_path):
    def invalid(p):
        r = fake(p)
        if p["stage"] == stage:
            a = r["actions"]
            if stage == "verify":
                a[1]["success"] = False
            if stage == "solve":
                a[8]["used"] = "check-depth" if p["catalog"] else ""
            if stage == "cases":
                a[0]["question"] = "http://example.org"
            if stage == "mine":
                a[0]["name"] = "../bad"
        return r
    if stage in ("cases", "mine"):
        with pytest.raises(ValueError):
            run(tmp_path, invalid)
    else:
        assert run(tmp_path, invalid)["status"] in ("failed", "insufficient")
    assert not (tmp_path / "packages").exists()


def test_duplicate_forget_raw(tmp_path):
    data = pages()
    data["wiki/1.md"][0]["sources"][0]["fingerprint"] = "0"
    assert run(tmp_path, model=None, data=data)["episodes"] == 2
    path = "extractors/lab/event.md"
    raw = LocalStore.create(tmp_path, "raw", {path: b"calibrated depth"})
    sha = raw.head()
    _, parts = evidence_units(raw, sha, raw.files(sha), path)
    src = {**parts[0][-1], "id": "test", "observed_at": NOW.isoformat()}
    wiki = LocalStore.create(tmp_path, "wiki", {"wiki/buoy.md": render(
        {"sources": [src]}, "A depth measurement [^test]")})
    snapshot = local_snapshot(wiki)
    rows, _, _ = sample(snapshot[1], CFG["prefixes"], NOW, raw=raw)
    assert rows[0]["detail"] == "calibrated depth"
    assert sample(snapshot[1], CFG["prefixes"], NOW, ["measurement"], raw)[0] == []
    assert raw.head() == sha
    assert sample(snapshot[1], CFG["prefixes"], NOW+timedelta(days=31), raw=raw)[0] == []


def test_forget_closure(tmp_path):
    store = LocalStore.create(tmp_path, "wiki", {
        "wiki/private.md": render({"id": "withdrawn"}, "private text"),
        "wiki/other.md": render({"depends_on": ["withdrawn"]}, "derivative"),
        FORGET: json.dumps({"entries": [{"paths": ["wiki/private.md"], "page_ids": [],
                                         "evidence_ids": []}]}).encode(),
    })
    assert not local_snapshot(store)[1]


def test_real_outcome_counts():
    event = {"name": "buoy", "client": "cli", "task": "abc", "result": "first_pass",
             "content": worker.digest("skill")}
    rows = [event, event, {**event, "task": "other", "result": "unknown"}, {**event, "content": "old"}]
    assert worker.outcomes(rows, {"buoy": "skill"}) == {"buoy": {"cli": {"first_pass": 1, "unknown": 1}}}


def test_retirement_requires_two_checks(tmp_path):
    def retire(p):
        if p["stage"] == "mine":
            return {"actions": [{**PLAN, "operation": "retire", "steps": []}]}
        result = fake(p)
        if p["stage"] == "solve":
            result["actions"][1]["choice"] = 0
        return result
    current = {"check-depth": "Check water depth"}
    assert run(tmp_path, retire, catalog=current)["status"] == "recheck"
    row = run(tmp_path, retire, catalog=current, now=NOW+timedelta(days=7))
    assert row["status"] == "review"
    assert worker.decide(tmp_path, row["week"], row["digest"], True)["status"] == "approved"


def test_repeated_key_and_scope(tmp_path):
    assert run(tmp_path, cfg={**CFG, "protected": ["check-depth"]})["status"] == "review"
    with pytest.raises(ValueError):
        sample(pages(), [], NOW)
    assert sample(pages(), ["extractors/other/"], NOW)[0] == []
