"""A single whole-response JSON fence can be allowed on the Claude route."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from secondbrain import dreamer_model as model


def invoke(result):
    envelope = json.dumps({"type": "result", "result": result})
    with patch.object(model, "require_claude_subscription"), patch.object(
            model.subprocess, "run", return_value=SimpleNamespace(stdout=envelope, returncode=0)):
        return model.call_subscription({}, provider="claude", model="opus")


def test_fence_is_explicit_and_never_relaxes_action_validation(monkeypatch):
    action = {"actions": [{"body": "See ```sql\nSELECT 1\n```"}]}
    fenced = "```json\n" + json.dumps(action) + "\n```"
    monkeypatch.delenv("BRAIN_DREAM_JSON_FENCE", raising=False)
    with pytest.raises(ValueError):
        invoke(fenced)
    monkeypatch.setenv("BRAIN_DREAM_JSON_FENCE", "1")
    assert invoke(fenced) == invoke(fenced.replace("json", "", 1)) == action
    for invalid in ("More\n" + fenced, fenced + fenced, fenced.replace("json", "sql", 1),
                    "```json\n{}\n```", "```\n[]\n```", "```json\n{bad}\n```"):
        with pytest.raises(ValueError):
            invoke(invalid)
