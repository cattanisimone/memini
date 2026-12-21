"""CLI contracts in disposable accounts. No user profiles or remote inference."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def call(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    def invoke(*args, expected=0, **env):
        result = subprocess.run(
            [sys.executable, "-I", "-m", "secondbrain.cli", "--json", *map(str, args)],
            text=True, capture_output=True, input="", timeout=90,
            env={"PATH": os.environ["PATH"], "HOME": str(home), **env})
        assert result.returncode == expected, (args, result.stderr, result.stdout)
        return json.loads(result.stdout) if result.stdout else result.stderr
    return invoke


def test_fresh_local_and_profile_are_independent(call, tmp_path):
    root = tmp_path / "Field notes"
    gateway = call("init", "--url", "https://example.test/mcp")
    args = ("init", "--local", "--root", root, "--port", 18211, "--provider", "claude", "--model", "sonnet")
    data = call(*args)
    assert data["created"] and data["sample"]["verified"]
    assert data["provider"] == "claude" and data["model"] == "sonnet"
    assert data["sample"]["url"].startswith("http://127.0.0.1:18211/git/local/wiki/blob/")
    server = data["mcpServers"]["memini-local"]
    assert Path(server["command"]).is_absolute()
    assert server["args"] == ["local", "--root", str(root), "mcp"]
    assert call("status")["url"] == gateway["url"]
    local = ("local", "--root", root)
    assert len(call(*local, "search", "Aurora")["results"]) == 1
    call(*local, "remember", "Pending", "--key", "real")
    before = call(*local, "status")
    repeat = call(*args)
    assert not repeat["created"] and not repeat.get("sample")
    assert before == call(*local, "status")
    assert call(*local, "dream")["episodes_examined"] == 1  # still offline
    result = call("connect", "codex", "--local", "--root", root)
    assert not result["registered"] and "mcp add memini-local --" in result["command"]
    assert " --allow-capture" not in result["command"]
    assert " --allow-capture" in call("connect", "claude-code", "--local", "--root", root,
                                    "--allow-capture")["command"]
    assert call("connect", "cursor", "--local", "--root", root)["mcpServers"]["memini-local"] == server


def test_no_mixed_modes_or_silent_overrides(call, tmp_path):
    root = tmp_path / "fresh"
    for extra in (("--profile", "other"), ("--token-file", "other"), ("--provider", "claude", "--model", "bad")):
        call("init", "--local", "--root", root, *extra, expected=1)
    assert not root.exists()
    assert not call("init", "--local", "--root", root, "--empty").get("sample")
    assert not call("local", "--root", root, "search", "Aurora")["results"]
    call("init", "--local", "--root", root, "--provider", "claude", expected=1)
    call("connect", "codex", "--root", root, expected=1)
    call("init", "--url", "https://example.test/mcp", "--root", root, expected=1)
    staged = call("init", "--hybrid", "--root", tmp_path / "remote")
    assert staged["stage"] == "configuration" and "mcpServers" not in staged


def test_configured_provider_is_explicit(call, monkeypatch, tmp_path):
    from secondbrain import cli, dreamer_model
    root = tmp_path / "example"
    call("init", "--local", "--root", root, "--empty", "--provider", "claude", "--model", "sonnet")
    call("local", "--root", root, "remember", "A test note")
    providers = []
    def fake(prompt, *, provider, model, guidance):
        from secondbrain.local import offline_notes
        providers.append((provider, model))
        return offline_notes(prompt)
    monkeypatch.setattr(dreamer_model, "call_subscription", fake)
    assert cli.main(["local", "--root", str(root), "dream", "--configured"]) == 0
    assert providers == [("claude", "sonnet")]


def test_guided_choices(monkeypatch, tmp_path, capsys):
    from secondbrain import cli
    root = tmp_path / "personal"
    answers = iter(["local", str(root), "18512", "offline", "yes"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *args: next(answers))
    assert cli.main(["init"]) == 0
    out = capsys.readouterr().out
    assert "Aurora" in out and "memini-local" in out and "18512" in out
    assert "doctor --local" in out
