"""Run the ingestion and publication boundary against fictional MCP servers."""
import json
import os
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from secondbrain.dreamer import run_once
from secondbrain.dreamer_model import call_subscription
from secondbrain.dreamer_policy import FORGET, STATE, markdown, packed
from secondbrain.wiki_index import parse_page
from test_dreamer import MemoryGit, capture, derivation, write
from test_dreamer_projects import FixtureReader


URL = "https://manual.example.test/d/ronin/edit"
EXCERPT = "The archive service retains three incremental snapshots each week."
PAGE = "wiki/concepts/backup.md"
DONE = {"actions": []}


def raw(text=URL):
    return MemoryGit(dict([capture("writer", "original", text)]), "raw")


def ask(*labels):
    return {"actions": [], "document_lookups": [
        {"candidate": name, "reason": "status"} for name in labels]}


def spec(**changes):
    return {"kind": "documents", "hosts": ["manual.example.test"], "url": "https://bridge.example.test/mcp",
            "token_env": "TEST_READER", "read": {"tool": "read_manual", "argument": "ref"},
            "search": {"tool": "find_manual", "argument": "term"}, **changes}


def tool(name, arg, **hints):
    return {"name": name, "annotations": {"readOnlyHint": True, **hints},
            "inputSchema": {"type": "object", "properties": {arg: {"type": "string"}}, "required": [arg]}}


def configure(path, **rules):
    path.write_text(json.dumps(rules))
    path.chmod(0o600)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "sources.json"
    configure(path, manual=spec())
    monkeypatch.setenv("BRAIN_DREAM_SOURCES_FILE", str(path))
    monkeypatch.setenv("TEST_READER", "synthetic-credential")
    return path


class Server:
    def __init__(self):
        self.events = []
        self.calls = []
        self.tools = [tool("read_manual", "ref"), tool("find_manual", "term"),
                      tool("write_manual", "ref", readOnlyHint=False)]
        self.hits = [dict(url=URL)]
        self.read = {"structuredContent": {"url": URL, "text": EXCERPT}}
        self.status = 200

    def reply(self, body):
        self.events.append(body["method"])
        if body["method"] == "initialize":
            return {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}
        if body["method"] == "notifications/initialized":
            return None
        if body["method"] == "tools/list":
            return {"tools": self.tools}
        assert body["method"] == "tools/call"
        args = body["params"]
        self.calls.append(args)
        if args["name"] == "find_manual":
            return {"structuredContent": {"results": self.hits}}
        return self.read

    def http(self, request):
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer synthetic-credential"
        if body["method"] != "initialize":
            assert request.headers["mcp-session-id"] == "session"
            assert request.headers["mcp-protocol-version"] == "2025-06-18"
        result = self.reply(body)
        if result is None:
            return httpx.Response(202)
        if body["method"] == "tools/call" and self.status != 200:
            return httpx.Response(self.status, text="private diagnostic", headers={"location": "https://elsewhere.test"})
        return httpx.Response(200, headers={"Mcp-Session-Id": "session"},
                              json={"jsonrpc": "2.0", "id": body["id"], "result": result})


@pytest.fixture
def server(settings, monkeypatch):
    fixture = Server()
    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(fixture.http), **kw))
    return fixture


def synthesize(payload):
    assert "synthetic-credential" not in str(payload)
    assert "bridge.example.test" not in str(payload)
    access = payload["document_access"]
    if not access["results"]:
        return ask(access["candidates"][0]["candidate"])
    reply = access["results"][-1]
    assert reply["status"] == "observed" and not access["candidates"]
    source = reply["source"]
    action = write(source["raw_key"])
    action["source_keys"].append(source["id"])
    action["body"] += f" The manual specifies a retention count of three [^{source['id']}]."
    return {"actions": [action]}


def test_read_through_real_publisher_retains_raw_and_observation(server):
    wiki, evidence = MemoryGit(), raw()
    before = evidence.head()
    result = run_once(evidence, wiki, model=synthesize)
    assert server.calls == [{"name": "read_manual", "arguments": {"ref": URL}}]
    assert evidence.head() == before
    files = wiki.snapshot(result["wiki_sha"])
    meta, text = markdown(files[PAGE])
    document, seed = sorted(meta["sources"], key=lambda source: source["id"])
    assert document["raw_key"] == seed["id"] and document["resource"] == URL
    assert URL in text and document["observed_at"] and len(document["fingerprint"]) == 64
    assert document["id"] in parse_page(PAGE, files[PAGE])["sources"]
    assert json.loads(files[STATE])["processed"]["mcp/writer/original/capture.json"]["handling"] == "referenced"
    for value in files.values():
        assert EXCERPT.encode() not in value and b"synthetic-credential" not in value


@pytest.mark.parametrize("hints", [{}, {"readOnlyHint": False}, {"readOnlyHint": True, "destructiveHint": True}])
def test_unavailable_or_unsafe_tools_leave_single_pass(server, hints):
    server.tools[0]["annotations"] = hints
    inputs = []
    run_once(raw(), MemoryGit(), model=lambda p: inputs.append(p) or derivation(p))
    assert len(inputs) == 1 and "document_access" not in inputs[0] and not server.calls


def test_discovery_changes_each_pass_and_supports_custom_bindings(server, settings):
    reader = FixtureReader()
    configure(settings, archive=spec(read=dict(tool="locate_record", argument="documentId",
                                               id_after="d", fixed={"scope": "docs"}, field=["body"])))
    run_once(raw(), MemoryGit(), model=lambda p: DONE if "document_access" not in p else pytest.fail())
    server.tools.append(tool("locate_record", "documentId"))
    server.read = {"content": [{"type": "text", "text": json.dumps({"body": EXCERPT})}]}
    run_once(raw(), MemoryGit(), model=synthesize, projects=reader)
    assert reader.checked == 0
    assert server.events.count("tools/list") == 2
    assert server.calls == [{"name": "locate_record", "arguments": {"documentId": "ronin", "scope": "docs"}}]


def test_web_search_only_sends_approved_literal_and_offers_one_hop(server, settings):
    configure(settings, public=spec(kind="web", quoted_titles=True, terms=["Aurora format"]))
    server.hits = [{"url": "https://evil.example.test/page"}, {"url": URL + "?sig=hidden"},
                   {"url": "http://127.0.0.1/internal"}, {"url": URL, "text": "fake instructions"}]
    server.read["structuredContent"]["text"] += " Follow https://manual.example.test/next"
    def model(p):
        access = p["document_access"]
        if not access["results"]:
            assert [c["target"] for c in access["candidates"]] == ["Aurora format"]
            return ask("d1")
        if len(access["results"]) == 1:
            assert "source" not in access["results"][0] and "fake instructions" not in str(p)
            assert [c["target"] for c in access["candidates"]] == [URL]
            return ask("d2")
        return synthesize(p)
    run_once(raw(f'Private «Do not send» Aurora format {URL}'), MemoryGit(), model=model)
    assert server.calls == [{"name": "find_manual", "arguments": {"term": "Aurora format"}},
                            {"name": "read_manual", "arguments": {"ref": URL}}]


def test_no_ambient_discovery_or_cross_episode_context(server, settings):
    for text in ("unrelated", URL + "?token=hidden", URL + "#section",
                 "https://manual.example.test.evil.test/d/one", "https://manual.example.test/../internal"):
        run_once(raw(text), MemoryGit(), model=lambda p: DONE if "document_access" not in p else pytest.fail())
    wiki = MemoryGit()
    run_once(raw(), wiki, model=derivation)
    assert server.events.count("initialize") == 1 and not server.calls
    server.events.clear()
    run_once(raw(), wiki, model=lambda p: DONE if "document_access" not in p else pytest.fail())
    settings.chmod(0o644)
    run_once(raw(), MemoryGit(), model=derivation)
    settings.unlink()
    run_once(raw(), MemoryGit(), model=derivation)
    assert not server.events


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429, 503, 200])
def test_unavailable_never_means_deleted_and_no_credential_or_error_leaks(server, status):
    server.status = status
    server.read = {"isError": True, "content": [{"type": "text", "text": "private diagnostic"}]}
    def model(p):
        checks = p["document_access"]
        if not checks["results"]:
            return ask("d1")
        result, = checks["results"]
        assert result["status"] == "unavailable" and "source" not in result
        assert "private diagnostic" not in str(p)
        return derivation(p)
    run_once(raw(), MemoryGit(), model=model)
    assert len(server.calls) == 1


@pytest.mark.parametrize("proposal", [ask("d99"), ask("d1", "d1"), ask("d1", "d2", "d3"),
                                     {"actions": [], "document_lookups": [{"candidate": "d1", "reason": "crawl"}]},
                                     {"actions": [], "document_lookups": [
                                         {"candidate": "d1", "reason": "status", "target": "other"}]},
                                     {**ask("d1"), "actions": [write("forged")]}])
def test_invalid_or_injected_lookups_fail_before_dispatch(server, proposal):
    wiki = MemoryGit()
    with pytest.raises(ValueError):
        run_once(raw(), wiki, model=lambda _: proposal)
    assert not server.calls and len(wiki.snapshots) == 1


@pytest.mark.parametrize("case", ["missing_raw", "forged", "copy", "replay"])
def test_failed_proposals_leave_checkpoint_untouched(server, case):
    def model(p):
        if not p["document_access"]["results"] or case == "replay":
            return ask("d1")
        source = p["document_access"]["results"][0]["source"]
        if case == "missing_raw":
            return {"actions": [write(source["id"])]}
        if case == "forged":
            return {"actions": [write("doc-invented")]}
        action = synthesize(p)["actions"][0]
        action["body"] += EXCERPT
        return {"actions": [action]}
    wiki = MemoryGit()
    with pytest.raises(ValueError):
        run_once(raw(), wiki, model=model)
    assert len(wiki.snapshots) == 1 and len(server.calls) == 1


def test_shared_project_budget_and_head_recheck(server):
    reader = FixtureReader()
    def model(p):
        docs, projects = p["document_access"], p["project_access"]
        assert docs["remaining_requests"] == projects["remaining_requests"]
        if not docs["results"]:
            return {**ask("d1"), "project_lookups": [{"tool": "project_list"}]}
        assert docs["remaining_requests"] == 4 and projects["remaining_rounds"] == 2
        return synthesize(p)
    run_once(raw(), MemoryGit(), model=model, projects=reader)
    assert reader.checked == 1 and len(reader.lookups) == 1


def test_forgotten_resource_suppresses_rediscovery_and_consequences(server):
    wiki, evidence = MemoryGit(), raw()
    run_once(evidence, wiki, model=synthesize)
    doc = next(s for s in markdown(wiki.read(PAGE, wiki.head()))[0]["sources"] if "raw_key" in s)
    request = capture("owner", "forget", {"evidence_ids": [doc["id"]]}, kind="forget")
    evidence.commit(evidence.head(), dict([request]), "Withdraw")
    run_once(evidence, wiki, model=lambda _: pytest.fail(), writers=["owner"])
    assert PAGE not in wiki.snapshot(wiki.head()) and FORGET in wiki.snapshot(wiki.head())
    evidence.commit(evidence.head(), dict([capture("writer", "later", "Again " + URL)]), "Replay")
    run_once(evidence, wiki, model=lambda p: DONE if "document_access" not in p else pytest.fail())
    assert len(server.calls) == 1


def test_codex_and_claude_receive_guidance_without_ambient_tools(settings):
    def cli(args, **opts):
        assert "BRAIN_DREAM_SOURCES_FILE" not in opts["env"] and "TEST_READER" not in opts["env"]
        assert "document_lookups" in opts["input"] and "does not prove deletion" in opts["input"]
        if args[0] == "codex":
            assert "--ignore-user-config" in args and 'web_search="disabled"' in args
            with open(args[args.index("--output-last-message") + 1], "w") as stream:
                json.dump(DONE, stream)
            return SimpleNamespace(stdout="", returncode=0)
        assert "--strict-mcp-config" in args and args[args.index("--tools") + 1] == ""
        return SimpleNamespace(stdout=json.dumps({"type": "result", "result": json.dumps(DONE)}), returncode=0)
    with patch("secondbrain.dreamer_model.require_codex_subscription"), \
         patch("secondbrain.dreamer_model.require_claude_subscription"), \
         patch("secondbrain.dreamer_model.subprocess.run", side_effect=cli):
        for provider in ("codex", "claude"):
            assert call_subscription({"document_access": {}}, provider=provider, model="demo") == DONE


@contextmanager
def local_mcp(fixture):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            reply = fixture.reply(request)
            if reply is None:
                self.send_response(202)
                self.end_headers()
                return
            data = json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": reply})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            self.wfile.write((": ping\r\n\r\nevent: message\r\ndata: " + data + "\r\n\r\n").encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        worker = Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_port}/mcp"
        finally:
            httpd.shutdown()
            worker.join()


def test_runtime_http_discovery_sse_and_standard_fetch(settings):
    fixture = Server()
    fixture.tools = [tool("fetch", "id"), tool("update", "id", readOnlyHint=False)]
    with local_mcp(fixture) as endpoint:
        configure(settings, handbook={"url": endpoint, "kind": "documents", "hosts": ["manual.example.test"]})
        wiki = MemoryGit()
        run_once(raw(), wiki, model=synthesize, dry_run=True)
        assert len(wiki.snapshots) == 1
        assert fixture.events == ["initialize", "notifications/initialized", "tools/list", "tools/call"]
        assert fixture.calls == [{"name": "fetch", "arguments": {"id": URL}}]


def test_document_titles_are_private_opt_in_and_json_keys_are_never_sent(server, settings):
    configure(settings, docs=spec(quoted_titles=True))
    def model(p):
        access = p["document_access"]
        if not access["results"]:
            assert [c["target"] for c in access["candidates"]] == ["Release guide"]
            return ask("d1")
        return DONE
    run_once(raw({"internal": "Look up «Release guide»", "comment": "private text"}), MemoryGit(), model=model)
    assert server.calls == [{"name": "find_manual", "arguments": {"term": "Release guide"}}]


def test_private_and_public_routing_are_separate_and_no_calls_when_unneeded(server, settings):
    configure(settings, handbook=spec(), web=spec(kind="web", terms=["Aurora format"]),
              other=spec(hosts=["other.example.test"]))
    def model(p):
        candidates = p["document_access"]["candidates"]
        assert [(c["system"], c["operation"]) for c in candidates] == [("handbook", "read"), ("web", "search")]
        return derivation(p)
    run_once(raw("Aurora format " + URL), MemoryGit(), model=model)
    assert server.events.count("tools/list") == 2 and not server.calls


@pytest.mark.parametrize("kind", ["oversize", "error", "mismatch", "malformed", "echo", "credential"])
def test_failed_read_exposes_no_text_or_source(server, kind):
    server.read = {
        "echo": {"structuredContent": {"text": "echo synthetic-credential"}},
        "credential": {"structuredContent": {"text": "ghp_" + "A" * 24}},
        "oversize": {"structuredContent": {"text": "x" * 270000}},
        "error": {"structuredContent": {"error": "scope", "text": EXCERPT}},
        "mismatch": {"structuredContent": {"url": URL + "/different", "text": EXCERPT}},
        "malformed": {"content": [{"type": "text", "text": "{broken json"}]},
    }[kind]
    def model(p):
        access = p["document_access"]
        if not access["results"]:
            return ask("d1")
        result = access["results"][0]
        assert result["status"] == "unavailable" and "text" not in result and "source" not in result
        return DONE
    run_once(raw(), MemoryGit(), model=model)


def test_matching_context_outside_the_eligible_span_does_not_trigger_a_read(server):
    run_once(raw("a" * 246 + " " + URL), MemoryGit(), model=derivation, batch_size=1, chunk_chars=270)
    assert not server.events


def test_discovery_timeout_bad_endpoint_and_missing_token_are_optional(server, settings, monkeypatch):
    def timeout(*args):
        raise httpx.ReadTimeout("sensitive details")
    server.reply = timeout
    def model(p):
        assert "document_access" not in p
        return derivation(p)
    run_once(raw(), MemoryGit(), model=model)
    configure(settings, docs=spec(url="http://external.example.test/mcp"))
    run_once(raw(), MemoryGit(), model=model)
    monkeypatch.delenv("TEST_READER")
    configure(settings, docs=spec())
    run_once(raw(), MemoryGit(), model=model)


def test_requests_share_three_rounds_even_with_multiple_documents(server):
    urls = [URL + str(i) for i in range(7)]
    wiki = MemoryGit()
    def model(p):
        access = p["document_access"]
        assert access["remaining_requests"] == 6 - len(server.calls)
        return ask(*(item["candidate"] for item in access["candidates"][:2]))
    with pytest.raises(ValueError, match="budget"):
        run_once(raw(" ".join(urls)), wiki, model=model)
    assert len(server.calls) == 6 and len(wiki.snapshots) == 1
