from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import httpx
import pytest

from secondbrain.extractors import adapters, framework, runner
from secondbrain.extractors.instances import load_instances
from secondbrain.run_monitor import event

EXAMPLES = Path(__file__).resolve().parents[1] / "integrations/extractors"
CONFIG = EXAMPLES / "instances.example.yaml"
END = datetime(2026, 3, 10, tzinfo=timezone.utc)
START = END - timedelta(days=1)
ROW = json.loads((EXAMPLES / "readings.jsonl").read_text().splitlines()[0])


def test_fictional_examples_are_off_and_preview_is_local(monkeypatch, capsys):
    monkeypatch.setattr(framework.GitStore, "from_env", lambda *_a, **_kw: pytest.fail("opened Raw"))
    assert not any(s.enabled for s in load_instances(CONFIG).values())
    args = ["--config", str(CONFIG)]
    assert runner.main([*args, "validate"]) == 0
    capsys.readouterr()
    for name, count in (("buoy-readings", 2), ("assistant-report", 1)):
        assert runner.main([*args, "preview", name]) == 0
        assert json.loads(capsys.readouterr().out) == {"source": name, "preview": count}
    for action, name in (("run", "buoy-readings"), ("preview", "reviewed-notes"),
                         ("preview", "buoy-alerts")):
        with pytest.raises(SystemExit):
            runner.main([*args, action, name])
    output = subprocess.check_output([sys.executable, str(EXAMPLES / "custom.py"), "--config",
                                      str(EXAMPLES / "custom.example.yaml"), "preview", "station-log",
                                      "--allow-external"])
    assert json.loads(output)["preview"] == 1


def test_normalized_snapshot_sources(tmp_path):
    db = tmp_path / "input.sqlite"
    with sqlite3.connect(db) as cx:
        cx.execute("CREATE TABLE memini_evidence (key, version, at, reference, kind, fact)")
        cx.execute("INSERT INTO memini_evidence VALUES (?,?,?,?,?,?)", tuple(ROW.values()))
    cx.close()
    git = ["git", "-C", str(tmp_path)]
    subprocess.run([*git, "init", "-q"], check=True)
    data = tmp_path / "notes.json"
    data.write_text(json.dumps([ROW]))
    subprocess.run([*git, "add", data.name], check=True)
    subprocess.run([*git, "-c", "user.name=Station", "-c", "user.email=station@example.invalid",
                    "commit", "-qm", "Fixture"], check=True)
    data.write_text("invalid uncommitted content")
    csv = tmp_path / "notes.csv"
    csv.write_text(",".join(ROW) + "\n" + ",".join(ROW.values()) + "\n")
    path = tmp_path / "config.yaml"
    path.write_text("""version: 1
extractors:
  - {id: lake, type: database, options: {path: input.sqlite}}
  - {id: hill, type: git-snapshot, options: {repo: ., path: notes.json}}
  - {id: sand, type: file-import, options: {path: notes.csv}}
""")
    for spec in load_instances(path).values():
        rows, state = adapters.collector(spec)(START, END, {})
        row, = rows
        assert row.fact == ROW["fact"]
        if spec.id == "hill":
            assert state["revision"] == subprocess.check_output([*git, "rev-parse", "HEAD"]).decode().strip()


def test_api_is_bounded_and_requires_complete_response(monkeypatch):
    spec = load_instances(CONFIG)["buoy-alerts"]
    monkeypatch.setenv("SURVEY_API_TOKEN", "test-token")
    batch = {"complete": False, "records": [ROW]}

    @contextmanager
    def stream(method, url, **kw):
        assert kw["params"] == {"start": START.isoformat(), "end": END.isoformat()}
        assert method == "GET" and not kw["follow_redirects"]
        assert kw["headers"]["Authorization"] == "Bearer test-token"
        yield httpx.Response(200, json=batch, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "stream", stream)
    with pytest.raises(ValueError):
        adapters.collector(spec)(START, END, {})
    batch["complete"] = True
    assert list(adapters.collector(spec)(START, END, {})[0])[0].key == ROW["key"]
    monkeypatch.setattr(adapters, "MAX_BYTES", 1)
    with pytest.raises(ValueError):
        adapters.collector(spec)(START, END, {})


def test_codex_only_receives_text_and_holds_identity(monkeypatch):
    seen = []

    def ask(prompt, entries, schema):
        assert set(entries) == {"text"} and "instrument changes" in prompt
        seen.append(entries["text"])
        return {"fact": "Selected" if len(seen) == 1 else None}

    monkeypatch.setattr(adapters.codex_selector, "ask", ask)
    collect = adapters.collector(load_instances(CONFIG)["reviewed-notes"], processors={"codex": adapters.select_text})
    records, state = collect(START, END, {})
    assert len(records) == 1 and records[0].fact == "Selected"
    assert records[0].reference == ROW["reference"]
    assert collect(START, END, state)[0] == [] and len(seen) == 2
    with pytest.raises(ValueError):
        adapters.select_text("password=private", "")
    assert len(seen) == 2


def test_run_receipt_and_monitor_exclude_input_and_error_text(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "survey.yaml"
    cfg.write_text("version: 1\nextractors:\n- {id: survey, type: file-import, enabled: true, options: {path: private.json}}")
    monkeypatch.setenv("BRAIN_EXTRACTOR_DIR", str(tmp_path / "state"))
    def fail(*args):
        raise RuntimeError("sensitive source text")
    monkeypatch.setattr(runner, "publish", fail)
    assert runner.main(["--config", str(cfg), "run", "survey"]) == 1
    receipt, = (tmp_path / "state/receipts").glob("*.json")
    assert receipt.stat().st_mode & 0o777 == 0o600
    text = receipt.read_text()
    assert capsys.readouterr().out == text
    assert "private" not in text and "sensitive" not in text
    row = event(json.loads(text), "local")
    assert row["job"] == "Extractor survey" and row["state"] == "error"
    with pytest.raises(ValueError):
        event(dict(json.loads(text), source="bad/path"), "local")
