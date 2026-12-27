"""Owner review uses fictional inputs and never starts the publisher."""
from email.message import Message
from io import BytesIO
import json
from unittest.mock import Mock, patch

import pytest

from secondbrain import skill_extractor as worker, skill_room as room
from test_skill_extractor import CFG, NOW, run


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = {**CFG, "mode": "review", "read_raw": False}
    root, plugin = tmp_path / "state", tmp_path / "fixture"
    plugin.mkdir()
    worker.save(plugin/"plugin.json", {"name": "fictional", "version": "1.0.0"})
    worker.save(tmp_path/"config.json", cfg)
    for k, v in {"STATE": root, "PLUGIN": plugin, "CONFIG": tmp_path/"config.json", "DELIVERY": "1"}.items():
        monkeypatch.setenv("BRAIN_SKILL_" + k, str(v))
    monkeypatch.setattr(room, "current_week", lambda: NOW.strftime("%G-W%V"))
    row = run(root, cfg=cfg)
    return root, plugin, dict(week=row["week"], digest=row["digest"])


def test_review_and_request(setup):
    state, plugin, approval = setup
    result = room.handle({"action":"read"})
    assert result["catalog"] == [] and result["version"] == "1.0.0"
    data = result["runs"][0]
    assert data["improved_cases"] == 2
    assert data["diff"] and len(data["evidence"]) == 3 and data["calls"] == 9
    assert data["tokens"]["candidate"] == [None]*3
    for private in ["Depth confirmed", "sources", "fingerprint", "Which reading", "extractors/"]:
        assert private not in json.dumps(result)
    with pytest.raises(ValueError):
        room.handle({**approval, "action":"publish"})
    for wrong in [dict(week="2020-W09"), dict(digest="0"*64), dict(content="another proposal")]:
        with pytest.raises(ValueError):
            room.handle({**approval, "action":"approve", **wrong})
    assert room.handle({**approval, "action":"approve"})["runs"][0]["status"] == "approved"
    assert not (state/"publish-requests").exists()
    with pytest.raises(ValueError):
        room.handle({**approval, "action":"approve"})
    room.handle({**approval, "action":"publish"})
    assert room.read(state/"publish-requests/approved.json")["digest"] == approval["digest"]
    assert not (plugin/"skills").exists()


@pytest.mark.parametrize("reason", ["catalog", "package", "expired", "protected"])
def test_stale_review(setup, reason, monkeypatch):
    state, plugin, approval = setup
    if reason == "catalog":
        worker.atomic(plugin/"skills/check-depth/SKILL.md", "manual")
    elif reason == "package":
        worker.atomic(state/"packages"/approval["digest"]/"SKILL.md", "changed")
    elif reason == "expired":
        monkeypatch.setattr(room, "current_week", lambda: "2026-W06")
    else:
        worker.save(plugin.parent/"config.json", {**CFG, "protected": ["check-depth"]})
    assert room.handle({"action":"read"})["runs"][0]["blocked"]
    with pytest.raises(ValueError):
        room.handle({**approval, "action":"approve"})


def test_limited_settings(setup):
    state, plugin, approval = setup
    data = room.handle({"action":"read"})
    item = dict(action="settings", mode="off", config=data["config"], raw=False)
    for wrong in [{"raw":True}, {"mode":"auto"}, {"raw":1}, {"topics":[]}, {"mode":"other"}]:
        with pytest.raises(ValueError):
            room.handle({**item, **wrong})
    assert room.handle(item)["mode"] == "off"
    with pytest.raises(ValueError):
        room.handle(item)
    with pytest.raises(ValueError):
        room.handle({**approval, "action":"approve"})
    assert room.settings(state, CFG)["mode"] == "off"


def test_bridge(setup):
    headers = Message()
    body = b'{"action":"read"}'
    for k,v in {"Host":"example.test:8787", "Origin":"http://example.test:8787",
                "X-Brain-Review":"1", "Content-Type":"application/json", "Content-Length":str(len(body))}.items():
        headers[k] = v
    handler = Mock(path="/api/skills", client_address=("100.64.0.2", 9000), headers=headers, rfile=BytesIO(body))
    handler.server.allowed_hosts = {"example.test"}
    with patch("secondbrain.ideas_host.owner", return_value=False):
        room.bridge(handler)
        assert handler.reply.call_args.args[0] == 403
    with patch("secondbrain.ideas_host.owner", return_value=True):
        room.bridge(handler)
        assert handler.reply.call_args.args[0] == 200
        headers.replace_header("Origin", "http://outside.test")
        room.bridge(handler)
        assert handler.reply.call_args.args[0] == 403


def test_outcome_is_versioned_owner_feedback(setup):
    state, plugin, _ = setup
    worker.atomic(plugin/"skills/check-depth/SKILL.md", "manual")
    item = room.handle({"action":"read"})["catalog"][0]
    event = dict(action="outcome", name=item["name"], content=item["content"], client="codex",
                 task="a"*32, result="corrected")
    room.handle(event)
    assert room.handle(event)["catalog"][0]["usage"]["codex"]["corrected"] == 1
    worker.atomic(plugin/"skills/check-depth/SKILL.md", "new")
    with pytest.raises(ValueError):
        room.handle(event)
    assert not room.handle({"action":"read"})["catalog"][0]["usage"]
