"""Maintain the wiki and resume pending evidence from the Git checkpoint."""
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from contextlib import closing, contextmanager, nullcontext
from functools import partial
from pathlib import Path

from . import dreamer_reflection as reflection
from . import dreamer_policy as policy
from . import dreamer_notes, dreamer_profile, telemetry
from .dreamer_inputs import (
    collect_evidence, collect_requests, context_pages, evidence_units, raw_paths, record_handling,
    scheduled_batch_size,
)
from .dreamer_model import INSTRUCTIONS, call_model, render_prompt
from .dreamer_entities import is_owner, review_profiles
from .dreamer_policy import FORGET, REDIRECTS, STATE, expand_forget, markdown, packed, render, classification_catalog
from .dreamer_policy import prune_relations
from .dreamer_projects import expand_project_targets, model_actions
from .dreamer_graph import WikiLookups
from .dreamer_semantic import SemanticCandidates
from .project_reader import ProjectReader
from .project_providers import ProjectRouter
from .dreamer_publish import ProposalRejected, apply_actions, manual_body, refresh_navigation, resolve_redirect
from .gitstore import Conflict, GitError, GitStore
from .raw_layout import raw_path_aliases


def read_record(repo, revision, files, path, empty):
    if path not in files:
        return copy.deepcopy(empty)
    value = json.loads(repo.read(path, revision))
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError(f"unrecognized control format at {path}")
    return value


def patch_record(changes, path, before, after):
    if before != after:
        changes[path] = packed(after)


def pin_inputs(raw, initial, initial_files, writers):
    current = raw.head()
    if current == initial:
        return
    current_files = raw.files(current)
    # A model pass may finish against its pinned evidence when only fresh notes
    # arrived. Edits, deletions, manifests and trusted forget controls need replay.
    for path in initial_files.keys() | current_files.keys():
        if initial_files.get(path) == current_files.get(path):
            continue
        pieces = path.split("/")
        if (path in initial_files or len(pieces) != 4 or pieces[0] != "mcp"
                or pieces[3] != "capture.json"):
            raise Conflict("raw advanced while preparing a revision")
        if pieces[1] in writers:
            capture = json.loads(raw.read(path, current))
            if capture.get("kind") == "forget":
                raise Conflict("new forget control requires a fresh snapshot")
    if raw.head() != current:
        raise Conflict("raw advanced during publication validation")


def local_wiki_cache(checkout):
    """Reuse local mirror bytes only under their content-derived Git blob IDs."""
    try:
        archived = subprocess.check_output(
            ["git", "-C", str(checkout), "archive", "HEAD", "wiki"],
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, timeout=20, stderr=subprocess.DEVNULL,
        )
        with tarfile.open(fileobj=io.BytesIO(archived), mode="r:") as archive:
            blobs = {}
            for member in archive:
                if not member.isfile() or not member.name.endswith(".md"):
                    continue
                payload = archive.extractfile(member).read()
                object_id = hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest()
                blobs[object_id] = payload
            return blobs
    except (OSError, subprocess.SubprocessError, tarfile.TarError):
        return {}


def wiki_snapshot(wiki, sha, files, blobs):
    """Reuse verified Git bytes while they still belong to the current wiki tree."""
    pages = {path: blob for path, blob in files.items()
             if path.startswith("wiki/") and path.endswith(".md")}
    for stale in blobs.keys() - set(pages.values()):
        del blobs[stale]
    result = {}
    for path, blob in pages.items():
        if blob not in blobs:
            blobs[blob] = wiki.read(path, sha)
        result[path] = markdown(blobs[blob])
    return result


def page_review(rows, originals, files, state):
    """Offer one outstanding check inside the existing, fully editable window."""
    receipts = state.get("page_reviews", {})
    for i, row in enumerate(rows):
        path = row["path"]
        meta, body = originals[path]
        if (not row["editable"] or not row["sources"] or not meta.get("dreamer_body_sha256")
                or path.endswith("/index.md") or meta.get("reflection_stamp") or is_owner(path, meta)
                or manual_body(meta, body)):
            continue
        previous = max(policy.revision_of(meta), policy.revision_of(receipts.get(files[path])))
        for revision, kinds, focus in policy.PAGE_REVISIONS:
            if previous < revision and row["type"] in kinds:
                return {"page": i, "from": previous, "to": revision, "focus": focus}


def record_page_reviews(result, payload, originals, pages, files, state):
    """Only generation changes the page. A confirmed no-op belongs to its exact Git blob."""
    for action in result["actions"]:
        if action["op"] != "write":
            continue
        path = action["path"]
        meta, body = pages[path]
        before = originals.get(action.get("from", path), ({}, ""))[0]
        if meta.get("type") != "index" and meta["dreamer_body_sha256"] != before.get("dreamer_body_sha256"):
            revision = max((rev for rev, kinds, _ in policy.PAGE_REVISIONS if meta["type"] in kinds), default=0)
            pages[path] = {**meta, **policy.generation(revision)}, body
    check = payload.get("page_review")
    if check and result.get("review") == "unchanged":
        path = payload["wiki_pages"][check["page"]]["path"]
        if pages.get(path) == originals[path]:
            state.setdefault("page_reviews", {})[files[path]] = policy.generation(check["to"])


def run_once(raw, wiki, *, model=call_model, projects=None, dry_run=False, writers=(),
             batch_size=4, chunk_chars=5500, page_limit=6, body_limit=16000,
             topic_review=False, review_when_idle=True, guidance="", validation_feedback=(), wiki_blobs=None, review_path=None, semantic=None):
    with telemetry.run(dry_run=dry_run) as monitor, telemetry.span("dreamer.attempt"):
        result = _pass(raw, wiki, model=model, projects=projects, dry_run=dry_run, writers=writers,
                       batch_size=batch_size, chunk_chars=chunk_chars, page_limit=page_limit,
                       body_limit=body_limit, topic_review=topic_review, review_when_idle=review_when_idle, guidance=guidance,
                       validation_feedback=validation_feedback, wiki_blobs=wiki_blobs, review_path=review_path, semantic=semantic)
        telemetry.annotate_summary(result, monitor)
        return result


def _pass(raw, wiki, *, model, projects, dry_run, writers, batch_size, chunk_chars, page_limit,
          body_limit, topic_review, review_when_idle, guidance, validation_feedback, wiki_blobs, review_path, semantic):
    if not ((batch_size is None or 1 <= batch_size <= 16) and 256 <= chunk_chars <= 16000
            and 2 <= page_limit <= 16 and 256 <= body_limit <= 24000):
        raise ValueError("invalid Dreamer batch or context bounds")
    with telemetry.span("dreamer.snapshot"):
        raw_sha, wiki_sha = raw.head(), wiki.head()
        raw_files, wiki_files = raw.files(raw_sha), wiki.files(wiki_sha)
        state_before = read_record(wiki, wiki_sha, wiki_files, STATE, {"version": 1})
        state = copy.deepcopy(state_before)
        if batch_size is None:
            batch_size = scheduled_batch_size(raw_files, state)
        forget_before = read_record(wiki, wiki_sha, wiki_files, FORGET, {"version": 1, "entries": []})
        forget = copy.deepcopy(forget_before)
        links_before = read_record(wiki, wiki_sha, wiki_files, REDIRECTS, {"version": 1, "paths": {}})
        links = copy.deepcopy(links_before)
        originals = wiki_snapshot(wiki, wiki_sha, wiki_files, {} if wiki_blobs is None else wiki_blobs)
    pages = dict(originals)
    entries = forget["entries"]
    with telemetry.span("dreamer.evidence"):
        collect_requests(raw, raw_sha, raw_files, state, entries, set(writers))
        # Preserve a content fingerprint even when the owner forgets an episode
        # before it has generated a page. An exact payload replay then stays suppressed.
        new_requests = entries[len(forget_before["entries"]):]
        outcome_keys = {}
        if new_requests:
            for path in raw_paths(raw_files):
                _, units = evidence_units(raw, raw_sha, raw_files, path)
                for _, _, source in units:
                    keys = {*raw_path_aliases(path), *source["evidence_ids"], *source["origin_ids"],
                            source["fingerprint"]}
                    record = state.get("processed", {}).get(path, {})
                    if "handling" in record and record["version"].split(":")[0] == raw_files[path]:
                        outcome_keys[path] = keys
                    for request in new_requests:
                        if keys.intersection(request["evidence_ids"]):
                            request["evidence_ids"] = sorted({
                                *request["evidence_ids"], source["fingerprint"], *source["origin_ids"]})
    for request in new_requests:
        # A previous permalink is a durable reference to today's canonical page.
        paths = set(request["paths"])
        request["paths"] = sorted(paths | {resolve_redirect(path, links["paths"]) for path in paths})
    expand_project_targets(entries)
    removed = expand_forget(entries, pages)
    for path in removed:
        del pages[path]
    prune_relations(pages, {pid for entry in entries for pid in entry["page_ids"]})
    for request in entries:
        paths = set(request["paths"])
        # Old paths pointing to a suppressed destination remain suppressed too.
        for old, new in list(links["paths"].items()):
            if old in paths or new in paths:
                paths.add(old)
                del links["paths"][old]
        request["paths"] = sorted(paths)

    # Erasure is a separate, deterministic and autonomous publication. It takes
    # precedence even when a model provider is offline or returns malformed JSON.
    forget_pass = forget != forget_before or bool(removed)
    lookup = {}
    if forget_pass:
        state.pop("daily_lookup", None)
        state.pop("event_cursor", None)
        state.pop("event_turn", None)
    if forget_pass:
        # Page withdrawals may also suppress repeated payloads under other IDs.
        # Reuse the pinned scan above. Drop uncheckable labels, retain offsets.
        denied = {key for entry in entries for key in entry["evidence_ids"]}
        for path, record in state.get("processed", {}).items():
            if "handling" in record and (path not in outcome_keys or outcome_keys[path] & denied):
                del record["handling"]
    rows = []
    graph = None
    consulted_projects = False
    note_key, batches, reviewed = None, [], []
    if not forget_pass:
        if guidance and model is call_model:
            model = partial(call_model, guidance=guidance)
        with telemetry.span("dreamer.evidence"):
            rows = collect_evidence(raw, raw_sha, raw_files, state, entries, batch_size, chunk_chars)
            wiki_rows = []
            if rows or review_when_idle:
                from datetime import date
                from .dreamer_state import recall, review_target, stale_keys
                target = None
                if not rows and not validation_feedback and page_limit > 1:
                    target = review_target(pages, raw_files, state, date.today(), body_limit)
                from . import dreamer_events
                seed = [dict(pages[target][0], editable=True)] if target else []
                prior, lookup = recall(raw, raw_sha, raw_files, state, entries, rows, seed, discover=True)
                plans, event_paths = dreamer_events.prepare(pages, rows, prior)
                candidate_lookup = None
                if semantic is not None and pages:
                    forget_hash = hashlib.sha256(wiki.read(FORGET, wiki_sha) if FORGET in wiki_files else b"").hexdigest()
                    candidate_lookup = lambda seeds: semantic.candidates(pages, wiki_files, forget_hash, rows, seeds)
                if review_path and not rows and not validation_feedback:
                    note_key = dreamer_notes.scope(raw, raw_sha, wiki, wiki_files, page_limit, body_limit, writers)
                    fingerprint = projects.fingerprint if isinstance(projects, ProjectRouter) else ""
                    if guidance or fingerprint:
                        note_key = hashlib.sha256((note_key + guidance + fingerprint).encode()).hexdigest()
                    batches = dreamer_notes.read(review_path, note_key)
                wiki_rows, editable, sources = context_pages(
                    pages, wiki_sha, wiki, state, rows + prior, page_limit, body_limit, blocked=bool(entries),
                    requested_paths=[item["path"] for item in validation_feedback
                                     if item["rule"] in ("page_not_editable", "title_collision", "event_collision")]
                                    + ([target] if target else []) + event_paths,
                    candidate_lookup=candidate_lookup,
                    covered={page for batch in batches for page in batch["pages"]})
                for page in wiki_rows:
                    if page.get("type") in ("todo", "event"):
                        page["unavailable_sources"] = stale_keys(page, raw_files)
                sources.update((row["source"]["id"], row["source"]) for row in rows + prior)
        if rows or wiki_rows or (review_when_idle and plans):
            payload = {"raw_commit": raw_sha, "wiki_commit": wiki_sha,
                       "episodes": rows, "wiki_pages": wiki_rows,
                       "classification_catalog": classification_catalog(pages),
                       "mode": "ingest-and-review" if rows else "periodic-organization"}
            if plans:
                payload["event_reviews"] = list(dreamer_events.reviews(plans, wiki_rows))
                lookup["event_checks"] = len(plans)
            if target:
                payload["task_review"] = target
            if prior:
                payload["prior_evidence"] = prior
            if lookup.get("pending"):
                payload["incomplete_recall"] = True
            feedback = [item for item in validation_feedback
                        if item["rule"] != "page_not_editable" or item["path"] in pages.keys() - editable]
            if feedback:
                payload["validation_feedback"] = feedback
            elif not validation_feedback and policy.upgrades_enabled():
                check = page_review(wiki_rows, originals, wiki_files, state)
                if check:
                    payload["page_review"] = check
            with telemetry.span("dreamer.model"):
                graph = WikiLookups(pages, payload, wiki, body_limit)
                result, consulted_projects = model_actions(model, payload, projects, sources, entries, graph=graph)
                if graph.rows:
                    payload["wiki_pages"] = wiki_rows + graph.rows
                    editable.update(row["path"] for row in graph.rows)
                    sources.update(graph.sources)
            with telemetry.span("dreamer.validate"):
                for action in result.get("actions", []):
                    if not isinstance(action, dict) or action.get("type") != "todo":
                        continue
                    invalid = set(stale_keys({"sources": list(sources.values())}, raw_files))
                    observations = action.get("observations")
                    for obs in observations if isinstance(observations, list) else []:
                        if isinstance(obs, dict) and isinstance(obs.get("source"), str) and obs["source"] in invalid:
                            raise ProposalRejected("unavailable_source", "Use current evidence or defer")
                dreamer_events.validate(result.get("actions", []), pages, sources, raw_files)
                referenced = apply_actions(result, pages, editable, sources, entries, links["paths"])
                lookup["events_proposed"] = sum(a.get("op") == "write" and a.get("type") == "event"
                                                for a in result["actions"])
                lookup["cited"] = sum(row["source"]["id"] in referenced for row in prior)
                lookup["conflicts"] = sum(a.get("status") == "review" for a in result["actions"])
                lookup["task_checks"] = int(bool(target))
                lookup["retained"] = int(bool(target) and result.get("task_verdict") == "retain")
                lookup["proposed"] = sum(a.get("type") == "todo" for a in result["actions"])
                review_profiles(model, payload, result["actions"])
                record_page_reviews(result, payload, originals, pages, wiki_files, state)
                record_handling(rows, state_before, state, referenced)
                if note_key and not result["actions"] and not consulted_projects and not graph.results:
                    reviewed = wiki_rows
                erased_again = expand_forget(entries, pages)
                if erased_again:
                    raise ValueError("model proposed content covered by an active forget request")

    # A full batch may still have a correction pending. Reserve the review for
    # the draining pass, even after busy intake. Expiry never needs inference.
    reflection_result = {}
    if not forget_pass:
        reflection_result = reflection.review(
            model, pages, state, entries, links["paths"],
            enabled=topic_review and len(rows) < batch_size,
            page_limit=page_limit, body_limit=body_limit)
    refresh_navigation(pages, entries)
    changes = {p: None for p in originals.keys() - pages.keys()}
    for path, (meta, body) in pages.items():
        if originals.get(path) != (meta, body):
            changes[path] = render(meta, body)
    if state.get("page_reviews"):
        live = {wiki_files[path] for path in pages if path not in changes}
        state["page_reviews"] = {k: v for k, v in state["page_reviews"].items() if k in live}
    state["last_raw_sha"] = raw_sha
    patch_record(changes, STATE, state_before, state)
    patch_record(changes, FORGET, forget_before, forget)
    patch_record(changes, REDIRECTS, links_before, links)
    summary = {"mode": "forget" if forget_pass else ("ingest" if rows else "review"),
               "raw_sha": raw_sha, "wiki_base": wiki_sha, "dry_run": dry_run,
               "changes": sorted(changes), "episodes_examined": len(rows), "last_batch_size": batch_size}
    if isinstance(projects, ProjectRouter):
        summary.update(projects.stats)
    if any(lookup.get(k) for k in ("read", "candidates", "pending", "task_checks", "event_checks", "events_proposed")):
        summary["reconciliation"] = lookup
    if graph and graph.results:
        summary["wiki_lookups"] = len(graph.results)
        summary["wiki_fetched"] = len(graph.rows)
    if reflection_result:
        summary["reflection"] = reflection_result
    with telemetry.span("dreamer.publish"):
        if consulted_projects:
            projects.verify()
        if changes and not dry_run:
            pin_inputs(raw, raw_sha, raw_files, writers)
            summary["wiki_sha"] = wiki.commit(
                wiki_sha, changes, f"Dreamer: {summary['mode']} from raw {raw_sha[:12]}")
    if "reconciliation" in summary:
        lookup["events_published"] = sum(p in pages and pages[p][0].get("type") == "event"
                                         for p in changes) if "wiki_sha" in summary else 0
        lookup["published"] = sum(p.startswith("wiki/todos/") and not p.endswith("/index.md")
                                  for p in changes) if "wiki_sha" in summary else 0
    if review_path and not dry_run and (note_key or forget_pass or rows):
        dreamer_notes.save(review_path, note_key, batches, reviewed)
    return summary


def run_pending(raw, wiki, *, dry_run=False, batch_size=4, retries=2,
                project_scope=nullcontext, wiki_cache=None, topic_review=False, review_when_idle=True, **pass_options):
    """Publish successive passes until the current raw queue is empty."""
    if not 0 <= retries <= 5:
        raise ValueError("retries must be between 0 and 5")

    summary = None
    wiki_blobs = {} if wiki_cache is None else wiki_cache
    changed_paths = set()
    episodes_examined = passes = 0
    kind = "scheduled"
    with telemetry.run(dry_run=dry_run, kind=kind):
        while True:
            validation_feedback = []
            for attempt in range(retries + 1):
                try:
                    with project_scope() as projects:
                        result = run_once(
                            raw, wiki, dry_run=dry_run, batch_size=batch_size, projects=projects,
                            topic_review=topic_review and attempt == 0 and review_when_idle,
                            review_when_idle=review_when_idle and passes == 0, validation_feedback=validation_feedback, wiki_blobs=wiki_blobs,
                            **pass_options)
                    break
                except ProposalRejected as rejection:
                    if attempt == retries:
                        raise
                    if rejection.feedback not in validation_feedback:
                        validation_feedback.append(rejection.feedback)
                except Conflict:
                    if attempt == retries:
                        raise
                    validation_feedback.clear()

            passes += 1
            changed_paths.update(result["changes"])
            episodes_examined += result["episodes_examined"]
            if summary is None:
                summary = result.copy()
            else:
                for key in ("wiki_lookups", "wiki_fetched", "project_lookups", "project_fetched", "project_unavailable"):
                    if key in result:
                        summary[key] = summary.get(key, 0) + result[key]
            if passes > 1 and "reconciliation" in result:
                counts = summary.setdefault("reconciliation", {})
                for key, value in result["reconciliation"].items():
                    counts[key] = value if key in {"policy", "pending"} else counts.get(key, 0) + value
            if "reflection" in result:
                previous = summary.get("reflection", {}) if passes > 1 else {}
                latest = result["reflection"]
                summary["reflection"] = {**previous, **latest}
                if "withdrawn" in previous:
                    summary["reflection"]["withdrawn"] = previous["withdrawn"] + latest.get("withdrawn", 0)
            summary["raw_sha"] = result["raw_sha"]
            summary["last_batch_size"] = result["last_batch_size"]
            if result["mode"] == "ingest":
                summary["mode"] = "ingest"
            if "wiki_sha" in result:
                summary["wiki_sha"] = result["wiki_sha"]

            # A full batch may leave more evidence. A forget pass runs before
            # evidence selection, so it always needs a following pass.
            if dry_run or (result["mode"] != "forget" and result["episodes_examined"] < result["last_batch_size"]
                           and raw.head() == result["raw_sha"]):
                return {**summary, "changes": sorted(changed_paths), "passes": passes,
                        "episodes_examined": episodes_examined}


@contextmanager
def local_lock():
    default = Path.home() / ".local" / "state" / "memini"
    folder = Path(os.getenv("BRAIN_STATE_DIR", str(default)))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "dreamer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield folder / "dreamer-notes.json"


def open_project_scope():
    reader = ProjectReader.from_env()
    return closing(reader) if reader is not None else nullcontext()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="plan a pass without a Git write")
    parser.add_argument("--batch-size", type=int, help="override automatic sizing with 1..16 chunks per pass")
    parser.add_argument("--instance", type=Path, default=os.getenv("BRAIN_INSTANCE_FILE"),
                        help="read [agents.dreamer] from this private TOML file")
    parser.add_argument("--show-profile", action="store_true", help="print private settings and sample prompt offline")
    parser.add_argument("--page-limit", type=int, help="initial wiki pages before optional lookups (2..16, default 6)")
    parser.add_argument("--body-limit", type=int, default=16000,
                        help="full-page edit context in characters (256..24000)")
    parser.add_argument("--chunk-chars", type=int, default=5500,
                        help="maximum raw characters per input chunk (256..16000)")
    parser.add_argument("--retries", type=int, default=2, help="retry snapshot conflicts and rejected edit proposals")
    args = parser.parse_args(argv)
    if not 0 <= args.retries <= 5:
        parser.error("--retries must be between 0 and 5")
    try:
        profile = dreamer_profile.load(args.instance, page_limit=args.page_limit)
    except (OSError, RuntimeError, ValueError):
        parser.error("Invalid Dreamer profile, check the TOML options and local guidance file")
    if args.show_profile:
        sample = {"mode": "ingest-and-review", "episodes": [], "wiki_pages": []}
        print(json.dumps({"page_limit": profile.page_limit, "review_when_idle": profile.review_when_idle,
                          "fingerprint": profile.fingerprint(INSTRUCTIONS + reflection.INTAKE),
                          "prompt": render_prompt(sample, guidance=profile.guidance)}, ensure_ascii=False))
        return
    raw = GitStore.from_env("raw", wait_for_rate_limit=True)
    wiki = GitStore.from_env("wiki", wait_for_rate_limit=True)
    writers = [w.strip() for w in os.getenv("BRAIN_FORGET_WRITERS", "").split(",") if w.strip()]
    semantic = SemanticCandidates.from_env()
    previous = os.getenv("BRAIN_INSTANCE_FILE")
    try:
        if args.instance:
            os.environ["BRAIN_INSTANCE_FILE"] = str(args.instance.resolve())
        with local_lock() as review_path:
            wiki_cache = {}
            result = run_pending(raw, wiki, dry_run=args.dry_run, retries=args.retries,
                                 project_scope=open_project_scope, writers=writers, semantic=semantic,
                                 review_path=review_path,
                                 topic_review=os.environ.get("BRAIN_DREAM_REFLECTION", "1") == "1",
                                 wiki_cache=wiki_cache,
                                 batch_size=args.batch_size, page_limit=profile.page_limit,
                                 review_when_idle=profile.review_when_idle, guidance=profile.guidance,
                                 body_limit=args.body_limit, chunk_chars=args.chunk_chars)
            print(json.dumps(result, sort_keys=True))
    except BlockingIOError:
        print("Dreamer already running", file=sys.stderr)
    finally:
        if previous is None:
            os.environ.pop("BRAIN_INSTANCE_FILE", None)
        else:
            os.environ["BRAIN_INSTANCE_FILE"] = previous
        if semantic is not None:
            semantic.close()


if __name__ == "__main__":
    main()
