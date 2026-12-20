"""Measure pinned Git trees and the daily extraction checkpoint, never raw evidence bodies."""
from __future__ import annotations

import argparse
from contextlib import closing, suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import sys
from zoneinfo import ZoneInfo

from .dreamer_inputs import evidence_cursor, raw_paths
from .dreamer_policy import STATE
from .gitstore import GitError, GitStore, oid
from .supervisor import private_settings


EXTRACTOR_STATE = "extractors/chatgpt/daily/state.json"


def extractor_checkpoint(raw, sha, paths):
    """Expose only timestamps from a complete, pinned daily export."""
    if EXTRACTOR_STATE not in paths:
        return None
    try:
        data = json.loads(raw.read(EXTRACTOR_STATE, sha))
        ZoneInfo(data["timezone"])
        if data.get("version") != 1:
            return None
        success = datetime.fromisoformat(data["last_successful_extraction_at"])
        end = datetime.fromisoformat(data["last_window_end_at"])
        files = data["last_export_paths"]
        if (success.tzinfo is None or end.tzinfo is None or end > success
                or not isinstance(files, dict) or set(files) != {"conversations", "memories", "manifest"}
                or any(not isinstance(path, str) or not path.startswith("extractors/chatgpt/daily/")
                       or path not in paths for path in files.values())):
            return None
        return {"last_success_at": success.isoformat(), "window_end_at": end.isoformat()}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, GitError):
        return None


def measure(raw, wiki):
    raw_sha, wiki_sha = raw.head(), wiki.head()
    raw_files = raw.files(raw_sha)
    wiki_files = wiki.files(wiki_sha)
    state = json.loads(wiki.read(STATE, wiki_sha)) if STATE in wiki_files else {"version": 1}
    if not isinstance(state, dict) or type(state.get("version")) is not int or state["version"] != 1:
        raise ValueError("Unsupported Dreamer checkpoint")
    done = state.get("processed", {})
    if not isinstance(done, dict):
        raise ValueError("Invalid Dreamer checkpoint")
    last_raw = state.get("last_raw_sha")
    if last_raw is not None:
        oid(last_raw)
    paths = raw_paths(raw_files)
    partial = pending_mcp = pending_extractor = 0
    for path in paths:
        _, _, offset = evidence_cursor(raw_files, path, done)
        if type(offset) is not int or offset < -1:
            raise ValueError("Invalid Dreamer offset")
        if offset == -1:
            continue
        partial += int(offset > 0)
        if path.startswith("mcp/"):
            pending_mcp += 1
        else:
            pending_extractor += 1
    pending = pending_mcp + pending_extractor
    return {
        "version": 1, "raw_sha": raw_sha, "wiki_sha": wiki_sha, "checkpoint_raw_sha": last_raw,
        "eligible_files": len(paths), "complete_files": len(paths) - pending,
        "pending_files": pending, "partial_files": partial,
        "pending_mcp_files": pending_mcp, "pending_extractor_files": pending_extractor,
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "extractor": extractor_checkpoint(raw, raw_sha, raw_files),
    }


def publish(report, target: Path):
    previous = {}
    with suppress(FileNotFoundError, ValueError):
        previous = json.loads(target.read_bytes())
    if not isinstance(previous, dict) or previous.get("version") != 1:
        previous = {}
    report = {**report, "previous_pending_files": previous.get("pending_files"),
              "previous_measured_at": previous.get("measured_at")}
    atomic_json(report, target)


def atomic_json(report, target):
    with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False) as handle:
        stage = Path(handle.name)
        try:
            json.dump(report, handle, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(stage, target)
        finally:
            stage.unlink(missing_ok=True)


def index_counts(dsn):
    import psycopg
    with psycopg.connect(dsn, connect_timeout=5, sslmode="verify-full") as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout = '5s'")
        return db.execute("""
            SELECT count(*), count(v.embedding)
            FROM brain_index.state s
            JOIN brain_index.generations g ON g.id = s.generation
            JOIN brain_index.chunks c ON c.generation = g.id
            LEFT JOIN brain_index.vectors v
              ON v.profile = g.profile AND v.profile = c.profile AND v.content_hash = c.content_hash
            WHERE s.singleton
        """).fetchone()


def index_sample(config, jobs, target):
    """Reuse the local read-only role. Keep only coverage and time in the UI cache."""
    reader = config.with_name("semantic-reader.json")
    if not reader.is_file():
        return None
    now = datetime.now(timezone.utc)
    try:
        settings = private_settings(reader)
        branch = jobs.get("BRAIN_WIKI_BRANCH", jobs.get("BRAIN_GIT_BRANCH", "main"))
        if (settings["BRAIN_WIKI_REPO"].casefold() != jobs["BRAIN_WIKI_REPO"].casefold()
                or settings["BRAIN_WIKI_BRANCH"] != branch):
            return None
        with suppress(OSError, ValueError, TypeError, KeyError, AttributeError):
            last = json.loads(target.read_bytes())["index_health"]
            age = (now - datetime.fromisoformat(last["at"])).total_seconds()
            if 0 <= age < (3600 if "chunks" in last else 300):
                return last
        chunks, vectors = index_counts(settings["BRAIN_DREAM_SEMANTIC_DSN"])
        return {"at": now.isoformat(), "chunks": chunks, "vectors": vectors}
    except Exception:
        # Keep Git observation available during a database outage. Never log DSNs.
        return {"at": now.isoformat()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = private_settings(args.config)
    for name in ("BRAIN_GITHUB_APP_ID", "BRAIN_GITHUB_INSTALLATION_ID", "BRAIN_GITHUB_PRIVATE_KEY_FILE",
                 "BRAIN_RAW_REPO", "BRAIN_WIKI_REPO", "BRAIN_GIT_BRANCH", "BRAIN_RAW_BRANCH", "BRAIN_WIKI_BRANCH"):
        if name in settings:
            os.environ[name] = settings[name]
    with closing(GitStore.from_env("raw", read_only=True)) as raw, \
            closing(GitStore.from_env("wiki", read_only=True)) as wiki:
        report = measure(raw, wiki)
        try:
            from .raw_monitor import collect
            report["raw_dashboard"] = collect(raw, wiki, report, args.output, atomic_json,
                                              settings.get("BRAIN_MONITOR_TIMEZONE", "UTC"))
        except Exception as exc:
            # Dashboard failures must not block wiki revision verification.
            print(f"Raw metrics unavailable ({type(exc).__name__})", file=sys.stderr)
    sample = index_sample(args.config, settings, args.output)
    if sample is not None:
        report["index_health"] = sample
    publish(report, args.output)
    print(f"Pending Raw files: {report['pending_files']} of {report['eligible_files']}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Backlog observation failed ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(1) from None
