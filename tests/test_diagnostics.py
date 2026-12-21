from test_first_run import call
import json


def test_local_checks_preserve_notes_and_report_only_counts(call, tmp_path):
    root = tmp_path / "example"
    cli = ("local", "--root", root)
    check = ("doctor", "--local", "--root", root)
    call("setup", "--local", "--root", root)
    call(*cli, "remember", "Confidential lighthouse", "--key", "one")
    call(*cli, "dream")
    before = call(*cli, "status")
    result = call(*check, "--query", "lighthouse")
    assert result["ok"] and result["mode"] == "local"
    assert result["checks"]["mcp"]["state"] == "ok"
    assert result["checks"]["stores"]["state"] == "ok"
    assert result["search"] == {"mode": "lexical", "matches": 1, "fetched": True}
    assert "lighthouse" not in json.dumps(result) and "Confidential" not in json.dumps(result)
    assert not call(*check, "--query", "missing")["search"]["fetched"]
    assert call(*check)["search"] == "untested"
    assert before == call(*cli, "status")
    (root / "instance.toml").write_text("private-information")
    failed = call(*check, expected=1)
    assert failed["checks"]["dreamer"]["state"] == "fail"
    assert "private-information" not in json.dumps(failed)
    assert not call(*check, PATH="", expected=1)["ok"]


def test_missing_vector_config_does_not_claim_healthy(call, tmp_path):
    root = tmp_path / "example"
    call("setup", "--local", "--root", root)
    (root / "vector.active").write_text("1")
    failed = call("doctor", "--local", "--root", root, expected=1)
    assert failed["checks"]["index_port"]["state"] == "fail"


def test_missing_and_hybrid_are_not_live(call, tmp_path):
    root = tmp_path / "hybrid"
    opts = ("--hybrid", "--root", root)
    assert not call("doctor", *opts, expected=1)["ok"]
    assert not root.exists()
    call("init", *opts)
    result = call("doctor", *opts)
    assert result["ok"] and result["mode"] == "hybrid" and result["deployment"] == "untested"
    assert result["checks"]["files"]["state"] == "ok"
    call("doctor", *opts, "--query", "x", expected=1)
    (root / "jobs.json").write_text('{"PRIVATE":"should-never-print", "bad": []}')
    failed = call("doctor", *opts, expected=1)
    assert not failed["ok"] and "should-never-print" not in json.dumps(failed)


def test_default_doctor_uses_local_only_without_hosted_profile(call):
    call("init", "--local", "--empty")
    assert call("doctor")["mode"] == "local"
    call("init", "--url", "https://example.test/mcp")
    assert "OAuth" in call("doctor", expected=1)
    assert call("doctor", "--local")["mode"] == "local"
    call("doctor", "--profile", "default", "--local", expected=1)
