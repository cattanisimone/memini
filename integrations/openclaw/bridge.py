#!/usr/bin/env python3
"""Mirror enrolled OpenClaw sessions into the shared passive capture worker."""

import argparse
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys

from secondbrain.agent_capture_openclaw import display_record


class BridgeError(RuntimeError):
    """Operational failure safe to display without exposing session content."""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = path.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        raise BridgeError("Bridge state directories must be owner-only directories")
    return path


def gateway(method, params):
    proc = subprocess.run(
        ["openclaw", "gateway", "call", method, "--params", json.dumps(params), "--json"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, check=False,
    )
    if proc.returncode:
        raise BridgeError(f"OpenClaw Gateway call failed ({method}, exit {proc.returncode})")
    result = json.loads(proc.stdout)
    if not isinstance(result, dict):
        raise BridgeError("Unexpected Gateway response")
    return result


def enqueue(session, path):
    event = {"hook_event_name": "Stop", "session_id": session, "transcript_path": str(path)}
    proc = subprocess.run(
        [sys.executable, "-I", "-m", "secondbrain.agent_capture", "enqueue", "--client", "openclaw"],
        input=json.dumps(event).encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=30, check=False,
    )
    if proc.returncode:
        raise BridgeError(f"Capture registration failed (exit {proc.returncode})")


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS checkpoint (id INTEGER PRIMARY KEY CHECK(id=1),
            physical TEXT NOT NULL, cursor TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mirror (physical TEXT PRIMARY KEY, size INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, physical TEXT NOT NULL,
            source TEXT NOT NULL, line BLOB, UNIQUE(physical, source));
        CREATE INDEX IF NOT EXISTS pending ON events(physical, seq) WHERE line IS NOT NULL;
        CREATE TEMP TABLE IF NOT EXISTS page (
            depth INTEGER, ordinal INTEGER, fragment INTEGER, source TEXT, line BLOB);
    """)


def flush(db, folder, notify):
    """Retry the exact same bytes and registration after any interrupted delivery."""
    pending = db.execute("SELECT DISTINCT physical FROM events WHERE line IS NOT NULL")
    for (physical,) in pending.fetchall():
        name = "openclaw-" + digest(folder.name + "/" + physical)
        path = folder / (name + ".jsonl")
        size = db.execute("SELECT size FROM mirror WHERE physical=?", (physical,)).fetchone()[0]
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+b") as output:
            if output.seek(0, os.SEEK_END) < size:
                raise BridgeError("The bridge mirror is shorter than its committed offset")
            output.seek(size)
            for (line,) in db.execute(
                "SELECT line FROM events WHERE physical=? AND line IS NOT NULL ORDER BY seq",
                (physical,),
            ):
                output.write(line)
            end = output.tell()
            if os.fstat(output.fileno()).st_size > end:
                raise BridgeError("Unexpected bytes after the bridge mirror's pending batch")
            output.flush()
            os.fsync(output.fileno())
        directory = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        notify(name, path)
        with db:
            db.execute("UPDATE mirror SET size=? WHERE physical=?", (end, physical))
            db.execute("UPDATE events SET line=NULL WHERE physical=? AND line IS NOT NULL", (physical,))


def check_session(response, key, physical=None):
    info = response.get("sessionInfo") or {}
    if not isinstance(info, dict) or info.get("incognito") or (info.get("key") and info["key"] != key):
        raise BridgeError("Gateway returned a different or incognito session")
    observed = response.get("sessionId") or info.get("sessionId")
    if physical and observed and physical != observed:
        raise BridgeError("Gateway switched physical sessions during capture")
    if response.get("windowReset"):
        raise BridgeError("Gateway changed the history window; retry the capture")
    return observed or physical


def mirror_fragments(record):
    # Keep JSONL records below the worker's byte limit even for escaped Unicode.
    limit = 512 * 1024
    text = record["text"]
    if len(text) <= limit:
        yield record
        return
    for start in range(0, len(text), limit):
        yield {**record, "source_id": record["source_id"] + "-" + str(start // limit),
               "text": text[start:start + limit]}


def stage(db, response, physical, key, depth, is_delta, rpc):
    rows = response.get("messages")
    if not isinstance(rows, list):
        raise BridgeError("Gateway history did not include a message array")
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise BridgeError("Unexpected Gateway history entry")
        if is_delta and row.get("sessionKey") != key:
            raise BridgeError("Gateway delta includes another session")
        message = row.get("message") if is_delta else row
        if not isinstance(message, dict):
            raise BridgeError("Gateway history has no display message")
        if message.get("role") not in ("user", "assistant"):
            continue
        meta = message.get("__openclaw") or {}
        native_id = meta.get("id") or row.get("messageId")
        if meta.get("truncated") and not meta.get("truncatedField"):
            if not native_id:
                raise BridgeError("Gateway reference has no message ID")
            full = rpc("chat.message.get", {"sessionKey": key, "sessionId": physical,
                       "messageId": native_id, "maxChars": 8000000})
            message = full.get("message")
            if not full.get("ok") or not isinstance(message, dict):
                raise BridgeError("Full Gateway message is unavailable; cursor retained")
            meta = message.get("__openclaw") or {}
            if meta.get("truncated") and not meta.get("truncatedField"):
                raise BridgeError("Full Gateway message is still truncated; cursor retained")
        record = display_record(message, native_id)
        if record:
            for fragment, item in enumerate(mirror_fragments(record)):
                line = (json.dumps(item, ensure_ascii=False) + "\n").encode()
                db.execute("INSERT INTO page VALUES (?, ?, ?, ?, ?)",
                           (depth, i, fragment, item["source_id"], line))


def eligible_direct(row, agent):
    if not isinstance(row, dict):
        return False
    key = row.get("key")
    if not isinstance(key, str) or not key.startswith("agent:" + agent + ":"):
        return False
    segments = key.lower().split(":")[2:]
    origin = row.get("origin") or {}
    if not isinstance(origin, dict):
        return False
    types = {x for x in (row.get("chatType"), origin.get("chatType")) if isinstance(x, str)}
    if types - {"direct"}:
        return False
    # OpenClaw's sharing policy (shared/draft/etc.) is independent of chat routing.
    # An unqualified main or global key can combine traffic from different surfaces.
    identifiable = ("direct" in segments or "dm" in segments or
                    (segments[0] == "explicit" and types == {"direct"}))
    reserved = {"group", "channel", "subagent", "cron", "incognito", "active-memory",
                "heartbeat", "hook", "node", "global"}
    return (identifiable and row.get("kind") == "direct"
            and row.get("agentId", agent) == agent and not row.get("incognito")
            and not row.get("spawnedBy") and not row.get("isDock")
            and not any(part in reserved or part.startswith("incognito-") for part in segments))


def discover(agent, state, rpc=gateway):
    """Advance one bounded roster page per pass, wrapping at the end."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", agent):
        raise BridgeError("A canonical OpenClaw agent ID is required for discovery")
    folder = private_directory(private_directory(state) / "discovery")
    with closing(sqlite3.connect(folder / "pages.sqlite3", timeout=60)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS pages (agent TEXT PRIMARY KEY, offset INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT offset FROM pages WHERE agent=?", (agent,)).fetchone()
        offset = row[0] if row else 0
        result = rpc("sessions.list", {
            "agentId": agent, "limit": 12, "offset": offset, "sortBy": "updatedAt",
            "requireLastInteraction": True, "excludeSubagents": True, "excludeCron": True,
            "excludeSystem": True, "excludeDock": True, "includeGlobal": False,
            "includeUnknown": False, "includeDerivedTitles": False, "includeLastMessage": False,
        })
        rows, more, following = result.get("sessions"), result.get("hasMore"), result.get("nextOffset")
        if not isinstance(rows, list) or not isinstance(more, bool) or len(rows) > 12:
            raise BridgeError("Gateway lacks the bounded sessions.list contract")
        if more and (type(following) is not int or following <= offset):
            raise BridgeError("Gateway omitted a valid nextOffset")
        db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?)", (agent, following if more else 0))
        return [row["key"] for row in rows if eligible_direct(row, agent)]


def collect(db, key, rpc, discovered_agent=None):
    saved = db.execute("SELECT physical,cursor FROM checkpoint WHERE id=1").fetchone()
    params = {"sessionKey": key, "limit": 200, "maxChars": 500000}
    if saved:
        result = rpc("chat.history", {**params, "cursor": saved[1]})
    if not saved or result.get("kind") == "reset":
        result = rpc("chat.history", params)
    is_delta = result.get("kind") == "delta"
    if result.get("kind") not in (None, "delta"):
        raise BridgeError("Unexpected Gateway history response")
    physical = check_session(result, key, saved[0] if is_delta and saved else None)
    if discovered_agent:
        details = result.get("sessionInfo")
        if not isinstance(details, dict) or not {"key", "kind"} <= details.keys():
            details = rpc("sessions.describe", {"key": key, "agentId": discovered_agent}).get("session")
        if (not eligible_direct(details, discovered_agent) or details["key"] != key
                or (details.get("sessionId") and details["sessionId"] != physical)):
            raise BridgeError("Discovered session no longer has a direct conversation route")
    cursor = result.get("deltaCursor")
    if not isinstance(physical, str) or not physical or not isinstance(cursor, str) or not cursor:
        raise BridgeError("A physical session ID and Gateway delta cursor are required")
    if is_delta and saved == (physical, cursor) and result.get("messages") == []:
        return
    with db:
        db.execute("DELETE FROM page")
        depth = 0
        visited = set()
        while True:
            stage(db, result, physical, key, depth, is_delta, rpc)
            older = result.get("olderCursor")
            if not older:
                if not is_delta and result.get("hasMore"):
                    raise BridgeError("Gateway has older history without a stable paging cursor")
                break
            if is_delta or older in visited:
                raise BridgeError("Unexpected Gateway pagination cursor")
            visited.add(older)
            result = rpc("chat.history", {**params, "cursor": older})
            check_session(result, key, physical)
            depth += 1
        db.execute("INSERT OR IGNORE INTO mirror VALUES (?, 0)", (physical,))
        db.execute("""INSERT OR IGNORE INTO events(physical, source, line)
                      SELECT ?, source, line FROM page ORDER BY depth DESC, ordinal, fragment""", (physical,))
        db.execute("INSERT OR REPLACE INTO checkpoint VALUES (1, ?, ?)", (physical, cursor))


def run_once(key, state, rpc=gateway, notify=enqueue, discovered_agent=None):
    if (not key.startswith("agent:") or len(key.split(":")) < 3 or "*" in key or
            any(part == "incognito" or part.startswith("incognito-") for part in key.lower().split(":"))):
        raise BridgeError("An exact, durable, agent-qualified OpenClaw session key is required")
    folder = private_directory(private_directory(state) / digest(key))
    with (folder / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with closing(sqlite3.connect(folder / "cursor.sqlite3")) as db:
            initialize(db)
            flush(db, folder, notify)
            collect(db, key, rpc, discovered_agent)
            flush(db, folder, notify)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", action="append", default=[], help="exact enrolled Gateway session key")
    parser.add_argument("--discover-direct", metavar="AGENT", action="append", default=[],
                        help="discover this agent's directly routed conversations")
    parser.add_argument("--state-dir", type=Path, required=True, help="private mirror root, also in roots.openclaw")
    args = parser.parse_args()
    if not args.session and not args.discover_direct:
        parser.error("select an exact --session or a --discover-direct agent")
    os.umask(0o077)
    failures = 0
    state = args.state_dir.expanduser().absolute()
    sessions = dict.fromkeys(args.session)
    for agent in dict.fromkeys(args.discover_direct):
        try:
            for key in discover(agent, state):
                sessions.setdefault(key, agent)
        except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"OpenClaw roster discovery failed ({type(exc).__name__})", file=sys.stderr)
            failures += 1
    for key, agent in sessions.items():
        try:
            run_once(key, state, discovered_agent=agent)
        except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            # Gateway content, session keys and authorization details stay out of logs.
            print(f"OpenClaw capture failed for {digest(key)[:12]} ({type(exc).__name__}): "
                  f"{exc if isinstance(exc, BridgeError) else 'check local state and Gateway availability'}",
                  file=sys.stderr)
            failures += 1
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
