"""Approved synthetic excerpts only."""
import pytest

from secondbrain.attribution import commitment_role, evidence_trace


def item(key, text, mine=True):
    return {"id": key, "at": "2025-01-03T12:00:00Z", "mine": mine, "text": text}


@pytest.mark.parametrize("message", ["OK!", "👍", "Thanks.", "Grazie", "Sì", "Va bene."])
def test_acknowledgement_alone_is_insufficient(message):
    assert commitment_role(item("a", message), personal=True, author_marked=False) is None


def test_authority_comes_from_decisive_message():
    other = item("a", "I'll book the court.", False)
    assert commitment_role(other, personal=True, author_marked=True) is None
    assert commitment_role(other, personal=False, author_marked=False) is None
    assert commitment_role(other, personal=False, author_marked=True) == "other"
    assert commitment_role({**other, "mine": True}, personal=True, author_marked=False) == "owner"


def test_trace_binds_content_version_roles_and_order_without_plaintext():
    reply = item("local-reply", "I'll book the court.")
    a = item("local-request", "Can you book?", False)
    b = item("local-time", "By Tuesday?", False)
    trace = evidence_trace(reply, [a, b])
    assert trace == evidence_trace(reply, [b, a])
    for change in ({"id": "revision"}, {"mine": True}, {"at": "2025-01-04T12:00:00Z"}, {"text": "Where?"}):
        assert trace != evidence_trace(reply, [a, {**b, **change}])
    assert trace != evidence_trace(a, [reply, b])
    for row in (reply, a, b):
        assert not any(row[k] in trace for k in ("id", "at", "text"))
    assert trace.count(":other:") == 2 and ":owner:" in trace
    with pytest.raises(ValueError):
        evidence_trace(reply, [reply])
