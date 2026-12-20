"""Offline test of an explicitly registered reader with two separate accounts."""
import base64
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from secondbrain.extractors import framework, runner
from secondbrain.extractors.adapters import collector
from secondbrain.extractors.instances import load_instances

END = datetime(2026, 3, 10, 12, tzinfo=timezone.utc)
START = END - timedelta(days=1)


def text(value):
    return {"mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(value.encode()).decode()}}


class Session:
    def __init__(self, account):
        self.account = account
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, dict(params)))
        if url.endswith("/messages"):
            data = ({"messages": [{"id": "expired"}, {"id": "removed"}, {"id": "otp"}]}
                    if params.get("pageToken") else {"messages": [{"id": "a/b"}], "nextPageToken": "more"})
        elif url.endswith("/events"):
            data = {"items": [{"id": "meeting", "summary": "Tide survey", "etag": "evt",
                               "updated": START.isoformat(), "start": {"date": "2026-03-15"}}]}
        else:
            when = END if url.endswith("expired") else START
            subject = "Verification code" if url.endswith("otp") else "Station report"
            data = {"internalDate": int(when.timestamp()*1000), "threadId": "thread",
                    "payload": {"headers": [{"name": "Subject", "value": subject},
                                            {"name": "To", "value": "hidden@example.invalid"}],
                                "mimeType": "multipart/alternative",
                                "parts": [{**text("attachment"), "filename": "file"},
                                          {**text("HTML"), "mimeType": "text/html"}, text(self.account)]}}
        reply = Mock(status_code=404 if url.endswith("removed") else 200)
        reply.json.return_value = data
        return reply


def config(tmp_path):
    p = tmp_path / "readers.yml"
    p.write_text("""version: 1
extractors:
  - {id: polar, type: api-polling, adapter: mail, enabled: true}
  - {id: coast, type: api-polling, adapter: mail, enabled: true}
  - {id: closed, type: api-polling, adapter: mail}
""")
    return p


def test_registration_is_explicit_and_never_opens_on_validate_or_disabled_run(tmp_path):
    from memini_collector_mail import account, register
    opened = Mock()
    adapters = {"mail": register({"closed": account(opened, Mock())})}
    args = ["--config", str(config(tmp_path))]
    assert runner.main(args + ["validate"]) != 0
    assert runner.main(args + ["validate"], adapters=adapters) == 0
    for cmd in (["run", "closed"], ["preview", "closed"]):
        with pytest.raises(SystemExit):
            runner.main(args + cmd, adapters=adapters)
    assert not opened.called


def test_calendar_is_opt_in_and_mail_identity_is_per_account(tmp_path):
    from memini_collector_mail import account, register
    sessions = {name: Session(name) for name in ("polar", "coast")}
    selected = Mock(side_effect=lambda item: ("decision", item["text"]))
    family, read = register({name: account(lambda s=s: nullcontext(s), selected, calendar_days=30 if name == "polar" else None,
                                            mailbox=0 if name == "polar" else 1)
                             for name, s in sessions.items()})
    specs = load_instances(config(tmp_path), adapters={"mail": family})
    docs = {}
    for key in sessions:
        records, state = collector(specs[key], adapters={"mail": read})(START, END, {})
        assert state == {} and records[0].key == "gmail:a/b" and records[0].at == START
        assert records[0].fact == key and any(u.endswith("a%2Fb") for u, _ in sessions[key].calls)
        docs.update(framework.prepare(key, records))
        if key == "polar":
            assert len(records) == 2 and records[1].key == "calendar:meeting"
            assert records[1].fact == "Confirmed · Tide survey · 2026-03-15"
        else:
            assert len(records) == 1 and "/u/1/" in records[0].reference
            assert not any(url.endswith("/events") for url, _ in sessions[key].calls)
    assert len(docs) == 3 and selected.call_count == 2
    assert all(set(c.args[0]) == {"date", "text", "subject"} for c in selected.call_args_list)
    with pytest.raises(ValueError):
        read(specs["closed"], START, END, {})


def test_partial_failure_cannot_advance_a_checkpoint():
    from memini_collector_mail import account
    session = Session("polar")
    original = session.get

    def broken(url, **kwargs):
        if url.endswith("/events"):
            raise OSError("calendar temporarily unavailable")
        return original(url, **kwargs)

    session.get = broken
    reader = account(lambda: nullcontext(session), lambda item: ("report", "Ice shelf stable"), calendar_days=30)
    store = Mock()
    store.files.return_value = {}
    with pytest.raises(OSError):
        framework.collect_and_publish(store, "polar", reader, END)
    assert not store.commit.called


def test_selector_can_skip_and_calendar_uses_the_previous_checkpoint():
    from memini_collector_mail import account
    session = Session("polar")
    read = account(lambda: nullcontext(session), lambda _: None, calendar_days=30)
    records, _ = read(START, END, {"through": START.isoformat()})
    assert [r.kind for r in records] == ["appointment"]
    assert sum(u.endswith("/events") for u, _ in session.calls) == 1
    for value in (0, True, 91):
        with pytest.raises(ValueError):
            account(Mock(), Mock(), calendar_days=value)
