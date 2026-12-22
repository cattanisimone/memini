"""Instance settings stay out of evidence, other model roles and persisted state."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from secondbrain import dreamer, dreamer_model as model
from secondbrain.dreamer_policy import FORGET
from test_dreamer import capture
from test_dreamer_review_notes import fixture


def configuration(folder, body='guidance_file = "agents/dreamer.md"', guidance="Prefer documented reasons."):
    (folder / "agents").mkdir(parents=True, exist_ok=True)
    (folder / "agents/dreamer.md").write_text(guidance)
    path = folder / "instance.toml"
    path.write_text("[agents.dreamer]\n" + body + "\n")
    return path


def test_default_preserves_exact_instructions_and_payload():
    payload = {"mode": "ingest-and-review", "project_access": {}, "document_access": {}, "episodes": ["ø"]}
    base = model.INSTRUCTIONS + model.PROJECT_GUIDANCE + model.DOCUMENT_GUIDANCE + model.reflection.INTAKE
    assert model.render_prompt(payload) == base + "\n\nINPUT JSON\n" + json.dumps(payload, ensure_ascii=False)


@pytest.mark.parametrize("role", ["entity-audit", "entity-backfill", "entity-membership", "entity-consolidation",
                                  "classification-backfill", "graph-select", "graph-audit", "ideation", "unknown", None])
def test_preference_never_leaks_into_other_roles(role):
    payload = {"mode": role, "stage": "review"}
    assert model.render_prompt(payload, guidance="Private preference") == model.render_prompt(payload)


@pytest.mark.parametrize("body", ['page_limit = 1', 'page_limit = 17', 'page_limit = true', 'page_limit = 2.5',
                                  'review_when_idle = "false"', 'allow_tools = true', 'guidance_file = 3',
                                  'guidance_file = "/etc/hosts"', 'guidance_file = "../outside.md"',
                                  'guidance_file = "missing.md"', 'guidance_file = "agents/env.json"'])
def test_invalid_profile_stops_before_reading_stores(tmp_path, body, capsys):
    path = configuration(tmp_path / "instance", body)
    (tmp_path / "outside.md").write_text("Private outside")
    with patch.object(dreamer.GitStore, "from_env") as store, pytest.raises(SystemExit) as exc:
        dreamer.main(["--instance", str(path)])
    assert exc.value.code == 2 and not store.called
    assert "Dreamer profile" in capsys.readouterr().err


def test_rejects_escaping_link_oversize_or_empty_guidance(tmp_path):
    path = configuration(tmp_path / "example")
    outside = tmp_path / "other.md"
    outside.write_text("Another account")
    g = path.parent / "agents/dreamer.md"
    for data in (b" " * 8, b"x" * 4097, b"\xff", b"no\x00commands", None):
        g.unlink()
        if data is None:
            g.symlink_to(outside)
        else:
            g.write_bytes(data)
        with pytest.raises(SystemExit) as exc:
            dreamer.main(["--instance", str(path), "--show-profile"])
        assert exc.value.code == 2


def test_explicit_and_environment_preview_is_local_and_isolated(tmp_path, monkeypatch, capsys):
    first = configuration(tmp_path / "one")
    second = configuration(tmp_path / "two", 'page_limit = 9\nreview_when_idle = false')
    monkeypatch.setenv("BRAIN_INSTANCE_FILE", str(first))
    with patch.object(dreamer.GitStore, "from_env") as stores, patch.object(model, "call_subscription") as call:
        dreamer.main(["--show-profile"])
        a = json.loads(capsys.readouterr().out)
        dreamer.main(["--instance", str(second), "--show-profile", "--page-limit", "8"])
        b = json.loads(capsys.readouterr().out)
        assert not stores.called and not call.called
    assert a["review_when_idle"] and a["page_limit"] == 6 and "Prefer documented" in a["prompt"]
    assert not b["review_when_idle"] and b["page_limit"] == 8 and "Prefer documented" not in b["prompt"]
    assert a["fingerprint"] != b["fingerprint"]


def test_guide_reaches_only_selected_model_stdin_and_invalidates_review_hints(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BRAIN_DREAM_PROVIDER", "claude")
    monkeypatch.setenv("BRAIN_DREAM_MODEL", "opus")
    raw, wiki = fixture(12)
    path = configuration(tmp_path, 'page_limit = 4\nguidance_file = "agents/dreamer.md"')
    notes = tmp_path / "review.json"
    response = SimpleNamespace(returncode=0, stdout=json.dumps({"type": "result", "result": '{"actions":[]}'}))
    with patch.object(dreamer.GitStore, "from_env", side_effect=[raw, wiki]*3), \
         patch.object(dreamer, "local_lock", return_value=nullcontext(notes)), \
         patch.object(model, "require_claude_subscription"), patch.object(model.subprocess, "run", return_value=response) as invoke:
        scopes = []
        for message in ["Prefer examples.", "Use dates.", "Use dates."]:
            configuration(tmp_path, 'page_limit = 4\nguidance_file = "agents/dreamer.md"', message)
            dreamer.main(["--instance", str(path)])
            options = invoke.call_args.kwargs
            prompt, inputs = options["input"].split("\n\nINPUT JSON\n")
            assert prompt.startswith(model.INSTRUCTIONS) and prompt.count(message) == 1
            assert len(json.loads(inputs)["wiki_pages"]) == 4 and message not in inputs
            assert message not in notes.read_text() + capsys.readouterr().out + str(options["env"])
            scopes.append(json.loads(notes.read_text())["scope"])
    assert invoke.call_count == 3 and scopes[0] != scopes[1] == scopes[2]


def test_retry_keeps_instructions_outside_the_input():
    payload = {"mode": "ingest-and-review", "validation_feedback": [{"rule": "invalid_citations"}]}
    with patch.object(model, "call_subscription", side_effect=[model.SubscriptionQuotaExhausted, {"actions": []}]) as call, \
         patch.dict("os.environ", {"BRAIN_DREAM_PROVIDER": "codex", "BRAIN_DREAM_MODEL": model.SOL_MODEL}):
        model.call_model(payload, guidance="Prefer dates")
    assert [turn.kwargs["provider"] for turn in call.call_args_list] == ["codex", "claude"]
    for turn in call.call_args_list:
        prompt = model.render_prompt(turn.args[0], guidance=turn.kwargs["guidance"])
        assert prompt.count("Prefer dates") == 1
        assert json.loads(prompt.split("\n\nINPUT JSON\n")[-1]) == payload


def test_disabled_idle_preserves_ingestion_and_withdrawals():
    raw, wiki = fixture()
    model_call = Mock(return_value={"actions": []})
    dreamer.run_pending(raw, wiki, model=model_call, review_when_idle=False)
    assert not model_call.called
    raw.commit(raw.head(), dict([capture("north", "first", "Observation")]), "new")
    dreamer.run_pending(raw, wiki, model=model_call, review_when_idle=False)
    assert model_call.call_count == 1 and model_call.call_args.args[0]["mode"] == "ingest-and-review"
    raw.commit(raw.head(), dict([capture("owner", "erase", {"paths": ["wiki/page-00.md"]}, "forget")]), "erase")
    dreamer.run_pending(raw, wiki, model=model_call, writers={"owner"}, review_when_idle=False)
    snap = wiki.snapshot(wiki.head())
    assert FORGET in snap and "wiki/page-00.md" not in snap and model_call.call_count == 1
