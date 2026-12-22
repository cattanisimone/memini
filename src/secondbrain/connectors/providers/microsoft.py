"""Work IQ resource mapping and projections for Outlook mail, calendars and Teams chats."""
import re
from urllib.parse import quote

from ...extractors.framework import instant
from ..core.contracts import Page, Record, require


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
