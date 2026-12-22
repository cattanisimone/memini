from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import base64
import json
from types import SimpleNamespace

import pytest

from secondbrain.extractors import source_github as gh
from secondbrain.extractors.source_google import google_api, google_mcp
from secondbrain.extractors.sources import source_collector
from test_source_runtime import NOW, START, collect, spec


def test_gh_reads_only_structured_queries_and_replays_changes(tmp_path, monkeypatch):
    job = spec(tmp_path, "github-gh", query="is:open", fields=["Stage"])
    calls = []
    node = {"updatedAt": NOW.isoformat(), "content": {"__typename": "Issue", "id": "I01",
            "number": 12, "title": "Ice buoy", "updatedAt": START.isoformat(),
            "url": "https://github.com/example-org/orbit/issues/12", "state": "OPEN"}, "f0": {"name": "Design"}}

    def run(argv, **kwargs):
        assert argv[:2] == ["gh", "api"] and not kwargs.get("shell")
        query = json.loads(kwargs["input"])
        assert "mutation" not in query["query"] and "is:open" not in query["query"]
        calls.append(query)
        if "projectV2" not in query["query"]:
            return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {"viewer": {"login": "example-reader"}}}))
        more = query["variables"]["after"] is None
        page = {"nodes": [node] if more else [], "pageInfo": {"hasNextPage": more,
                "endCursor": "next" if more else None}}
        project = {"items": page, "field0": {"name": "Stage"}}
        return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {"organization": {"projectV2": project}}}))

    monkeypatch.setattr(gh.subprocess, "run", run)
    read = source_collector(job)
    first, state = read(START, NOW, {})
    assert len(first) == 1 and "Stage: Design" in first[0].fact and first[0].reference.endswith("/12")
    assert calls[-1]["variables"]["after"] == "next" and calls[-1]["variables"]["q"] == "is:open"
    assert not read(START, NOW, state)[0]
    node["f0"]["name"] = "Build"
    changed, _ = read(START, NOW, state)
    assert changed[0].key == first[0].key and "Build" in changed[0].fact
    job.options["access"]["binding"] = "not-approved"
    before = len(calls)
    with pytest.raises(ValueError):
        source_collector(job)(START, NOW, {})
    assert len(calls) == before + 1


@pytest.mark.parametrize("data", [{"errors": [{}]}, {"data": {}}, {"data": None}, "unexpected"])
def test_gh_invalid_response_is_not_empty_success(tmp_path, monkeypatch, data):
    monkeypatch.setattr(gh.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps(data)))
    with pytest.raises(ValueError):
        source_collector(spec(tmp_path, "github-gh"))(START, NOW, {})


class Session:
    def __init__(self, respond):
        self.respond = respond

    def get(self, url, *, params, timeout, allow_redirects):
        assert not allow_redirects and timeout > 0
        data = self.respond(url, params)
        return SimpleNamespace(status_code=200, json=lambda: data)


def test_same_event_via_api_mcp_and_two_calendars(tmp_path):
    scope = {"calendars": ["primary", "lab"]}
    job = spec(tmp_path, "google-calendar-api", scope=scope)
    event = {"id": "repeated", "summary": "Prototype", "updated": START.isoformat(), "status": "confirmed",
             "start": {"dateTime": NOW.isoformat()}, "end": {"dateTime": (NOW + timedelta(hours=1)).isoformat()},
             "recurringEventId": "series", "originalStartTime": {"dateTime": NOW.isoformat()},
             "description": "Never forward this passcode", "conferenceData": {"entryPoints": ["hidden"]}}
    reads = []

    def respond(url, args):
        reads.append(url)
        assert args["singleEvents"] == "true" and "timeMin" in args
        return {"items": [deepcopy(event)]}
    api = google_api("calendar", scope["calendars"], lambda: nullcontext(Session(respond)))
    results, state = collect(job, api)
    assert len(set(reads)) == 2 and len({r.key for r in results}) == 2
    assert all("Prototype" in r.fact and "passcode" not in r.fact and "hidden" not in r.fact for r in results)
    job = spec(tmp_path, "google-calendar-mcp", scope=scope)

    def invoke(tool, args):
        assert tool == "list_events" and args["calendarId"] in scope["calendars"]
        return {"events": [deepcopy(event)]}

    mcp = google_mcp("calendar", scope["calendars"], invoke, agent_profile="reader", provider="example")
    assert collect(job, mcp, old=state)[0] == []
    event["status"] = "cancelled"
    delta, _ = collect(job, mcp, old=state)
    assert len(delta) == 2 and all("cancelled" in r.fact for r in delta)
    with pytest.raises(ValueError):
        collect(job, replace(mcp, containers=frozenset({"primary"})))


def test_gmail_api_and_mcp_ids_attachments_scope_and_partial_threads(tmp_path):
    job = spec(tmp_path, "gmail-api")
    mid = "m123"
    common = {"id": mid, "threadId": "th", "labelIds": ["INBOX"], "internalDate": str(int(START.timestamp()*1000))}
    def respond(url, params):
        if url.endswith("/messages"):
            assert params["labelIds"] == ["INBOX"] and "-in:drafts" in params["q"]
            return {"messages": [{"id": mid}]}
        assert url.endswith("/messages/m123")
        body = {"mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(b"Review today").decode()}}
        return {**common, "payload": {"headers": [{"name": "Subject", "value": "Orbit"}],
                                      "parts": [body, {**body, "filename": "private.txt"}]}}
    api = google_api("mail", ["INBOX"], lambda: nullcontext(Session(respond)))
    records, state = collect(job, api)
    assert [r.fact for r in records] == ["Orbit\nReview today"]
    job = spec(tmp_path, "gmail-mcp")
    message = {**common, "subject": "Orbit", "plaintextBody": "Review today"}

    def invoke(tool, args):
        if tool == "search_threads":
            assert "label:INBOX" in args["query"]
            return {"threads": [{"id": "th"}]}
        assert tool == "get_thread" and args["threadId"] == "th"
        return {"id": "th", "messages": [message]}
    reader = google_mcp("mail", ["INBOX"], invoke, agent_profile="reader", provider="test")
    assert collect(job, reader, old=state)[0] == []
    message["labelIds"] = ["DRAFT", "INBOX"]
    assert not collect(job, reader)[0]
    message["labelIds"] = ["INBOX"]
    del message["plaintextBody"]
    message["snippet"] = "Review"
    assert "partial" in collect(job, reader)[0][0].kind
    with pytest.raises(ValueError):
        google_mcp("mail", ["INBOX OR elsewhere"], invoke, agent_profile="reader", provider="test")
