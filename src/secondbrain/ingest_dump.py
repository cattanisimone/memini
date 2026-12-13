"""Preserve an owner-supplied account ZIP and project supported evidence into private raw Git."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import sys
import tempfile
import zipfile

from .dump_projection import ProjectionError, claude_memory_account, member_kind, project_member
from .gitstore import Conflict, GitError, GitStore, git_blob_id
from .ingest import json_bytes
from .raw_layout import raw_write_path

BLOCK = 2 * 1024 * 1024
TEXT_CHARS = 200_000
BATCH_BYTES = 3 * 1024 * 1024
MAX_FILES = 100_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stage_record(db, provider, member, kind, key, text):
    identity = digest(key.encode())
    version = digest(text.encode())
    folder = f"extractors/account-dumps/{provider}/{kind}/{identity}/{version}"
    logical = f"account-dumps:{provider}:{kind}:{identity}"
    aliases = [logical]
    if provider == "claude" and kind == "conversation":
        aliases.append("claude-ai:" + key.replace("/", ":"))
    for i, start in enumerate(range(0, len(text), TEXT_CHARS)):
        part = f"{folder}/{i:06d}"
        path = part + "/evidence.md"
        data = text[start:start + TEXT_CHARS].encode()
        record = {"schema_version": 1, "extractor": "account-dumps", "provider": provider,
                  "kind": kind, "native_key": key, "logical_id": logical, "version_sha256": version,
                  "part": i, "documents": [{"path": path, "sha": git_blob_id(data),
                  "evidence_id": f"{logical}:{version}:{i}", "evidence_ids": aliases}]}
        db.execute("INSERT OR IGNORE INTO evidence VALUES (?,?,?)", (part, json_bytes(record), data))
        db.execute("INSERT OR IGNORE INTO origins VALUES (?,?)", (member, part))


def member_location(info, wrapper, provider):
    name = info.filename
    path = PurePosixPath(name)
    if ("\\" in name or name.startswith("/") or ".." in path.parts or info.is_dir()
            or "__MACOSX" in path.parts or stat.S_ISLNK(info.external_attr >> 16)):
        return False
    if claude_memory_account(provider, name):
        return True
    if wrapper and wrapper.casefold() in {"attachments", "assets", "uploads", "files"}:
        wrapper = None
    parents = path.parts[:-1]
    if parents and wrapper and parents[0] == wrapper:
        parents = parents[1:]
    return not parents or parents == (provider,)


def inspect_zip(path, provider, db, limit):
    report = {"provider": provider, "members": 0, "projected_members": 0, "archived_only_members": 0,
              "conversations": {"members": 0, "records": 0},
              "saved_memories": {"members": 0, "records": 0}}
    with zipfile.ZipFile(path) as archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        if len(entries) > MAX_FILES:
            raise ValueError("Too many archive members")
        prefixes = {PurePosixPath(i.filename).parts[0] for i in entries
                    if PurePosixPath(i.filename).parts and "__MACOSX" not in PurePosixPath(i.filename).parts}
        wrapper = next(iter(prefixes)) if len(prefixes) == 1 else None
        names = Counter(i.filename for i in entries)
        budget = 4 * limit
        for seq, info in enumerate(entries):
            name = info.filename
            kind = member_kind(provider, name) if member_location(info, wrapper, provider) else None
            reason, count = "unrecognized_or_attachment", 0
            stats = report["conversations" if kind == "conversation" else "saved_memories"]
            if kind:
                stats["members"] += 1
                if names[name] != 1:
                    reason = "ambiguous_member_name"
                elif info.flag_bits & 1:
                    reason = "encrypted"
                elif info.file_size > limit or info.file_size > budget:
                    reason = "projection_byte_limit"
                else:
                    budget -= info.file_size
                    db.execute("SAVEPOINT member")
                    try:
                        with archive.open(info) as reader:
                            for rec_kind, key, text in project_member(provider, name, reader):
                                stage_record(db, provider, seq, rec_kind, key, text)
                                count += 1
                    except (ProjectionError, UnicodeError, NotImplementedError):
                        db.execute("ROLLBACK TO member")
                        reason, count = "unsupported_member_format", 0
                    else:
                        reason = "projected" if count else "recognized_no_visible_records"
                        stats["records"] += count
                        report["projected_members"] += 1
                    finally:
                        db.execute("RELEASE member")
            report["members"] += 1
            if reason not in {"projected", "recognized_no_visible_records"}:
                report["archived_only_members"] += 1
            db.execute("INSERT INTO members VALUES (?,?)", (seq, json.dumps({
                "member": seq, "name": name, "bytes": info.file_size, "crc32": f"{info.CRC:08x}",
                "kind": kind, "projection": reason, "records": count}, ensure_ascii=False)))
    return report, any(claude_memory_account(provider, entry.filename) for entry in entries)


def jsonl_parts(lines):
    block = bytearray()
    for line in lines:
        encoded = (line + "\n").encode()
        if block and len(block) + len(encoded) > BLOCK:
            yield bytes(block)
            block.clear()
        block.extend(encoded)
    if block:
        yield bytes(block)


class Publisher:
    """Compare immutable blobs on every retry and publish each evidence/manifest pair together."""
    def __init__(self, raw):
        self.raw = raw
        self.commits = 0
        self.created = 0
        self.base = raw.head() if raw else None
        self.tree = raw.files(self.base) if raw else {}

    def put(self, files, message):
        if not self.raw:
            return
        for attempt in range(3):
            changes = {raw_write_path(p, self.tree): data for p, data in files.items()}
            expected = {p: git_blob_id(data) for p, data in changes.items()}
            pending = {p: data for p, data in changes.items() if p not in self.tree}
            if any(self.tree[p] != expected[p] for p in changes.keys() & self.tree.keys()):
                raise ValueError("Immutable account dump destination has different content")
            if not pending:
                return
            try:
                self.base = self.raw.commit(self.base, pending, message)
            except Conflict:
                if attempt == 2:
                    raise
                self.base = self.raw.head()
                self.tree = self.raw.files(self.base)
            else:
                self.tree.update(expected)
                self.commits += 1
                self.created += len(pending)
                return


def import_dump(path, provider, raw=None, *, member_limit=128 * 1024 * 1024):
    if provider not in {"chatgpt", "claude"} or member_limit <= 0:
        raise ValueError("Expected a supported provider and a positive projection limit")
    with tempfile.TemporaryDirectory(prefix="secondbrain-account-") as tmp:
        local = Path(tmp) / "source.zip"
        whole = hashlib.sha256()
        with Path(path).open("rb") as source, local.open("xb") as target:
            for chunk in iter(lambda: source.read(BLOCK), b""):
                whole.update(chunk)
                target.write(chunk)
        fingerprint = whole.hexdigest()
        root = f"archives/account-dumps/{provider}/{fingerprint}"
        with closing(sqlite3.connect(Path(tmp) / "records.sqlite3")) as db:
            db.executescript("""
                CREATE TABLE evidence (folder TEXT PRIMARY KEY, manifest BLOB NOT NULL, body BLOB NOT NULL);
                CREATE TABLE origins (member INTEGER, folder TEXT, PRIMARY KEY(member, folder));
                CREATE TABLE members (seq INTEGER PRIMARY KEY, data TEXT NOT NULL);
            """)
            report, has_account_memory = inspect_zip(local, provider, db, member_limit)
            pub = Publisher(raw)
            inventory = {}
            def save(path, data):
                dest = f"{root}/{path}"
                pub.put({dest: data}, "Preserve account dump source material")
                return {"path": dest, "bytes": len(data), "sha256": digest(data)}
            parts = []
            size = local.stat().st_size
            with local.open("rb") as source:
                for i, chunk in enumerate(iter(lambda: source.read(BLOCK), b"")):
                    name = "source.zip" if size <= BLOCK else f"source.zip.parts/{i:08d}"
                    parts.append(save(name, chunk))
            inventories = {
                "members": (row[0] for row in db.execute("SELECT data FROM members ORDER BY seq")),
                "evidence": (json.dumps({"member": member, "folder": folder})
                    for member, folder in db.execute("SELECT member,folder FROM origins ORDER BY member,folder")),
            }
            # Different projection limits or future decoder revisions must not collide with an earlier receipt.
            version = 2 if has_account_memory else 1
            view = f"views/v{version}-{member_limit}"
            for table, rows in inventories.items():
                inventory[table] = [save(f"{view}/{table}/{i:06d}.jsonl", data)
                                    for i, data in enumerate(jsonl_parts(rows))]
            source_record = {"version": 1, "provider": provider, "sha256": fingerprint,
                             "bytes": size, "parts": parts}
            pub.put({root + "/archive.json": json_bytes(source_record)}, "Record complete account export archive")
            batch = {}
            total = 0
            for folder, manifest, body in db.execute("SELECT * FROM evidence ORDER BY folder"):
                size = len(manifest) + len(body)
                if batch and (total + size > BATCH_BYTES or len(batch) >= 100):
                    pub.put(batch, "Materialize account export evidence")
                    batch, total = {}, 0
                batch[folder + "/manifest.json"] = manifest
                batch[folder + "/evidence.md"] = body
                total += size
            pub.put(batch, "Materialize account export evidence")
            receipt_path = root + "/" + view + "/receipt.json"
            receipt = {"version": version, "extractor": "account-dumps", "status": "complete",
                       "archive": root + "/archive.json", "archive_sha256": fingerprint,
                       "provider_state_coverage": "unverified", "member_limit_bytes": member_limit,
                       "inventory": inventory, **report}
            pub.put({receipt_path: json_bytes(receipt)}, "Complete one-shot account dump intake")
            return {**report, "archive_sha256": fingerprint, "receipt_path": receipt_path,
                    "published": raw is not None, "commits": pub.commits, "created_files": pub.created}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("chatgpt", "claude"))
    parser.add_argument("zip", type=Path)
    parser.add_argument("--publish", action="store_true", help="commit to the configured private raw repository")
    parser.add_argument("--max-member-mib", type=int, default=128,
                        help="maximum uncompressed size per projected member; cumulative limit is four times this value")
    args = parser.parse_args()
    raw = None
    try:
        if args.publish:
            raw = GitStore.from_env("raw")
        print(json.dumps(import_dump(args.zip, args.provider, raw,
                                    member_limit=args.max_member_mib * 1024 * 1024), sort_keys=True))
    except (OSError, KeyError, ValueError, GitError, sqlite3.Error, zipfile.BadZipFile) as exc:
        print(f"Account dump intake stopped ({type(exc).__name__}). Retry the same ZIP after correction.",
              file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if raw:
            raw.close()


if __name__ == "__main__":
    main()
