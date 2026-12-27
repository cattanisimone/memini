"""Read-only, bounded sampling of attributed Wiki evidence."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

from .agent_capture_redaction import redact_text
from .dreamer_inputs import evidence_units
from .dreamer_policy import FORGET, expand_forget, markdown


def digest(value):
    return sha256(value.encode()).hexdigest()


def local_snapshot(wiki):
    sha = wiki.head()
    files = wiki.files(sha)
    policy = wiki.read(FORGET, sha) if FORGET in files else b""
    pages = {p: markdown(wiki.read(p, sha)) for p in files
             if p.startswith("wiki/") and p.endswith(".md") and not p.endswith("/index.md")}
    removed = expand_forget(json.loads(policy)["entries"] if policy else [], pages)
    return sha, {p: pages[p] for p in pages.keys() - removed}, files, sha256(policy).hexdigest()


def excerpt(text, terms, limit):
    text = redact_text(text)
    text = re.sub(r"https?://\S+|\S+@\S+|\b[\da-f]{20,}\b", "[omitted]", text, flags=re.I)
    if any(term.casefold() in text.casefold() for term in terms):
        return ""
    return " ".join(text.split())[:limit]


def sample(pages, prefixes, now, terms=(), raw=None):
    """Deduplicate by original thread and content before selecting recent episodes."""
    if not prefixes or any(not p.startswith(("extractors/", "sources/", "mcp/"))
                           or ".." in p or not p.endswith("/") for p in prefixes):
        raise ValueError("Explicit source prefixes required")
    candidates = []
    eligible = set()
    for path, (meta, body) in pages.items():
        if (meta.get("type") in ("profile", "index") or
                meta.get("status") in ("closed", "archived", "retired", "cancelled", "done", "withdrawn", "historical", "satisfied", "review")
                or meta.get("sensitive") or meta.get("private") or meta.get("no_export")):
            continue
        for src in meta.get("sources") or ():
            if not isinstance(src, dict):
                continue
            key = src.get("path") or ""
            if not key.startswith(tuple(prefixes)) or ".." in key or not src.get("fingerprint"):
                continue
            identity = digest(json.dumps([path, key, src["fingerprint"]]))
            eligible.add(identity)
            try:
                when = datetime.fromisoformat(str(src.get("observed_at")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if not when.tzinfo or not now - timedelta(days=30) <= when <= now:
                continue
            # A source must actually be cited. Never copy a page into a skill.
            marker = "[^" + str(src.get("id")) + "]"
            lines = [line.replace(marker, "") for line in body.splitlines()
                     if marker in line and not line.lstrip().startswith("[^")]
            snippet = excerpt(" ".join(lines), terms, 520)
            if snippet:
                candidates.append((when, identity, src, snippet))
    selected, seen = [], set()
    for when, identity, src, snippet in sorted(candidates, key=lambda x: (x[0], x[1]), reverse=True):
        origins = src.get("origin_ids") or [src.get("evidence_id") or src["path"]]
        keys = {*origins, src["fingerprint"], digest(snippet)}
        if not seen.isdisjoint(keys):
            continue
        seen.update(keys)
        selected.append((identity, src, snippet))
        if len(selected) == 36:
            break
    rows = []
    if raw is not None and selected:
        sha = raw.head()
        files = raw.files(sha)
        sizes = raw.sizes(sha)
    for i, (identity, src, snippet) in enumerate(selected):
        row = {"id": i, "wiki": snippet}
        path = src["path"]
        if (raw is not None and i < 12 and path in files and sizes.get(path, 10**9) <= 500_000
                and (path.endswith(".md") or path.endswith("/capture.json"))):
            text, parts = evidence_units(raw, sha, files, path)
            for start, stop, record in parts:
                if record["fingerprint"] == src["fingerprint"]:
                    span = src.get("span", [start, stop])
                    left, right = max(start, span[0]), min(stop, span[1])
                    if left < right:
                        row["detail"] = excerpt(text[left:right], terms, 700)
                    break
        rows.append(row)
    return rows, [s[0] for s in selected], eligible
