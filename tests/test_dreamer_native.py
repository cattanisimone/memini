"""Fictional cloud connector. Exercise the worker through real pipes, receipts and publisher."""
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from secondbrain import dreamer_native as native
from secondbrain.control_ui import run_model
from secondbrain.dreamer import run_once
from secondbrain.dreamer_model import call_model
from secondbrain.dreamer_policy import markdown
from secondbrain.dreamer_sources import load_sources
from secondbrain.dreamer_subscriptions import SubscriptionQuotaExhausted
from test_dreamer import MemoryGit, derivation
from test_dreamer_documents import DONE, EXCERPT, PAGE, URL, ask, configure, raw, synthesize

READER = {"name": "notion-fetch", "annotations": {"readOnly": True}}
FINDER = {"name": "notion-search", "annotations": {"readOnly": True}}
WRITER = {"name": "update", "annotations": {"destructive": True}}
SERVER = {"name": "claude.ai Notion", "source": "claudeai", "status": "connected",
          "tools": [READER, FINDER, WRITER]}
SPEC = {"transport": "claude", "server": SERVER["name"], "kind": "documents",
        "hosts": ["manual.example.test", "www.notion.so", "app.notion.com"],
        "read": {"tool": "notion-fetch", "argument": "id"},
        "search": {"tool": "notion-search", "argument": "query"}, "terms": ["Aurora manual"]}

# Model-free control protocol simulator. No access to real CLI config or credentials.
PEER = """
import json, sys
config = json.loads(sys.argv[1])
for line in sys.stdin:
    frame = json.loads(line)
    assert frame['type'] == 'control_request'
    request = frame['request']
    with open(config['log'], 'a') as log:
        print(json.dumps(request), file=log)
    kind = request['subtype']
    reply = {'request_id':frame['request_id'], 'subtype':'success'}
    if kind == 'initialize':
        print(json.dumps({'type':'system', 'subtype':'ui_invalidate'}))
        reply['response'] = {'capabilities':config['capabilities']}
    elif kind == 'mcp_status':
        reply['response'] = {'mcpServers':config['servers']}
    else:
        assert kind == 'mcp_call' and request['check_permissions'] is True
        if config['deny']:
            reply.update(subtype='error', error='private diagnostic')
        elif request['tool'].endswith('__notion-search'):
            reply['response'] = {'structuredContent':{'results':config['hits']}}
        else:
            reply['response'] = config['result']
    print(json.dumps({'type':'control_response', 'response':reply}), flush=True)
"""


@pytest.fixture
def job(tmp_path, monkeypatch):
    settings = tmp_path / "sources.json"
    configure(settings, archive=SPEC)
    for k, v in {"BRAIN_DREAM_PROVIDER": "claude", "BRAIN_DREAM_MODEL": "opus",
                 "BRAIN_DREAM_SOURCES_FILE": str(settings), "BRAIN_STATE_DIR": str(tmp_path),
                 "GITHUB_TOKEN": "private-token", "BRAIN_DREAM_RUN_RECEIPTS": "1"}.items():
        monkeypatch.setenv(k, v)
    log = tmp_path / "calls"
    config = dict(log=str(log), capabilities=[native.PERMISSIONS], servers=[SERVER], deny=False,
                  hits=[{"url": "https://other.example.test/1"}, {"url": URL}],
                  result={"structuredContent": {"url": URL, "text": EXCERPT}})
    starts = []
    popen = subprocess.Popen

    def start(args, **kw):
        assert args[0] == "claude" and args[args.index("--tools") + 1] == ""
        assert args[args.index("--permission-mode") + 1] == "dontAsk"
        assert not {"GITHUB_TOKEN", "BRAIN_DREAM_SOURCES_FILE", "ANTHROPIC_API_KEY"} & kw["env"].keys()
        assert not any(Path(kw["cwd"]).iterdir())
        starts.append(args)
        return popen([sys.executable, "-c", PEER, json.dumps(config)], **kw)

    monkeypatch.setattr(native, "require_claude_subscription", lambda *_: None)
    monkeypatch.setattr(native.subprocess, "Popen", start)

    def calls():
        if not log.exists():
            return []
        return [r for line in log.read_text().splitlines() if (r := json.loads(line))["subtype"] == "mcp_call"]

    def receipt():
        path, = (tmp_path / "receipts").glob("*.json")
        return json.loads(path.read_text())
    return SimpleNamespace(settings=settings, config=config, starts=starts, calls=calls, receipt=receipt)


def test_native_read_and_private_run_summary(job):
    wiki = MemoryGit()
    run_once(raw(), wiki, model=synthesize)
    document, seed = sorted(markdown(wiki.read(PAGE, wiki.head()))[0]["sources"], key=lambda s: s["id"])
    assert document["raw_key"] == seed["id"] and document["resource"] == URL
    assert document["observed_at"] and document["fingerprint"]
    assert job.calls() == [{"subtype": "mcp_call", "tool": "mcp__claude_ai_Notion__notion-fetch",
                            "check_permissions": True, "arguments": {"id": URL}}]
    args, = job.starts
    assert args[args.index("--allowedTools") + 1:] == [
        "mcp__claude_ai_Notion__notion-fetch", "mcp__claude_ai_Notion__notion-search"]
    receipt = job.receipt()
    for secret in (URL, EXCERPT, "notion-fetch", "Aurora manual", "Notion", "private-token"):
        assert secret not in json.dumps(receipt)
    counts = dict(configured=1, searches=0, reads=1, unavailable=0)
    receipt["document_checks"]["claude"]["secret"] = "private-token"
    assert run_model(receipt)["documentChecks"] == {"invalid": 0, "claude": counts}
    receipt["document_checks"]["claude"]["reads"] = True
    assert "documentChecks" not in run_model(receipt)
    del receipt["document_checks"]
    assert "documentChecks" not in run_model(receipt)


def test_search_then_read_uses_one_client_and_one_raw_anchor(job):
    def model(payload):
        access = payload["document_access"]
        if len(access["results"]) < 2:
            choice, = access["candidates"]
            if access["results"]:
                assert "source" not in access["results"][0]
                assert choice["raw_key"] == access["results"][0]["raw_key"]
            return ask(choice["candidate"])
        return synthesize(payload)
    run_once(raw("Consult the Aurora manual."), MemoryGit(), model=model)
    assert len(job.starts) == 1
    assert [r["arguments"] for r in job.calls()] == [{"query": "Aurora manual"}, {"id": URL}]
    assert job.receipt()["document_checks"]["claude"]["searches"] == 1


@pytest.mark.parametrize("text", ["Unrelated", "Aurora manuals", URL + "?token=hidden", URL])
def test_no_speculative_connection(job, text):
    run_once(raw(text), MemoryGit(), model=derivation)
    assert not job.starts
    assert job.receipt()["document_checks"]["claude"]["reads"] == 0


def test_reject_invented_arguments_before_opening_cli(job):
    request = ask("d1")
    request["document_lookups"][0]["query"] = "All pages"
    with pytest.raises(ValueError, match="Invalid document lookup"):
        run_once(raw(), MemoryGit(), model=lambda _: request)
    assert not job.starts


@pytest.mark.parametrize("change", [
    {"capabilities": []}, {"capabilities": native.PERMISSIONS},
    {"servers": [dict(SERVER, source="user")]}, {"servers": [dict(SERVER, status="needs-auth")]},
    {"servers": [SERVER, dict(SERVER, name="claude_ai_Notion")]},
    {"servers": [dict(SERVER, tools=[READER, READER])]},
    {"servers": [dict(SERVER, tools=[dict(READER, annotations={})])]},
    {"servers": [dict(SERVER, tools=[dict(READER, annotations={"readOnly": True, "destructive": True})])]},
    {"servers": [dict(SERVER, tools=[WRITER])]},
    {"deny": True}, {"result": {"isError": True, "content": [{"type": "text", "text": "private diagnostic"}]}},
    {"result": {"structuredContent": {"url": URL + "2", "text": EXCERPT}}},
    {"result": {"content": [{"type": "text", "text": "{"}]}},
])
def test_fail_closed_without_losing_raw(job, change, caplog):
    job.config.update(change)

    def model(payload):
        results = payload["document_access"]["results"]
        if not results:
            return ask("d1")
        reply, = results
        assert reply["status"] == "unavailable" and "source" not in reply and "text" not in reply
        assert "private diagnostic" not in str(payload)
        return derivation(payload)
    run_once(raw(), MemoryGit(), model=model)
    assert len(job.calls()) == int("deny" in change or "result" in change)
    assert job.receipt()["document_checks"]["claude"]["unavailable"] == 1
    assert "private diagnostic" not in caplog.text


@pytest.mark.parametrize("bad", [{"server": "*"}, {"transport": "other"}, {"token_env": "TOKEN"},
                                 {"read": {"tool": "*", "argument": "id"}}, {"read": SPEC["search"]},
                                 {"kind": "web"}, {"url": "https://manual.example.test"}])
def test_invalid_bindings(job, bad):
    configure(job.settings, unsafe={**SPEC, **bad})
    assert load_sources() == ({}, {"invalid": 1})


def test_write_tool_rejected_even_when_bound_as_read(job):
    configure(job.settings, unsafe={**SPEC, "read": {"tool": "update", "argument": "id"}})
    run_once(raw(), MemoryGit(), model=lambda p: DONE if p["document_access"]["results"] else ask("d1"))
    assert not job.calls()


def test_explicit_route_cannot_fall_back(job, monkeypatch):
    with patch("secondbrain.dreamer_model.call_subscription", side_effect=SubscriptionQuotaExhausted) as call:
        with pytest.raises(SubscriptionQuotaExhausted):
            call_model({})
        call.assert_called_once_with({}, provider="claude", model="opus")
    monkeypatch.delenv("BRAIN_DREAM_PROVIDER")
    assert load_sources() == ({}, {"invalid": 1})


def test_matching_notion_page_id_only(job):
    page = "ac" * 16
    link = "https://app.notion.com/Guide-" + page
    canonical = "https://www.notion.so/" + page
    data = {"text": EXCERPT, "url": canonical}
    job.config["result"] = {"content": [{"type": "text", "text": json.dumps(data)}]}
    wiki = MemoryGit()
    run_once(raw(link), wiki, model=synthesize)
    assert link in markdown(wiki.read(PAGE, wiki.head()))[1]
    hosts = SPEC["hosts"] + ["example.test"]
    assert native._page_id("https://example.test/" + page, hosts) is None
    assert native._page_id(canonical + "?key=anything", hosts) is None
    assert native._page_id(canonical, ["app.notion.com"]) is None


def test_no_search_if_read_tool_is_missing(job):
    job.config["servers"] = [dict(SERVER, tools=[FINDER])]
    run_once(raw("Aurora manual"), MemoryGit(),
             model=lambda p: DONE if p["document_access"]["results"] else ask("d1"))
    assert not job.calls()


def test_authentication_timeout_is_optional(job, monkeypatch):
    def timeout(*_):
        raise subprocess.TimeoutExpired("claude", 15)
    monkeypatch.setattr(native, "require_claude_subscription", timeout)
    run_once(raw(), MemoryGit(), model=lambda p: derivation(p) if p["document_access"]["results"] else ask("d1"))
    assert not job.starts and job.receipt()["document_checks"]["claude"]["unavailable"] == 1


@pytest.mark.parametrize("mode", ["silent", "oversize", "mismatch"])
def test_bounded_channel_rejects_timeout_oversize_or_bad_id(mode):
    peer = """
import json, sys, time
if sys.argv[1] == "oversize":
    print("x" * 300000, flush=True)
if sys.argv[1] == "mismatch":
    print(json.dumps({"type": "control_response", "response": {"request_id": "other"}}), flush=True)
time.sleep(2)
"""
    with subprocess.Popen([sys.executable, "-c", peer, mode], stdin=-1, stdout=-1) as proc:
        try:
            with pytest.raises(ValueError):
                native._Channel(proc).request("mcp_call", time.monotonic() + 0.4)
        finally:
            proc.kill()
