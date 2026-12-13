"""Import a local Claude.ai conversation export into versioned raw Git evidence."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import io
import json
from pathlib import Path, PurePosixPath
import sqlite3
import sys
import tempfile
from uuid import UUID
import zipfile

from .gitstore import Conflict, GitError, GitStore, git_blob_id
from .ingest import json_bytes
from .raw_layout import raw_write_path


ROOT = "extractors/claude-ai"
CHUNK = 65536
MAX_BATCH_BYTES = 3 * 1024 * 1024


class ExportError(ValueError):
    """Export or destination cannot be reconciled without changing source meaning."""


@contextmanager
def export_text(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            members = [entry for entry in archive.infolist()
                       if not entry.is_dir() and PurePosixPath(entry.filename).name == "conversations.json"
                       and "__MACOSX" not in PurePosixPath(entry.filename).parts]
            if len(members) != 1 or members[0].flag_bits & 1:
                raise ExportError("The ZIP must contain a single unencrypted conversations.json member")
            with archive.open(members[0]) as stream, io.TextIOWrapper(stream, encoding="utf-8-sig") as src:
                yield src
    else:
        with path.open(encoding="utf-8-sig") as src:
            yield src


def conversations(stream):
    """Decode a top-level array incrementally; only the current object must fit in memory."""
    decoder = json.JSONDecoder()
    buf = ""

    def token():
        nonlocal buf
        buf = buf.lstrip(" \t\r\n")
        while not buf:
            block = stream.read(CHUNK)
            if not block:
                return ""
            buf = block.lstrip(" \t\r\n")
        return buf[0]

    if token() != "[":
        raise ExportError("Expected the conversations.json array")
    buf = buf[1:]
    if token() != "]":
        while True:
            while True:
                try:
                    value, end = decoder.raw_decode(buf)
                    break
                except json.JSONDecodeError:
                    block = stream.read(max(CHUNK, len(buf)))
                    if not block:
                        raise ExportError("Invalid conversation JSON") from None
                    buf += block
            if not isinstance(value, dict):
                raise ExportError("Expected a conversation object")
            buf = buf[end:]
            yield value
            marker = token()
            if marker == "]":
                break
            if marker != ",":
                raise ExportError("Expected a conversation separator")
            buf = buf[1:]
            if token() != "{":
                raise ExportError("Expected a conversation after the separator")
    buf = buf[1:]
    if token():
        raise ExportError("Unexpected content after the conversations array")


def native_id(value):
    try:
        if not isinstance(value, str):
            raise ValueError
        return str(UUID(value))
    except ValueError:
        raise ExportError("Missing or invalid native UUID") from None


def stamp(value):
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value)
        if moment.utcoffset() is None:
            raise ValueError
        return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (TypeError, ValueError, OverflowError):
        raise ExportError("Expected a source timestamp with timezone") from None


def projected_text(message):
    blocks = message.get("content")
    if isinstance(blocks, dict):
        if not blocks:
            blocks = []
        elif isinstance(blocks.get("type"), str):
            blocks = [blocks]
        else:
            raise ExportError("Unsupported Claude content shape")
    if isinstance(blocks, list) and blocks:
        texts = []
        for block in blocks:
            if not isinstance(block, dict):
                raise ExportError("Expected a Claude content block")
            if block.get("type") == "text":
                if not isinstance(block.get("text"), str):
                    raise ExportError("Malformed visible text block")
                texts.append(block["text"])
        return "\n".join(texts)
    # Older exports use a flat text field. Unknown structured formats are not flattened.
    if blocks is not None and not isinstance(blocks, list):
        raise ExportError("Unsupported Claude content shape")
    text = message.get("text", "")
    if not isinstance(text, str):
        raise ExportError("Malformed legacy text field")
    return text


def stage(db, conversation):
    cid = native_id(conversation.get("uuid"))
    thread = f"claude-ai:{cid}"
    folder = f"{ROOT}/{cid}"
    title = conversation.get("name") or ""
    if not isinstance(title, str) or not isinstance(conversation.get("chat_messages"), list):
        raise ExportError("Expected a conversation name and chat_messages array")
    created, updated = (stamp(conversation.get(k)) for k in ("created_at", "updated_at"))
    metadata = {"schema_version": 1, "extractor": "claude-ai", "native_id": cid,
                "source_url": f"https://claude.ai/chat/{cid}", "title": title,
                "created_at": created, "updated_at": updated, "revision_at": updated or created}
    summary_path = folder + "/conversation.md"
    summary = (f"# Claude.ai conversation\n\nConversation: {cid}\n\n" + title + "\n").encode()
    metadata["documents"] = [{"path": summary_path, "evidence_id": thread, "sha": git_blob_id(summary)}]
    insert(db, folder + "/manifest.json", metadata, summary)
    visible = skipped = 0
    for message in conversation["chat_messages"]:
        if not isinstance(message, dict):
            raise ExportError("Expected a chat message object")
        sender = message.get("sender")
        if sender in ("system", "tool", "developer"):
            skipped += 1
            continue
        if sender not in ("human", "assistant"):
            raise ExportError("Unsupported Claude message sender")
        text = projected_text(message)
        if not text.strip():
            skipped += 1
            continue
        mid = native_id(message.get("uuid"))
        parent = message.get("parent_message_uuid")
        parent = native_id(parent) if parent else None
        created, updated = (stamp(message.get(k)) for k in ("created_at", "updated_at"))
        role = "user" if sender == "human" else "assistant"
        eid = thread + ":" + mid
        dest = folder + "/messages/" + mid
        mdpath = dest + "/message.md"
        # Include the branch edge in the model-visible evidence. Each turn stays independently citable.
        header = [f"# Claude.ai {role} message", f"Conversation: {cid}", f"Message: {mid}"]
        if parent:
            header.append(f"Reply to: {parent}")
        if created:
            header.append(f"Sent: {created}")
        body = ("\n\n".join([header[0], "\n".join(header[1:]), text]) + "\n").encode()
        manifest = {"schema_version": 1, "extractor": "claude-ai", "native_id": mid,
                    "conversation_id": cid, "source_url": metadata["source_url"],
                    "parent_message_uuid": parent, "sender": sender,
                    "created_at": created, "updated_at": updated, "revision_at": updated or created,
                    "documents": [{"path": mdpath, "evidence_id": eid, "evidence_ids": [thread],
                                   "sha": git_blob_id(body)}]}
        insert(db, dest + "/manifest.json", manifest, body)
        visible += 1
    return visible, skipped


def insert(db, path, meta, body=None):
    try:
        db.execute("INSERT INTO records VALUES (?,?,?)", (path, json_bytes(meta), body))
    except sqlite3.IntegrityError:
        raise ExportError("Duplicate conversation or visible message UUID in the export") from None


def reconcile(db, raw, *, batch_size=25):
    """Commit each manifest together with its text, retrying moves by other Git writers."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    result = {"changed_records": 0, "unchanged_records": 0, "older_records": 0, "commits": 0}
    records = db.execute("SELECT path, meta, body FROM records ORDER BY path")
    base = raw.head()
    tree = raw.files(base)
    batch, size = [], 0
    for row in records:
        entry_bytes = len(row[1]) + len(row[2] or b"")
        if batch and (len(batch) == batch_size or size + entry_bytes > MAX_BATCH_BYTES):
            base, tree = publish(raw, batch, result, base, tree)
            batch, size = [], 0
        batch.append(row)
        size += entry_bytes
    if batch:
        publish(raw, batch, result, base, tree)
    return result


def publish(raw, batch, result, base, tree):
    for attempt in range(3):
        changes = {}
        counts = {"unchanged_records": 0, "older_records": 0, "changed_records": 0}
        for logical_path, meta_bytes, body in batch:
            path = raw_write_path(logical_path, tree)
            meta = json.loads(meta_bytes)
            mdpath = raw_write_path(meta["documents"][0]["path"], tree) if body is not None else None
            if tree.get(path) == git_blob_id(meta_bytes) and (mdpath is None or tree.get(mdpath) == git_blob_id(body)):
                counts["unchanged_records"] += 1
                continue
            if path in tree:
                prior = json.loads(raw.read(path, base))
                if (prior.get("extractor") != "claude-ai" or prior.get("schema_version") != 1
                        or prior.get("native_id") != meta["native_id"]):
                    raise ExportError("Unexpected metadata at a Claude extractor destination")
                if prior != meta:
                    current_time, previous_time = meta["revision_at"], prior.get("revision_at")
                    if current_time and previous_time and current_time < previous_time:
                        counts["older_records"] += 1
                        continue
                    if not current_time or (previous_time and current_time <= previous_time):
                        raise ExportError("Conflicting records have indistinguishable source revisions")
            changes[path] = meta_bytes
            if mdpath:
                changes[mdpath] = body
            counts["changed_records"] += 1
        if changes:
            try:
                base = raw.commit(base, changes, "Import Claude.ai conversation evidence")
            except Conflict:
                if attempt < 2:
                    base = raw.head()
                    tree = raw.files(base)
                    continue
                raise
            tree.update({path: git_blob_id(data) for path, data in changes.items()})
            result["commits"] += 1
        for key, n in counts.items():
            result[key] += n
        return base, tree


def import_export(path, raw=None, *, batch_size=25):
    """Validate the entire input locally before the first Git operation."""
    with tempfile.TemporaryDirectory(prefix="secondbrain-claude-") as tmp:
        with closing(sqlite3.connect(Path(tmp) / "staging.sqlite3")) as db:
            db.execute("CREATE TABLE records (path TEXT PRIMARY KEY, meta BLOB NOT NULL, body BLOB)")
            count = visible = skipped = 0
            with export_text(path) as src, db:
                for conversation in conversations(src):
                    added, omitted = stage(db, conversation)
                    count += 1
                    visible += added
                    skipped += omitted
            report = {"conversations": count, "visible_messages": visible, "skipped_messages": skipped,
                      "published": raw is not None}
            if raw is not None:
                report.update(reconcile(db, raw, batch_size=batch_size))
            return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="local conversations.json or Claude export ZIP")
    parser.add_argument("--publish", action="store_true", help="write to the configured private raw repository")
    parser.add_argument("--batch-size", type=int, default=25, help="maximum records in a Git commit")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    raw = None
    try:
        if args.publish:
            raw = GitStore.from_env("raw")
        print(json.dumps(import_export(args.export, raw, batch_size=args.batch_size), sort_keys=True))
    except ExportError as exc:
        print(f"Claude.ai export rejected: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError, KeyError, GitError, sqlite3.Error, zipfile.BadZipFile) as exc:
        print(f"Claude.ai import interrupted ({type(exc).__name__}). Rerun after correcting the cause.", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if raw is not None:
            raw.close()


if __name__ == "__main__":
    main()
