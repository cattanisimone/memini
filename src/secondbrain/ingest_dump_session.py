"""Import original account-export ZIPs and link their completed receipts in private raw Git."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import zipfile

from .gitstore import Conflict, GitError, GitStore
from .ingest import json_bytes
from .ingest_dump import BLOCK, import_dump

TOTAL_FIELDS = ("bytes", "zip_members", "archived_only_members",
                "conversation_message_records", "saved_memory_records")


def fingerprint(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(BLOCK), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def publish_receipt(raw, path, receipt):
    for attempt in range(3):
        head = raw.head()
        try:
            existing = json.loads(raw.read(path, head))
        except FileNotFoundError:
            try:
                revision = raw.commit(head, {path: json_bytes(receipt)}, "Complete account export session")
                return receipt, revision
            except Conflict:
                if attempt == 2:
                    raise
                continue
        if not isinstance(existing, dict):
            raise ValueError("Invalid stored session receipt")
        original_date = existing.get("intake_date_utc")
        if not isinstance(original_date, str) or date.fromisoformat(original_date).isoformat() != original_date:
            raise ValueError("Invalid stored session date")
        expected = {**receipt, "intake_date_utc": original_date}
        if json_bytes(existing) != json_bytes(expected):
            raise ValueError("Existing session receipt differs from the verified archives or account context")
        return existing, head


def import_session(paths, provider, account_context, raw=None):
    if provider not in {"claude", "chatgpt"} or not isinstance(account_context, str) or not account_context.strip():
        raise ValueError("Provide the provider and account context for this export")
    inputs = sorted((Path(p) for p in paths), key=lambda p: p.name)
    if not inputs or len({p.name for p in inputs}) != len(inputs):
        raise ValueError("A session requires ZIPs with distinct original filenames")
    expected = {p: fingerprint(p) for p in inputs}
    identities = [[p.name, expected[p][0]] for p in inputs]
    serialized = json.dumps(identities, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    session_id = hashlib.sha256(serialized).hexdigest()
    prefix = f"archives/account-dumps/{provider}"
    receipt_path = f"{prefix}/sessions/{session_id}/receipt.json"

    archives = []
    for path in inputs:
        sha, size = expected[path]
        result = import_dump(path, provider, raw)
        if result["archive_sha256"] != sha:
            raise ValueError("A ZIP changed during intake. Retry with the original files")
        archives.append({
            "original_name": path.name, "bytes": size, "sha256": sha,
            "archive": f"{prefix}/{sha}/archive.json", "receipt": result["receipt_path"],
            "zip_members": result["members"], "archived_only_members": result["archived_only_members"],
            "conversation_message_records": result["conversations"]["records"],
            "saved_memory_records": result["saved_memories"]["records"],
        })

    if any(fingerprint(path) != expected[path] for path in inputs):
        raise ValueError("A ZIP changed during intake. Retry with the original files")
    receipt = {
        "version": 1, "provider": provider, "account_context": account_context,
        "status": "complete", "session_id": session_id,
        "intake_date_utc": datetime.now(timezone.utc).date().isoformat(),
        "archive_count": len(archives),
        "totals": {field: sum(archive[field] for archive in archives) for field in TOTAL_FIELDS},
        "archives": archives,
    }
    revision = None
    if raw is not None:
        receipt, revision = publish_receipt(raw, receipt_path, receipt)
    return {"published": raw is not None, "receipt_path": receipt_path,
            "verified_at_commit": revision, "receipt": receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("chatgpt", "claude"))
    parser.add_argument("--account-context", required=True, help="account label, such as personal")
    parser.add_argument("zips", nargs="+", type=Path, help="original ZIP files for this export")
    parser.add_argument("--publish", action="store_true", help="publish to the configured private raw repository")
    args = parser.parse_args()
    raw = None
    try:
        if args.publish:
            raw = GitStore.from_env("raw")
        print(json.dumps(import_session(args.zips, args.provider, args.account_context, raw),
                         ensure_ascii=False, sort_keys=True))
    except (OSError, KeyError, ValueError, GitError, sqlite3.Error, zipfile.BadZipFile) as exc:
        print(f"Account dump session stopped ({type(exc).__name__}). Check the original ZIPs, account label "
              "and previous receipts before retrying.", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if raw is not None:
            raw.close()


if __name__ == "__main__":
    main()
