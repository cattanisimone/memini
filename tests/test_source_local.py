"""Round trip using only disposable Git roots, fake pages and offline note publication."""
import json
import os

import pytest

from secondbrain import cli
from secondbrain.extractors import runner
from secondbrain.extractors.source_catalog import example
from secondbrain.extractors.sources import Binding, Page
from secondbrain.local_store import LocalStore
from test_source_runtime import row


def test_local_source_is_atomic_offline_and_cited(tmp_path, capsys, monkeypatch):
    root, config = tmp_path / "notes", tmp_path / "reader.json"
    job = example("slack-search")
    job["enabled"] = True
    config.write_text(json.dumps({"version": 1, "extractors": [job]}))
    assert cli.main(["setup", "--root", str(root), "--local"]) == 0
    assert cli.main(["sources", "simulate", "--config", str(config), job["id"]]) == 0
    capsys.readouterr()
    raw = LocalStore(root, "raw")
    previous = raw.head()
    monkeypatch.setenv("BRAIN_INSTANCE_FILE", "/isolated/test/instance.toml")
    def read(q):
        assert os.environ["BRAIN_INSTANCE_FILE"] == str(root / "instance.toml")
        return Page([row("Pelican planning")], None)
    def run(callback, *actions):
        bindings = {(job["id"], "example-reader"): Binding("slack-search", frozenset({"C_ORBIT"}), callback,
                                                            agent_profile="reader", provider="example")}
        return runner.main(["--config", str(config), "--local-root", str(root), actions[0], job["id"],
                           *actions[1:]], bindings=bindings)
    assert run(read, "preview", "--allow-external") == 0
    assert raw.head() == previous
    assert run(lambda _: Page([row("x"*13000)], None), "run") == 1
    assert raw.head() == previous
    assert run(read, "run") == 0
    after = raw.head()
    paths = raw.files(after).keys() - raw.files(previous).keys()
    assert len(paths) == 2 and f"extractors/{job['id']}/daily/state.json" in paths
    note, = [p for p in paths if p.endswith("capture.json")]
    text = json.loads(raw.read(note, after))["payload"]["text"]
    assert "Pelican" in text and "example:one" in text and "partial" in text
    assert run(read, "run") == 0
    assert set(raw.files(raw.head())) == set(raw.files(after))
    assert os.environ["BRAIN_INSTANCE_FILE"] == "/isolated/test/instance.toml"
    assert "Pelican" not in capsys.readouterr().out
    local = ["local", "--root", str(root), "--json"]
    assert cli.main(local + ["dream"]) == 0
    assert json.loads(capsys.readouterr().out)["episodes_examined"] == 1
    assert cli.main(local + ["search", "Pelican"]) == 0
    assert json.loads(capsys.readouterr().out)["results"]


def test_local_root_does_not_redirect_other_extractors(tmp_path):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"version": 1, "extractors": [
        {"id": "test", "type": "file-import", "options": {"path": "demo.json"}, "enabled": True}]}))
    with pytest.raises(SystemExit):
        runner.main(["--config", str(path), "--local-root", str(tmp_path), "run", "test"])
