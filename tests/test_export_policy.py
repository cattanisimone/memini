"""Fictional export targets, owner decisions and untrusted labels."""
import json
from unittest.mock import patch

import pytest
import yaml

from secondbrain.local_store import LocalStore
from test_first_run import call


def setup(tmp_path, call):
    root, dest = tmp_path / "source", tmp_path / "handoff"
    dest.mkdir(mode=0o700)
    call("setup", "--local", "--root", root)
    policy = root / "policy.toml"
    policy.write_text(f'''format = 1
deny_terms = ["Fictional Delta"]
[targets.research]
directory = "{dest}"
sensitivity = ["public"]
ownership = ["personal"]
''')
    policy.chmod(0o600)
    return root, dest, ("export", "--root", root, "--target", "research")


def page(text, name, labels=None, **extra):
    fields = dict(id=name, title=name, type="observation", **extra)
    if labels is not None:
        fields["classification"] = labels
    return ("---\n" + yaml.safe_dump(fields) + "---\n" + text + "\n").encode()


def test_explicit_decision_tracks_revision_and_never_rewrites_the_wiki(call, tmp_path):
    root, dest, command = setup(tmp_path, call)
    op = ("local", "--root", root)
    call(*op, "remember", "Daybreak at the harbor", "--key", "morning")
    call(*op, "dream")
    path = call(*op, "search", "Daybreak")["results"][0]["path"]
    before = call(*op, "status")
    assert not call(*command)["eligible"]
    classify = ("classify", "--root", root, "--page", path, "--sensitivity", "public", "--ownership", "personal")
    call(*classify, "--revision", "b" * 40, expected=1)
    call(*classify, "--revision", before["wiki_sha"])
    assert before == call(*op, "status")
    report = call(*command, "--dry-run")
    assert report["eligible"] == 1 and not list(dest.iterdir())
    assert path not in json.dumps(report) and "Daybreak" not in json.dumps(report)
    reviewed = call(*command, "--review")
    assert reviewed["reviewed"] == 1 and not list(dest.iterdir())
    copy, = root.glob("memini-*/note-*.txt")
    publish = (*command, "--approve", report["approval"])
    policy = root / "policy.toml"
    original = policy.read_bytes()
    policy.write_bytes(original.replace(b"Fictional Delta", b"Fictional Gamma"))
    call(*publish, expected=1)
    assert not list(dest.iterdir())
    policy.write_bytes(original)
    preview = copy.read_bytes()
    copy.write_text("changed copy")
    call(*publish, expected=1)
    assert not list(dest.iterdir())
    copy.write_bytes(preview)
    assert call(*publish)["published"] == 1
    assert call(*publish)["published"] == 0
    note, = dest.rglob("*.txt")
    content = note.read_text()
    assert content == copy.read_text()
    assert "Daybreak" in content
    assert not any(term in content for term in (path, "http", "[^", "dreamer:", "mcp/", "classification"))
    wiki = LocalStore(root, "wiki", write=True)
    head = wiki.head()
    wiki.commit(head, {path: wiki.read(path, head) + b"More context\n"}, "update")
    call(*publish, expected=1)
    assert call(*command)["eligible"] == 0


def test_rejects_mixed_labels_dependencies_withdrawals_and_private_patterns(call, tmp_path):
    root, dest, command = setup(tmp_path, call)
    wiki = LocalStore(root, "wiki", write=True)
    ok = {"sensitivity": ["public"], "ownership": ["personal"]}
    pages = {
        "free": page("Open sea", "free", ok),
        "closed": page("confidential", "closed", dict(ok, sensitivity=["public", "confidential"])),
        "inherited": page("Derived", "inherited", ok, depends_on=["closed"]),
        "missing": page("Unlabeled", "missing"),
        "ip": page("design", "ip", dict(ok, ownership=["company-ip"])),
        "ancestor": page("Unknown", "ancestor", ok, depends_on=["absent"]),
        "unsafe": page("Fictional DELTA", "unsafe", ok),
        "withdrawn": page("Withdrawn", "withdrawn", ok),
    }
    for i, body in enumerate(("user@example.test", "https://example.test/a", "127.0.0.1",
                              "api_key = fictional", "AKIA" + "Z" * 16, "[link](relative.md)", "fc00::19",
                              "-----BEGIN " + "PRIVATE KEY-----" + "\nexample")):
        pages[f"case{i}"] = page(body, f"case{i}", ok)
    changes = {f"wiki/{name}.md": text for name, text in pages.items()}
    changes[".brain/forget.json"] = b'{"version":1,"entries":[{"id":"test","paths":["wiki/withdrawn.md"]}]}'
    rev = wiki.commit(wiki.head(), changes, "examples")
    call("classify", "--root", root, "--page", "wiki/closed.md", "--revision", rev,
         "--sensitivity", "public", "--ownership", "personal")
    report = call(*command)
    assert report["eligible"] == 1 and report["published"] == 0
    assert not list(dest.iterdir())
    assert "Fictional" not in json.dumps(report)
    call(*command, "--approve", report["approval"], expected=1)
    call(*command, "--review")
    assert call(*command, "--approve", report["approval"])["published"] == 1
    single, = dest.rglob("*.txt")
    assert single.read_text().strip() == "Open sea"


def test_changes_fail_closed_before_publication_or_provider(call, tmp_path):
    root, dest, command = setup(tmp_path, call)
    policy = root / "policy.toml"
    original = policy.read_text()
    call(*command, "--approve", "deadbeef", expected=1)
    for text in ("bad config", original.replace("ownership", "owner"), original.replace(str(dest), str(root))):
        policy.write_text(text)
        error = call(*command, expected=1)
        assert str(dest) not in error
    policy.write_text(original)
    call(*command[:-1], "unknown", expected=1)
    policy.chmod(0o644)
    call(*command, expected=1)
    policy.chmod(0o600)
    assert not list(dest.iterdir())
    from secondbrain import dreamer_model
    with patch.dict("os.environ", BRAIN_INSTANCE_FILE=str(root / "instance.toml")), \
         patch.object(dreamer_model.subprocess, "run") as invoke:
        with pytest.raises(RuntimeError, match="policy"):
            dreamer_model.call_subscription({"mode": "ideation"}, provider="claude", model="opus")
        invoke.assert_not_called()
    call("local", "--root", root, "remember", "A wave")
    assert "policy" in call("local", "--root", root, "dream", "--provider", "claude", expected=1)
    assert call("local", "--root", root, "dream")["episodes_examined"] == 1


def test_model_policy_and_diagnostics_do_not_expose_private_terms(tmp_path, call):
    from secondbrain.export_policy import check_model
    root, dest, cmd = setup(tmp_path, call)
    policy = root / "policy.toml"
    policy.write_text('model_providers=["claude"]\n' + policy.read_text())
    with patch.dict("os.environ", BRAIN_INSTANCE_FILE=str(root / "instance.toml")):
        check_model("claude", {"text": "Sea"})
        original = policy.read_text()
        for term in ('Delta "North"', "Delta\\North", "Delta\nNorth"):
            policy.write_text(original.replace('"Fictional Delta"', json.dumps(term)))
            with pytest.raises(RuntimeError, match="policy"):
                check_model("claude", {"context": [{"text": term}]})
        policy.write_text(original)
        with pytest.raises(RuntimeError, match="policy"):
            check_model("codex", {"text": "Sea"})
        with pytest.raises(RuntimeError, match="policy"):
            check_model("claude", {"text": "fictional DELTA"})
        with pytest.raises(RuntimeError, match="policy"):
            check_model("claude", {"text": "Sea"}, "Fictional Delta")
    doctor = ("doctor", "--local", "--root", root)
    report = call(*doctor)
    assert report["checks"]["policy"]["state"] == "ok" and "Fictional" not in json.dumps(report)
    policy.chmod(0o644)
    assert call(*doctor, expected=1)["checks"]["policy"]["state"] == "fail"
