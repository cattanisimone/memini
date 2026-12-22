"""Source discovery is inert. Imported files are a separate existing contract."""
from copy import deepcopy
import json

import pytest

from secondbrain import cli
from secondbrain.extractors import runner
from secondbrain.extractors.instances import load_instances
from secondbrain.extractors.source_catalog import catalog, example


def specs(tmp_path, *jobs):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"version": 1, "extractors": jobs}))
    return load_instances(path)


def test_discovery_and_disabled_examples(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda *a, **k: pytest.fail("unexpected process"))
    assert cli.main(["sources", "list", "--json"]) == 0
    profiles = json.loads(capsys.readouterr().out)["sources"]
    assert {p["source"] for p in profiles} == {"calendar", "mail", "projects", "chat", "meetings", "ai"}
    assert {p["method"] for p in profiles} == {"api", "gh", "agent_mcp", "agent_browser"}
    assert all(not p["enabled"] and p["service"] != "whatsapp" for p in profiles)
    assert [p["method"] for p in profiles if p["service"] == "chatgpt"] == ["agent_browser"]
    for row in profiles:
        assert cli.main(["sources", "example", row["id"], "--json"]) == 0
        config = json.loads(capsys.readouterr().out)
        job, = config["extractors"]
        spec, = specs(tmp_path, job).values()
        assert spec.type == "source" and spec.adapter == row["source"] and not spec.enabled
        path = str(tmp_path / "jobs.json")
        assert runner.main(["--config", path, "validate"]) == 0
        assert runner.main(["--config", path, "simulate", job["id"]]) == 0
        assert '"simulation": true' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        runner.main(["--config", path, "preview", job["id"]])
    with pytest.raises(SystemExit):
        runner.main(["--config", path, "run", job["id"]])


def test_reject_unsafe_scope_unknown_settings_and_double_writers(tmp_path):
    job = example("slack-search")
    opts = job["options"]
    channel, = opts["scope"]["channels"]
    for patch in ({"scope": {"channels": []}}, {"scope": {"channels": ["*"]}},
                  {"scope": {"channels": [channel], "never_read": [channel]}},
                  {"scope": {"channels": [channel], "direct_messages": "true"}},
                  {"access": {**opts["access"], "tool_profile": "gmail-mcp"}},
                  {"access": {**opts["access"], "method": "api"}},
                  {"service": "other"}, {"ai": {"classify": True}},
                  {"ai": {"summarize": "writer"}}, {"extra": "x"},
                  {"rules": [{"channel": channel, "output": "original"}]},
                  {"rules": [{"channel": "other"}]}, {"limits": {"max_pages": True}}):
        with pytest.raises(ValueError):
            specs(tmp_path, {**job, "options": {**opts, **patch}})
    a = {**job, "enabled": True}
    b = deepcopy(a)
    b["id"] = "other"
    with pytest.raises(ValueError):
        specs(tmp_path, a, b)
    b["options"]["scope"]["channels"] = ["SECOND"]
    assert len(specs(tmp_path, a, b)) == 2
    with pytest.raises(ValueError):
        specs(tmp_path, {**job, "processing": {"mode": "ai-assisted", "provider": "codex"}})
    assert len({p["id"] for p in catalog()}) == len(catalog())
