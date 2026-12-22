"""Source contract for trusted, already authorized readers. No plugin discovery."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable


def require(condition):
    if not condition:
        raise ValueError("Invalid source contract")


@dataclass(frozen=True)
class Request:
    source: str
    container: str
    start: datetime
    end: datetime
    cursor: str | None
    agent_profile: str | None
    sections: tuple[str, ...] = ()
    direct_messages: bool = False
    group_messages: bool = False
    fields: tuple[str, ...] = ()
    query: str = ""


@dataclass(frozen=True)
class Record:
    id: str
    at: datetime
    reference: str
    text: str
    revision: str = ""
    origin: str = "source"
    visibility: str = "channel"
    mentioned: bool = False
    followed: bool = False
    truncated: bool = False
    sections: dict[str, str] = field(default_factory=dict)
    thread: str = ""
    event: str = ""
    sender: str = ""


@dataclass(frozen=True)
class Page:
    records: list[Record]
    cursor: str | None
    # Successful, verified page, even when the profile itself only supports search.
    complete: bool = True


@dataclass(frozen=True)
class Binding:
    """A host grant pinned to one account and tool profile, never supplied by YAML.

    A binding must constrain metadata, content and tools BEFORE calling the provider,
    verify identity, scope, schemas and pagination, and reject any unexpected result.
    """
    profile: str
    containers: frozenset[str]
    read: Callable[[Request], Page]
    agent_profile: str | None = None
    provider: str | None = None
    full: bool = False
    sections: frozenset[str] = frozenset({"notes", "summary"})
    direct_messages: bool = False
    group_messages: bool = False


@dataclass(frozen=True)
class Model:
    provider: str
    # No tools or access to the reader. Classification returns a bool, summary a string.
    invoke: Callable[[str, str], bool | str]
