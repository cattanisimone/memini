"""Memini CLI checks with isolated homes and the actual JavaScript gateway."""
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from secondbrain import cli


@pytest.fixture(autouse=True)
def config(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for key in list(os.environ):
        if key.startswith("MEMINI_TOKEN"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("MEMINI_TOKEN", "operator")
    return tmp_path / "memini" / "profiles.json"


@pytest.fixture
def run(capsys):
    def invoke(*args, code=0):
        result = cli.main(list(args))
        out, err = capsys.readouterr()
        assert result == code, (result, err)
        if code == 1:
            assert not out
            return err
        assert not err
        return json.loads(out) if "--json" in args else out
    return invoke


@pytest.fixture
def gateway(run):
    if not shutil.which("node"):
        pytest.skip("Node is required for the CLI/MCP contract tests")
    fixture = Path(__file__).parent / "fixtures" / "cli_gateway.mjs"
    with subprocess.Popen(["node", str(fixture)], stdout=subprocess.PIPE, text=True) as server:
        try:
            url = server.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            run("init", "--url", url)
            yield url
        finally:
            server.terminate()
            server.wait(timeout=5)


def test_installed_module(config):
    result = subprocess.run([sys.executable, "-m", "secondbrain.cli", "--json", "profile", "list"],
                            capture_output=True, check=True, text=True)
    assert json.loads(result.stdout) == {"current": None, "profiles": []}
    assert not config.exists()


def test_profiles_are_private_and_do_not_mix_credentials(run, config):
    run("init", "--url", "https://aurora.test/mcp")
    run("--profile", "field", "init", "--url", "http://localhost:7123/mcp")
    assert config.stat().st_mode & 0o777 == 0o600
    assert config.parent.stat().st_mode & 0o777 == 0o700
    assert "operator" not in config.read_text()
    assert run("--json", "profile", "list")["current"] == "default"
    assert run("status", "--profile", "field", "--json")["credential"] == "MEMINI_TOKEN_FIELD"
    assert "MEMINI_TOKEN_FIELD" in run("search", "ice", "--profile", "field", code=1)
    assert "already exists" in run("init", "--url", "https://other.test/mcp", code=1)
    assert "MEMINI_TOKEN_FIELD" in run("profile", "use", "field", "--json")["profiles"][1]["credential"]
    assert run("--json", "status")["name"] == "field"
    config.chmod(0o644)
    assert "permissions" in run("status", code=1)


@pytest.mark.parametrize("url", ["http://aurora.test", "https://secret@aurora.test", "https://aurora.test/?x=secret",
                                 "https://aurora.test/#secret", "http://localhost:0", "https://a.test\\b"])
def test_endpoint_validation_precedes_storage(url, run, config):
    assert "secret" not in run("init", "--url", url, code=1)
    assert not config.exists()


def test_token_file_never_falls_back_to_env(run, gateway, tmp_path):
    token = tmp_path / "token"
    token.write_text("reader\n")
    token.chmod(0o644)
    run("init", "--url", gateway, "--profile", "east", "--token-file", str(token))
    assert "0600" in run("--profile", "east", "search", "x", code=1)
    token.chmod(0o600)
    run("profile", "use", "east")
    tools = run("doctor", "--json")["descriptors"]
    assert "capture" not in tools
    assert "HTTP 403" in run("remember", "private", code=1)
    assert "HTTP 403" in run("ideas", "list", code=1)


def test_gateway_read_path_and_fallback(run, gateway):
    assert run("doctor", "--json")["search"] == "untested"
    report = run("doctor", "--query", "station", "--json")["search"]
    assert report["mode"] == "lexical" and report["fallback_reason"] == "unavailable"
    hit, = run("search", "alba", "--context", "ocean", "--project", "station", "--limit", "3",
               "--valid-at", "2026-03-16", "--kind", "decision", "--json")["results"]
    assert hit["excerpt"] == "alba" and hit["context"] == "ocean"
    assert "Sample at dawn" in run("fetch", hit["id"])
    assert "Aurora" in run("fetch", hit["path"], "--compact")
    assert "part_of" in run("context", hit["id"])
    assert "revision_mismatch" in run("context", "b"*40 + ":" + hit["path"], code=3)
    assert "modified" in run("changes", "--after", "b"*40)
    assert "40-character" in run("changes", "--since", "2d", code=1)
    claim, = run("trace", hit["id"], "--history", "--json")["claims"]
    assert claim["unresolved"] == ["station"]
    assert "\x1b" not in run("recall", "\x1b[2J")
    assert "1–50" in run("search", "ice", "--limit", "0", code=1)


def test_capture_stdin_file_retry_conflict_and_withdrawal(run, gateway, tmp_path, monkeypatch):
    note = tmp_path / "note.md"
    note.write_text("È l'alba.\n", encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(note.read_bytes())))
    receipt = run("remember", "--json")
    assert receipt["created"] is True
    again = run("remember", "--file", str(note), "--key", receipt["key"], "--json")
    assert again["created"] is False and receipt["sha"] == again["sha"]
    err = run("remember", "private", "--key", receipt["key"], code=1)
    assert "private" not in err and "operator" not in err
    assert "empty" in run("remember", "  ", code=1)
    assert "256 KiB" in run("remember", "x"*262144, code=1)
    assert "awaits processing" in run("forget", "--evidence-id", receipt["evidence_id"], "--confirm")


def test_ideas_version_and_key(run, gateway):
    row, = run("ideas", "list", "--json")["items"]
    idea = row["id"]
    assert row["versionNumber"] == 0
    assert run("--json", "ideas", "fetch", idea)["events"] == []
    run("ideas", "comment", idea, "--version", "0", "--feedback", "Reviewed", "--key", "c1")
    accept = ["ideas", "accept", idea, "--key", "a1", "--confirm", "--json", "--version"]
    assert "failed" in run(*accept, "0", code=1)
    result = run(*accept, "1")
    assert result["status"] == "accepted"
    assert result == run(*accept, "1")


@pytest.mark.parametrize("args", [
    ["forget", "--page-id", "buoy"],
    ["ideas", "dismiss", "x", "--key", "dismiss", "--version", "0"],
    ["ideas", "accept", "x", "--key", "accept", "--version", "0", "--conf"],
])
def test_explicit_confirmation_required(args):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2


def test_registration_preview_does_not_execute_or_output_tokens(run):
    url = "https://example.test/mcp"
    run("init", "--url", url)
    with patch("secondbrain.cli.subprocess.run") as launch:
        assert run("connect", "cursor", "--json") == {"mcpServers": {"memini": {"url": url}}}
        assert "operator" not in run("connect", "codex")
        launch.assert_not_called()
        run("connect", "claude-code", "--apply")
        assert launch.call_args.args[0] == ["claude", "mcp", "add", "--transport", "http", "memini",
                                           "--scope", "user", url]
        assert "MEMINI_TOKEN" not in launch.call_args.kwargs["env"]


def test_worker_uses_supervisor_and_never_uses_gateway_profile(run, tmp_path):
    settings = tmp_path / "jobs.json"
    settings.write_text("{}")
    settings.chmod(0o600)
    flags = ["--config", str(settings), "--state", str(tmp_path)]
    with patch("secondbrain.supervisor.subprocess.run") as launch:
        launch.return_value.returncode = 0
        assert "Local jobs" in run("--profile", "field", "index", *flags, code=1)
        launch.assert_not_called()
        run("dream", "--dry-run", *flags)
        assert launch.call_args.args[0][-2:] == ["secondbrain.dreamer", "--dry-run"]
        assert "MEMINI_TOKEN" not in launch.call_args.kwargs["env"]
        run("index", *flags)
        assert launch.call_args.args[0][-1] == "secondbrain.indexer"


def test_demo_offline_ignores_profiles_and_telemetry(run, config, monkeypatch):
    monkeypatch.setenv("BRAIN_OTEL_ENABLED", "1")
    monkeypatch.setenv("BRAIN_DREAM_RUN_RECEIPTS", "1")
    with patch("secondbrain.telemetry._provider") as provider, patch("socket.socket.connect") as network:
        response = run("demo", "--json")
        provider.assert_not_called()
        network.assert_not_called()
    assert response["citation_verified"] is True
    assert response["handling"] == "referenced"
    assert "dawn" in response["excerpt"]
    assert os.environ["BRAIN_OTEL_ENABLED"] == "1"
    assert not config.exists()


def test_removing_an_active_profile_cannot_silently_switch_gateways(run, tmp_path):
    token = tmp_path / "private-token"
    token.write_text("reader")
    run("init", "--url", "https://aurora.test", "--token-file", str(token))
    run("init", "--profile", "north", "--url", "https://north.test")
    assert "another default" in run("profile", "remove", "default", "--confirm", code=1)
    run("profile", "use", "north")
    run("profile", "remove", "default", "--confirm")
    run("profile", "remove", "north", "--confirm")
    assert token.read_text() == "reader"
    assert run("profile", "list", "--json") == {"current": None, "profiles": []}
