"""Worker-only configuration and the small, content-free run receipt contract."""
import json
import logging
import os
import re
import stat

from .dreamer_subscriptions import claude_only

TRANSPORTS = ("http", "claude")
COUNTERS = ("configured", "reads", "searches", "unavailable")
LOG = logging.getLogger(__name__)


def _settings():
    path = os.getenv("BRAIN_DREAM_SOURCES_FILE")
    if not path:
        return {}
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 65536):
            raise ValueError("Invalid source settings file")
        raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Source settings exceed budget")
        servers = json.loads(raw)
    if not isinstance(servers, dict) or len(servers) > 6:
        raise ValueError("Invalid MCP configuration")
    return servers


def _source(name, spec):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", name) or not isinstance(spec, dict):
        raise ValueError("Invalid source alias or rule")
    kind, hosts = spec["kind"], spec["hosts"]
    if (kind not in ("documents", "web") or not isinstance(hosts, list)
            or not hosts or not all(isinstance(h, str) and h for h in hosts)):
        raise ValueError("Invalid source scope")
    terms = spec.get("terms", [])
    if not isinstance(terms, list) or len(terms) > 64 or not all(
            isinstance(t, str) and 3 <= len(t) <= 298 and t.isprintable() for t in terms):
        raise ValueError("Invalid terms")
    if spec.get("transport", "http") == "http":
        return {"transport": "http", "read": {"tool": "fetch", "argument": "id"},
                "search": {"tool": "search", "argument": "query"}, **spec}
    if (spec["transport"] != "claude" or kind != "documents" or not claude_only()
            or set(spec) - {"kind", "hosts", "terms", "quoted_titles", "transport", "server", "read", "search"}
            or not re.fullmatch(r"claude[._]ai[ _][a-zA-Z0-9][a-zA-Z0-9 ._-]{0,80}", spec["server"])
            or "__" in spec["server"] or not spec["read"]):
        raise ValueError("Invalid native source or provider")
    names = set()
    for op in ("read", "search"):
        rule = spec.get(op)
        if rule is None:
            continue
        if (set(rule) != {"tool", "argument"} or rule["tool"] in names
                or not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}", value)
                           and "__" not in value for value in rule.values())):
            raise ValueError("Invalid native tool binding")
        names.add(rule["tool"])
    return spec


def load_sources():
    """Keep good sources usable even when another source is misconfigured."""
    specs, stats = {}, {"invalid": 0}
    errors = (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError, OverflowError)
    try:
        servers = _settings()
    except errors:
        LOG.warning("Dreamer source settings unavailable")
        return {}, {"invalid": 1}
    for name, rule in servers.items():
        try:
            spec = _source(name, rule)
        except errors:
            stats["invalid"] += 1
            LOG.warning("Optional Dreamer source unavailable")
            continue
        specs[name] = spec
        counts = stats.setdefault(spec["transport"], dict.fromkeys(COUNTERS, 0))
        counts["configured"] += 1
    return specs, stats


def public_counts(data):
    """Treat receipts as untrusted. Never forward a source name, tool, endpoint or query."""
    def count(n):
        return type(n) is int and 0 <= n <= 1000000

    if not isinstance(data, dict) or not count(data.get("invalid")) or set(data) - {"invalid", *TRANSPORTS}:
        return None
    result = {"invalid": data["invalid"]}
    for key in TRANSPORTS:
        if key in data:
            row = data[key]
            if (not isinstance(row, dict) or not all(count(row.get(k)) for k in COUNTERS)
                    or not row["configured"]):
                return None
            result[key] = {k: row[k] for k in COUNTERS}
    return result
