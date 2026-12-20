"""Import paired Markdown exports from the private memini-imports archive.

Every published batch is immutable. A corrected pair produces a new version.
The importer owns the paired export and its state in the raw ChatGPT directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

import yaml

from .gitstore import Conflict, GitError, GitStore
from .raw_layout import PAIRED_IMPORT_ID, raw_write_path


ROOT = f"extractors/{PAIRED_IMPORT_ID}"
STATE = f"{ROOT}/state.json"
UPSTREAM_STATE = "metadata/extraction-state.json"
EXPORT = re.compile(r"^exports/(\d{4}/\d{2}/\d{2})/(conversations|memories)_([^/]+)\.md$")
LOCAL_ID = re.compile(r"(?<![\w#])([CM]\d{1,5})(?!\w)")


class ImportError(ValueError):
    """The source or durable cursor violates the import format."""


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


@dataclass
class Batch:
    day: str
    stamp: str
    files: dict[str, str]

    @property
    def key(self) -> str:
        return f"{self.day}/{self.stamp}"


def discover(tree: dict[str, str]) -> list[Batch]:
    batches: dict[tuple[str, str], Batch] = {}
    for path in sorted(tree):
        match = EXPORT.fullmatch(path)
        if not match:
            continue
        day, kind, stamp = match.groups()
        date.fromisoformat(day.replace("/", "-"))
        batch = batches.setdefault((day, stamp), Batch(day, stamp, {}))
        batch.files[kind] = path
    for batch in batches.values():
        sidecar = f"metadata/relationships/{batch.day.replace('/', '-')}.json"
        if sidecar in tree:
            batch.files["relationships"] = sidecar
    return list(batches.values())


def frontmatter(data: bytes) -> tuple[dict, str]:
    text = data.decode("utf-8-sig")
    if "\x00" in text:
        raise ImportError("A Markdown source contains binary data")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."}), None)
    if end is None:
        raise ImportError("Unterminated Markdown frontmatter")
    try:
        meta = yaml.safe_load("\n".join(lines[1:end])) or {}
    except yaml.YAMLError:
        raise ImportError("Invalid Markdown frontmatter") from None
    if not isinstance(meta, dict):
        raise ImportError("Expected a mapping in Markdown frontmatter")
    return meta, "\n".join(lines[end + 1:])


def state_at(raw: GitStore, sha: str) -> dict:
    try:
        value = json.loads(raw.read(raw_write_path(STATE, raw.files(sha)), sha))
    except FileNotFoundError:
        return {"version": 1, "batches": {}, "last_reconciled_source_commit": None}
    if not isinstance(value, dict) or value.get("version") != 1 or not isinstance(value.get("batches"), dict):
        raise ImportError("Unsupported or damaged importer state; refusing to overwrite it")
    return value


def source_watermark(source: GitStore, sha: str, tree: dict[str, str]) -> dict:
    if UPSTREAM_STATE not in tree:
        return {}
    state = json.loads(source.read(UPSTREAM_STATE, sha))
    if not isinstance(state, dict):
        raise ImportError("Expected a mapping in upstream extraction state")
    fields = ("bootstrap_start_at", "last_successful_extraction_at", "last_window_end_at",
              "last_export_id", "overlap_hours")
    return {key: state[key] for key in fields if key in state}


def batch_digest(batch: Batch, tree: dict[str, str]) -> str:
    inputs = {path: tree[path] for path in batch.files.values()}
    return hashlib.sha256(json_bytes(inputs)).hexdigest()


def prepare(source: GitStore, sha: str, tree: dict[str, str], batch: Batch, fingerprint: str,
            previous: dict) -> tuple[str, str, dict[str, bytes]]:
    prefix = f"{ROOT}/chatgpt/{batch.day}/{fingerprint[:32]}"
    changes: dict[str, bytes] = {}
    documents = []
    identifiers = set()
    parsed = {}
    for kind in ("conversations", "memories"):
        path = batch.files[kind]
        data = source.read(path, sha)
        meta, body = frontmatter(data)
        export_id = meta.get("export_id")
        if export_id is not None:
            if not isinstance(export_id, str) or not export_id.strip() or len(export_id) > 250 or "#" in export_id:
                raise ImportError("Invalid export_id in a Markdown source")
            identifiers.add(export_id)
        parsed[kind] = (path, data, meta, body)
    if len(identifiers) > 1:
        raise ImportError("Paired Markdown files claim different export IDs")
    export_id = next(iter(identifiers), f"chatgpt:{batch.day}:{batch.stamp}")
    for kind, (path, data, meta, body) in parsed.items():
        dest = f"{prefix}/{PurePosixPath(path).name}"
        changes[dest] = data
        letter = "C" if kind == "conversations" else "M"
        ids = sorted({f"{export_id}#{v}" for v in LOCAL_ID.findall(body) if v.startswith(letter)})
        documents.append({
            "kind": kind, "path": dest, "source_path": path, "sha": tree[path],
            "evidence_id": f"{export_id}#{kind}", "evidence_ids": ids,
            "metadata": {key: str(meta[key]) for key in
                         ("schema_version", "extracted_at", "timezone", "window_start_at",
                          "window_end_at", "source", "coverage", "previous_export_id")
                         if key in meta and meta[key] is not None},
        })
    sidecar = batch.files.get("relationships")
    relationship_metadata = None
    if sidecar:
        data = source.read(sidecar, sha)
        json.loads(data.decode("utf-8-sig"))
        dest = f"{prefix}/relationships.json"
        changes[dest] = data
        relationship_metadata = {"path": dest, "source_path": sidecar, "sha": tree[sidecar]}
    manifest = {
        "version": 1, "extractor": PAIRED_IMPORT_ID, "channel": "chatgpt",
        "export_id": export_id, "export_id_fallback": not identifiers,
        "source_repo": source.repo, "source_commit": sha, "source_batch": batch.key,
        "coverage": "partial_unverified", "documents": documents, "fingerprint": fingerprint,
        "relationships": relationship_metadata, "supersedes": previous.get("path"),
    }
    changes[f"{prefix}/manifest.json"] = json_bytes(manifest)
    return prefix, export_id, changes


def reconcile(source: GitStore, raw: GitStore, *, max_batches: int, dry_run: bool) -> dict:
    if max_batches < 1:
        raise ValueError("max_batches must be positive")
    source_sha = source.head()
    raw_sha = raw.head()
    tree = source.files(source_sha)
    batches = discover(tree)
    state = state_at(raw, raw_sha)
    if state.get("source_repo", source.repo) != source.repo:
        raise ImportError("Importer state belongs to another repository")
    state["source_repo"] = source.repo
    watermark = source_watermark(source, source_sha, tree)
    imported = pending = remaining = 0

    def publish(updates: dict[str, bytes], message: str) -> None:
        nonlocal raw_sha
        if dry_run:
            return
        if source.head() != source_sha:
            raise Conflict("Source advanced during import")
        tree = raw.files(raw_sha)
        changes = {raw_write_path(path, tree): data for path, data in updates.items()}
        raw_sha = raw.commit(raw_sha, changes, message)

    for batch in batches:
        if not {"conversations", "memories"}.issubset(batch.files):
            pending += 1
            continue
        fingerprint = batch_digest(batch, tree)
        prior = state["batches"].get(batch.key, {})
        if prior.get("fingerprint") == fingerprint:
            continue
        if imported >= max_batches:
            remaining += 1
            continue
        path, export_id, files = prepare(source, source_sha, tree, batch, fingerprint, prior)
        # Reappearing historical versions reuse the immutable batch at its original path.
        existing_manifest = f"{path}/manifest.json"
        raw_tree = raw.files(raw_sha)
        manifest_path = raw_write_path(existing_manifest, raw_tree)
        if manifest_path in raw_tree:
            previous_bytes = raw.read(manifest_path, raw_sha)
            saved = json.loads(previous_bytes)
            if saved.get("fingerprint") != fingerprint:
                raise ImportError("Historical batch path collision")
            files[existing_manifest] = previous_bytes
        state["batches"][batch.key] = {"fingerprint": fingerprint, "path": path, "export_id": export_id}
        state["progress_source_commit"] = source_sha
        files[STATE] = json_bytes(state)
        publish(files, "Import paired ChatGPT evidence")
        imported += 1

    # A missing partner is revisited on every run. Never conflate this cursor with
    # the source extractor's independent, overlapping 48-hour observation window.
    if not remaining and not pending:
        state["last_reconciled_source_commit"] = source_sha
        state["source_watermark"] = watermark
        publish({STATE: json_bytes(state)}, "Record reconciled ChatGPT source revision")
    return {"source_commit": source_sha, "imported": imported, "pending_pairs": pending,
            "remaining_pairs": remaining, "dry_run": dry_run}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="inspect and validate without publishing")
    parser.add_argument("--max-batches", type=int, default=20)
    options = parser.parse_args()
    source, raw = GitStore.from_env("source"), GitStore.from_env("raw")
    try:
        for attempt in range(3):
            try:
                result = reconcile(source, raw, max_batches=options.max_batches, dry_run=options.dry_run)
                print(json.dumps(result, sort_keys=True))
                return
            except Conflict:
                if attempt == 2:
                    raise
    except (GitError, ValueError, UnicodeError) as exc:
        print(f"Import stopped ({type(exc).__name__}); no incomplete batch was published.",
              file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        source.close()
        raw.close()


if __name__ == "__main__":
    main()
