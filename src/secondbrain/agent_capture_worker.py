"""Read registered transcript tails and deliver visible conversation batches."""
from __future__ import annotations

from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
import time

from .agent_capture import CLIENTS, check_private, connect, fingerprint, project_key
from .agent_capture_mcp import send_capture
from .agent_capture_redaction import REDACTED, redact_text
from .agent_capture_rows import visible_message


MAX_LINE_BYTES = 8 * 1024 * 1024
READ_BUDGET = 2 * 1024 * 1024
MAX_LINES = 256
PART_CHARS = 8000
MAX_BATCH_BYTES = 112 * 1024
# This marker lives in the SQLite outbox and is stripped from the MCP payload.
REDACTED_OUTBOX = "_capture_redacted_v1"


def private_text(path: Path, limit: int) -> str:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        check_private(os.fstat(stream.fileno()))
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("private settings or token file too large")
    return data.decode("utf-8")


def exclusions(cfg, name):
    values = cfg.get(name, [])
    if not isinstance(values, list):
        raise ValueError("expected an array of excluded paths")
    result = set()
    for value in values:
        if not isinstance(value, str) or "\0" in value or len(value) > 4096:
            raise ValueError("invalid exclusion")
        path = Path(value)
        if path.anchor != "/" or path.parent == path or ".." in path.parts:
            raise ValueError("expected an absolute excluded directory")
        result.add(project_key(path))
    return result


def settings(path: Path):
    """Preserve the original three-field validation interface for installers."""
    return worker_settings(path)[:3]


def worker_settings(path: Path):
    cfg = json.loads(private_text(path, 64 * 1024))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("roots"), dict):
        raise ValueError("expected roots per client")
    roots = {}
    for client, values in cfg["roots"].items():
        if client not in CLIENTS or not isinstance(values, list):
            raise ValueError("invalid client roots")
        result = []
        for value in values:
            if not isinstance(value, str) or not Path(value).is_absolute() or ".." in Path(value).parts:
                raise ValueError("transcript roots must be absolute")
            root = Path(value)
            if root.parent == root:
                raise ValueError("choose a transcript directory")
            result.append(root)
        roots[client] = result
    endpoint, token = cfg.get("mcp_url"), cfg.get("token_file")
    if not isinstance(endpoint, str) or not isinstance(token, str) or not Path(token).is_absolute():
        raise ValueError("missing MCP URL or absolute token file")
    return roots, endpoint, Path(token), exclusions(cfg, "excluded_roots"), exclusions(cfg, "excluded_projects")


def under_root(client, path, roots):
    return next((root for root in roots.get(client, []) if path != root and path.is_relative_to(root)), None)


@contextmanager
def open_transcript(root: Path, path: Path):
    # The operator enrolls a trusted on-disk directory. Traverse beneath its fd
    # without following symlinks, including symlinks swapped after registration.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        parts = path.relative_to(root).parts
        if not parts or ".." in parts or path.suffix != ".jsonl":
            raise ValueError("unsafe transcript path")
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise ValueError("expected a local owner-held transcript file")
            yield stream, info
    finally:
        os.close(directory)


def anchor(stream, position):
    import hashlib
    start = max(0, position - 512)
    data = os.pread(stream.fileno(), position - start, start)
    if len(data) != position - start:
        raise OSError("transcript changed during scan")
    return hashlib.sha256(data).hexdigest()


def batch_entries(messages):
    batch, size = [], 0
    for event_id, message in messages:
        text = redact_text(message["text"])
        count = (len(text) + PART_CHARS - 1) // PART_CHARS
        for part in range(count):
            entry = {"id": event_id, "role": message["role"], "part": part + 1, "parts": count,
                     "text": text[part * PART_CHARS:(part + 1) * PART_CHARS]}
            if message.get("timestamp"):
                entry["timestamp"] = message["timestamp"]
            encoded = json.dumps(entry, ensure_ascii=True, separators=(",", ":"))
            if batch and (len(batch) == 24 or size + len(encoded) > MAX_BATCH_BYTES):
                yield batch
                batch, size = [], 0
            batch.append(entry)
            size += len(encoded)
    if batch:
        yield batch


def publication(db, row, messages):
    fresh = []
    for event_id, msg in messages:
        ins = db.execute("INSERT OR IGNORE INTO seen(event_key) VALUES(?)", (event_id,))
        if ins.rowcount == 1:
            fresh.append((event_id, msg))
    for batch in batch_entries(fresh):
        key = "turn-batch-v1-" + fingerprint([(m["id"], m["part"]) for m in batch])
        payload = {"version": 1, "client": row["client"], "session_id": row["session"],
                   "messages": batch, REDACTED_OUTBOX: True}
        db.execute("INSERT INTO outbox(session_key,delivery_key,payload) VALUES(?,?,?)",
                   (row["id"], key, json.dumps(payload, ensure_ascii=True, separators=(",", ":"))))
    return len(fresh)


def redact_pending(db, session_key):
    """Filter a legacy queue while the worker holds its drain lock."""
    queued = []
    turns = {}
    for item in db.execute("SELECT * FROM outbox WHERE session_key=? ORDER BY seq", (session_key,)):
        payload = json.loads(item["payload"])
        if payload.get(REDACTED_OUTBOX) is True:
            continue
        queued.append((item, payload))
        for part in payload["messages"]:
            turns.setdefault(part["id"], []).append(part)

    for parts in turns.values():
        count = parts[0]["parts"]
        if len(parts) != count or any(
            part["part"] != index or part["parts"] != count for index, part in enumerate(parts, 1)
        ):
            # A previously delivered fragment may contain the start of a secret.
            # A remaining suffix alone cannot be checked reliably.
            for part in parts:
                part["text"] = REDACTED
            continue
        original = "".join(part["text"] for part in parts)
        clean = redact_text(original)
        if clean != original:
            # Keep the existing batch boundaries and fragment identities.
            for part in parts[:-1]:
                length = len(part["text"])
                part["text"], clean = clean[:length], clean[length:]
            parts[-1]["text"] = clean

    for item, payload in queued:
        key = item["delivery_key"]
        if payload != json.loads(item["payload"]):
            # A previous send might have committed before its response was lost.
            # A modified body cannot be replayed under the original key.
            key += "-redacted"
        payload[REDACTED_OUTBOX] = True
        db.execute("UPDATE outbox SET delivery_key=?, payload=? WHERE seq=?",
                   (key, json.dumps(payload, ensure_ascii=True, separators=(",", ":")), item["seq"]))


def outgoing(db, item):
    key, payload = item["delivery_key"], json.loads(item["payload"])
    if payload.get(REDACTED_OUTBOX) is not True:
        with db:
            redact_pending(db, item["session_key"])
        key, encoded = db.execute(
            "SELECT delivery_key, payload FROM outbox WHERE seq=?", (item["seq"],)
        ).fetchone()
        payload = json.loads(encoded)
    del payload[REDACTED_OUTBOX]
    return key, payload


def scan(db, row, root, report):
    client = row["client"]
    if client == "openclaw":
        from .agent_capture_openclaw import visible_openclaw
    with open_transcript(root, Path(row["path"])) as (stream, info):
        position = row["position"]
        discard = row["discard"]
        if ((row["device"], row["inode"]) != (info.st_dev, info.st_ino)
                or info.st_size < position or anchor(stream, position) != row["anchor"]):
            position, discard = 0, False
        stream.seek(position)
        start = position
        messages = []
        skipped = 0
        more = False
        for _ in range(MAX_LINES):
            before = stream.tell()
            if before - start >= READ_BUDGET:
                more = True
                break
            line = stream.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            if len(line) > MAX_LINE_BYTES or discard:
                if not discard:
                    skipped += 1
                discard = not line.endswith(b"\n")
                position = stream.tell()
                continue
            if not line.endswith(b"\n"):
                break  # Writer may still be appending UTF-8 bytes.
            position = stream.tell()
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError("expected a JSON object")
                msg = visible_openclaw(obj) if client == "openclaw" else visible_message(client, obj)
            except (ValueError, RecursionError):
                skipped += 1
                continue
            if msg:
                # A native record ID survives rotations. Legacy records without
                # IDs use their timestamp/content or, if undated, their byte offset.
                stamp = msg.get("timestamp")
                native_id = msg.get("source_id")
                event = fingerprint(client, row["session"], native_id or stamp or before,
                                    msg["role"], msg["text"])
                messages.append((event, msg))
        else:
            more = stream.tell() < info.st_size
        tail = anchor(stream, position)
        with db:
            report["messages"] += publication(db, row, messages)
            db.execute("""UPDATE sessions SET device=?,inode=?,position=?,anchor=?,discard=?,
                checked=?,due=?,skipped=skipped+? WHERE id=?""",
                (info.st_dev, info.st_ino, position, tail, int(discard), time.time(),
                 0 if more else time.time() + 60, skipped, row["id"]))
        report["skipped_lines"] += skipped


def drain(config: Path, folder: Path, *, sessions=8, requests=8, send=send_capture):
    if not 1 <= sessions <= 128 or not 1 <= requests <= 128:
        raise ValueError("sessions and requests must be in the range 1..128")
    roots, endpoint, token_path, blocked_roots, projects = worker_settings(config)

    def permitted(db, item, key):
        path = Path(item["path"])
        root = under_root(item["client"], path, roots)
        if not root or (blocked_roots and any(project_key(p) in blocked_roots for p in (path, *path.parents))):
            return None
        if projects:
            known = {row[0] for row in db.execute("SELECT project FROM session_projects WHERE session_key=?", (key,))}
            if not known or "" in known or known & projects:
                return None
        return root

    result = {"scanned": 0, "messages": 0, "delivered": 0, "failed": 0, "skipped_lines": 0}
    with closing(connect(folder)) as db, os.fdopen(
        os.open(folder / "drain.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+b"
    ) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return dict(result, busy=True)
        now = time.time()
        rows = db.execute("""SELECT * FROM sessions AS s WHERE due<=? AND NOT EXISTS
            (SELECT 1 FROM outbox AS o WHERE o.session_key=s.id)
            ORDER BY checked,id LIMIT ?""", (now, sessions)).fetchall()
        for row in rows:
            root = permitted(db, row, row["id"])
            if root is not None:
                try:
                    scan(db, row, root, result)
                    result["scanned"] += 1
                    continue
                except FileNotFoundError:
                    pass  # The host can register a path before creating the first line.
                except (OSError, ValueError):
                    result["failed"] += 1
            with db:
                db.execute("UPDATE sessions SET due=?,checked=? WHERE id=?", (now + 180, now, row["id"]))
        token = None
        for _ in range(requests):
            item = db.execute("""SELECT o.*,s.client,s.path FROM outbox o JOIN sessions s ON s.id=o.session_key
                WHERE o.retry<=? AND NOT EXISTS (SELECT 1 FROM outbox earlier
                WHERE earlier.session_key=o.session_key AND earlier.seq<o.seq) ORDER BY o.seq LIMIT 1""",
                (now,)).fetchone()
            if item is None:
                break
            if permitted(db, item, item["session_key"]) is None:
                with db:
                    db.execute("UPDATE outbox SET retry=? WHERE seq=?", (now + 180, item["seq"]))
                continue
            try:
                key, payload = outgoing(db, item)
                if token is None:
                    token = private_text(token_path, 64 * 1024).strip()
                    if not token or any(char.isspace() for char in token):
                        raise ValueError("invalid MCP access token")
                send(endpoint, token, key, payload)
            except (RuntimeError, ValueError, OSError):
                result["failed"] += 1
                delay = min(3600, 5 * 2 ** min(item["failures"], 10))
                with db:
                    db.execute("UPDATE outbox SET retry=?,failures=failures+1 WHERE seq=?",
                               (now + delay, item["seq"]))
                continue
            with db:
                db.execute("DELETE FROM outbox WHERE seq=?", (item["seq"],))
            result["delivered"] += 1
        result["pending_batches"] = db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    return result
