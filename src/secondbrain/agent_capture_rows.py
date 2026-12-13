"""Select visible text from native JSONL records without invoking a model.

Claude's session reader documents the transcript flags and block shapes:
https://github.com/anthropics/claude-agent-sdk-python/blob/main/src/claude_agent_sdk/_internal/sessions.py
Codex's persisted UI events depend on thread history mode:
https://github.com/openai/codex/blob/main/codex-rs/rollout/src/policy.rs
"""

from __future__ import annotations

from datetime import datetime


# Claude may wrap CLI output and injected context in ordinary user text blocks.
# Only inspect the start of a line; a prose mention of a tag remains user text.
_CLAUDE_INTERNAL = (
    "<system-reminder>", "<local-command-", "<session-start-hook>",
    "<ide_opened_file>", "<ide_selection>", "<command-name>", "<command-message>",
    "<task-notification>", "<teammate-message", "<tick>", "<goal>",
)


def _result(role, parts, timestamp, source_id):
    # Preserve whitespace inside the selected text and the order of its blocks.
    text = "\n".join(part for part in parts if isinstance(part, str) and part.strip())
    if not text:
        return None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return None
    data = {"role": role, "text": text}
    if isinstance(timestamp, str) and len(timestamp) <= 64:
        try:
            datetime.fromisoformat(timestamp)
        except ValueError:
            pass
        else:
            data["timestamp"] = timestamp
    if isinstance(source_id, str) and 0 < len(source_id) <= 256 and source_id.isascii() and source_id.isprintable():
        data["source_id"] = source_id
    return data


def _text_blocks(content, kind):
    if not isinstance(content, list):
        return []
    return [b["text"] for b in content if isinstance(b, dict)
            and b.get("type") == kind and isinstance(b.get("text"), str)]


def _claude(row):
    # Print mode can resume a transcript already registered by an interactive session.
    if row.get("entrypoint") == "sdk-cli":
        return None
    role = row.get("type")
    if role not in ("user", "assistant"):
        return None
    if any(row.get(flag) for flag in (
        "isMeta", "isSidechain", "teamName", "isCompactSummary",
        "isApiErrorMessage", "agentId", "sourceToolAssistantUUID",
    )):
        return None
    message = row.get("message")
    if not isinstance(message, dict) or message.get("role") != role or message.get("model") == "<synthetic>":
        return None
    content = message.get("content")
    if role == "user" and isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_result" for block in content
    ):
        return None
    parts = [content] if isinstance(content, str) else _text_blocks(content, "text")
    if role == "user":
        parts = [part for part in parts if not any(
            line.lstrip().startswith(_CLAUDE_INTERNAL) for line in part.splitlines()
        )]
    # The CLI can emit multiple blocks with different UUIDs but one message.id.
    return _result(role, parts, row.get("timestamp"), row.get("uuid"))


def _codex(row):
    # Raw response_item messages can include model-only context in the user role.
    # Completed UI events supply the visible text once in each native history mode.
    event = row.get("payload")
    if row.get("type") != "event_msg" or not isinstance(event, dict):
        return None
    kind = event.get("type")
    if kind in ("user_message", "agent_message"):
        item = event
        role = "user" if kind == "user_message" else "assistant"
        parts = [event.get("message")]
        source_id = event.get("item_id")
    elif kind == "item_completed":
        item = event.get("item")
        if not isinstance(item, dict) or item.get("type") not in ("UserMessage", "AgentMessage"):
            return None
        role = "user" if item["type"] == "UserMessage" else "assistant"
        block_type = "text" if role == "user" else "Text"
        parts = _text_blocks(item.get("content"), block_type)
        source_id = item.get("id")
    else:
        return None
    moderation = item.get("moderation")
    if item.get("moderated") or item.get("display") or (
        isinstance(moderation, dict) and (moderation.get("moderated") or moderation.get("display"))
    ):
        return None
    return _result(role, parts, row.get("timestamp"), source_id)


def visible_message(client: str, record: dict) -> dict | None:
    """Return one allowlisted text message. Unsupported row shapes produce no capture."""
    if not isinstance(record, dict):
        return None
    if client == "claude-code":
        return _claude(record)
    if client == "codex":
        return _codex(record)
    raise ValueError(f"Unknown transcript client: {client}")
