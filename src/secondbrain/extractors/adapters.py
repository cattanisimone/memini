"""Small, read-only adapters for normalized evidence. Never publish from an adapter."""
from contextlib import closing
import csv
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess

import httpx

from ..agent_capture_redaction import redact_text
from . import codex_selector
from .framework import Evidence, digest, instant

MAX_BYTES = 8 * 1024 * 1024
COLUMNS = ("key", "version", "at", "reference", "kind", "fact")


def decode(data, suffix):
    if len(data) > MAX_BYTES:
        raise ValueError("Split oversized inputs before ingestion")
    text = data.decode("utf-8-sig")
    if suffix == ".csv":
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames or sorted(reader.fieldnames) != sorted(COLUMNS):
            raise ValueError("Expected the six evidence columns")
        return list(reader)
    if suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if suffix == ".json":
        return json.loads(text)
    raise ValueError("Expected JSON, JSONL or CSV")


def completed(batch):
    if not isinstance(batch, dict) or set(batch) != {"complete", "records"} or batch["complete"] is not True:
        raise ValueError("Require one complete batch")
    return batch["records"]


def normalized(rows):
    if not isinstance(rows, list):
        raise ValueError("Expected a list of records")
    for row in rows:
        if not isinstance(row, dict) or row.keys() != set(COLUMNS):
            raise ValueError("Invalid evidence row")
        yield Evidence(**{**row, "at": instant(row["at"])})


def read_file(spec, start, end, old):
    path = spec.directory / spec.options["path"]
    with path.open("rb") as stream:
        data = decode(stream.read(MAX_BYTES + 1), path.suffix)
    if spec.type == "agent-driven":
        data = completed(data)
    return normalized(data), {}


def read_api(spec, start, end, old):
    options = spec.options
    headers = {"Accept": "application/json"}
    if "token_env" in options:
        token = os.environ[options["token_env"]]
        if not token.strip():
            raise ValueError("Missing API credential")
        headers["Authorization"] = "Bearer " + token
    params = {"start": start.isoformat(), "end": end.isoformat()}
    with httpx.stream("GET", options["url"], params=params, headers=headers,
                      follow_redirects=False, timeout=30) as reply:
        reply.raise_for_status()
        data = bytearray()
        for chunk in reply.iter_bytes():
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("Response exceeds one batch")
    return normalized(completed(json.loads(data))), {}


def read_database(spec, start, end, old):
    path = (spec.directory / spec.options["path"]).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute(
            "SELECT key, version, at, reference, kind, fact FROM memini_evidence LIMIT 10001")]
        if len(rows) > 10000:
            raise ValueError("Split large snapshots before ingestion")
    return normalized(rows), {}


def read_git(spec, start, end, old):
    repo = spec.directory / spec.options["repo"]
    path = spec.options["path"]

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL,
                                       stdin=subprocess.DEVNULL, timeout=30,
                                       env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"})

    revision = git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    target = revision + ":" + path
    if int(git("cat-file", "-s", target)) > MAX_BYTES:
        raise ValueError("Snapshot too large")
    rows = decode(git("cat-file", "blob", target), Path(path).suffix)
    return normalized(rows), {"revision": revision}


BUILTINS = {"file-import": read_file, "api-polling": read_api, "database": read_database,
            "git-snapshot": read_git, "agent-driven": read_file}


def select_text(text, prompt):
    """Only the normalized fact and operator instructions reach the provider."""
    if len(text) > 4000 or prompt != redact_text(prompt) or text != redact_text(text):
        raise ValueError("Review long or potentially sensitive input")
    schema = {"type": "object", "required": ["fact"], "additionalProperties": False,
              "properties": {"fact": {"type": ["string", "null"], "maxLength": 1200}}}
    result = codex_selector.ask("Keep one short, supported fact or return null. Do not invent details. "
                                "Never include credentials. " + prompt, {"text": text}, schema)
    if set(result) != {"fact"}:
        raise ValueError("Invalid selection")
    fact = result["fact"]
    if fact is not None and (not isinstance(fact, str) or not 1 <= len(fact.strip()) <= 1200
                             or fact != redact_text(fact)):
        raise ValueError("Invalid fact")
    return fact


def collector(spec, *, adapters=None, processors=None):
    """Bind trusted callbacks. A processor can skip or rewrite text, never attribution."""
    read = BUILTINS.get(spec.adapter) or (adapters or {})[spec.adapter]
    process = None
    if spec.processing["mode"] == "ai-assisted":
        process = (processors or {})[spec.processing["provider"]]

    def collect(start, end, old):
        rows, state = read(spec, start, end, old)
        if process is None:
            return rows, state
        selected = []
        # A complete snapshot can repeat for days. Keep only the latest set of
        # input hashes (including skips), never the input text, in the checkpoint.
        previous = set(old.get("processed_versions", []))
        current = {}
        for row in rows:
            key = digest([row.key, row.version, spec.processing])
            if key in current and current[key] != row:
                raise ValueError("Conflicting evidence for one version")
            current[key] = row
        for key, row in current.items():
            if key in previous:
                continue
            text = process(row.fact, spec.processing.get("prompt", ""))
            if text is not None:
                selected.append(replace(row, fact=text))
        return selected, {**state, "processed_versions": sorted(current)}

    return collect
