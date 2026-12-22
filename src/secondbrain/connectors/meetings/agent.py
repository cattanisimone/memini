"""Common section reader for Notion and Granola with optional agenda matching."""
from dataclasses import dataclass
from datetime import datetime

from ..core.contracts import Page, Record, require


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
