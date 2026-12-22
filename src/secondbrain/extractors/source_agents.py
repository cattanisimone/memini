"""Source-specific projections for trusted, instance-owned readers.

The host binds a single read operation per callback. The callbacks must reject
incomplete pagination and unexpected tools, arguments, payloads and recipients.
They get no writer. No CLI, browser, client or credential is selected here.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from urllib.parse import quote

from .framework import instant
from .sources import Binding, Page, Record, require


class VerifiedTools:
    """Pin one trusted client's read operations and input schemas.

    discover returns that client's name → inputSchema inventory. The client
    enforces the same restrictions before execution and returns ONE tool receipt.
    A receipt alone cannot prevent an unauthorized request.
    """
    def __init__(self, expected, discover, permit, invoke):
        self.expected = deepcopy(expected)
        self.discover, self.permit, self.invoke = discover, permit, invoke

    def __call__(self, name, args):
        require(name in self.expected and self.expected[name]
                and self.discover().get(name) == self.expected[name])
        require(self.permit(name, deepcopy(args)) is True)
        actual, sent, payload = self.invoke(name, deepcopy(args))
        require(actual == name and sent == args and isinstance(payload, dict)
                and not payload.get("isError") and not payload.get("error"))
        return payload


@dataclass(frozen=True)
class Agent:
    profile: str
    provider: str

    def bind(self, name, containers, read, **grants):
        require(bool(self.profile) and bool(self.provider))
        return Binding(name, frozenset(containers), read, self.profile, self.provider, **grants)


def slack_search(agent, channels, search, *, followed=(), user_id=None):
    """search(channel_id, start, end) returns all parsed hits in the bounded window."""
    followed = frozenset(followed)

    def read(q):
        hits = search(q.container, q.start, q.end)
        require(isinstance(hits, list))
        records = []
        for hit in hits:
            require(hit["channel_id"] == q.container)
            stamp = hit["ts"]
            at = datetime.fromtimestamp(float(stamp), timezone.utc)
            if not q.start <= at < q.end:
                continue
            thread = hit.get("thread_ts") or ""
            text = hit["text"]
            mentioned = bool(user_id and (f"<@{user_id}>" in text or hit.get("user_id") == user_id))
            records.append(Record(stamp, at, hit["permalink"], text, mentioned=mentioned,
                                  followed=bool(thread and thread in followed), thread=thread,
                                  visibility=hit.get("visibility", "channel")))
        return Page(records, None)

    return agent.bind("slack-search", channels, read)


@dataclass(frozen=True)
class NoteRef:
    id: str
    container: str
    edited: datetime
    reference: str
    title: str = ""
    start: datetime | None = None


@dataclass(frozen=True)
class AgendaEvent:
    title: str
    start: datetime
    end: datetime
    reference: str


def match_event(ref, candidates):
    # Only link one unambiguous timed event. Invitees are not evidence of attendance.
    active = [event for event in candidates if event.start <= ref.start < event.end]
    match = [event for event in active if ref.title and event.title.casefold() == ref.title.casefold()]
    choices = match or active
    return choices[0].reference if len(choices) == 1 else None


def meetings(profile, agent, containers, list_notes, read_note, *, agenda=None,
             sections=frozenset({"notes", "summary"}), full=False):
    """List authorized metadata first. Fetch only requested sections, never all by default."""
    require(profile in ("notion-notes", "granola-notes"))

    def read(q):
        refs, cursor = list_notes(q)
        require(isinstance(refs, list) and len(refs) <= 100)
        require(all(isinstance(ref, NoteRef) and ref.container == q.container for ref in refs))
        records = []
        for ref in refs:
            if not q.start <= ref.edited < q.end:
                continue
            parts = read_note(ref, q.sections)
            require(isinstance(parts, dict) and parts.keys() <= set(q.sections))
            related = ""
            if agenda and ref.start and any(parts.values()):
                related = match_event(ref, agenda(ref)) or ""
            records.append(Record(ref.id, ref.edited, ref.reference, "", sections=parts, event=related))
        return Page(records, cursor)

    return agent.bind(profile, containers, read, sections=frozenset(sections), full=full)


def conversations(agent, projects, export):
    """Consume one verified read-only response. A finished export can have partial coverage."""
    def read(q):
        batch = export(q)
        require(batch.get("coverage") == "partial_unverified" and batch.get("complete") is True
                and isinstance(batch.get("items"), list))
        rows = []
        for item in batch["items"]:
            require(item["project"] == q.container)
            rows.append(Record(item["id"], instant(item["at"]), item["reference"],
                               item["text"], origin=item["role"]))
        return Page(rows, batch.get("next"))

    return agent.bind("chatgpt-browser", projects, read)


def _body(item):
    body = item["body"]
    # A host can convert HTML to visible plain text before handing it to this binding.
    require(body["contentType"].lower() == "text")
    return body["content"]


def _work_item(q, item):
    if q.source == "calendar":
        def time(key):
            when = item.get(key, {})
            return f"{when.get('dateTime', '')} {when.get('timeZone', '')}".strip()
        status = "cancelled" if item.get("isCancelled") else "confirmed"
        require(status == "cancelled" or (time("start") and time("end")))
        text = f"{status} · {item.get('subject') or '(untitled)'} · {time('start')} → {time('end')}"
        return Record(item["id"], instant(item["lastModifiedDateTime"]), item["webLink"], text)
    if q.source == "mail":
        require(item["parentFolderId"] == q.container)
        if item["isDraft"] or not q.start <= instant(item["receivedDateTime"]) < q.end:
            return None
        text = (item.get("subject", "") + "\n" + _body(item)).strip()
        return Record(item["id"], instant(item["receivedDateTime"]), item["webLink"], text,
                      thread=item.get("conversationId", ""),
                      sender=((item.get("from") or {}).get("emailAddress") or {}).get("address", ""))
    require(item["chatId"] == q.container)
    return Record(item["id"], instant(item.get("lastModifiedDateTime") or item["createdDateTime"]),
                  item["webUrl"], _body(item), thread=item.get("replyToId") or "",
                  visibility=item.get("visibility", "channel"), mentioned=item.get("mentioned", False),
                  followed=item.get("followed", False))


def work_iq(source, agent, containers, fetch, *, full=False):
    """The host maps the exact path and window to its authorized fetch schema."""
    names = {"calendar": "outlook-calendar", "mail": "outlook-mail", "chat": "teams-chat"}
    containers = frozenset(containers)
    require(source in names and all(re.fullmatch(r"[a-zA-Z0-9_:@=+-]+", key) for key in containers))

    def read(q):
        key = quote(q.container, safe="")
        paths = {"mail": f"/me/mailFolders/{key}/messages", "chat": f"/me/chats/{key}/messages",
                 "calendar": "/me/events" if key == "primary" else f"/me/calendars/{key}/events"}
        items, cursor = fetch(paths[source], q)
        require(isinstance(items, list))
        return Page([row for item in items if (row := _work_item(q, item)) is not None], cursor)

    return agent.bind(names[source], containers, read, full=full)
