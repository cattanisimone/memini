"""Fresh, disposable installations. Never load the developer's credentials."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest


def cli(*args, expected=0, stdin=None, env=None):
    command = [sys.executable, "-I", "-m", "secondbrain.cli", *map(str, args)]
    result = subprocess.run(command, input=stdin or "", capture_output=True, text=True, timeout=60, env=env)
    assert result.returncode == expected, (command, result.stderr, result.stdout)
    return result.stdout


def setup(folder, mode="local", *args):
    return json.loads(cli("setup", "--" + mode, "--root", folder, "--json", *args))


def test_install_private_git_and_repeat_without_overwriting(tmp_path):
    target = tmp_path / "Field notes"
    result = setup(target)
    assert result["mode"] == "local" and result["created"]
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    for name in ("raw", "wiki"):
        repo = target / (name + ".git")
        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()
        assert git("remote") == ""
        assert git("rev-parse", "--is-bare-repository") == "true"
        assert git("branch", "--show-current") == "main"
        assert git("rev-list", "--count", "HEAD") == "1"
    assert stat.S_IMODE((target / "instance.toml").stat().st_mode) == 0o600
    custom = '[agents.dreamer]\npage_limit=4\n'
    (target / "instance.toml").write_text(custom)
    assert not setup(target)["created"]
    assert (target / "instance.toml").read_text() == custom
    cli("setup", "--hybrid", "--root", target, expected=1)
    cli("setup", "--local", "--root", target, "--port", 12321, expected=1)
    assert not (target / "jobs.json").exists()


def test_refuse_unrelated_directories_and_store_links(tmp_path):
    target = tmp_path / "existing"
    target.mkdir()
    (target / "notes").write_text("untouched")
    cli("setup", "--local", "--root", target, expected=1)
    assert list(target.iterdir()) == [target / "notes"]
    link = tmp_path / "link"
    link.symlink_to(target)
    cli("setup", "--local", "--root", link, expected=1)
    home = tmp_path / "new"
    setup(home)
    (home / "raw.git").rename(home / "copy")
    (home / "raw.git").symlink_to(home / "copy")
    cli("setup", "--local", "--root", home, expected=1)


def test_hybrid_stages_only_templates_and_preserves_settings(tmp_path):
    home = tmp_path / "hosted"
    data = setup(home, "hybrid")
    assert data["mode"] == "hybrid" and data["stage"] == "configuration"
    assert not (home / "raw.git").exists()
    jobs = home / "jobs.json"
    assert json.loads(jobs.read_text())["BRAIN_RAW_REPO"].endswith("/memini-raw")
    assert stat.S_IMODE(jobs.stat().st_mode) == 0o600
    assert (home / "schema.sql").read_bytes() == (Path(__file__).parents[1] / "src/secondbrain/sql/schema.sql").read_bytes()
    jobs.write_text('{"custom": true}')
    assert not setup(home, "hybrid")["created"]
    assert json.loads(jobs.read_text()) == {"custom": True}
    cli("setup", "--local", "--root", home, expected=1)


def test_local_store_pins_compare_and_swap_and_private_only(tmp_path, monkeypatch):
    from secondbrain.local_store import LocalStore
    from secondbrain.gitstore import GitError, Conflict
    home = tmp_path / "lab"
    setup(home)
    monkeypatch.setenv("GIT_DIR", str(home / "wiki.git"))
    store = LocalStore(home, "raw", write=True)
    before = store.head()
    path = "inbox/a note.md"
    after = store.commit(before, {path: b"one"}, "Observe")
    assert store.commit(after, {path: b"one"}, "Repeat") == after
    with pytest.raises(Conflict):
        store.commit(before, {path: b"two"}, "Overwrite")
    with pytest.raises(GitError):
        LocalStore(home, "raw").commit(after, {path: None}, "Delete")
    with pytest.raises(ValueError):
        store.commit(after, {"../escape": b"data"}, "Unsafe")
    last = store.commit(after, {path: None}, "Remove")
    assert store.read(path, after) == b"one" and path not in store.files(last)
    subprocess.run(["git", "--git-dir", home / "raw.git", "remote", "add",
                    "unexpected", "https://example.invalid/repo"], check=True)
    with pytest.raises(GitError):
        store.commit(last, {path: b"three"}, "Unsafe")
    cli("setup", "--local", "--root", home, expected=1)
