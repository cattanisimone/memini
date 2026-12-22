"""Scoped Google sessions or authorized tool calls, shared event and message identities."""
from datetime import datetime, timezone
from email.utils import parseaddr
import re
from urllib.parse import quote

from memini_collector_mail import GMAIL, message_text
from .framework import instant
from .sources import Binding, Page, Record, require


def event_record(item, request):
    def time(part):
        value = item.get(part) or {}
        return value.get("dateTime") or value.get("date") or ""

    status = item.get("status", "confirmed")
    start, end = time("start"), time("end")
    require(status == "cancelled" or (start and end))
    event = item["id"]
    when = instant(item["updated"]) if item.get("updated") else request.start
    # Keep wall times and all-day dates as supplied. Occurrence IDs survive reschedules.
    title = item.get("summary") or "(untitled)"
    text = f"{status} · {title} · {start} → {end}"
    ref = item.get("htmlLink") or f"calendar:{request.container}:{event}"
    return Record(event, when, ref, text)


def message_record(message, request, thread, *, api):
    when = datetime.fromtimestamp(int(message["internalDate"]) / 1000, timezone.utc)
    labels = set(message["labelIds"])
    if (request.container not in labels or labels & {"SPAM", "TRASH", "DRAFT"}
            or not request.start <= when < request.end):
        return None
    if api:
        part = message["payload"]
        subject = next((h["value"] for h in part.get("headers", []) if h["name"].lower() == "subject"), "")
        sender = next((h["value"] for h in part.get("headers", []) if h["name"].lower() == "from"), "")
        text = message_text(part)
    else:
        subject = message.get("subject", "")
        sender = message.get("sender", "")
        text = message.get("plaintextBody")
    if re.search(r"\b(otp|one.time (code|password)|verification code|codice di verifica)\b", subject, re.I):
        return None
    partial = not text
    body = text or message.get("snippet", "")
    require(body or subject)
    return Record(message["id"], when, "gmail:" + thread + ":" + message["id"],
                  (subject + "\n" + body).strip(), thread=thread, truncated=partial, sender=parseaddr(sender)[1])


def page_data(data, key):
    require(isinstance(data, dict) and not data.get("error") and not data.get("truncated"))
    # Gmail can omit messages in an explicitly empty result.
    if key == "messages" and data.get("resultSizeEstimate") == 0:
        data.setdefault(key, [])
    require(isinstance(data.get(key), list) and len(data[key]) <= 250)
    return data[key], data.get("nextPageToken")


def get(session, url, **params):
    response = session.get(url, params=params, timeout=40, allow_redirects=False)
    require(response.status_code == 200)
    return response.json()


def mail_window(q):
    return f"after:{int(q.start.timestamp()) - 1} before:{int(q.end.timestamp()) + 1} -in:spam -in:trash -in:drafts"


def google_api(source, containers, open_session):
    """Use only the supplied read-only Google session. Never request additional scopes."""
    require(source in ("calendar", "mail"))

    def read(q):
        page = {"pageToken": q.cursor} if q.cursor else {}
        with open_session() as session:
            if source == "calendar":
                url = "https://www.googleapis.com/calendar/v3/calendars/" + quote(q.container, safe="") + "/events"
                data = get(session, url, timeMin=q.start.isoformat(), timeMax=q.end.isoformat(),
                           singleEvents="true", showDeleted="true", maxResults=100, **page)
                events, cursor = page_data(data, "items")
                return Page([event_record(item, q) for item in events], cursor)
            data = get(session, GMAIL, q=mail_window(q), labelIds=[q.container], maxResults=25, **page)
            messages, cursor = page_data(data, "messages")
            require(len(messages) <= 25)
            rows = []
            for entry in messages:
                require(re.fullmatch(r"[a-zA-Z0-9_-]+", entry["id"]))
                message = get(session, GMAIL + "/" + entry["id"], format="full")
                require(message["id"] == entry["id"])
                row = message_record(message, q, message["threadId"], api=True)
                if row:
                    rows.append(row)
            return Page(rows, cursor)

    name = "google-calendar-api" if source == "calendar" else "gmail-api"
    return Binding(name, frozenset(containers), read, full=True)


def google_mcp(source, containers, invoke, *, agent_profile, provider, full=False):
    """The host must verify calls and return tool results, never assistant prose.

    Gmail reads whole threads. Only bind it where that read boundary is permitted.
    """
    require(source in ("calendar", "mail"))
    containers = frozenset(containers)
    if source == "mail":
        require(all(re.fullmatch(r"[A-Za-z0-9_-]+", label) for label in containers))

    def read(q):
        page = {"pageToken": q.cursor} if q.cursor else {}
        if source == "calendar":
            data = invoke("list_events", {"calendarId": q.container, "startTime": q.start.isoformat(),
                                         "endTime": q.end.isoformat(), "orderBy": "startTime",
                                         "pageSize": 10, **page})
            events, cursor = page_data(data, "events")
            return Page([event_record(item, q) for item in events], cursor)
        data = invoke("search_threads", {"query": mail_window(q) + " label:" + q.container,
                                        "view": "THREAD_VIEW_MINIMAL", "pageSize": 10, **page})
        threads, cursor = page_data(data, "threads")
        require(len(threads) <= 10)
        rows = []
        for thread in threads:
            tid = thread["id"]
            require(re.fullmatch(r"[A-Za-z0-9_-]+", tid))
            result = invoke("get_thread", {"threadId": tid, "messageFormat": "PLAIN_TEXT"})
            require(result.get("id", tid) == tid)
            messages, remaining = page_data(result, "messages")
            require(remaining is None and messages and len(messages) == result.get("messageCount", len(messages)))
            for message in messages:
                require(message.get("threadId", tid) == tid)
                row = message_record(message, q, tid, api=False)
                if row:
                    rows.append(row)
        return Page(rows, cursor)

    name = "google-calendar-mcp" if source == "calendar" else "gmail-mcp"
    return Binding(name, containers, read, agent_profile, provider, full=full)
