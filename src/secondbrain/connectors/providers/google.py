"""Bind a single Google account to an explicitly selected source and transport."""
import re

from ..calendar import google as calendar
from ..core.contracts import Binding, require
from ..mail import gmail


def google_api(source, containers, open_session):
    """Use only the supplied read-only Google session. Never request additional scopes."""
    require(source in ("calendar", "mail"))
    reader = calendar if source == "calendar" else gmail

    def read(q):
        page = {"pageToken": q.cursor} if q.cursor else {}
        with open_session() as session:
            return reader.read_api(q, session, page)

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
    reader = calendar if source == "calendar" else gmail

    def read(q):
        page = {"pageToken": q.cursor} if q.cursor else {}
        return reader.read_mcp(q, invoke, page)

    name = "google-calendar-mcp" if source == "calendar" else "gmail-mcp"
    return Binding(name, containers, read, agent_profile, provider, full=full)
