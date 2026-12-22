from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from secondbrain.extractors import runner
from secondbrain.extractors.framework import collect_and_publish
from secondbrain.extractors.instances import load_instances
from secondbrain.extractors.source_catalog import example
from secondbrain.extractors.sources import Binding, Model, Page, Record, source_collector

NOW = datetime(2026, 3, 10, 12, tzinfo=timezone.utc)
START = NOW - timedelta(days=1)


def row(text="launch", **changes):
    return replace(Record("one", START, "example:one", text), **changes)


def spec(tmp_path, profile="slack-search", **options):
    job = example(profile)
    job["options"].update(options)
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"version": 1, "extractors": [job]}))
    return load_instances(path)[job["id"]]


def bind(job, read, **kwargs):
    access = job.options["access"]
    return Binding(access["tool_profile"], frozenset(next(iter(job.options["scope"].values()))), read,
                   agent_profile=access.get("agent_profile"), provider="example" if "agent_profile" in access else None,
                   **kwargs)


def collect(job, binding, models=None, old=None):
    return source_collector(job, bindings={(job.id, "example-reader"): binding}, models=models)(
        START, NOW, old or {})


def test_scope_preflight_and_two_stage_ai(tmp_path):
    job = spec(tmp_path, scope={"channels": ["C1", "C2"], "never_read": ["private"]},
               rules=[{"channel": "C2", "priority": "high", "include": ["launch"],
                       "exclude": ["internal"], "output": "summary", "select": "mentions_or_followed_threads"}],
               ai={"classify": "rank", "summarize": "brief", "instructions": "Short"})
    calls, inputs = [], []

    def read(request):
        calls.append(request)
        assert not request.direct_messages and request.agent_profile == "reader"
        return Page([row(mentioned=True), row("internal launch", id="two", mentioned=True),
                     row("launch", id="three")], None) if request.container == "C2" else Page([], None)

    bound = bind(job, read)
    models = {(job.id, "classify", "rank"): Model("example", lambda body, prompt: inputs.append(body) or True),
              (job.id, "summarize", "brief"): Model("example", lambda body, prompt: inputs.append(prompt) or "Ready")}
    for bad in (replace(bound, containers=frozenset({"C1"})), replace(bound, profile="teams-chat"),
                replace(bound, agent_profile="other"), replace(bound, provider=None)):
        with pytest.raises(ValueError):
            collect(job, bad, models)
    with pytest.raises(ValueError):
        collect(job, bound, {})
    assert calls == []
    result, state = collect(job, bound, models)
    assert [r.container for r in calls] == ["C2", "C1"]
    item, = result
    assert item.fact == "Ready" and "summary" in item.kind and "partial" in item.kind
    assert item.reference == "example:one" and inputs[0] == "launch" and "Short" in inputs[1]
    assert all(t not in json.dumps(state) for t in ["launch", "internal", "Ready", "C1", "example:one"])
    assert collect(job, bound, models, state)[0] == [] and len(inputs) == 2


def test_untrusted_or_incomplete_pages_never_publish(tmp_path):
    job = spec(tmp_path, limits={"max_pages": 2})
    from test_extractor_framework import Raw
    for page in [Page([row()], "repeated"), Page([row()], None, complete=False),
                 Page([row(visibility="direct")], None), Page([row(), row("different")], None),
                 Page([row(reference="")], None), Page([row("x" * 200001)], None)]:
        raw = Raw()
        callback = source_collector(job, bindings={(job.id, "example-reader"): bind(job, lambda req: page)})
        with pytest.raises(ValueError):
            collect_and_publish(raw, job.id, callback, NOW)
        assert raw.data == {}


def test_pagination_across_allowed_channels_and_incompatible_state(tmp_path):
    job = spec(tmp_path, "slack-history", scope={"channels": ["C1", "C2"]})
    def read(q):
        return Page([row()], "second") if q.cursor is None else Page([row(id="two")], None)
    records, state = collect(job, bind(job, read))
    assert len({r.key for r in records}) == 4
    with pytest.raises(ValueError):
        collect(job, bind(job, read), old={"schema": 1, "through": NOW.isoformat()})
    with pytest.raises(ValueError):
        collect(job, bind(job, read), old={**state, "source_identity": "another-account"})
    strict = spec(tmp_path, "slack-history", rules=[{"channel": "C_ORBIT", "output": "original"}])
    with pytest.raises(ValueError):
        collect(strict, bind(strict, lambda _: pytest.fail("unverified coverage")))
    with pytest.raises(ValueError):
        collect(strict, bind(strict, lambda _: Page([row(truncated=True)], None), full=True))


def test_ai_conversations_preserve_authorship_and_coverage(tmp_path):
    job = spec(tmp_path, "chatgpt-browser")
    records, _ = collect(job, bind(job, lambda _: Page([row(origin="user"), row("suggest", id="2", origin="assistant"),
                                                        row("notes", id="3", origin="summary")], None)))
    assert all("partial" in r.kind for r in records)
    assert all(origin in r.kind for origin, r in zip(("user", "assistant", "summary"), records))
    with pytest.raises(ValueError):
        collect(job, bind(job, lambda _: Page([row()], None)))


def test_meetings_without_calendar_or_transcripts(tmp_path):
    job = spec(tmp_path, "notion-notes", sections=["notes", "summary"], settle_minutes=30)
    def read(q):
        assert q.sections == ("notes", "summary") and q.end == NOW - timedelta(minutes=30)
        return Page([row("", sections={"notes": "Decision", "summary": "First"})], None)
    result, state = collect(job, bind(job, read))
    assert "Decision" in result[0].fact and "First" in result[0].fact
    edit = row("", sections={"notes": "Decision", "summary": "Second"})
    changed, _ = collect(job, bind(job, lambda _: Page([edit], None)), old=state)
    assert "Second" in changed[0].fact and "Decision" not in changed[0].fact
    with pytest.raises(ValueError):
        collect(job, bind(job, lambda _: Page([row("", sections={"transcript": "out of scope"})], None)))
    job = spec(tmp_path, "notion-notes", sections=["transcript"])
    with pytest.raises(ValueError):
        collect(job, bind(job, lambda _: pytest.fail("transcript not granted")))


def test_runner_explicit_preview_and_model_denial(tmp_path, capsys, monkeypatch):
    job = spec(tmp_path)
    calls = []
    binding = bind(job, lambda q: calls.append(q) or Page([row("private text")], None))
    args = ["--config", str(tmp_path / "jobs.json"), "preview", job.id, "--allow-external"]
    assert runner.main(args) == 2
    assert runner.main(args, bindings={(job.id, "example-reader"): binding}) == 0
    assert len(calls) == 1 and "private text" not in capsys.readouterr().out
    def deny(*args):
        raise RuntimeError("private reason")
    monkeypatch.setattr("secondbrain.export_policy.check_model", deny)
    assert runner.main(args, bindings={(job.id, "example-reader"): binding}) == 2
    assert len(calls) == 1 and "private reason" not in capsys.readouterr().err
