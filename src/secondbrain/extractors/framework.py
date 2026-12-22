"""Stable Raw layout and one optimistic Git transaction per instance and window."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import yaml

from ..gitstore import Conflict, GitStore
from ..raw_layout import PAIRED_IMPORT_ID

# Independent archive writers already own these prefixes and checkpoint formats.
RESERVED = {"chatgpt", "chatgpt-manual", "claude", "claude-ai", "account-dumps", "memini-imports", PAIRED_IMPORT_ID}


def instance_id(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value)
            or value in RESERVED):
        raise ValueError("Invalid or reserved extractor ID")
    return value


def private_write(path: Path, content: str):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content.encode())
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Source timestamp lacks timezone")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class Evidence:
    key: str
    version: str
    at: datetime
    reference: str
    kind: str
    fact: str

    def __post_init__(self):
        if (not isinstance(self.at, datetime) or self.at.utcoffset() is None
                or any(not isinstance(v, str) or not v.strip() or "\0" in v
                       for v in (self.key, self.version, self.reference, self.kind, self.fact))):
            raise ValueError("Invalid evidence")

    def document(self, source):
        day = self.at.astimezone(timezone.utc)
        path = f"extractors/{instance_id(source)}/daily/{day:%Y/%m/%d}/{digest([self.key, self.version])}.md"
        meta = {"source": source, "source_id": self.key, "version": self.version, "kind": self.kind,
                "observed_at": day.isoformat(), "reference": self.reference}
        return path, ("---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
                      + "---\n\n" + self.fact.strip() + "\n").encode()


def prepare(source, records):
    changes = {}
    seen = {}
    for item in records:
        if not isinstance(item, Evidence):
            raise ValueError("Collector must return Evidence")
        path, data = Evidence.document(item, source)
        key = item.key, item.version
        if key in seen and seen[key] != (path, data):
            raise ValueError("Conflicting evidence for one version")
        seen[key] = path, data
        changes[path] = data
    return changes


def prepare_local(source, records):
    """The offline reader expects plain capture notes. Commit them with the same checkpoint."""
    from ..local import capture_record
    changes = {}
    for row in records:
        if not isinstance(row, Evidence):
            raise ValueError("Invalid source record")
        key = digest([instance_id(source), row.key, row.version])
        text = f"{row.fact}\n\n{source} · {row.kind} · {row.at.isoformat()}\n{row.reference}"
        path, record = capture_record("source-" + key, {"text": text})
        record["created_at"] = row.at.isoformat()
        data = json.dumps(record).encode()
        if path in changes and changes[path] != data:
            raise ValueError("Conflicting local records")
        changes[path] = data
    return changes


def collect_and_publish(store, source, collect, end, *, bootstrap_start=None, encode=prepare):
    """Call collect(start, end, old) once. A failed collection never advances state."""
    prefix = f"extractors/{instance_id(source)}/daily/"
    marker = prefix + "state.json"
    base = store.head()
    files = store.files(base)
    old = {}
    if marker in files:
        old = json.loads(store.read(marker, base))
        if not isinstance(old, dict) or old.get("schema") != 1 or "through" not in old:
            raise ValueError("Unsupported checkpoint")
    start = instant(old["through"]) if old else (bootstrap_start or end - timedelta(days=1))
    if end.utcoffset() is None or start.utcoffset() is None:
        raise ValueError("Window requires aware timestamps")
    if start >= end:
        return 0
    records, extra = collect(start, end, old)
    if not isinstance(extra, dict) or {"schema", "through"} & extra.keys():
        raise ValueError("Collector state cannot override the checkpoint")
    changes = {p: data for p, data in encode(source, records).items() if p not in files}
    checkpoint = {"schema": 1, **extra, "through": end.isoformat()}
    changes[marker] = (json.dumps(checkpoint, ensure_ascii=False, sort_keys=True, indent=2,
                                  allow_nan=False) + "\n").encode()
    for _ in range(5):
        try:
            store.commit(base, changes, f"Record {source} observations through {end:%Y-%m-%d %H:%M} UTC")
            return len(changes) - 1
        except Conflict:
            base = store.head()
            latest = store.files(base)
            if any(latest.get(p) != files.get(p) for p in changes):
                raise Conflict("Source changed during publication. Retry from its checkpoint.") from None
    raise Conflict("Raw is busy. The source checkpoint is still pending.")


def publish(spec, collect, end, folder, *, local_root=None):
    instance_id(spec.id)
    if not spec.enabled:
        raise ValueError("Disabled instance")
    # Keep the first lower bound across failed runs, even before a Raw checkpoint exists.
    pending = folder / (spec.id + ".start")
    if not pending.exists():
        private_write(pending, (end - timedelta(days=1)).isoformat())
    start = instant(pending.read_text().strip())
    if local_root is not None:
        from ..local_store import LocalStore
        raw = LocalStore(local_root, "raw", write=True)
        count = collect_and_publish(raw, spec.id, collect, end, bootstrap_start=start, encode=prepare_local)
    else:
        with closing(GitStore.from_env("raw", wait_for_rate_limit=True)) as raw:
            count = collect_and_publish(raw, spec.id, collect, end, bootstrap_start=start)
    pending.unlink(missing_ok=True)
    return count
