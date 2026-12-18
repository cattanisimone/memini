"""One fictional capture, a scripted model reply and a real citation check, entirely in memory."""
from __future__ import annotations

import json
import os

from .dreamer import run_once
from .dreamer_policy import STATE, markdown
from .gitstore import git_blob_id
from .wiki_index import Forget, chunks, parse_page, visible_pages


class _Snapshots:
    """Small in-memory implementation of the Git methods used by one Dreamer pass."""

    def __init__(self, repo, files):
        self.repo = repo
        self.trees = [files]

    def head(self):
        return f"{len(self.trees):040d}"

    def files(self, sha):
        return {k: git_blob_id(v) for k, v in self.trees[int(sha)-1].items()}

    def read(self, path, sha):
        return self.trees[int(sha)-1][path]

    def commit(self, sha, changes, message):
        self.trees.append({k: v for k, v in (self.trees[int(sha)-1] | changes).items() if v is not None})
        return self.head()


def demo():
    writer = "a" * 64
    key_hash = "b" * 64
    evidence = f"mcp/{writer}/{key_hash}"
    path = evidence + "/capture.json"
    page = "wiki/ocean/buoy.md"
    note = "The buoy samples at dawn because the weather station uses the sunset radio slot."
    record = {"version": 1, "writer": writer, "key_hash": key_hash, "kind": "note", "evidence_id": evidence,
              "payload": {"text": note}, "created_at": "2026-03-16T05:30:00Z"}
    raw = _Snapshots("aurora/raw", {path: json.dumps(record).encode()})
    wiki = _Snapshots("aurora/wiki", {})

    def scripted_reply(prompt):
        episode, = prompt["episodes"]
        key = episode["source"]["id"]
        text = json.loads(episode["text"])["text"]
        return {"actions": [{"op": "write", "path": page, "id": "tidal-buoy", "type": "observation",
                             "title": "Tidal buoy", "context": "ocean", "source_keys": [key],
                             "body": f"## Sampling\n\n{text} [^{key}]"}]}

    # Keep demo activity out of worker receipts and remote telemetry.
    switches = ("BRAIN_DREAM_RUN_RECEIPTS", "BRAIN_OTEL_ENABLED")
    previous = {key: os.environ.pop(key) for key in switches if key in os.environ}
    try:
        revision = run_once(raw, wiki, model=scripted_reply)["wiki_sha"]
    finally:
        os.environ.update(previous)
    content = wiki.read(page, revision)
    pages = visible_pages({page: parse_page(page, content)}, Forget.parse(None))
    passage = next((chunk for chunk in chunks(pages) if note in chunk.excerpt), None)
    meta, body = markdown(content)
    source, = meta["sources"]
    outcome = json.loads(wiki.read(STATE, revision))["processed"][path]["handling"]
    if (not passage or outcome != "referenced" or source["evidence_id"] != evidence or
            source["resource"] not in body or json.loads(raw.read(source["path"], source["sha"])) != record):
        raise RuntimeError("The offline citation check failed.")
    return {"mode": "offline demo", "question": "Why sample at dawn?", "excerpt": passage.excerpt,
            "page": page, "section": passage.anchor, "handling": outcome, "citation_verified": True}
