"""Policy, coverage and tool capability regressions."""
import json

import pytest

from secondbrain.extractors.source_agents import VerifiedTools
from secondbrain.extractors.sources import Model, Page
from secondbrain.extractors import runner
from test_source_runtime import bind, collect, row, spec


def test_tool_contract_requires_scoped_calls_and_matches_receipts():
    sent = []
    schema = {"type": "object", "properties": {"calendarId": {"type": "string"}}}
    trusted = {"list_events": schema}
    def invoke(name, args):
        sent.append(args)
        return name, args, {"events": []}
    allowed = lambda tool, params: params.get("calendarId") == "A" and set(params) == {"calendarId"}
    tools = VerifiedTools(trusted, lambda: {**trusted, "send_message": {}}, allowed, invoke)
    with pytest.raises(ValueError):
        tools("send_message", {"calendarId": "A"})
    with pytest.raises(ValueError):
        tools("list_events", {"calendarId": "other"})
    with pytest.raises(ValueError):
        VerifiedTools(trusted, lambda: {"list_events": {}}, allowed, invoke)("list_events", {"calendarId": "A"})
    assert not sent
    assert tools("list_events", {"calendarId": "A"}) == {"events": []}
    with pytest.raises(ValueError):
        VerifiedTools(trusted, lambda: trusted, allowed, lambda *a: ("other", {}, {}))(
            "list_events", {"calendarId": "A"})


def test_empty_board_after_success_needs_review(tmp_path):
    job = spec(tmp_path, "github-gh")
    _, state = collect(job, bind(job, lambda q: Page([row()], None)))
    with pytest.raises(ValueError):
        collect(job, bind(job, lambda q: Page([], None)), old=state)


def test_missing_binding_cannot_open_destination(tmp_path, monkeypatch, capsys):
    job = spec(tmp_path)
    path = tmp_path / "jobs.json"
    data = json.loads(path.read_text())
    data["extractors"][0]["enabled"] = True
    path.write_text(json.dumps(data))
    monkeypatch.setattr(runner, "publish", lambda *a: pytest.fail("unbound source opened the store"))
    assert runner.main(["--config", str(path), "run", job.id]) == 2
    assert "binding" in capsys.readouterr().err


def test_separated_revisions_are_still_deduplicated(tmp_path):
    job = spec(tmp_path, "notion-notes")
    def notes(value):
        return bind(job, lambda q: Page([row("", sections={"notes": value, "summary": "Same"})], None))
    first, state = collect(job, notes("Start"))
    _, state = collect(job, bind(job, lambda q: Page([], None)), old=state)
    second, state = collect(job, notes("Revise"), old=state)
    assert "Same" not in second[0].fact
    third, _ = collect(job, notes("Start"), old=state)
    assert third[0].version != first[0].version


def test_preview_is_offline_and_reports_a_real_policy_decision(tmp_path, capsys):
    job = spec(tmp_path, rules=[{"channel": "C_ORBIT", "exclude": ["orbit"]}])
    args = ["--config", str(tmp_path / "jobs.json"), "simulate", job.id]
    assert runner.main(args, bindings={(job.id, "example-reader"): bind(job, lambda _: pytest.fail("live"))}) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["included"] == 0 and result["filtered"] == 1 and result["coverage"] == "partial"
    assert "C_ORBIT" not in json.dumps(result)


def test_agent_permission_and_instruction_guards(tmp_path):
    job = spec(tmp_path, ai={"classify": "rank"})
    with pytest.raises(ValueError):
        collect(job, bind(job, lambda q: Page([row()], None)),
                {(job.id, "classify", "rank"): Model("example", lambda *args: "yes")})
    with pytest.raises(ValueError):
        spec(tmp_path, "google-calendar-api", scope={"calendars": [".."]})


def test_late_meeting_and_unchanged_sections(tmp_path):
    job = spec(tmp_path, "notion-notes")
    data = {"notes": "Orbit", "summary": "Earlier"}
    records, state = collect(job, bind(job, lambda q: Page([row("", sections=data)], None)))
    assert records
    data["summary"] = ""
    records, _ = collect(job, bind(job, lambda q: Page([row("", sections=data)], None)), old=state)
    assert len(records) == 1 and "cleared" in records[0].fact and "Earlier" not in records[0].fact


def test_approved_period_and_explicit_mail_exclusions(tmp_path):
    job = spec(tmp_path, "gmail-api", rules=[{"label": "INBOX", "senders": ["inbox.example.org"],
                                             "exclude_senders": ["bot@inbox.example.org"]}])
    results, _ = collect(job, bind(job, lambda _: Page([
        row(sender="bot@inbox.example.org"), row(sender="team@inbox.example.org", id="ok"),
        row(sender="nobody@other.example.org", id="out")], None)))
    assert len(results) == 1
