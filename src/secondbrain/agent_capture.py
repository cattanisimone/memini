"""Register local agent transcripts and drain the passive capture queue."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
import unicodedata

CLIENTS = ("claude-code", "codex", "openclaw")
EVENTS = {"SessionStart", "Stop", "SessionEnd"}
MAX_HOOK_BYTES = 512 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, client TEXT NOT NULL, session TEXT NOT NULL, path TEXT NOT NULL,
    due REAL NOT NULL DEFAULT 0, checked REAL NOT NULL DEFAULT 0,
    device INTEGER, inode INTEGER, position INTEGER NOT NULL DEFAULT 0, anchor TEXT,
    discard INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_due ON sessions(due, checked);
CREATE TABLE IF NOT EXISTS seen (
    event_key TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY, session_key TEXT NOT NULL REFERENCES sessions(id),
    delivery_key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
    retry REAL NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS outbox_session ON outbox(session_key, seq);
"""


def fingerprint(*values) -> str:
    raw = json.dumps(values, ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def project_key(path):
    # Lexical matching keeps the registration hook independent of project filesystem access.
    return fingerprint("project-v1", unicodedata.normalize("NFC", str(path)).casefold())


def project_keys(cwd):
    if not isinstance(cwd, str) or len(cwd) > 4096 or "\0" in cwd:
        return {""}
    path = Path(cwd)
    if not path.is_absolute() or path.anchor != "/" or ".." in path.parts or len(path.parts) > 64:
        return {""}
    return {project_key(root) for root in (path, *path.parents)}


def state_dir() -> Path:
    return Path(os.getenv("BRAIN_CAPTURE_STATE_DIR", "~/.local/state/memini/agent-capture")).expanduser()


def check_private(st, *, directory=False):
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("use an owner-only directory (0700) or file (0600)")


def connect(folder: Path) -> sqlite3.Connection:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_private(folder.lstat(), directory=True)
    path = folder / "queue.sqlite3"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        check_private(os.fstat(fd))
    finally:
        os.close(fd)
    db = sqlite3.connect(path, timeout=0.25)
    db.row_factory = sqlite3.Row
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "\nPRAGMA user_version=1;\nCOMMIT;")
        elif version != 1:
            raise ValueError("unsupported capture queue schema")
        db.execute("""CREATE TABLE IF NOT EXISTS session_projects (
            session_key TEXT NOT NULL, project TEXT NOT NULL, PRIMARY KEY(session_key, project)
        )""")
    except BaseException:
        db.close()
        raise
    return db


def enqueue(client: str, envelope: object, folder: Path) -> bool:
    if client not in CLIENTS or not isinstance(envelope, dict):
        return False
    event = envelope.get("hook_event_name")
    if not isinstance(event, str) or event not in EVENTS:
        return False
    sid = envelope.get("session_id")
    path = envelope.get("transcript_path")
    if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9._:/@+-]{1,250}", sid):
        return False
    if not isinstance(path, str) or len(path) > 4096 or "\0" in path:
        return False
    path_obj = Path(path)
    if not path_obj.is_absolute() or path_obj.suffix != ".jsonl" or ".." in path_obj.parts:
        return False
    # The hook never opens the transcript, reads secrets, or imports networking or a model.
    with closing(connect(folder)) as db, db:
        key = fingerprint(client, sid, str(path_obj))
        inserted = db.execute("""INSERT OR IGNORE INTO sessions(id,client,session,path) VALUES(?,?,?,?)""",
                              (key, client, sid, str(path_obj))).rowcount
        if not inserted:
            db.execute("UPDATE sessions SET due=0 WHERE id=? AND due>?", (key, time.time()))
        # Never grant a previously unscoped session access on a later change of directory.
        if inserted or db.execute("SELECT 1 FROM session_projects WHERE session_key=?", (key,)).fetchone():
            db.executemany("INSERT OR IGNORE INTO session_projects VALUES(?, ?)",
                           ((key, project) for project in project_keys(envelope.get("cwd"))))
    return True


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    hook = commands.add_parser("enqueue")
    hook.add_argument("--client", choices=CLIENTS, required=True)
    worker = commands.add_parser("drain")
    worker.add_argument("--config", type=Path, required=True)
    worker.add_argument("--sessions", type=int, default=8, help="sessions scanned in one run (default 8)")
    worker.add_argument("--requests", type=int, default=8, help="MCP uploads in one run (default 8)")
    args = cli.parse_args(argv)
    try:
        if args.action == "enqueue":
            if args.client == "claude-code" and os.getenv("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
                return 0
            raw = sys.stdin.buffer.read(MAX_HOOK_BYTES + 1)
            if len(raw) > MAX_HOOK_BYTES:
                raise ValueError("event exceeds the hook input bound")
            enqueue(args.client, json.loads(raw), state_dir())
            return 0
        from .agent_capture_worker import drain
        report = drain(args.config, state_dir(), sessions=args.sessions, requests=args.requests)
        print(json.dumps(report, sort_keys=True))
        return 1 if report.get("failed") else 0
    except (ValueError, TypeError, OSError, sqlite3.Error, RuntimeError) as exc:
        # Hooks receive private event content. Print no payload, paths, tokens or response bodies.
        print(f"secondbrain capture: {type(exc).__name__}; registration or drain incomplete", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
