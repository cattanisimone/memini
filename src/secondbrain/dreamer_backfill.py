"""Resumable metadata-only classification using the existing Dreamer subscription.

Each successful batch is an atomic wiki commit. No raw checkpoint, body,
navigation, redirect, or source metadata is modified. A new trusted forget
control stops this maintenance run so the normal Dreamer can process it.
"""
from __future__ import annotations

import argparse
import copy
import fcntl
import json
import os
import subprocess
import time
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

import yaml

from . import telemetry
from .dreamer import read_record, wiki_snapshot, pin_inputs, local_lock
from .dreamer_inputs import collect_requests
from .dreamer_model import call_model
from .dreamer_policy import (FORGET, STATE, classification_catalog,
                             classification_owner_managed, expand_forget,
                             markdown, page_id, wiki_path)
from .dreamer_publish import apply_classification, ProposalRejected
from .gitstore import Conflict, GitStore, git_blob_id
from .supervisor import DEFAULT_STATE, private_settings


class PendingForget(ValueError):
    """The ordinary Dreamer must publish pending erasures first."""


def pending(pages):
    return [path for path, (meta, _) in sorted(pages.items())
            if not path.endswith("/index.md") and meta.get("type") != "index"
            and "classification" not in meta and not classification_owner_managed(meta)]


def page_context(path, meta, body):
    # Bound input while retaining both ends of a long page. Classification
    # never uses raw evidence, past diffs, or provider/tool credentials.
    limit = 8000
    truncated = len(body) > limit
    if truncated:
        body = body[:6000] + "\n[... bounded excerpt ...]\n" + body[-2000:]
    return {"path": path, "id": page_id(path, meta), "editable": True,
            "title": meta.get("title") or Path(path).stem,
            "type": meta.get("type"), "context": meta.get("context"),
            "body": body, "truncated": truncated}


def classification_bytes(original, action):
    meta, body = markdown(original)
    if "classification" in meta or classification_owner_managed(meta):
        raise Conflict("Classification is no longer pending")
    before = copy.deepcopy(meta)
    apply_classification(action, meta)
    if "classification" not in meta:
        raise ValueError("Classification not published")
    # Render only the YAML header. In particular do not use render(), which
    # normalizes body whitespace. Preserve a BOM and the exact body bytes.
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    result = bom + ("---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
                    + "---\n").encode() + body.encode()
    after, checked_body = markdown(result)
    if checked_body != body or {k: v for k, v in after.items()
            if k not in {"classification", "dreamer_classification_sha256"}} != before:
        raise ValueError("Metadata-only publication invariant failed")
    return result


def check_forget(raw, raw_sha, raw_files, wiki, wiki_sha, files, pages, writers):
    state = read_record(wiki, wiki_sha, files, STATE, {"version": 1})
    ledger = read_record(wiki, wiki_sha, files, FORGET, {"version": 1, "entries": []})
    entries = copy.deepcopy(ledger["entries"])
    collect_requests(raw, raw_sha, raw_files, state, entries, set(writers))
    if entries != ledger["entries"] or expand_forget(entries, pages):
        raise PendingForget("Pending forget control; ordinary Dreamer takes priority")


def run_batch(raw, wiki, *, model=call_model, batch_size=24, writers=(), blobs=None):
    if not 1 <= batch_size <= 32:
        raise ValueError("classification batch size must be 1..32")
    blobs = {} if blobs is None else blobs
    with telemetry.span("dreamer.snapshot"):
        wiki_sha, raw_sha = wiki.head(), raw.head()
        files, raw_files = wiki.files(wiki_sha), raw.files(raw_sha)
        pages = wiki_snapshot(wiki, wiki_sha, files, blobs)
        check_forget(raw, raw_sha, raw_files, wiki, wiki_sha, files, pages, writers)
        paths = pending(pages)
    selected = paths[:batch_size]
    if not selected:
        return {"published": 0, "pending": 0, "wiki_sha": wiki_sha}
    payload = {"mode": "classification-backfill", "raw_commit": raw_sha,
               "wiki_commit": wiki_sha, "episodes": [],
               "wiki_pages": [page_context(p, *pages[p]) for p in selected],
               "classification_catalog": classification_catalog(pages)}
    if wiki.head() != wiki_sha:
        raise Conflict("Wiki advanced before classification inference")
    pin_inputs(raw, raw_sha, raw_files, set(writers))
    with telemetry.span("dreamer.model"):
        response = model(payload)
    with telemetry.span("dreamer.validate"):
        if not isinstance(response, dict) or set(response) != {"actions"}:
            raise ValueError("Expected only a classification action list")
        actions = response["actions"]
        if not isinstance(actions, list) or len(actions) != len(selected):
            raise ValueError("Expected one classification action per selected page")
        updates = {}
        for action in actions:
            if (not isinstance(action, dict) or set(action) != {"op", "path", "id", "classification"}
                    or action["op"] != "classify"):
                raise ValueError("Only metadata classification actions are permitted")
            path = wiki_path(action["path"])
            if path not in selected or path in updates or action["id"] != page_id(path, pages[path][0]):
                raise ValueError("Invalid classification target or identity")
            original = blobs[files[path]]
            updates[path] = classification_bytes(original, action)
        if set(updates) != set(selected):
            raise ValueError("Incomplete classification batch")
    with telemetry.span("dreamer.publish"):
        pin_inputs(raw, raw_sha, raw_files, set(writers))
        revision = wiki.commit(wiki_sha, updates, f"Dreamer: classify {len(updates)} pending wiki pages")
        for data in updates.values():
            blobs[git_blob_id(data)] = data
    return {"published": len(updates), "pending": len(paths) - len(updates), "wiki_sha": revision}


def run_backfill(raw, wiki, *, model=call_model, batch_size=24, writers=(),
                 batch_lock=nullcontext, pause=0, retries=2):
    if not 1 <= batch_size <= 32 or not 0 <= retries <= 5:
        raise ValueError("Invalid classification batch or retry limit")
    blobs = {}
    total = batches = 0
    size = batch_size
    while True:
        result = None
        for attempt in range(retries + 1):
            try:
                with batch_lock(), telemetry.run(dry_run=False, kind="classification-backfill") as monitor, telemetry.span("dreamer.attempt"):
                    result = run_batch(raw, wiki, model=model, batch_size=size, writers=writers, blobs=blobs)
                    telemetry.annotate_summary(result, monitor)
                break
            except PendingForget:
                raise
            except Conflict:
                if attempt == retries:
                    raise
            except (ProposalRejected, ValueError, subprocess.TimeoutExpired) as exc:
                if attempt == retries or isinstance(exc, subprocess.TimeoutExpired):
                    if size == 1:
                        raise
                    size = max(1, size // 2)
                    print(json.dumps({"job": "classification-backfill", "status": "reduce-batch",
                                      "batch_size": size, "error_class": type(exc).__name__}), flush=True)
                    break
        if result is None:
            continue
        total += result["published"]
        batches += bool(result["published"])
        print(json.dumps({"job": "classification-backfill", **result,
                          "published_total": total, "batches": batches}, sort_keys=True), flush=True)
        if result["published"] == 0:
            return {"published": total, "pending": 0, "batches": batches, "wiki_sha": result["wiki_sha"]}
        # Release both Dreamer locks between batches. The scheduled job and
        # deployer may acquire them before the next classification pass.
        if pause:
            time.sleep(pause)


@contextmanager
def maintenance_lock(state):
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (state / "supervisor-dreamer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with local_lock():
            yield


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--batch-size", type=int, default=24)
    args = parser.parse_args(argv)
    os.umask(0o077)
    os.environ.update(private_settings(args.config.expanduser()))
    state = args.state.expanduser()
    writers = [w.strip() for w in os.getenv("BRAIN_FORGET_WRITERS", "").split(",") if w.strip()]
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        # A separate lock prevents duplicate maintenance loops, but never
        # interferes with the normal supervisor's per-batch lock.
        with (state / "classification-backfill.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps({"job": "classification-backfill", "status": "started"}), flush=True)
            with closing(GitStore.from_env("raw", read_only=True, wait_for_rate_limit=True)) as raw, \
                    closing(GitStore.from_env("wiki", wait_for_rate_limit=True)) as wiki:
                run_backfill(raw, wiki, batch_size=args.batch_size, writers=writers,
                             batch_lock=lambda: maintenance_lock(state), pause=2)
            print(json.dumps({"job": "classification-backfill", "status": "completed"}), flush=True)
    except PendingForget:
        # The normal worker owns forget publication; never ingest or write
        # a forget command from this maintenance path.
        print(json.dumps({"job": "classification-backfill", "status": "paused-for-forget"}), flush=True)
        return 2
    except Exception as exc:
        # No model output, private paths or source material in the logs.
        print(json.dumps({"job": "classification-backfill", "status": "stopped",
                          "error_class": type(exc).__name__}), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
