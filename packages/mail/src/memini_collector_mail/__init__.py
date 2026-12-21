"""Gmail reader with an explicit account, selection policy and optional Calendar."""
import base64
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import re
from urllib.parse import quote, urljoin

from secondbrain.extractors.framework import Evidence, digest, instant, instance_id

# The relative API route uses Google's "me" alias, never a local account name.
GMAIL = urljoin("https://gmail.googleapis.com/gmail/v1/", "users/me/messages")
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def exported_note(data):
    """Import only an explicitly selected message's plain body, without headers or attachments."""
    from email import policy
    from email.parser import BytesParser
    from email.errors import MessageError

    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
        body = message.get_body(preferencelist=("plain",))
        if body is None or body.get_filename() is not None or body.is_attachment():
            raise ValueError("A plain message body is required")
        return body.get_content(errors="strict").strip()
    except (LookupError, MessageError):
        raise ValueError("Invalid exported message") from None


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def message_text(part):
    """Select one alternative and ignore attachments, markup and scripts."""
    body = part.get("body", {})
    if part.get("filename") or body.get("attachmentId"):
        return ""
    kind = part.get("mimeType")
    children = part.get("parts")
    if children:
        if kind == "multipart/alternative":
            ordered = sorted(children, key=lambda p: p.get("mimeType") != "text/plain")
            return next(filter(None, map(message_text, ordered)), "")
        return "\n".join(filter(None, map(message_text, children)))
    if kind not in {"text/plain", "text/html"} or not body.get("data"):
        return ""
    data = body["data"]
    text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(errors="replace")
    if kind == "text/plain":
        return text
    parser = _VisibleText()
    parser.feed(text)
    parser.close()
    return " ".join(parser.parts)


def _pages(session, url, key, **params):
    seen = set()
    while True:
        response = session.get(url, params=dict(params), timeout=40)
        response.raise_for_status()
        page = response.json()
        yield from page.get(key, [])
        token = page.get("nextPageToken")
        if not token:
            return
        if token in seen:
            raise ValueError("Repeated page token")
        seen.add(token)
        params["pageToken"] = token


def mail_records(session, start, end, select, *, mailbox=0):
    """Only the account's selector decides which facts to publish."""
    query = f"after:{int(start.timestamp())-1} before:{int(end.timestamp())+1} -in:spam -in:trash -in:drafts"
    for entry in _pages(session, GMAIL, "messages", q=query, maxResults=100):
        mid = entry["id"]
        response = session.get(GMAIL + "/" + quote(mid, safe=""), params={"format": "full"}, timeout=40)
        if response.status_code == 404:
            continue
        response.raise_for_status()
        message = response.json()
        when = datetime.fromtimestamp(int(message["internalDate"]) / 1000, timezone.utc)
        if not start <= when < end:
            continue
        payload = message.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        subject = headers.get("subject", "")
        if re.search(r"\b(?:otp|one.time (?:code|password)|verification code|codice di verifica)\b", subject, re.I):
            continue
        selected = select({"subject": subject[:300], "text": message_text(payload)[:9000], "date": when.isoformat()})
        if selected is not None:
            if not isinstance(selected, tuple) or len(selected) != 2:
                raise ValueError("Expected a kind and a fact, or None")
            link = f"https://mail.google.com/mail/u/{mailbox}/#all/" + message["threadId"]
            yield Evidence("gmail:" + mid, mid, when, link, *selected)


def calendar_records(session, start, end, *, bootstrap=False, days=30):
    """Deterministic primary calendar events. No calls to the message selector."""
    feeds = [_pages(session, CALENDAR, "items", updatedMin=(start-timedelta(seconds=1)).isoformat(),
                    showDeleted="true", maxResults=250)]
    if bootstrap:
        feeds.append(_pages(session, CALENDAR, "items", timeMin=start.isoformat(),
                            timeMax=(end+timedelta(days=days)).isoformat(), singleEvents="true", maxResults=250))
    seen = set()
    for i, feed in enumerate(feeds):
        for event in feed:
            key, version = event["id"], event.get("etag") or digest(event)
            when = instant(event["updated"]) if event.get("updated") else start
            if (key, version) in seen or when >= end or (not i and when < start):
                continue
            seen.add((key, version))
            if event.get("eventType", "default") not in {"default", "outOfOffice", "fromGmail"}:
                continue
            timing = event.get("start") or event.get("originalStartTime") or {}
            finish = event.get("end", {})
            title = event.get("summary", "Calendar event")[:300]
            status = event.get("status", "confirmed")
            text = f"{status.capitalize()} · {title} · {timing.get('dateTime') or timing.get('date', '')}"
            until = finish.get("dateTime") or finish.get("date")
            if until:
                text += " → " + until
            yield Evidence("calendar:" + key, version, when, event.get("htmlLink") or "calendar:primary:" + key,
                           "appointment", text)


def account(open_session, select, *, calendar_days=None, mailbox=0):
    """Bind one trusted read-only session factory and selection callback."""
    if calendar_days is not None and (type(calendar_days) is not int or not 1 <= calendar_days <= 90):
        raise ValueError("Expected 1..90 calendar bootstrap days")
    if type(mailbox) is not int or mailbox < 0 or not callable(open_session) or not callable(select):
        raise ValueError("Invalid account binding")

    def collect(start, end, old):
        with open_session() as session:
            rows = list(mail_records(session, start, end, select, mailbox=mailbox))
            if calendar_days is not None:
                rows.extend(calendar_records(session, start, end, bootstrap=not old, days=calendar_days))
        return rows, {}

    return collect


def register(accounts):
    """Return a runner adapter with a fixed mapping from instance ID to account."""
    bound = {instance_id(key): reader for key, reader in accounts.items()}

    def read(spec, start, end, old):
        if spec.id not in bound or spec.options or spec.processing != {"mode": "deterministic"}:
            raise ValueError("Unexpected account or second processing stage")
        return bound[spec.id](start, end, old)

    return "api-polling", read
