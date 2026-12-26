"""Serve the private Memini control room with owner-only idea review."""
from __future__ import annotations

import argparse
import fcntl
import ipaddress
import json
import math
import os
import plistlib
import re
import threading
import sys
from zoneinfo import ZoneInfo
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import httpx
import psycopg

from .dreamer_sources import public_counts
from .atlas_clusters import TOPIC_FILE, current_affinity, layout_vectors
from .control_graph import Checkout, WikiReader
from .control_relational import MapCache, options as relational_options
from .gitstore import oid
from .supervisor import DEFAULT_STATE, private_settings
from .wiki_index import Forget, LEDGER_PATH
from . import control_usage

PHASES = {"dreamer.run": "Run", "dreamer.attempt": "Attempt",
          "dreamer.snapshot": "Read wiki context", "dreamer.evidence": "Collect evidence",
          "dreamer.model": "Synthesize", "dreamer.provider": "Provider call",
          "dreamer.validate": "Validate citations", "dreamer.publish": "Publish wiki"}
CATEGORIES = {"revision_conflict": "Git revision conflict", "timeout": "Timed out",
              "subscription_quota": "Subscription quota exhausted",
              "validation": "Validation failed", "other": "Operation failed"}
VALIDATION_DETAILS = {
    "page_not_editable": "Validation failed: page outside this attempt's editable context.",
    "invalid_move": "Validation failed: missing move source or occupied destination.",
}
RECEIPT_ID = re.compile(r"[0-9a-f]{32}")
MODEL_ID = re.compile(r"(?:gpt-[0-9.-]+-sol|sonnet|claude-(?:sonnet|haiku|opus)-[0-9][0-9.-]{0,40})")
DEFAULT_CONFIG = Path.home() / ".config" / "memini" / "control-ui.json"
DEFAULT_RECEIPTS = Path.home() / ".local" / "state" / "memini"
OBSERVATION_MAX_AGE_SECONDS = 7 * 60
SETTINGS = ("BRAIN_MONITOR_TIMEZONE", "BRAIN_WIKI_REPO", "BRAIN_RAW_REPO", "BRAIN_STATE_DIR", "BRAIN_UI_BACKLOG_FILE",
            "BRAIN_UI_WIKI_CHECKOUT", "BRAIN_UI_DATABASE_URL", "BRAIN_UI_MCP_HEALTH_URL",
            "BRAIN_UI_ENCODER_HEALTH_URL", "BRAIN_UI_INDEXER_LOG", "BRAIN_UI_GRAFANA_URL",
            "BRAIN_UI_RUN_MONITOR_ENABLED", "BRAIN_UI_SUPABASE_USAGE_ENABLED", "BRAIN_OTEL_ENABLED")


def retrieval_reports(path):
    """Expose aggregate metrics only. Reject partial data instead of reporting zero hits."""
    def count(value):
        if type(value) is not int or not 0 <= value <= 10**10:
            raise ValueError
        return value

    def scores(row):
        n, first, five = (count(row[k]) for k in ("n", "first", "five"))
        mrr = row["mrr"]
        if not first <= five <= n:
            raise ValueError
        if n and (type(mrr) not in (int, float) or not 0 <= mrr <= 1):
            raise ValueError
        return dict(n=n, first=first, five=five, mrr=mrr if n else None)

    if not path:
        return []
    try:
        with path.open("rb") as file:
            data = file.read(65537)
        if len(data) > 65536:
            return []
        rows = json.loads(data)
        if not isinstance(rows, list) or len(rows) > 12:
            return []
        output = []
        for raw in rows:
            sha, suite = raw["sha"], raw["suite"]
            if not re.fullmatch("[0-9a-f]{40}", sha) or not re.fullmatch("[0-9a-f]{12}", suite):
                return []
            row = {k: count(raw[k]) for k in ("at", "pages", "dated", "facts", "improved", "regressed", "missing")}
            if row["dated"] > min(row["pages"], row["facts"]):
                return []
            if "ranker" in raw:
                if not re.fullmatch("[0-9a-f]{12}", raw["ranker"]):
                    return []
                row.update(ranker=raw["ranker"], elapsed=count(raw["elapsed"]))
            if "passages" in raw:
                data = raw["passages"]
                section = {k: count(data[k]) for k in ("n", "marked", "simple", "missing")}
                if not re.fullmatch("[0-9a-f]{12}", data["suite"]):
                    return []
                section["suite"] = data["suite"]
                if not section["simple"] <= section["marked"] <= section["n"] <= 40:
                    return []
                section["short"] = {}
                for source, target in ((data, section), (data["short"], section["short"])):
                    ceiling = [section["n"] - section["missing"]] * 2
                    for key, base in (("page", "n"), ("markers", "marked"), ("cited", "marked"), ("strict", "simple")):
                        first, three = map(count, source[key])
                        if first > three or first > ceiling[0] or three > min(section[base], ceiling[1]):
                            return []
                        target[key] = ceiling = [first, three]
                row["passages"] = section
            for key in ("negative", "temporal"):
                passed, total = map(count, raw[key])
                if passed > total:
                    return []
                row[key] = [passed, total]
            groups = {mode: {lang: scores(raw["groups"][mode][lang]) for lang in ("all", "it", "en", "es", "pt")}
                      for mode in ("lexical", "baseline", "hybrid")}
            for group in groups.values():
                for metric in ("n", "first", "five"):
                    if group["all"][metric] != sum(group[k][metric] for k in ("it", "en", "es", "pt")):
                        return []
                if any(group[k]["n"] != groups["hybrid"][k]["n"] for k in group):
                    return []
            if row["improved"] + row["regressed"] > groups["hybrid"]["all"]["n"]:
                return []
            output.append(dict(row, sha=sha, suite=suite, groups=groups))
        return sorted(output, key=lambda x: x["at"], reverse=True)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return []



def timestamp(value=None):
    instant = datetime.now(timezone.utc) if value is None else datetime.fromtimestamp(value, timezone.utc)
    return instant.isoformat(timespec="seconds")


def numeric(value):
    return type(value) in (int, float) and 0 <= value < 2**63 and math.isfinite(value)


def clock(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def sol_standard_usd(model, inp, out, attr):
    # Standard API equivalent, 30 min cache writes, pricing checked 2026-12-12.
    # https://developers.openai.com/api/docs/models/gpt-6.2-sol
    if model != "gpt-6.2-sol":
        return None
    read = attr.get("gen_ai.usage.cache_read.input_tokens")
    write = attr.get("gen_ai.usage.cache_creation.input_tokens")
    if not all(numeric(v) for v in (inp, out, read, write)) or read + write > inp:
        return None
    inputs = (inp-read-write)*2 + read*0.10 + write*2.50
    long = inp > 272000
    return (inputs*(2 if long else 1) + out*(15 if long else 10))/1_000_000


def run_model(data):
    run_id = data["run_id"]
    if data["version"] != 1 or not RECEIPT_ID.fullmatch(run_id):
        raise ValueError("Invalid run receipt")
    started = clock(data["started_at"])
    duration = data["duration_ms"]
    if not numeric(duration) or data["outcome"] not in {"ok", "error"}:
        raise ValueError("Invalid run outcome or duration")
    trace = data.get("trace_id", "")
    if not isinstance(trace, str) or not RECEIPT_ID.fullmatch(trace):
        trace = None

    spans, attempts, calls = [], [], []
    failure = None
    for span in data["spans"]:
        phase = span.get("phase")
        if phase not in PHASES:
            continue
        attempt, offset, elapsed = (span[field] for field in ("attempt", "offset_ms", "duration_ms"))
        if type(attempt) is not int or attempt < 0 or not numeric(offset) or not numeric(elapsed):
            continue
        attr = span.get("attributes", {})
        ok = span.get("outcome") == "ok"
        label = PHASES[phase]
        detail = "Completed" if ok else CATEGORIES.get(attr.get("brain.error.category"), "Operation failed")
        if not ok and attr.get("brain.error.category") == "validation":
            detail = VALIDATION_DETAILS.get(attr.get("brain.validation.rule"), detail)
        if phase == "dreamer.run" and not ok:
            failure = detail
        if phase == "dreamer.provider":
            provider = attr.get("brain.provider")
            provider = provider if provider in ("codex", "claude") else "Unknown"
            model = attr.get("gen_ai.response.model") or attr.get("gen_ai.request.model")
            if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
                model = "Unknown"
            inp, out = (attr.get("gen_ai.usage." + key + "_tokens") for key in ("input", "output"))
            estimate = attr.get("brain.cost.estimated_usd")
            estimate = estimate if numeric(estimate) and attr.get("brain.cost.basis") == "cli_api_equivalent" else None
            if estimate is None and provider == "codex":
                estimate = sol_standard_usd(model, inp, out, attr)
            calls.append({"provider": provider, "model": model, "duration": elapsed / 1000,
                          "input": inp if numeric(inp) else None, "output": out if numeric(out) else None,
                          "estimate": estimate, "attempt": attempt})
            label = f"{provider} · {model}"
        if phase == "dreamer.attempt":
            attempts.append({"n": attempt, "tone": "ok" if ok else "fail",
                             "state": "Completed" if ok else "Failed",
                             "dur": f"{elapsed / 1000:.1f} s", "note": detail})
        if phase != "dreamer.run":
            kind = "error" if not ok else "model" if phase == "dreamer.provider" else "ok"
            spans.append([label, offset / 1000, elapsed / 1000, kind, detail,
                          f"try {attempt}" if attempt else ""])
    if not spans:
        spans.append(["Run", 0, duration / 1000, "ok" if data["outcome"] == "ok" else "error",
                      "No child spans recorded.", ""])
    inp = [c["input"] for c in calls if c["input"] is not None]
    out = [c["output"] for c in calls if c["output"] is not None]
    tokens = " / ".join(f"{sum(values):,}" if values else "—" for values in (inp, out)) if inp or out else None
    coverage = sum(c["input"] is not None and c["output"] is not None for c in calls)
    estimates = [c["estimate"] for c in calls if c["estimate"] is not None]
    finished = data["outcome"] == "ok"
    kinds = {"graph-backfill": "Wiki link review", "entity-backfill": "People and projects", "classification-backfill": "Classification backfill", "external-profile": "External profile refresh"}
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in kinds:
        kind = "scheduled"
    started_at = datetime.fromisoformat(data["started_at"])
    ended = datetime.fromisoformat(data["ended_at"]) if data.get("ended_at") else started_at + timedelta(milliseconds=duration)
    if ended.tzinfo is None or started_at.tzinfo is None or ended < started_at:
        raise ValueError("Invalid receipt timestamps")
    label = "Dreamer dry run" if data.get("dry_run") is True else kinds.get(kind, "Dreamer execution")
    checks = public_counts(data.get("document_checks")) if kind == "scheduled" else None
    return {**({"documentChecks": checks} if checks is not None else {}),
            "id": run_id, "trace": trace, "label": label, "kind": kind, "finishedAt": ended.isoformat(),
            "job": "Dreamer", "time": started, "state": "Completed" if finished else "Failed",
            "tone": "ok" if finished else "fail", "duration": duration / 1000, "failure": failure,
            "scope": "Wiki consolidation", "provider": ", ".join(sorted({c["provider"] for c in calls})) or "Unknown",
            "tokens": tokens,
            "charge": "Unknown", "estimate": f"${sum(estimates):.5f} · {len(estimates)}/{len(calls)} calls" if estimates else None,
            "coverage": f"{coverage} of {len(calls)} provider calls",
            "revision": "Unknown", "raw": None, "attempts": attempts, "spans": spans, "calls": calls}


def worker_state(lock_path):
    """Observe the exclusive supervisor lock without creating a lock file."""
    try:
        with lock_path.open("rb") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return "Running"
            fcntl.flock(handle, fcntl.LOCK_UN)
            return "Idle"
    except OSError:
        return "Unobserved"


def recent_runs(folder):
    try:
        # Receipt names are opaque. Modification time bounds disk reads, then
        # their recorded UTC start time determines display order.
        candidates = sorted((p for p in folder.iterdir() if p.suffix == ".json"
                             and RECEIPT_ID.fullmatch(p.stem) and not p.is_symlink()),
                            key=lambda p: p.stat().st_mtime, reverse=True)[:50]
    except FileNotFoundError:
        return {"runs": [], "state": "No receipts"}
    except OSError:
        return {"runs": [], "state": "Unavailable"}
    collected = []
    skipped = 0
    for path in candidates:
        try:
            if path.stat().st_size > 2_000_000 or not path.is_file():
                raise ValueError("Invalid receipt file")
            raw = json.loads(path.read_bytes())
            if raw["run_id"] != path.stem:
                raise ValueError("Receipt ID mismatch")
            collected.append(run_model(raw))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            skipped += 1
    return {"runs": sorted(collected, key=lambda run: run["time"], reverse=True),
            "state": "Partial" if skipped else "Available" if collected else "No receipts"}


def receipt_time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Receipt requires an offset")
    return dt


def job_health(latest, worker, *, now=None):
    """Health follows the most recent finished job, not backlog or lock state."""
    now = now or datetime.now(timezone.utc)
    if not latest:
        return "Unobserved", "off", "No completed execution is recorded.", None
    finished = receipt_time(latest["finishedAt"])
    age = (now - finished).total_seconds()
    if age < -30:
        return "Unverified", "warn", "Completion timestamp is in the future.", None
    if latest["state"] == "Failed":
        return "Last run failed", "fail", "The last finished execution failed.", finished.isoformat()
    if age > 86400:
        return "Overdue", "warn", "The last successful execution is older than 24 hours.", finished.isoformat()
    return ("Running" if worker == "Running" else "Last run OK", "ok",
            "The last finished execution succeeded within 24 hours.", finished.isoformat())


EXTRACTOR_FAILURES = {
    "credits_required": "Claude credits exhausted. The next scheduled run will resume from the last published window.",
    "rate_limit": "Claude usage limit reached. The next scheduled run will retry the outstanding window.",
    "billing_error": "Claude reported a billing issue.",
    "authentication_failed": "Claude authentication failed. Check the worker login.",
    "chrome_connection": "The browser extension could not connect.",
    "chatgpt_login": "The browser needs a ChatGPT login.",
}


def extractor_receipts(folder):
    result = []
    try:
        candidates = sorted((p for p in folder.iterdir() if p.suffix == ".json"
                             and RECEIPT_ID.fullmatch(p.stem) and not p.is_symlink()),
                            key=lambda p:p.stat().st_mtime, reverse=True)[:30]
    except OSError:
        return result
    for p in candidates:
        try:
            if p.stat().st_size > 8192 or not p.is_file():
                continue
            row = json.loads(p.read_bytes())
            start, end = receipt_time(row["started_at"]), receipt_time(row["ended_at"])
            if (row["version"] != 1 or row["id"] != p.stem or row["outcome"] not in {"ok","error"}
                    or end < start):
                continue
            result.append({"id": p.stem, "finishedAt": end.isoformat(), "time": clock(row["started_at"]),
                           "duration": (end-start).total_seconds(),
                           "state": "Completed" if row["outcome"] == "ok" else "Failed",
                           "source": "Local execution receipt"})
            code = row.get("failure_code")
            if row["outcome"] == "error" and isinstance(code, str) and code in EXTRACTOR_FAILURES:
                result[-1]["failure"] = EXTRACTOR_FAILURES[code]
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            continue
    return sorted(result, key=lambda row:receipt_time(row["finishedAt"]), reverse=True)


def extractor_history(folder, checkpoint):
    rows = extractor_receipts(folder)
    if checkpoint:
        try:
            stamp = receipt_time(checkpoint["last_success_at"])
            end = receipt_time(checkpoint["window_end_at"])
            if end > stamp:
                raise ValueError("Invalid extraction window")
            # A local success for that export may finish shortly after publication;
            # keep the checkpoint separately as source evidence, not a duplicate run.
            if not any(r["state"] == "Completed" and receipt_time(r["finishedAt"]) >= stamp
                       and receipt_time(r["finishedAt"]) - stamp <= timedelta(hours=2) for r in rows):
                rows.append({"id": "raw-checkpoint", "finishedAt": stamp.isoformat(),
                             "time": clock(stamp.isoformat()), "duration": None,
                             "state": "Completed", "source": "Raw export checkpoint"})
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
    return sorted(rows, key=lambda row:receipt_time(row["finishedAt"]), reverse=True)[:30]


def latest_extractor_run(history):
    """Use a Raw publication as initial evidence only until the first worker receipt."""
    return next((row for row in history if row["source"] == "Local execution receipt"),
                history[0] if history else None)


def daily_schedule(label):
    """Read the installed launchd calendar without exposing private plist data."""
    path = Path.home() / "Library" / "LaunchAgents" / (label + ".plist")
    try:
        if path.stat().st_size > 65536:
            return None
        calendar = plistlib.loads(path.read_bytes()).get("StartCalendarInterval")
        if not isinstance(calendar, dict) or set(calendar) != {"Hour", "Minute"}:
            return None
        h, m = calendar["Hour"], calendar["Minute"]
        if type(h) is int and type(m) is int and 0 <= h < 24 and 0 <= m < 60:
            return f"{h:02d}:{m:02d}"
    except (OSError, ValueError, TypeError, AttributeError, plistlib.InvalidFileException):
        pass
    return None


def backlog_observation(path):
    if path is None:
        return None
    content = json.loads(path.read_bytes())
    if content.get("version") != 1:
        raise ValueError("Unknown observation schema")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(content["measured_at"])).total_seconds()
    if age < -30:
        raise ValueError("Observation timestamp is in the future")
    for key in ("wiki_sha", "raw_sha"):
        oid(content[key])
    if content.get("checkpoint_raw_sha") is not None:
        oid(content["checkpoint_raw_sha"])
    for key in ("eligible_files", "complete_files", "pending_files", "partial_files",
                "pending_mcp_files", "pending_extractor_files"):
        if type(content[key]) is not int or content[key] < 0:
            raise ValueError("Invalid observation count")
    return content, age <= OBSERVATION_MAX_AGE_SECONDS


def index_health(sample):
    try:
        checked = receipt_time(sample["at"])
        age = (datetime.now(timezone.utc) - checked).total_seconds()
        if not -30 <= age <= 4500:
            return "Stale", "warn", "No recent index check.", None
        chunks, vectors = sample["chunks"], sample["vectors"]
        if not all(type(v) is int and v >= 0 for v in (chunks, vectors)) or vectors > chunks:
            raise ValueError
        state = "Empty" if not chunks else "Incomplete" if chunks != vectors else "Vectorized"
        return (state, "ok" if state == "Vectorized" else "warn",
                f"{vectors:,} of {chunks:,} active chunks have vectors. Query encoding is checked separately.",
                checked.isoformat())
    except (ValueError, KeyError, TypeError, AttributeError):
        return "Unavailable", "warn", "The read-only index check failed.", None


def backlog_change(sample):
    previous_count = sample.get("previous_pending_files")
    if type(previous_count) is not int or previous_count < 0:
        return None
    try:
        measured = datetime.fromisoformat(sample["measured_at"])
        previous = datetime.fromisoformat(sample.get("previous_measured_at"))
        if measured.tzinfo is None or previous.tzinfo is None:
            return None
        elapsed = (measured - previous).total_seconds()
    except (ValueError, TypeError):
        return None
    if elapsed <= 0:
        return None
    if elapsed < 60:
        interval = f"{elapsed:.0f} s"
    elif elapsed < 3600:
        interval = f"{elapsed / 60:.2g} min"
    else:
        interval = f"{elapsed / 3600:.2g} h"
    change = sample["pending_files"] - previous_count
    return f"{change:+,} over {interval}"


def indexer_observation(path):
    with path.open("rb") as log:
        stat = os.fstat(log.fileno())
        skip = max(0, stat.st_size - 65536)
        if skip:
            log.seek(skip)
            log.readline(65536)
        tail = log.read(65536)
    for line in reversed(tail.splitlines()):
        try:
            row = json.loads(line)
            if row["status"] in {"current", "published"}:
                return oid(row["wiki_sha"]), timestamp(stat.st_mtime)
        except (ValueError, KeyError, TypeError):
            continue
    return None


def external_https(value):
    parsed = urlsplit(value)
    return (parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username
            and not parsed.password and not parsed.query and not parsed.fragment)


class Reader:
    def __init__(self, settings, checkout=None):
        self.settings = settings
        self.monitor_timezone = ZoneInfo(settings.get("BRAIN_MONITOR_TIMEZONE", "UTC")).key
        self.receipts = Path(settings.get("BRAIN_STATE_DIR", DEFAULT_RECEIPTS)) / "receipts"
        self.dreamer_lock = DEFAULT_STATE / "supervisor-dreamer.lock"
        self.extractor_dir = DEFAULT_STATE / "extractor-chatgpt"
        self.checkout = checkout
        self.backlog_file = Path(settings["BRAIN_UI_BACKLOG_FILE"]) if settings.get("BRAIN_UI_BACKLOG_FILE") else None
        # Configuration is fixed at startup. No observation or probe can toggle a view.
        history = settings.get("BRAIN_UI_RUN_MONITOR_ENABLED")
        if history is None and self.backlog_file and self.backlog_file.parent == DEFAULT_STATE / "control-ui":
            # Existing standard installs pair this directory with the reader config.
            # Only check for the configuration file, never open the credential.
            history = "1" if DEFAULT_CONFIG.with_name("grafana-read.env").is_file() else "0"
        self.monitoring = {
            "costs": history == "1",
            "cloud": settings.get("BRAIN_UI_SUPABASE_USAGE_ENABLED") == "1",
        }
        grafana = settings.get("BRAIN_UI_GRAFANA_URL")
        try:
            self.grafana_url = grafana if grafana and external_https(grafana) else None
        except ValueError:
            self.grafana_url = None
        self._wiki = None
        if checkout is not None and settings.get("BRAIN_WIKI_REPO") and settings.get("BRAIN_RAW_REPO"):
            self._wiki = WikiReader(Checkout(checkout, settings["BRAIN_WIKI_REPO"]),
                                    settings["BRAIN_RAW_REPO"], self.verified_wiki_head)
        self.indexer_log = Path(settings.get("BRAIN_UI_INDEXER_LOG", DEFAULT_STATE / "indexer.log"))
        self._status = {}
        self.lock = threading.Lock()
        self.relational_lock = threading.Lock()
        self.relational_cache = MapCache()
        self.relational_policy = None

    def verified_wiki_head(self):
        observation = backlog_observation(self.backlog_file)
        if observation is None or not observation[1]:
            raise ValueError("Verified wiki observation is stale or unavailable")
        return observation[0]["wiki_sha"]

    def graph(self, *, for_layout=False):
        with self.lock:
            if self._wiki is None:
                raise ValueError("Wiki checkout not configured")
            result = self._wiki.graph()
            topics = current_affinity(DEFAULT_STATE / TOPIC_FILE, result, for_layout=for_layout)
            graph = {key: result[key] for key in ("revision", "nodes", "edges", "communities", "classification_coverage")}
            if for_layout and topics:
                graph["_load_vectors"] = lambda: layout_vectors(DEFAULT_STATE / TOPIC_FILE, result, topics["profile"])
            return graph | {"topics": topics, "affinity": topics}

    def relational_map(self, query):
        revision, mode, dims, depth, metric = relational_options(query)
        with self.relational_lock:
            graph = self.graph(for_layout=True)
            if graph["revision"] != revision:
                raise ValueError("Wiki revision changed")
            policy = self._wiki.last["policy"]
            if policy != self.relational_policy:
                self.relational_cache.items.clear()
                self.relational_policy = policy
            result = self.relational_cache.get(graph, mode, dims, depth, metric)
            if self.verified_wiki_head() != revision or self._wiki.checkout.head() != revision:
                raise ValueError("Wiki revision changed during map generation")
            return result

    def page_preview(self, query, *, full=False):
        if len(query) > 200:
            raise ValueError("Invalid page preview request")
        args = parse_qs(query, strict_parsing=True, max_num_fields=2)
        if set(args) != {"revision", "id"} or any(len(values) != 1 for values in args.values()):
            raise ValueError("Invalid page preview request")
        revision, identifier = args["revision"][0], args["id"][0]
        if not re.fullmatch(r"[a-f0-9]{40}", revision) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("Invalid page preview identifier")
        with self.lock:
            if self._wiki is None:
                raise ValueError("Wiki checkout not configured")
            if full:
                return self._wiki.page_preview(revision, identifier, full=True)
            return self._wiki.page_preview(revision, identifier)

    def runs(self):
        result = {**recent_runs(self.receipts), "worker": worker_state(self.dreamer_lock),
                  "monitoring": self.monitoring, "grafanaUrl": self.grafana_url}
        if self.monitoring["costs"] and self.backlog_file:
            try:
                path = self.backlog_file.with_name("monitoring.json")
                if not path.is_symlink() and path.stat().st_size < 16000000:
                    snapshot = json.loads(path.read_bytes())
                    if (isinstance(snapshot, dict) and isinstance(snapshot.get("runs"), list)
                            and isinstance(snapshot.get("daily", []), list)
                            and numeric(snapshot.get("at")) and snapshot["at"] < 253402300800):
                        result["monitor"] = snapshot
            except (OSError, ValueError):
                pass
        return result

    def index(self):
        dsn = self.settings.get("BRAIN_UI_DATABASE_URL")
        if not dsn:
            return None
        with psycopg.connect(dsn, connect_timeout=3,
                             options="-c default_transaction_read_only=on -c statement_timeout=2500") as db:
            return db.execute(
                "SELECT g.wiki_sha, g.profile, g.forget_hash, g.published_at "
                "FROM brain_index.state s JOIN brain_index.generations g ON g.id = s.generation "
                "WHERE s.singleton").fetchone()

    def probe(self, name):
        label = name.upper()
        url = self.settings.get(f"BRAIN_UI_{label}_HEALTH_URL")
        if name == "encoder" and not url:
            url = "http://127.0.0.1:8081/health"
        if not url:
            return None
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
            raise ValueError("Unexpected health URL format")
        with httpx.Client(timeout=3, follow_redirects=False, trust_env=False) as client:
            response = client.get(url)
            response.raise_for_status()
        if name == "encoder":
            data = response.json()
            if data.get("status") != "ok" or not isinstance(data.get("profile"), str):
                raise ValueError("Unexpected encoder health response")
            return data["profile"]
        suffix = "/.well-known/oauth-protected-resource"
        data = response.json()
        expected = url.removesuffix(suffix)
        auth = data.get("authorization_servers")
        if (not external_https(url) or expected == url or data.get("resource") != expected
                or not isinstance(auth, list) or not auth
                or not all(isinstance(item, str) and external_https(item) for item in auth)):
            raise ValueError("Invalid MCP discovery metadata")
        return True

    def status(self):
        with self.lock:
            return self._status_snapshot()

    def _status_snapshot(self):
        observed = timestamp()
        signals, revs = [], {"wiki": None, "raw": None, "index": None, "checkpoint": None}

        def emit(key, label, state, tone, source, detail, *, success=False):
            if success:
                self._status[key] = observed
            signals.append({"key": key, "label": label, "state": state, "tone": tone, "source": source,
                            "observedAt": self._status.get(key), "detail": detail})

        def check(key, label, source, action):
            try:
                value = action()
            except Exception:
                emit(key, label, "Unavailable", "warn", source, "The latest observation failed.")
                return None
            if value is None:
                emit(key, label, "Unobserved", "off", source, "No observation available.")
            else:
                emit(key, label, "Observed", "ok", source, "", success=True)
            return value

        try:
            observation = backlog_observation(self.backlog_file)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            observation = None
        pending = None
        checkpoint = None
        raw_current = False
        if observation:
            sample, raw_current = observation
            measured = sample["measured_at"]
            revs.update(raw=sample["raw_sha"], wiki=sample["wiki_sha"],
                        checkpoint=sample.get("checkpoint_raw_sha"))
            pending = sample["pending_files"]
            checkpoint = sample.get("extractor")
            partial = sample["partial_files"]
            for key, label in (("raw", "Raw evidence"), ("wiki", "Wiki"),
                               ("checkpoint", "Dreamer checkpoint"), ("pending", "Raw scan backlog")):
                self._status[key] = measured
                if key == "pending":
                    state = f"{pending:,} unscanned" if raw_current else "Stale"
                    tone = "off" if raw_current else "warn"
                    detail = (f"{pending:,} unscanned of {sample['eligible_files']:,} eligible files; "
                              f"{partial:,} partially scanned; {sample['pending_mcp_files']:,} MCP and "
                              f"{sample['pending_extractor_files']:,} extractor files pending.")
                    trend = backlog_change(sample)
                    if trend:
                        detail += f" Net change {trend}."
                elif key == "checkpoint":
                    current = bool(revs["checkpoint"] and revs["checkpoint"] == revs["raw"])
                    state = ("Current" if current else "Behind raw") if raw_current and revs["checkpoint"] else "Unverified"
                    tone = "ok" if current and raw_current else "off" if raw_current and revs["checkpoint"] else "warn"
                    detail = "Informational: compared with Raw HEAD at observation time. A backlog between scheduled runs is normal."
                else:
                    state, tone = ("Observed", "ok") if raw_current else ("Stale", "warn")
                    detail = "Revision observed by the read-only mirror refresh."
                emit(key, label, state, tone, "Git aggregate snapshot", detail)
        else:
            emit("pending", "Raw scan backlog", "Unavailable", "warn", "Git aggregate snapshot",
                 "No verified raw and wiki observation is available.")
        control = None
        if self.checkout is not None:
            try:
                local = Checkout(self.checkout, "").head()
                fetched = (self.checkout.parent / "wiki-last-fetch").stat().st_mtime
                stale = not raw_current or local != revs["wiki"]
                emit("checkout", "Wiki checkout", "Unverified" if not raw_current else "Behind" if stale else "Current",
                     "warn" if stale else "ok", "Local Git", f"Last successful sync {timestamp(fetched)}.", success=True)
                if not stale:
                    wiki = Checkout(self.checkout, "")
                    tree = wiki.files(local)
                    control = Forget.parse(wiki.read(LEDGER_PATH, local) if LEDGER_PATH in tree else None)
            except Exception:
                emit("checkout", "Wiki checkout", "Unavailable", "warn", "Local Git", "No successful sync recorded.")

        index = None
        if self.settings.get("BRAIN_UI_DATABASE_URL"):
            index = check("index", "Index generation", "PostgreSQL", self.index)
        else:
            local_index = check("index", "Indexer last success", "Local indexer log",
                                lambda: indexer_observation(self.indexer_log))
            if local_index:
                revs["index"], log_modified = local_index
                match = raw_current and revs["index"] == revs["wiki"]
                state = "Matches observed wiki" if match else "Behind observed wiki" if raw_current else "Wiki unverified"
                signals[-1].update(state=state, tone="ok" if match else "warn",
                                   detail=f"Last successful worker revision. Log updated {log_modified}; live database unverified.")
        profile = check("encoder", "Query encoder", "HTTP health", lambda: self.probe("encoder"))
        mcp = check("mcp", "MCP discovery", "OAuth protected-resource metadata", lambda: self.probe("mcp"))
        if mcp:
            signals[-1].update(state="Reachable", detail="Resource and HTTPS authorization servers match the discovery contract.")
        if index:
            revs["index"] = index[0]
            current = index[0] == revs["wiki"]
            if control is None:
                state, tone, detail = "Unverified", "warn", "Current forget policy is unavailable."
            elif index[2] != control.hash:
                state, tone, detail = "Blocked", "fail", "Index forget policy differs from the wiki."
            elif profile and profile != index[1]:
                state, tone, detail = "Profile mismatch", "warn", "Index and query encoder profiles differ."
            elif not profile:
                state, tone, detail = "Encoder unobserved", "warn", "Hybrid retrieval could not be verified."
            else:
                state, tone = ("Current", "ok") if current else ("Behind wiki", "warn")
                detail = "Wiki and index revisions match." if current else "The index serves an earlier wiki revision."
            emit("search", "Search index", state, tone, "Generation, wiki policy and encoder", detail, success=True)
        elif observation and not self.settings.get("BRAIN_UI_DATABASE_URL") and "index_health" in sample:
            state, tone, detail, checked = index_health(sample["index_health"])
            self._status["search"] = checked
            emit("search", "Search index", state, tone, "Hourly read-only coverage check", detail)
        runs = self.runs()
        worker = runs["worker"]
        ordinary = [r for r in runs["runs"] if r["label"] == "Dreamer execution"]
        ordinary.sort(key=lambda r: receipt_time(r["finishedAt"]), reverse=True)
        latest = ordinary[0] if ordinary else None
        state, tone, detail, ended = job_health(latest, worker)
        detail += f" Supervisor: {worker}."
        if latest and latest["failure"]:
            detail += " " + latest["failure"]
        if raw_current and pending is not None:
            detail += f" Raw scan backlog: {pending:,} files (informational)."
        schedules = {"dreamer": daily_schedule("com.memini.dreamer"),
                     "extractor": daily_schedule("com.memini.extractor-chatgpt")}
        if schedules["dreamer"]:
            detail += f" Scheduled daily at {schedules['dreamer']} Mac local time."
        self._status["dreamer"] = ended
        emit("dreamer", "Dreamer worker", state, tone, "Supervisor lock and local receipts", detail)
        extractor_worker = worker_state(self.extractor_dir / "run.lock")
        history = extractor_history(self.extractor_dir / "receipts", checkpoint)
        latest_export = latest_extractor_run(history)
        state, tone, detail, ended = job_health(latest_export, extractor_worker)
        if latest_export and latest_export.get("failure"):
            detail = latest_export["failure"]
        if latest_export and latest_export["source"] == "Raw export checkpoint":
            if tone == "ok":
                state = "Export published"
            detail = "Latest published export checkpoint. " + detail.replace("execution", "export")
            if not raw_current and tone == "ok":
                state, tone = "Checkpoint stale", "warn"
        elif history and history[0]["source"] == "Raw export checkpoint" and tone == "fail":
            detail += " A newer export was published separately. The worker has not recorded a recovery."
        export_checkpoint = None
        if checkpoint:
            try:
                window_end = receipt_time(checkpoint["window_end_at"]).isoformat()
                export_checkpoint = {"windowEnd": window_end}
                detail += f" Export window through {window_end} (best effort)."
            except (KeyError, ValueError, TypeError):
                pass
        detail += f" Supervisor: {extractor_worker}."
        if schedules["extractor"]:
            detail += f" Scheduled daily at {schedules['extractor']} Mac local time."
        self._status["extractor"] = ended
        if history or schedules["extractor"] or extractor_worker == "Running":
            emit("extractor", "Extractor ChatGPT", state, tone, "Local execution receipts and Raw checkpoint", detail)
        export = self.settings.get("BRAIN_OTEL_ENABLED") == "1"
        emit("telemetry", "Trace export", "Configured" if export else "Disabled", "off", "Worker settings",
             "Delivery has no live probe." if export else "Local receipts can still be available.")
        quotas = {"metrics": []}
        if self.monitoring["cloud"] and self.backlog_file:
            quotas, capacity = control_usage.report(self.backlog_file.with_name(control_usage.FILENAME))
            signals.extend(capacity)
        reports = retrieval_reports(self.backlog_file.with_name("retrieval-quality.json")
                                    if self.backlog_file else None)
        return {"observedAt": observed, "timezone": self.monitor_timezone, "signals": signals, "revisions": revs, "supabase": quotas,
                "quality": reports,
                "unscannedRawFiles": pending, "backlogCurrent": raw_current,
                "rawMonitor": sample.get("raw_dashboard") if observation else None,
                "schedules": schedules, "extractorHistory": history, "exportCheckpoint": export_checkpoint,
                "indexEvidence": "database" if index else "worker_log" if revs["index"] else None,
                "monitoring": self.monitoring, "grafanaUrl": self.grafana_url}


CSP = ("default-src 'none'; manifest-src 'self'; script-src 'self' 'unsafe-inline'; worker-src 'self'; style-src 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, host, port, reader, *, dns_name=None, handler=None):
        self.allowed_hosts = {host}
        if host == "127.0.0.1":
            self.allowed_hosts.add("localhost")
        if dns_name:
            self.allowed_hosts.add(dns_name.lower().removesuffix("."))
        self.reader = reader
        self.document = files("secondbrain").joinpath("ui/index.html").read_bytes()
        self.atlas_script = files("secondbrain").joinpath("ui/wiki-atlas.js").read_bytes()
        self.relational_script = files("secondbrain").joinpath("ui/relational-atlas.js").read_bytes()
        self.app_icons = {
            "/" + name: files("secondbrain").joinpath("ui/" + name).read_bytes()
            for name in (
                "apple-touch-icon.png", "icon-192.png", "icon-512.png",
                "favicon-16.png", "favicon-32.png", "favicon-48.png", "favicon.svg",
            )
        }
        self.app_icons["/apple-touch-icon-precomposed.png"] = self.app_icons["/apple-touch-icon.png"]
        self.icon = files("secondbrain").joinpath("ui/second-brain-icon.png").read_bytes()
        self.phone_brand_icon = files("secondbrain").joinpath("ui/phone-brand-icon.png").read_bytes()
        super().__init__((host, port), handler or Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # Paths can contain private wiki identifiers and never belong in logs.
        pass

    def reply(self, status, payload, media="application/json; charset=utf-8"):
        if isinstance(payload, dict):
            payload = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if self.path == "/api/skills":
            from .skill_room import bridge
            return bridge(self)
        if self.path != "/api/ideas":
            return self.reply(405, {"error": "Read-only resource"})
        from .ideas_host import bridge
        bridge(self)

    def do_GET(self):
        host = self.headers.get("Host", "").partition(":")[0].lower().removesuffix(".")
        cross_site = self.headers.get("Sec-Fetch-Site") == "cross-site"
        navigation = (self.path == "/" and self.headers.get("Sec-Fetch-Mode") == "navigate"
                      and self.headers.get("Sec-Fetch-Dest") == "document")
        if host not in self.server.allowed_hosts or (cross_site and not navigation):
            self.reply(403, {"error": "Origin denied"})
            return
        if self.path == "/api/mac-inventory":
            if self.client_address[0] != "127.0.0.1":
                return self.reply(403, {"error":"Local access only"})
            from .ideas_host import inventory
            try:
                self.reply(200, inventory())
            except Exception:
                self.reply(503, {"available": False})
            return
        if self.path == "/":
            self.reply(200, self.server.document, "text/html; charset=utf-8")
            return
        if self.path == "/assets/skills.js":
            return self.reply(200, files("secondbrain").joinpath("ui/skills.js").read_bytes(),
                              "text/javascript; charset=utf-8")
        if self.path == "/assets/relational-atlas.js":
            self.reply(200, self.server.relational_script, "text/javascript; charset=utf-8")
            return
        if self.path == "/assets/wiki-atlas.js":
            self.reply(200, self.server.atlas_script, "text/javascript; charset=utf-8")
            return
        if self.path in self.server.app_icons:
            media = "image/svg+xml" if self.path.endswith(".svg") else "image/png"
            return self.reply(200, self.server.app_icons[self.path], media)
        if self.path == "/manifest.webmanifest":
            return self.reply(200, {
                "name": "Memini", "short_name": "Memini", "id": "/",
                "start_url": "/#graph", "scope": "/", "display": "standalone",
                "theme_color": "#101a28", "background_color": "#101a28",
                "icons": [{"src": f"/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png"}
                          for size in (192, 512)],
            }, "application/manifest+json")
        if self.path == "/assets/phone-brand-icon.png":
            self.reply(200, self.server.phone_brand_icon, "image/png")
            return
        if self.path == "/assets/second-brain-icon.png":
            self.reply(200, self.server.icon, "image/png")
            return
        if self.path == "/healthz":
            self.reply(200, {"ok": True})
            return
        parsed = urlsplit(self.path)
        if parsed.path == "/api/page-body":
            try:
                result = self.server.reader.page_preview(parsed.query, full=True)
            except Exception:
                self.reply(503, {"error":"Page unavailable or revision changed"})
                return
            self.reply(200, result)
            return
        if parsed.path == "/api/page-preview":
            try:
                result = self.server.reader.page_preview(parsed.query)
            except Exception:
                self.reply(503, {"error": "Page preview unavailable or Wiki revision changed"})
                return
            self.reply(200, result)
            return
        if parsed.path == "/api/relational-map":
            try:
                result = self.server.reader.relational_map(parsed.query)
            except Exception as exc:
                print(f"Relational map unavailable ({type(exc).__name__})", file=sys.stderr)
                self.reply(503, {"error": "Relational geometry unavailable or Wiki revision changed"})
                return
            self.reply(200, result)
            return
        endpoint = {"/api/graph": self.server.reader.graph, "/api/status": self.server.reader.status,
                    "/api/runs": self.server.reader.runs}.get(self.path)
        if endpoint is None:
            self.reply(404, {"error": "Path not found"})
            return
        try:
            result = endpoint()
        except Exception as exc:
            print(f"Control UI {self.path} unavailable ({type(exc).__name__})", file=sys.stderr)
            self.reply(503, {"error": "Live data unavailable"})
            return
        self.reply(200, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--dns-name", help="exact MagicDNS name of this Tailscale node")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--wiki-checkout", type=Path)
    args = parser.parse_args()
    address = ipaddress.IPv4Address(args.host)
    if not address.is_loopback and address not in ipaddress.IPv4Network("100.64.0.0/10"):
        parser.error("Bind to loopback or the assigned Tailscale IPv4 address.")
    cfg = args.config or DEFAULT_CONFIG
    configured = private_settings(cfg) if args.config is not None or cfg.exists() else {}
    settings = {key: configured.get(key, os.environ.get(key)) for key in SETTINGS
                if key in configured or key in os.environ}
    checkout = args.wiki_checkout
    if checkout is None and settings.get("BRAIN_UI_WIKI_CHECKOUT"):
        checkout = Path(settings["BRAIN_UI_WIKI_CHECKOUT"])
    if checkout is not None and not checkout.is_absolute():
        parser.error("Wiki checkout must be an absolute path.")
    with Server(args.host, args.port, Reader(settings, checkout), dns_name=args.dns_name) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
