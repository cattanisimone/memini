"""Project provider-labelled conversation and memory evidence from account exports."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote

from .ingest_claude import ExportError, conversations, projected_text


class ProjectionError(ValueError):
    """The member cannot be projected reliably. Keep the source archive."""


_CONVERSATIONS = re.compile(r"conversations(?:[-_]\d+)?\.json")
_MEMORIES = re.compile(r"(?:memor(?:y|ies)|saved[-_ ]?memor(?:y|ies)|user[-_]memories)\.(?:json|txt|md)")

_CLAUDE_MEMORY_MEMBER = re.compile(
    r"memories/(?P<account>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json",
    re.IGNORECASE | re.ASCII,
)


def claude_memory_account(provider, name):
    if provider in {"claude", "claude-ai"}:
        match = _CLAUDE_MEMORY_MEMBER.fullmatch(name)
        if match:
            return match["account"].lower()
    return None


def member_kind(provider, name):
    if provider not in {"chatgpt", "claude", "claude-ai"}:
        raise ProjectionError("Unsupported export provider")
    if claude_memory_account(provider, name):
        return "saved-memory"
    base = PurePosixPath(name).name.casefold()
    if _CONVERSATIONS.fullmatch(base):
        return "conversation"
    if _MEMORIES.fullmatch(base):
        return "saved-memory"
    return None


@contextmanager
def _text_reader(stream):
    if isinstance(stream.read(0), str):
        yield stream
    else:
        text = io.TextIOWrapper(stream, encoding="utf-8-sig")
        try:
            yield text
        finally:
            text.detach()


def _id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ProjectionError("Missing or unsupported native identifier")
    return quote(value, safe="-")


def _body(label, fields, text):
    lines = [f"{key}: {value}" for key, value in fields
             if value is not None and value != "" and isinstance(value, (str, int, float))]
    return f"# {label}\n\n" + "\n".join(lines) + "\n\n" + text + "\n"


def _active_path(nodes, current):
    if not isinstance(current, str) or current not in nodes:
        return None
    seen = set()
    while current is not None:
        if not isinstance(current, str) or current in seen or current not in nodes:
            return None
        seen.add(current)
        node = nodes[current]
        if not isinstance(node, dict):
            return None
        current = node.get("parent")
    return seen


def _chatgpt(chat):
    thread = _id(chat.get("conversation_id") or chat.get("id"))
    nodes = chat.get("mapping")
    if not isinstance(nodes, dict):
        raise ProjectionError("Unsupported ChatGPT conversation mapping")
    active = _active_path(nodes, chat.get("current_node"))
    for key, node in nodes.items():
        if not isinstance(node, dict):
            raise ProjectionError("Malformed ChatGPT conversation node")
        msg = node.get("message")
        if msg is None:
            continue
        if not isinstance(msg, dict) or not isinstance(msg.get("author"), dict):
            raise ProjectionError("Malformed ChatGPT message")
        role = msg["author"].get("role")
        if role not in ("user", "assistant") or msg.get("recipient") not in (None, "all"):
            continue
        meta = msg.get("metadata") or {}
        if not isinstance(meta, dict):
            raise ProjectionError("Malformed ChatGPT message metadata")
        if meta.get("is_visually_hidden_from_conversation"):
            continue
        content = msg.get("content")
        if not isinstance(content, dict):
            raise ProjectionError("Malformed ChatGPT message content")
        if content.get("content_type") not in ("text", "multimodal_text"):
            continue
        parts = content.get("parts")
        if not isinstance(parts, list):
            raise ProjectionError("Malformed ChatGPT visible text")
        text = "\n".join(part for part in parts if isinstance(part, str))
        if not text.strip():
            continue
        mid = _id(msg.get("id") or key)
        branch = "unresolved" if active is None else ("current" if key in active else "alternate")
        fields = [("Conversation", thread), ("Message", mid), ("Role", role),
                  ("Branch at export", branch), ("Parent node", node.get("parent")),
                  ("Source title", chat.get("title")), ("Source time", msg.get("create_time"))]
        yield "conversation", f"{thread}/{mid}", _body("ChatGPT message", fields, text)


def _claude(chat):
    thread = _id(chat.get("uuid"))
    messages = chat.get("chat_messages")
    if not isinstance(messages, list):
        raise ProjectionError("Unsupported Claude conversation structure")
    for msg in messages:
        if not isinstance(msg, dict):
            raise ProjectionError("Malformed Claude message")
        sender = msg.get("sender")
        if sender in ("system", "developer", "tool"):
            continue
        if sender not in ("human", "assistant"):
            raise ProjectionError("Unknown Claude message role")
        text = projected_text(msg)
        if not text.strip():
            continue
        mid = _id(msg.get("uuid"))
        fields = [("Conversation", thread), ("Message", mid),
                  ("Role", "user" if sender == "human" else "assistant"),
                  ("Parent message", msg.get("parent_message_uuid")), ("Source title", chat.get("name")),
                  ("Source time", msg.get("created_at"))]
        yield "conversation", f"{thread}/{mid}", _body("Claude message", fields, text)


def _memory(text, identifier=None, *, scope=None, moment=None, source_path=None):
    if not isinstance(text, str):
        raise ProjectionError("Unsupported saved-memory text")
    if text.strip():
        fallback = "sha256-" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        key = _id(identifier) if identifier else fallback
        if scope:
            key = _id(scope) + "/" + key
        fields = [("Scope", scope), ("Source time", moment), ("Source file", source_path)]
        yield "saved-memory", key, _body("Exported saved memory", fields, text)


def _memory_rows(value, provider):
    if isinstance(value, list):
        for row in value:
            yield from _memory_rows(row, provider)
        return
    if isinstance(value, str):
        yield from _memory(value)
        return
    if not isinstance(value, dict):
        raise ProjectionError("Unsupported saved-memory entry")
    if (value.get("is_deleted") is True or value.get("is_forgotten") is True
            or value.get("deleted_at") or value.get("status") in ("forgotten", "deleted")):
        return
    for field in ("memories", "saved_memories"):
        if isinstance(value.get(field), list):
            yield from _memory_rows(value[field], provider)
            return
    if provider != "chatgpt" and ("conversations_memory" in value or "project_memories" in value):
        moment = value.get("updated_at")
        if value.get("conversations_memory") is not None:
            yield from _memory(value["conversations_memory"], scope="account", moment=moment)
        projects = value.get("project_memories")
        if projects is not None:
            if isinstance(projects, dict):
                for key, text in projects.items():
                    yield from _memory(text, scope="project-" + _id(key), moment=moment)
            elif isinstance(projects, list):
                for row in projects:
                    if not isinstance(row, dict):
                        raise ProjectionError("Unsupported Claude project memory")
                    scope = "project-" + _id(row.get("project_uuid") or row.get("project_id") or row.get("uuid"))
                    yield from _memory(row.get("memory"), scope=scope, moment=row.get("updated_at") or moment)
            else:
                raise ProjectionError("Unsupported Claude project-memory collection")
        return
    for field in ("memory", "text", "content"):
        if isinstance(value.get(field), str):
            yield from _memory(value[field], value.get("id") or value.get("uuid"), moment=value.get("updated_at"))
            return
    raise ProjectionError("Unrecognized saved-memory schema")


def _claude_account_memories(value, account):
    identity = value.get("account_uuid") if isinstance(value, dict) else None
    if not isinstance(identity, str) or identity.lower() != account:
        raise ProjectionError("Claude memory account does not match the archive path")
    legacy_fields = "conversations_memory" in value or "project_memories" in value
    if legacy_fields:
        yield from _memory_rows(value, "claude")
    elif "memory_files" not in value:
        raise ProjectionError("Unrecognized Claude account memory file")

    files = value.get("memory_files", [])
    if not isinstance(files, list):
        raise ProjectionError("Unsupported Claude memory files collection")
    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise ProjectionError("Malformed Claude memory file")
        path = entry.get("path")
        _id(path)
        if path in seen:
            raise ProjectionError("Duplicate Claude memory file path")
        seen.add(path)
        yield from _memory(entry.get("content"), "file:" + path, scope="account-" + account,
                           source_path=path, moment=entry.get("updated_at"))


def project_member(provider, name, stream):
    """Yield (kind, stable native key, visible evidence) for one export member.

    The caller owns the stream. Stage all rows before accepting a member.
    Unknown members, tombstones and messages without visible text yield no rows.
    """
    kind = member_kind(provider, name)
    if kind is None:
        return
    try:
        with _text_reader(stream) as text:
            if kind == "conversation":
                project_chat = _chatgpt if provider == "chatgpt" else _claude
                for chat in conversations(text):
                    yield from project_chat(chat)
            elif name.casefold().endswith(".json"):
                data = json.load(text)
                account = claude_memory_account(provider, name)
                if account:
                    yield from _claude_account_memories(data, account)
                else:
                    yield from _memory_rows(data, provider)
            else:
                yield from _memory(text.read())
    except (UnicodeError, json.JSONDecodeError, ExportError, RecursionError) as exc:
        raise ProjectionError("Unsupported text, JSON or conversation structure") from exc
