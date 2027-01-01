import json
from pathlib import Path
import subprocess

import pytest

from secondbrain import skill_checks as checks
from test_skill_extractor import run


def test_duplicate_keys_even_nested():
    for field in ("license: MIT\nlicense: MIT", 'metadata: {x: 1, "x": 2}', "name: example", "foo: ["):
        with pytest.raises(ValueError):
            checks.check_frontmatter(f"---\nname: example\n{field}\n---\nBody")
    checks.check_frontmatter("---\nname: example\nlicense: MIT\n---\nBody\nlicense: example")


def test_report_is_advisory_and_does_not_repeat_input():
    raw = {"version": checks.VERSION, "overall_status": "failed", "incomplete_scans": [],
           "results": [{"findings": [{"check_name": "body_heading", "message": "private text"}]}],
           "total_errors": 1, "total_warnings": 2, "harness_compatibility": {"private path": [
               {"harness": client, "status": "loads"} for client in checks.CLIENTS]}}
    report = checks.summarize(raw)
    assert report["heading"] and report["status"] == "advisory" and "private" not in json.dumps(report)
    raw["harness_compatibility"]["another"] = [{"harness": "codex", "status": "not_loaded"}]
    assert checks.summarize(raw)["clients"]["codex"] == "not_loaded"
    raw["incomplete_scans"] = ["schema"]
    with pytest.raises(ValueError):
        checks.summarize(raw)


def test_scanner_timeout_preserves_release_policy_and_replay(tmp_path, monkeypatch):
    binary = tmp_path / "fake"
    binary.touch()
    monkeypatch.setenv("MEMINI_SKILLEVALUATOR", str(binary))
    monkeypatch.setenv("UNRELATED_CREDENTIAL", "private")
    calls = []

    def timeout(cmd, **kwargs):
        calls.append(cmd)
        assert "--no-llm" in cmd and cmd[cmd.index("--tiers")+1] == "1"
        assert "UNRELATED_CREDENTIAL" not in kwargs["env"]
        folder = Path(cmd[cmd.index("validate")+1])
        assert sorted(p.name for p in folder.rglob("*")) == ["SKILL.md"]
        assert "Depth confirmed" not in (folder / "SKILL.md").read_text()
        raise subprocess.TimeoutExpired(cmd, 60)

    monkeypatch.setattr(subprocess, "run", timeout)
    row = run(tmp_path)
    assert row["status"] == "ready" and row["static_check"]["status"] == "unavailable"
    assert run(tmp_path) == row and len(calls) == 1
    assert not Path(calls[0][calls[0].index("validate")+1]).exists()


def test_packaged_skills_have_unique_keys():
    from scripts.build_chatgpt_plugin import build_plugin, ROOT
    import io
    from zipfile import ZipFile

    with ZipFile(io.BytesIO(build_plugin(ROOT))) as archive:
        for path in archive.namelist():
            if path.endswith("/SKILL.md"):
                checks.check_frontmatter(archive.read(path).decode())
