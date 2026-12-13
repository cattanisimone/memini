"""Decode visible OpenClaw Gateway mirror records for the shared capture worker."""

from datetime import datetime, timezone
from hashlib import sha256
import json


FORMAT = "openclaw.display.v1"


def visible_openclaw(record: dict) -> dict | None:
    """Accept only the bridge's text-only, versioned record format."""
    if record.get("format") != FORMAT or record.get("role") not in ("user", "assistant"):
        return None
    text, source = record.get("text"), record.get("source_id")
    if not isinstance(text, str) or not text.strip() or not isinstance(source, str) or not source:
        return None
    result = {"role": record["role"], "text": text, "source_id": source}
    if isinstance(record.get("timestamp"), str):
        result["timestamp"] = record["timestamp"]
    return result


def display_record(message: dict, native_id: str | None = None) -> dict | None:
    """Project committed Gateway display text; copy no other content or metadata."""
    role = message.get("role")
    if role not in ("user", "assistant"):
        return None
    value = message.get("content")
    if isinstance(value, list):
        value = "\n".join(
            item["text"] for item in value
            if isinstance(item, dict) and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        )
    if not isinstance(value, str) or not value.strip():
        return None
    meta = message.get("__openclaw")
    if isinstance(meta, dict):
        native_id = meta.get("id") or native_id
    if not isinstance(native_id, str) or not native_id:
        raise ValueError("A visible Gateway message has no stable source ID")
    # A source can split into display fragments or acquire an edited visible body.
    identity = json.dumps([native_id, role, value], ensure_ascii=False).encode()
    record = {"format": FORMAT, "source_id": sha256(identity).hexdigest(),
              "role": role, "text": value}
    timestamp = message.get("timestamp")
    if isinstance(timestamp, str) and timestamp:
        record["timestamp"] = timestamp
    elif isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool):
        record["timestamp"] = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat()
    return record
