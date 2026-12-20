from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .dreamer_inputs import evidence_cursor, raw_paths
from .dreamer_policy import STATE
from .raw_layout import PAIRED_IMPORT_ID, legacy_raw_path


def source(path):
    if path.startswith("mcp/"):
        return "MCP capture"
    parts = legacy_raw_path(path).split("/")
    key = parts[1] if len(parts) > 2 else ""
    if key == "account-dumps" and len(parts) > 3:
        key = parts[2]
    return {PAIRED_IMPORT_ID: "ChatGPT", "chatgpt": "ChatGPT", "chatgpt-manual": "ChatGPT",
            "claude": "Claude", "claude-ai": "Claude", "claude-work-profile": "Claude",
            "mail": "Mail", "gmail": "Mail", "calendar": "Calendar", "google": "Google",
            "portfolio": "Portfolio", "file-imports": "File imports",
            "supermemory": "Supermemory", "files": "File imports"}.get(key, "Other extractors")


def digest(value):
    return sha256(value.encode()).hexdigest()


def snapshot(raw, wiki, head, revision):
    """Use exactly the Dreamer eligibility and version logic. No paths leave this function."""
    files, sizes = raw.files(head), raw.sizes(head)
    state = {}
    if revision and STATE in wiki.files(revision):
        state = json.loads(wiki.read(STATE, revision))
        if state.get("version") != 1:
            raise ValueError("Invalid checkpoint")
    done = state.get("processed", {})
    rows = {}
    for path in raw_paths(files):
        logical, version, offset = evidence_cursor(files, path, done)
        key = digest(logical)
        if key in rows:
            raise ValueError("Duplicate logical evidence")
        rows[key] = [source(path), sizes.get(path), digest(version), -1 if offset == -1 else int(offset > 0)]
    return rows


def daily(day, before, after):
    if before is None or after is None:
        return None
    intake = {}
    scans = 0
    for key, (name, size, version, status) in after.items():
        old = before.get(key)
        if old is None:
            data = intake.setdefault(name, [0, 0])
            data[0] += 1
            data[1] = None if size is None or data[1] is None else data[1] + size
        if status == -1 and (not old or old[2] != version or old[3] != -1):
            scans += 1
    return {"date": day, "sources": intake, "scans": scans,
            "pending": sum(row[3] != -1 for row in after.values())}


def dashboard(current, history, now, first_seen):
    days = [daily(day, before, after) for (_, before), (day, after) in zip(history, history[1:])]
    sources = {}
    oldest = []
    seen = {}
    start = int(now.timestamp())
    for key, (name, size, version, status) in current.items():
        group = sources.setdefault(name, {"name": name, "files": 0, "pending": 0, "partial": 0,
                                         "aged": 0, "age": None, "last": None})
        group["files"] += 1
        if status == -1:
            continue
        token = digest(key + version)
        since = min(start, first_seen.get(token, start))
        for day, rows in reversed(history):
            if rows is None or key not in rows or rows[key][2] != version or rows[key][3] == -1:
                break
            boundary = datetime.combine(datetime.fromisoformat(day).date() + timedelta(days=1), time.min, now.tzinfo)
            since = min(since, int(boundary.timestamp()))
        seen[token] = since
        age = start - since
        group["pending"] += 1
        group["partial"] += int(status > 0)
        group["aged"] += int(age >= 86400)
        group["age"] = max(group["age"] or 0, age)
        oldest.append({"ref": token[:10], "source": name, "age": age, "bytes": size, "partial": bool(status)})
    for day in days:
        if day:
            for name in day["sources"]:
                if name in sources:
                    sources[name]["last"] = day["date"]
    oldest.sort(key=lambda item: (-item["age"], item["ref"]))
    return {"days": days, "sources": sorted(sources.values(), key=lambda row: (-row["pending"], row["name"])),
            "oldest": oldest[:10], "at": start}, seen


def collect(raw, wiki, report, target: Path, save, zone="UTC"):
    now = datetime.fromisoformat(report["measured_at"]).astimezone(ZoneInfo(zone))
    cache_file = target.with_name("raw-history.json")
    identity = digest(json.dumps([raw.repo, raw.branch, wiki.repo, wiki.branch, zone]))
    try:
        cache = json.loads(cache_file.read_bytes())
        if cache.get("identity") != identity:
            cache = {}
    except (OSError, ValueError, AttributeError):
        cache = {}
    current = snapshot(raw, wiki, report["raw_sha"], report["wiki_sha"])
    if sum(row[3] != -1 for row in current.values()) != report["pending_files"]:
        raise ValueError("Pending mismatch")
    history = {}
    cached = cache.get("history", {})
    for n in range(1, 9):
        boundary = datetime.combine(now.date()-timedelta(days=n-1), time.min, now.tzinfo)
        day = (boundary.date()-timedelta(days=1)).isoformat()
        if day in cached:
            history[day] = cached[day]
            continue
        cutoff = (boundary.astimezone(timezone.utc)-timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            head = raw.revision_at(report["raw_sha"], cutoff)
            revision = wiki.revision_at(report["wiki_sha"], cutoff) if head else None
            history[day] = snapshot(raw, wiki, head, revision) if head else None
        except Exception as exc:
            print(f"Raw history gap {day} ({type(exc).__name__})", flush=True)
            break
    ordered = [((now.date()-timedelta(days=n)).isoformat(), history.get((now.date()-timedelta(days=n)).isoformat()))
               for n in range(8, 0, -1)]
    data, seen = dashboard(current, ordered, now, cache.get("seen", {}))
    # A successful query with no older commit is a known empty baseline.
    # An absent dictionary key is a failed lookup and must remain a gap.
    for i, ((prior, before), (day, after)) in enumerate(zip(ordered, ordered[1:])):
        if prior in history and before is None and after is not None:
            data["days"][i] = {**daily(day, {}, after), "initial": True}
    data["schema"] = 2
    save({"version": 1, "identity": identity, "history": history, "seen": seen}, cache_file)
    return data
