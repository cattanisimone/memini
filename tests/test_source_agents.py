from dataclasses import replace
from datetime import timedelta

import pytest

from secondbrain.extractors.source_agents import (Agent, AgendaEvent, NoteRef, conversations, meetings, slack_search,
                                                 work_iq)
from test_source_runtime import NOW, START, collect, spec

AGENT = Agent("reader", "example")


def test_slack_only_searches_granted_conversations_and_links_threads(tmp_path):
    job = spec(tmp_path, quiet_minutes=20, rules=[{"channel": "C_ORBIT", "select": "mentions_or_followed_threads"}])
    rows = [{"channel_id": "C_ORBIT", "ts": str(START.timestamp()), "text": "Status?",
             "permalink": "https://example.test/t/1", "thread_ts": "parent"}]
    def search(channel, start, end):
        assert channel == "C_ORBIT" and end == NOW - timedelta(minutes=20)
        return rows
    binding = slack_search(AGENT, ["C_ORBIT"], search, followed={"parent"})
    items, _ = collect(job, binding)
    assert items[0].reference == rows[0]["permalink"] and "partial" in items[0].kind
    rows[0]["channel_id"] = "denied"
    with pytest.raises(ValueError):
        collect(job, binding)


def test_scoped_meeting_sections_optional_ambiguous_agenda_and_late_summary(tmp_path):
    job = spec(tmp_path, "notion-notes")
    ref = NoteRef("id", "lab-notes", START, "https://example.test/n", "Orbit", START)
    event = AgendaEvent("Orbit", START, START + timedelta(minutes=30), "calendar:match")
    notes = {"notes": "Review"}
    requests = []
    def fetch(ref, sections):
        requests.append(sections)
        return notes
    def listing(q):
        return [ref], None
    def binding(agenda=None):
        return meetings("notion-notes", AGENT, ["lab-notes"], listing, fetch, agenda=agenda)
    first, state = collect(job, binding())
    assert requests == [("notes", "summary")] and "calendar:" not in first[0].fact
    notes["summary"] = "Later"
    second, state = collect(job, binding(), old=state)
    assert "Later" in second[0].fact and "Review" not in second[0].fact
    assert "calendar:match" in collect(job, binding(lambda r: [event]))[0][0].fact
    ambiguous = collect(job, binding(lambda r: [event, replace(event, reference="calendar:other")]))
    assert "calendar:" not in ambiguous[0][0].fact
    ref = replace(ref, container="other")
    requests.clear()
    with pytest.raises(ValueError):
        collect(job, binding())
    assert requests == []


def test_work_iq_scopes_paths_and_keeps_distinct_accounts(tmp_path):
    paths = []
    def fetch(path, q):
        paths.append(path)
        return ([{"id": "event1", "subject": "Rescheduled", "lastModifiedDateTime": START.isoformat(),
                  "webLink": "example:one", "start": {"dateTime": "2026-03-10T10:00:00", "timeZone": "UTC"},
                  "end": {"dateTime": "2026-03-10T11:00:00", "timeZone": "UTC"}}], None)
    job = spec(tmp_path, "outlook-calendar")
    reader = work_iq("calendar", AGENT, ["primary"], fetch)
    result, state = collect(job, reader)
    assert paths == ["/me/events"] and "Rescheduled" in result[0].fact
    assert collect(job, reader, old=state)[0] == []
    job = spec(tmp_path, "teams-chat", scope={"channels": ["chat:1"]})
    def chat(path, q):
        assert path == "/me/chats/chat%3A1/messages"
        return [{"id": "item", "chatId": "chat:1", "createdDateTime": START.isoformat(),
                 "body": {"contentType": "text", "content": "Ready"}, "webUrl": "example:one"}], None
    assert collect(job, work_iq("chat", AGENT, ["chat:1"], chat))[0][0].fact == "Ready"
    with pytest.raises(ValueError):
        work_iq("chat", AGENT, ["../messages"], chat)


def test_ai_export_is_read_only_recoverable_and_never_promoted(tmp_path):
    job = spec(tmp_path, "chatgpt-browser")
    item = {"id": "1", "project": "research", "at": START.isoformat(),
            "role": "summary", "text": "Proposal", "reference": "conversation:abc"}
    data = {"coverage": "partial_unverified", "complete": True, "items": [item]}
    reader = conversations(AGENT, ["research"], lambda q: data)
    result, _ = collect(job, reader)
    assert "summary" in result[0].kind and "partial" in result[0].kind
    data["complete"] = False
    with pytest.raises(ValueError):
        collect(job, reader)
    data["complete"] = True
    item["project"] = "private"
    with pytest.raises(ValueError):
        collect(job, reader)
