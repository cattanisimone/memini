"""Versioned control records and Markdown metadata used by the Dreamer."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import PurePosixPath
from typing import Any

import yaml

from .raw_layout import raw_path_aliases


FORGET = ".brain/forget.json"
STATE = ".brain/dreamer-state.json"
REDIRECTS = ".brain/redirects.json"
NAV = "wiki/index.md"
TODO_PREFIX = "wiki/todos/"
TODO_INDEX = TODO_PREFIX + "index.md"
TODO_INDEX_ID = "brain-todo-index"
TODO_STATES = ("open", "done", "cancelled", "satisfied", "withdrawn", "historical", "review")
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@+-]{0,299}\Z")
FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)

# Worker release and editorial revisions are independent of the checkpoint
# format. Append a rule only when older prose benefits from a specific check.
DREAMER_VERSION = "1.1.0"
PAGE_REVISIONS = (
    (1, {"concept", "decision", "entity", "event", "note", "preference", "project"},
     "Lead with the reusable answer, preserving exceptions, dates and cited history."),
)


def upgrades_enabled():
    return os.getenv("BRAIN_DREAM_UPGRADES", "1") == "1"


def generation(revision):
    return {"dreamer_version": DREAMER_VERSION, "dreamer_revision": revision}


def revision_of(record, default=0):
    value = record.get("dreamer_revision") if isinstance(record, dict) else None
    return value if type(value) is int and value >= 0 else default


def packed(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def string_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(s, str) and s for s in value):
        raise ValueError(f"{label} must be a list of non-empty strings")
    return value


CLASSIFICATION_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")
RELATION_KINDS = ("part_of", "instance_of", "related_to")


def page_relations(meta):
    """Navigation by stable page ID. These links never imply evidentiary support."""
    data = meta.get("semantic_links")
    if not isinstance(data, dict):
        return {}
    return {target: kind for target, kind in data.items()
            if isinstance(target, str) and KEY.fullmatch(target) and kind in RELATION_KINDS}


def prune_relations(pages, removed_ids):
    """Erase references to withdrawn pages without cascading across topical links."""
    if not removed_ids:
        return
    for path, (meta, body) in pages.items():
        links = meta.get("semantic_links")
        if isinstance(links, dict) and removed_ids.intersection(links):
            pages[path] = {**meta, "semantic_links": {k:v for k,v in links.items() if k not in removed_ids}}, body


def checked_classification(value):
    """Bounded, ordered paths; first path is primary, later paths are secondary."""
    if not isinstance(value, dict) or len(value) > 12:
        raise ValueError("classification must be a mapping of up to 12 dimensions")
    result = {}
    for dimension, paths in value.items():
        if not isinstance(dimension, str) or not CLASSIFICATION_SLUG.fullmatch(dimension):
            raise ValueError("invalid classification dimension")
        if not isinstance(paths, list) or not 1 <= len(paths) <= 8:
            raise ValueError("classification dimension requires 1..8 paths")
        checked = []
        for path in paths:
            if (not isinstance(path, str) or len(path) > 160
                    or not 1 <= len(path.split("/")) <= 6
                    or not all(CLASSIFICATION_SLUG.fullmatch(piece) for piece in path.split("/"))):
                raise ValueError("invalid classification path")
            if path not in checked:
                checked.append(path)
        result[dimension] = checked
    return dict(sorted(result.items()))


def classification_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")))


def classification_owner_managed(meta):
    if "classification" in (meta.get("dreamer_preserve_fields") or []):
        return True
    stamp = meta.get("dreamer_classification_sha256")
    if "classification" not in meta:
        return stamp is not None
    try:
        return stamp != classification_digest(checked_classification(meta["classification"]))
    except ValueError:
        return True


def page_classification(meta):
    """A malformed historical/manual field cannot break unrelated readers."""
    try:
        return checked_classification(meta.get("classification", {}))
    except ValueError:
        return {}


def classification_catalog(pages):
    from collections import Counter
    counts = {}
    for meta, _ in pages.values():
        for dimension, paths in page_classification(meta).items():
            counts.setdefault(dimension, Counter()).update(paths)
    # Derive from the visible wiki, never persist a second copy of private tags.
    result, remaining = {}, 12000
    for dimension, counter in sorted(counts.items())[:24]:
        paths = []
        for path, _ in sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:80]:
            if remaining < len(path) + len(dimension) + 10:
                break
            paths.append(path)
            remaining -= len(path) + len(dimension) + 10
        if paths:
            result[dimension] = paths
    return result


def wiki_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith("wiki/") or not path.endswith(".md"):
        raise ValueError("expected a wiki Markdown path")
    pure = PurePosixPath(path)
    if ("\\" in path or len(path) > 400 or any(ord(c) < 32 for c in path)
            or str(pure) != path or any(piece.startswith(".") for piece in pure.parts)):
        raise ValueError("unsafe wiki path")
    return path


def load_metadata(text: str, *, native: bool = False):
    """Use only safe constructors. Keep worker and index ingestion on the original reader."""
    if native and hasattr(yaml, "CSafeLoader"):
        try:
            return yaml.load(text, Loader=yaml.CSafeLoader)
        except yaml.YAMLError:
            # LibYAML rejects some input accepted by the Python reader.
            pass
    return yaml.safe_load(text)


def markdown(data: bytes, *, native: bool = False) -> tuple[dict, str]:
    text = data.decode("utf-8-sig")
    match = FRONT.match(text)
    if not match:
        if text.startswith("---\n") or text.startswith("---\r\n"):
            raise ValueError("unterminated wiki frontmatter")
        return {}, text
    meta = load_metadata(match.group(1), native=native) or {}
    if not isinstance(meta, dict):
        raise ValueError("wiki frontmatter must be a mapping")
    return meta, text[match.end():]


def render(meta: dict, body: str) -> bytes:
    return ("---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
            + "---\n\n" + body.strip() + "\n").encode()


def page_id(path: str, meta: dict) -> str:
    value = meta.get("id") or meta.get("page_id")
    return value if isinstance(value, str) and value else "page-" + digest(path)[:20]


def references(meta: dict) -> set[str]:
    result: set[str] = set()
    for item in meta.get("sources") or []:
        if isinstance(item, str):
            result.add(item)
        elif isinstance(item, dict):
            for field in ("id", "evidence_id", "path", "resource", "fingerprint"):
                value = item.get(field)
                if isinstance(value, str):
                    result.update(raw_path_aliases(value) if field == "path" else (value,))
            result.update(string_list(item.get("evidence_ids", []), "source evidence_ids"))
            result.update(string_list(item.get("origin_ids", []), "source origin_ids"))
    return result


def checked_request(payload: dict) -> dict:
    if not isinstance(payload, dict) or not set(payload) <= {"paths", "page_ids", "evidence_ids"}:
        raise ValueError("forget requires structured stable targets")
    result = {}
    for key in ("paths", "page_ids", "evidence_ids"):
        targets = string_list(payload.get(key, []), key)
        if key == "paths":
            for value in targets:
                wiki_path(value)
        elif any(not KEY.fullmatch(value) for value in targets):
            raise ValueError(f"invalid {key} target")
        result[key] = sorted(set(targets))
    if not any(result.values()):
        raise ValueError("forget requires at least one target")
    return result


def expand_forget(entries: list[dict], pages: dict[str, tuple[dict, str]]) -> set[str]:
    """Record the transitive closure of source/page dependencies for historical reads."""
    removed = set()
    for entry in entries:
        paths = set(string_list(entry.get("paths"), "forget paths"))
        ids = set(string_list(entry.get("page_ids"), "forget page_ids"))
        evidence = set(string_list(entry.get("evidence_ids"), "forget evidence_ids"))
        # A page-only request must also block replay of its original premises.
        # For mixed-source pages this deliberately suppresses the complete unit.
        seeds = [(path, meta) for path, (meta, _) in pages.items()
                 if (path in paths or page_id(path, meta) in ids)
                 and path not in entry.get("derived_paths", [])]
        for _, meta in seeds:
            for src in meta.get("sources") or []:
                if isinstance(src, dict):
                    evidence.update(x for x in [src.get("evidence_id"), src.get("fingerprint")]
                                    if isinstance(x, str) and x)
                    evidence.update(string_list(src.get("origin_ids", []), "source origin_ids"))
                elif isinstance(src, str):
                    evidence.add(src)
        derived = set(entry.get("derived_paths", []))
        while True:
            changed = False
            for path, (meta, _) in pages.items():
                pid = page_id(path, meta)
                deps = set(string_list(meta.get("depends_on", []), "depends_on"))
                if path in paths or pid in ids or deps & ids or references(meta) & evidence:
                    if path not in paths or pid not in ids:
                        changed = True
                    if path not in paths and pid not in ids:
                        derived.add(path)
                    paths.add(path)
                    ids.add(pid)
            if not changed:
                break
        entry["derived_paths"] = sorted(derived)
        entry["evidence_ids"] = sorted(evidence)
        entry["paths"] = sorted(paths)
        entry["page_ids"] = sorted(ids)
        removed.update(paths & pages.keys())
    return removed
