"""Supabase Free capacity. Store numeric project aggregates only on the Mac."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from math import ceil
import os
import re
from pathlib import Path
from statistics import median
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


BASE = "https://api.supabase.com/v1/projects/"
ROOT = Path.home() / "Library/Application Support/Memini/control-ui"
FILENAME = "supabase-usage.json"
HOUR = 3600
MONTH = 30 * 24
DB_LIMIT = 500_000_000
FIELDS = ("invocations", "e5", "http_bytes", "unknown_size", "index_bytes")
# Previous five-column buckets remain usable for totals. Only newly
# attributed hours contribute to the per-function measurements.
DETAIL = ("mcp", "mcp_errors", "embeds", "embed_timed", "embed_ms", "mcp_bytes", "e5_bytes")
SIZE = """SELECT (SELECT sum(pg_catalog.pg_database_size(datname))::bigint FROM pg_catalog.pg_database) AS database_bytes,
       (SELECT sum(pg_catalog.pg_total_relation_size(c.oid))::bigint
          FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='brain_model' AND c.relkind='r') AS model_bytes,
       (SELECT sum(pg_catalog.pg_total_relation_size(c.oid))::bigint
          FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='brain_index' AND c.relkind='r') AS search_bytes"""
OUTCOMES = ("ok", "timeout", "rate_limit", "worker_limit", "upstream_5xx", "http_error",
            "invalid_response", "profile_mismatch", "unconfigured", "invalid_origin", "unavailable", "other")
SEARCH_SQL = ", ".join(f"countIf(outcome='{key}') AS search_{key}" for key in OUTCOMES)
TRAFFIC = f"""SELECT {SEARCH_SQL}, toUnixTimestamp(toStartOfHour(timestamp)) AS hour_start,
       countIf(source = 'function_edge_logs') AS invocations,
       countIf(worker) AS e5, countIf(gateway) AS mcp,
       countIf(gateway AND startsWith(log_attributes['response.status_code'],'5')) AS mcp_errors,
       countIf(encoded) AS embeds, countIf(encoded AND isNotNull(duration)) AS embed_timed,
       sumIf(ifNull(duration,0),encoded) AS embed_ms,
       sumIf(bytes_out,gateway) AS mcp_bytes, sumIf(bytes_out,worker) AS e5_bytes,
       sumIf(bytes_out,source!='function_logs') AS http_bytes,
       countIf(source!='function_logs' AND empty(log_attributes['response.headers.content_length'])) AS unknown_size
  FROM (SELECT timestamp, source, log_attributes,
        if(source='function_logs',extract(event_message,'^memini_retrieval_v1 ([a-z0-9_]+)'),'') AS outcome,
        source='function_edge_logs' AND match(log_attributes['request.pathname'], '/memini-mcp(/|$)') AS gateway,
        source='function_edge_logs' AND match(log_attributes['request.pathname'], '/memini-e5(/|$)') AS worker,
        source='function_edge_logs' AND endsWith(log_attributes['request.pathname'], '/memini-e5/embed')
            AND log_attributes['response.status_code']='200' AS encoded,
        toUInt64OrNull(log_attributes['execution_time_ms']) AS duration,
        toUInt64OrZero(log_attributes['response.headers.content_length']) AS bytes_out
     FROM logs
     WHERE (source IN ('edge_logs','function_edge_logs') AND log_attributes['request.method'] != 'OPTIONS')
        OR (source='function_logs' AND startsWith(event_message,'memini_retrieval_v1 '))) AS requests
 GROUP BY hour_start ORDER BY hour_start"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(endpoint, body=None):
    project = os.environ["SUPABASE_PROJECT_REF"]
    if not re.fullmatch(r"[a-z0-9]{20}", project):
        raise ValueError("Invalid Supabase project reference")
    request = Request(BASE + project + endpoint,
                      data=json.dumps(body).encode() if body else None,
                      headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"],
                               "Content-Type": "application/json", "User-Agent": "Memini-usage/1"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=45) as response:
        return json.loads(response.read(65536))


def count(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 0 <= value <= 10**16:
        raise ValueError("Invalid usage counter")
    return value


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(path):
    if path and not path.is_symlink() and path.is_file() and path.stat().st_size <= 512_000:
        data = json.loads(path.read_bytes())
        if data.get("version") == 1:
            return data
    return {}


def index_totals(path, start, end):
    """Measure returned SQL field bytes, excluding protocol overhead and retries."""
    totals = {}
    if path.is_file() and not path.is_symlink():
        with path.open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 4_000_000))
            for line in f:
                try:
                    row = json.loads(line)
                    at = count(row["read_at"])
                    if start <= at < end:
                        hour = at // HOUR * HOUR
                        totals[hour] = totals.get(hour, 0) + count(row["read_bytes"])
                except (KeyError, ValueError, TypeError):
                    continue
    return totals


def collect(root, now, request=fetch, *, project=None):
    # Re-read complete UTC hours so late arrivals are counted once. Free logs
    # cover 24 hours. Never fill gaps after a prolonged outage with zeros.
    end = (now - 600) // HOUR * HOUR
    start = end - 22 * HOUR
    try:
        snapshot = read(root / FILENAME)
    except (OSError, ValueError, AttributeError):
        snapshot = {}
    if project is not None:
        if not re.fullmatch(r"[a-z0-9]{20}", project):
            raise ValueError("Invalid Supabase project reference")
        fingerprint = hashlib.sha256(project.encode("ascii")).hexdigest()
        if snapshot and snapshot.get("project") != fingerprint:
            raise ValueError("Use a separate control directory for each project")
        snapshot["project"] = fingerprint
    snapshot["version"] = 1
    errors = []
    try:
        size = request("/database/query/read-only", {"query": SIZE})[0]
        used = count(size["database_bytes"])
        if not used:
            raise ValueError("No database observation")
        # Keep the latest observation per hour, including the last pre-upgrade sample.
        history = {h: count(n) for h, n in snapshot.get("storage", {}).items()
                   if now - MONTH * HOUR <= count(h) <= now}
        if snapshot.get("db_at") and now - MONTH * HOUR <= count(snapshot["db_at"]) <= now:
            history[str(snapshot["db_at"] // HOUR * HOUR)] = count(snapshot["database"])
        history[str(now // HOUR * HOUR)] = used
        snapshot.update(database=used, model=count(size["model_bytes"] or 0), db_at=now,
                        search_bytes=count(size["search_bytes"]) if size.get("search_bytes") is not None else None,
                        storage=history)
    except Exception as exc:
        errors.append(("database", type(exc).__name__, getattr(exc, "code", None)))
    try:
        response = request("/analytics/endpoints/logs?" + urlencode({
            "sql": TRAFFIC, "iso_timestamp_start": utc(start), "iso_timestamp_end": utc(end)}))
        if response.get("error") or not response["result"]:
            raise ValueError("No log observations")
        hours = {k: v for k, v in snapshot.get("hours", {}).items()
                 if end - MONTH * HOUR <= count(k) < end}
        # Keep the five original counters readable across a rolling UI upgrade.
        components = {k: v for k, v in snapshot.get("components", {}).items() if k in hours}
        index = index_totals(root.parent / "indexer.log", start, end)
        searches = {k: v for k, v in snapshot.get("searches", {}).items() if k in hours}
        seen = set()
        for row in response["result"]:
            h = count(row["hour_start"])
            if start <= h < end and h % HOUR == 0:
                values = [count(row[k]) for k in FIELDS[:-1]]
                if values[1] > values[0]:
                    raise ValueError("Inconsistent totals")
                details = [count(row[k]) for k in DETAIL] if "mcp" in row else []
                if details:
                    gateway, errors_5xx, embeds, timed, _, mbytes, ebytes = details
                    if (gateway + values[1] > values[0] or errors_5xx > gateway
                            or timed > embeds or embeds > values[1] or mbytes + ebytes > values[2]):
                        raise ValueError("Inconsistent component counts")
                    components[str(h)] = details
                else:
                    components.pop(str(h), None)
                if "search_ok" in row:
                    searches[str(h)] = {k: n for k in OUTCOMES if (n := count(row["search_" + k]))}
                seen.add(h)
                previous = hours.get(str(h), [0] * len(FIELDS))
                hours[str(h)] = values + [max(index.get(h, 0), count(previous[-1]))]
        if not seen:
            raise ValueError("Incomplete log response")
        # Hours with no HTTP traffic can still have local Indexer reads.
        for h, n in index.items():
            if h not in seen:
                hours.setdefault(str(h), [0, 0, 0, 0, n])
        snapshot.update(hours=hours, searches=searches, components=components, logs_at=max(seen) + HOUR)
    except Exception as exc:
        errors.append(("analytics", type(exc).__name__, getattr(exc, "code", None)))
    return snapshot, errors


def database_trend(storage, current):
    # Median of pairwise slopes on daily closing sizes resists a transient
    # index rebuild. Require a week of evidence before extrapolating.
    daily = {}
    for hour, used in storage:
        daily[hour // 86400] = (hour, used)
    points = list(daily.values())
    if len(points) < 8 or points[-1][0] - points[0][0] < 7 * 86400:
        return None
    rate = median((new - old) * 86400 / (end - start)
                  for i, (start, old) in enumerate(points) for end, new in points[i + 1:])
    remaining = max(0, DB_LIMIT - current)
    return {"bytesDay": round(rate),
            "daysLeft": 0 if not remaining else ceil(remaining / rate) if rate > 0 else None}


def summarize(snapshot, now):
    measured = count(snapshot.get("db_at", 0))
    logged = count(snapshot.get("logs_at", 0))
    if max(measured, logged) > now + 300:
        raise ValueError("Future observation")
    cutoff = now // HOUR * HOUR - MONTH * HOUR
    buckets = sorted((count(h), row) for h, row in snapshot.get("hours", {}).items()
                     if cutoff <= count(h) < logged)
    hours = [row for _, row in buckets]
    if any(not isinstance(row, list) or len(row) != len(FIELDS) for row in hours):
        raise ValueError("Unexpected bucket")
    totals = {key: sum(count(row[i]) for row in hours) for i, key in enumerate(FIELDS)}
    components = snapshot.get("components", {})
    detail = [components[str(h)] for h, _ in buckets if str(h) in components]
    if any(not isinstance(row, list) or len(row) != len(DETAIL) for row in detail):
        raise ValueError("Unexpected component bucket")
    edge = {k: sum(count(row[i]) for row in detail) for i, k in enumerate(DETAIL)}
    edge["hours"] = len(detail)
    observations = snapshot.get("searches", {})
    rows = [observations[str(h)] for h, _ in buckets if str(h) in observations]
    outcomes = {k: sum(count(row.get(k, 0)) for row in rows) for k in OUTCOMES}
    if sum(outcomes.values()):
        edge["outcomes"] = outcomes
    edge["e5"] = sum(count(row[1]) for h, row in buckets if str(h) in components)
    storage = {count(h): count(n) for h, n in snapshot.get("storage", {}).items()
               if cutoff <= count(h) <= measured}
    if measured:
        storage[measured // HOUR * HOUR] = count(snapshot["database"])
    search = snapshot.get("search_bytes")
    samples = sorted(storage.items())
    trend = None
    if measured and now - measured <= 12 * HOUR:
        trend = database_trend(samples, snapshot["database"])
    # Expose only aggregate measurements, never request paths or log events.
    series = [[h, row[0], row[2] + row[4]] for h, row in buckets]
    metrics = []

    def add(key, name, value, limit, at):
        stale = now - at > 12 * HOUR
        critical = value * 10 >= limit * 9
        warning = value * 10 >= limit * 7
        tone = "fail" if critical else "warn" if stale or warning else "ok"
        metrics.append(dict(key=key, name=name, value=value, limit=limit, tone=tone,
                            at=at, stale=stale, percent=round(value * 100 / limit, 2)))

    if measured:
        add("database", "Database", count(snapshot["database"]), DB_LIMIT, measured)
    if logged and hours:
        def project(value):
            return round(value * MONTH / len(hours))
        add("functions", "Edge invocations", project(totals["invocations"]), 500_000, logged)
        add("traffic", "Observed traffic", project(totals["http_bytes"] + totals["index_bytes"]),
            5_000_000_000, logged)
    return dict(metrics=metrics, hours=len(hours), model=count(snapshot.get("model", 0)),
                searchBytes=None if search is None else count(search), edge=edge,
                storage=samples, trend=trend, series=series, **totals)


def report(path, now=None):
    if not path or not path.is_file():
        return {"metrics": []}, []
    try:
        data = summarize(read(path), int(time.time()) if now is None else now)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        data = {"metrics": []}
    signals = []
    for m in data["metrics"]:
        suffix = " of Free" if m["key"] == "database" else " projected · 30 days"
        state = f"{m['percent']:g}%" + suffix
        if m["stale"]:
            state = "Stale · " + state
        if m["key"] == "database":
            detail = "PostgreSQL databases including templates. At 70% review growth and evaluate moving E5 to the Mac."
        else:
            detail = f"Estimated from {data['hours']} observed project hours. Confirm organization totals in Supabase Usage."
            if m["key"] == "traffic":
                detail += " Partial HTTP, Indexer and Atlas payloads only."
        signals.append(dict(key="quota-" + m["key"], label="Supabase · " + m["name"], state=state,
                            tone=m["tone"], source="Project usage sample", detail=detail, observedAt=utc(m["at"])))
    if len(signals) < 3 and path:
        signals.append(dict(key="quota-sample", label="Supabase quotas", state="Incomplete", tone="warn",
                            source="Project usage sample", detail="One or more measurements are unavailable.",
                            observedAt=None))
    return data, signals


def main():
    os.umask(0o077)
    if not all(os.getenv(k) for k in ("SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF")):
        raise SystemExit("Set SUPABASE_ACCESS_TOKEN and SUPABASE_PROJECT_REF for this optional sampler.")
    root = Path(os.getenv("MEMINI_CONTROL_DIR", str(ROOT))).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        data, errors = collect(root, int(time.time()), project=os.environ["SUPABASE_PROJECT_REF"])
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    info = summarize(data, int(time.time()))
    with tempfile.NamedTemporaryFile(dir=root, mode="w", delete=False) as handle:
        json.dump(data, handle, separators=(",", ":"), allow_nan=False)
    os.replace(handle.name, root / FILENAME)
    for m in info["metrics"]:
        print(m["name"], m["value"], "of", m["limit"], m["tone"])
    print("Observed hours", info["hours"], "E5 invocations", info["e5"], "model bytes", info["model"])
    print("Cloud component hours", info["edge"]["hours"], "MCP requests", info["edge"]["mcp"],
          "successful E5 embeds", info["edge"]["embeds"], "index bytes", info["searchBytes"])
    for source, kind, status in errors:
        print("Collection failed", source, kind, status)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
