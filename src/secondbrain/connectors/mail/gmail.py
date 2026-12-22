"""Read permitted messages from Gmail API responses or authorized tool results."""
from datetime import datetime, timezone
from email.utils import parseaddr
import re

from memini_collector_mail import GMAIL, message_text
from ..core.contracts import Page, Record, require
from ..providers.google_pages import get, page_data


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


def mail_window(q):
    return f"after:{int(q.start.timestamp()) - 1} before:{int(q.end.timestamp()) + 1} -in:spam -in:trash -in:drafts"


def read_api(q, session, page):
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


def read_mcp(q, invoke, page):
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
