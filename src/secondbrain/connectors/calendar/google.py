"""Use the same event identities for Google Calendar API and tool responses."""
from urllib.parse import quote

from ...extractors.framework import instant
from ..core.contracts import Page, Record, require
from ..providers.google_pages import get, page_data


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


def read_api(q, session, page):
    url = "https://www.googleapis.com/calendar/v3/calendars/" + quote(q.container, safe="") + "/events"
    data = get(session, url, timeMin=q.start.isoformat(), timeMax=q.end.isoformat(),
               singleEvents="true", showDeleted="true", maxResults=100, **page)
    events, cursor = page_data(data, "items")
    return Page([event_record(item, q) for item in events], cursor)


def read_mcp(q, invoke, page):
    data = invoke("list_events", {"calendarId": q.container, "startTime": q.start.isoformat(),
                                 "endTime": q.end.isoformat(), "orderBy": "startTime",
                                 "pageSize": 10, **page})
    events, cursor = page_data(data, "events")
    return Page([event_record(item, q) for item in events], cursor)
