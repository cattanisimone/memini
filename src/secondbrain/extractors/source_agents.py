"""Compatibility imports for the original agent readers."""
from ..connectors.ai.agent import conversations
from ..connectors.chat.slack import slack_search
from ..connectors.core.agents import Agent, VerifiedTools
from ..connectors.core.contracts import Binding, Page, Record, require
from ..connectors.meetings.agent import AgendaEvent, NoteRef, match_event, meetings
from ..connectors.providers.microsoft import work_iq
