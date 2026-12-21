"""The vector option never selects a deployed database or a remote Docker context."""
import json
import os
import subprocess
import sys
from unittest.mock import patch

import pytest


def test_local_database_plan_is_private_and_never_uses_ambient_settings(tmp_path, monkeypatch):
    from secondbrain.local_vectors import config, composition, compose
    monkeypatch.setenv("BRAIN_DATABASE_URL", "postgresql://example.invalid/elsewhere")
    one = config(tmp_path, create=True)
    assert config(tmp_path) == one
    assert (tmp_path / "vector.json").stat().st_mode & 0o077 == 0
    assert one["reader"] != one["password"]
    stack = composition(one)
    assert set(stack["services"]) == {"db"}
    db = stack["services"]["db"]
    assert db["ports"] == ["127.0.0.1::5432"]
    assert db["environment"]["POSTGRES_DB"] == "memini"
    assert db["volumes"] == ["data:/var/lib/postgresql/data"]
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid")
    with patch("subprocess.run") as run, pytest.raises(RuntimeError):
        compose(one, "up", "-d")
    run.assert_not_called()


def test_refuse_tampered_vector_project(tmp_path):
    from secondbrain.local_vectors import config
    cfg = config(tmp_path, create=True)
    cfg["project"] = "some-other-app"
    (tmp_path / "vector.json").write_text(json.dumps(cfg))
    with pytest.raises(ValueError):
        config(tmp_path)


@pytest.mark.skipif(not os.environ.get("MEMINI_TEST_VECTOR_IMAGE"), reason="Opt in to disposable Docker and E5")
def test_vector_round_trip(tmp_path):
    from secondbrain.local_vectors import config, compose
    root = tmp_path / "temporary"
    cli = [sys.executable, "-I", "-m", "secondbrain.cli"]
    subprocess.run([*cli, "setup", "--local", "--root", root], check=True)

    def call(*args):
        return json.loads(subprocess.check_output([*cli, "local", "--root", root, "--json", *args],
                                                  text=True, timeout=220))
    call("remember", "The harbor station transmits its readings at dawn.")
    call("dream")
    try:
        index = call("index", "--image", os.environ["MEMINI_TEST_VECTOR_IMAGE"])
        assert index["new_vectors"] > 0
        data = call("search", "stazione del porto")
        assert data["mode"] == "hybrid" and data["results"]
        assert call("fetch", data["results"][0]["id"])["sha"] == index["wiki_sha"]
        report = json.loads(subprocess.check_output(
            [*cli, "doctor", "--json", "--local", "--root", root, "--query", "porto"],
            text=True, timeout=220))
        assert report["ok"] and report["checks"]["index_port"]["state"] == "ok"
        assert report["search"]["mode"] == "hybrid" and report["search"]["fetched"]
        assert call("index")["status"] == "current"
        assert call("stop-index")["mode"] == "lexical"
        assert call("search", "harbor")["mode"] == "lexical"
    finally:
        if (root / "vector.json").exists():
            compose(config(root), "down", "--volumes")
