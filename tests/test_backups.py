"""Archive only fictional stores and newly generated test identities."""
import json
import plistlib
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from test_first_run import call


requires_age = pytest.mark.skipif(not all(map(shutil.which, ("age", "age-keygen"))), reason="install age")


def paths(tmp_path, call):
    root, dest, key = tmp_path / "notes", tmp_path / "external", tmp_path / "identity"
    dest.mkdir()
    call("setup", "--local", "--root", root)
    return root, dest, key


def configure(root, dest, key):
    return ("backup", "--root", root, "configure", "--destination", dest, "--identity", key, "--generate-key")


def test_off_until_configured_and_reject_unsafe_paths(call, tmp_path):
    root, dest, key = paths(tmp_path, call)
    call("backup", "--root", root, "create", expected=1)
    assert not list(dest.iterdir())
    assert "backup" not in call("doctor", "--local", "--root", root)["checks"]
    for folder, identity in ((dest, dest / "key"), (root, key), (dest, root / "key"), (dest / "missing", key)):
        call(*configure(root, folder, identity), expected=1)
        assert not identity.exists()
    assert not (root / "backup.json").exists()


@requires_age
def test_restore_duplicate_capture_preferences_and_pending_note(call, tmp_path):
    root, dest, key = paths(tmp_path, call)
    local = ("local", "--root", root)
    call(*local, "remember", "Harbor dawn", "--key", "one")
    call(*local, "dream")
    call(*local, "remember", "Signal in queue", "--key", "two")
    call("collectors", "--root", root, "enable", "text")
    (root / "instance.toml").write_text('[agents.dreamer]\nguidance_file = "hints.md"\n')
    (root / "hints.md").write_text("Prefer short pages.")
    (root / "unrelated").write_text("unrelated")
    before = call(*local, "status")
    cmd = ("backup", "--root", root)
    call(*configure(root, dest, key))
    assert not key.stat().st_mode & 0o077
    check = ("doctor", "--local", "--root", root)
    assert call(*check)["checks"]["backup"]["state"] == "warn"
    response = call(*cmd, "create")
    archive, = dest.iterdir()
    assert archive.suffix == ".age" and b"Harbor" not in archive.read_bytes()
    assert str(key) not in json.dumps(response) and response["verified"]
    assert call(*cmd, "list")["archives"][0]["name"] == archive.name
    assert call(*cmd, "verify", archive)["verified"]
    health = call(*check)["checks"]["backup"]
    assert health["state"] == "ok" and 0 <= health["age_hours"] < 1
    restored = tmp_path / "recovered"
    restore = ("backup", "restore", archive, "--identity", key)
    assert call(*restore, "--check")["verified"]
    assert not restored.exists()
    call(*restore, "--to", root, expected=1)
    call(*restore, "--to", restored)
    assert (restored / "hints.md").read_text() == "Prefer short pages."
    assert (restored / "collector-text.json").exists()
    assert not any((restored / p).exists() for p in ("unrelated", "backup.json", "vector.active", "identity"))
    assert call(*local, "status") == before
    for name in ("raw_sha", "wiki_sha"):
        assert call("local", "--root", restored, "status")[name] == before[name]
    use = ("local", "--root", restored)
    assert not call(*use, "remember", "Harbor dawn", "--key", "one")["created"]
    assert call(*use, "search", "Harbor")["results"]
    assert call(*use, "dream")["episodes_examined"] == 1
    assert call(*use, "search", "Signal")["results"]
    plist = tmp_path / "job.plist"
    call(*cmd, "schedule", "--output", plist, "--hour", 4, "--minute", 12)
    plan = plistlib.loads(plist.read_bytes())
    assert plan["StartCalendarInterval"] == {"Hour": 4, "Minute": 12}
    assert plan["ProgramArguments"][-1] == "create"
    assert str(key) not in plist.read_text()
    archive.unlink()
    assert call(*check)["checks"]["backup"]["state"] == "warn"


@requires_age
def test_wrong_key_damage_retention_and_unavailable_disk(call, tmp_path):
    root, dest, key = paths(tmp_path, call)
    cmd = ("backup", "--root", root)
    call(*configure(root, dest, key), "--keep-daily", 1, "--keep-monthly", 0)
    call(*cmd, "create")
    one, = dest.iterdir()
    other = tmp_path / "wrong"
    subprocess.run(["age-keygen", "-o", other], check=True, capture_output=True)
    restore = ("backup", "restore", one, "--to", tmp_path / "clone", "--identity")
    call(*restore, other, expected=1)
    original = one.read_bytes()
    for data in (original[:-1], original[:-1] + bytes([original[-1] ^ 1])):
        one.write_bytes(data)
        call(*restore, key, expected=1)
    assert not (tmp_path / "clone").exists()
    one.write_bytes(original)
    unrelated = dest / "memini-foreign.age"
    unrelated.write_bytes(b"other")
    saved = tmp_path / "disconnected"
    dest.rename(saved)
    call(*cmd, "create", expected=1)
    assert not dest.exists()
    saved.rename(dest)
    assert one.read_bytes() == original
    key.chmod(0o644)
    call(*cmd, "create", expected=1)
    assert one.exists()
    key.chmod(0o600)
    call(*cmd, "create")
    assert not one.exists()
    assert unrelated.read_bytes() == b"other"


def test_rotation_preserves_hash_mismatches_and_the_previous_month(tmp_path):
    from secondbrain import backup
    dest = tmp_path / "outside"
    dest.mkdir()
    cfg = {"daily": 1, "monthly": 1, "id": "test"}
    month = datetime.now(timezone.utc).replace(day=1) - timedelta(days=1)
    records = []
    for i in range(3):
        file = dest / f"memini-{i:032x}.age"
        file.write_bytes(bytes([i]))
        records.append({"time": (month - timedelta(hours=i)).isoformat(), "name": file.name,
                        "sha256": backup.digest(file)})
    backup.save(tmp_path, backup.RECEIPTS, {"id": "test", "archives": records})
    (dest / records[1]["name"]).write_text("changed")
    new = dest / ("memini-" + "f" * 32 + ".age")
    new.write_bytes(b"new")
    backup.record(tmp_path, cfg, dest, new)
    assert [r["name"] for r in backup.history(tmp_path, cfg)] == [new.name, records[0]["name"]]
    assert (dest / records[1]["name"]).read_text() == "changed"
    assert not (dest / records[2]["name"]).exists()


@requires_age
def test_managed_git_uses_committed_history_only(call, tmp_path):
    root, dest, key = paths(tmp_path, call)
    state = tmp_path / "settings"
    state.mkdir(mode=0o700)
    call(*configure(state, dest, key), "--raw-repo", root / "raw.git", "--wiki-repo", root / "wiki.git")
    call("backup", "--root", state, "create")
    file, = dest.iterdir()
    copy = tmp_path / "check"
    result = call("backup", "restore", file, "--identity", key, "--to", copy)
    assert result["mode"] == "managed"
    assert {p.name for p in copy.iterdir()} == {"raw.git", "wiki.git"}
    assert subprocess.check_output(["git", "-C", copy / "wiki.git", "rev-parse", "HEAD"]) == subprocess.check_output(
        ["git", "-C", root / "wiki.git", "rev-parse", "HEAD"])
