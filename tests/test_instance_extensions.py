"""An instance owns its writer, agent guidance and architecture descriptions."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from secondbrain import collectors, dreamer_model as model, dreamer_profile


def test_instance_writer_and_veto_share_the_preview_contract(tmp_path):
    path = tmp_path / "reading.txt"
    path.write_text("At the harbor")
    messages = []
    def write(key, data):
        messages.append((key, data))
        return {"sha": "a" * 40, "created": len(messages) == 1, "evidence_id": "example"}
    def refuse(note):
        assert "harbor" in note
        return False

    select = collectors.import_selected
    with pytest.raises(RuntimeError):
        select("text", path, enabled=False, writer=write)
    for writer in (None, write):
        with pytest.raises(RuntimeError):
            select("text", path, enabled=True, accept=refuse, writer=writer)
    assert select("text", path, enabled=True)["saved"] is False
    assert not messages
    receipt = select("text", path, enabled=True, writer=write)
    assert receipt["created"] and receipt["evidence_id"] == "example"
    assert not select("text", path, enabled=True, writer=write)["created"]
    import hashlib
    note = "Imported from text\n\nAt the harbor"
    assert messages == [("collector-text-" + hashlib.sha256(note.encode()).hexdigest(), {"text": note})] * 2


def test_generation_and_review_have_independent_additive_preferences(tmp_path, monkeypatch):
    cfg = tmp_path / "instance.toml"
    base = '[agents.ideator]\nguidance_file="ideas.md"\n[agents.reviewer]\nguidance_file="review.md"\n'
    cfg.write_text(base)
    monkeypatch.setenv("BRAIN_INSTANCE_FILE", str(cfg))
    (tmp_path / "ideas.md").write_text("Prefer local experiments.")
    (tmp_path / "review.md").write_text("Check maintenance cost.")
    result = SimpleNamespace(returncode=0, stdout=json.dumps({"type": "result", "result": '{"actions":[]}'}))
    with patch.object(model, "require_claude_subscription"), patch.object(
            model.subprocess, "run", return_value=result) as invoke:
        for stage in ("generation", "review"):
            payload = {"mode": "ideation", "stage": stage}
            model.call_subscription(payload, provider="claude", model="opus")
            request = invoke.call_args.kwargs
            prompt, inputs = request["input"].split("\n\nINPUT JSON\n")
            assert prompt.startswith(model.render_prompt(payload).split("\n\nINPUT JSON\n")[0])
            assert ("Prefer local experiments." in prompt) == (stage == "generation")
            assert ("Check maintenance cost." in prompt) == (stage == "review")
            assert json.loads(inputs) == payload and "maintenance cost" not in str(request["env"])
        policy = tmp_path / "policy.toml"
        policy.write_text('format=1\nmodel_providers=["claude"]\ndeny_terms=["maintenance cost"]\n')
        policy.chmod(0o600)
        with pytest.raises(RuntimeError, match="policy"):
            model.call_subscription(payload, provider="claude", model="opus")
        assert invoke.call_count == 2
    for extra in ('tools=true', 'page_limit=3', '[agents.other]'):
        cfg.write_text(base + extra)
        with pytest.raises(ValueError):
            dreamer_profile.load(cfg)
    cfg.write_text(base.replace('"review.md"', '"../outside.md"'))
    with pytest.raises(ValueError):
        dreamer_profile.load(cfg)


def test_instance_interpreter_preserves_worker_locks_and_private_execution(tmp_path, monkeypatch):
    import fcntl
    import sys
    from secondbrain import cli

    config = tmp_path / "jobs.json"
    config.write_text('{"MEMINI_TOKEN_ALIAS": "ignored", "ALLOWED": "ok"}')
    config.chmod(0o600)
    monkeypatch.setenv("MEMINI_TOKEN", "ignored")
    state = tmp_path / "state"
    python = tmp_path / "worker"
    python.symlink_to(sys.executable)

    def interpreter(job, directory):
        assert job == "dreamer" and directory == state.resolve()
        return python

    args = ["dream", "--config", str(config), "--state", str(state), "--dry-run"]
    with patch("secondbrain.supervisor.subprocess.run", return_value=SimpleNamespace(returncode=0)) as run:
        assert cli.main(args, worker_python=interpreter) == 0
        assert run.call_args.args[0] == [str(python), "-I", "-m", "secondbrain.dreamer", "--dry-run"]
        options = run.call_args.kwargs
        assert options["cwd"] == state.resolve() and len(options["pass_fds"]) == 1
        assert options["env"]["ALLOWED"] == "ok" and not any(k.startswith("MEMINI_TOKEN") for k in options["env"])
        with (state / "supervisor-dreamer.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            assert cli.main(args, worker_python=interpreter) == 1
        python.unlink()
        assert cli.main(args, worker_python=interpreter) == 1
        assert run.call_count == 1


def test_architecture_is_private_bounded_data_only(tmp_path):
    from secondbrain.local_ui import architecture
    file = tmp_path / "architecture.json"
    assert not architecture(tmp_path)
    reader = {"name": "Log import", "detail": "Save local readings", "action": "Append notes"}
    file.write_text(json.dumps({"format": 1, "reader": reader}))
    file.chmod(0o600)
    assert architecture(tmp_path)["reader"] == reader
    for change in ({"script": "execute"}, {"name": "a" * 90}, {"detail": "<script>unsafe</script>"},
                   {"detail": ""}, {"action": "\n"}):
        file.write_text(json.dumps({"format": 1, "reader": {**reader, **change}}))
        with pytest.raises(ValueError):
            architecture(tmp_path)
    file.chmod(0o644)
    with pytest.raises(ValueError):
        architecture(tmp_path)
