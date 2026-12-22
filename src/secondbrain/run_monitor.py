"""Forward bounded execution summaries and cache the private Grafana read model."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import unquote, urlsplit

import httpx

from .supervisor import DEFAULT_STATE, private_settings
from .indexer_telemetry import inherited_settings

ROOT = DEFAULT_STATE / "control-ui"
CONF = Path.home() / ".config/memini"
DAY = 86400
JOBS = ("Ideator", "Dreamer", "External profile", "Classification", "Wiki link review", "People and projects", "Dreamer dry run",
        "ChatGPT", "Mail", "Portfolio", "Indexer")
NUMBERS = ("duration", "input", "output", "usd", "calls", "priced", "records")
STATES = ("ok", "error", "setup-required")


def atomic(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(value, f, allow_nan=False)
    os.replace(f.name, path)


def clean(row):
    from .control_ui import numeric, RECEIPT_ID
    if ((row["job"] not in JOBS and not re.fullmatch(r"Extractor [a-z][a-z0-9-]{0,47}", row["job"]))
            or row["state"] not in STATES
            or not RECEIPT_ID.fullmatch(row["id"]) or not numeric(row["end"])):
        raise ValueError
    safe = {k: row[k] for k in ("job", "id", "state", "end")}
    for k in NUMBERS:
        if numeric(row.get(k)):
            safe[k] = row[k]
    if RECEIPT_ID.fullmatch(row.get("trace") or ""):
        safe["trace"] = row["trace"]
    return safe


def event(data, source):
    from .control_ui import run_model, receipt_time
    if source in ("dream", "ideator"):
        r = run_model(data)
        job = {"external-profile": "External profile", "entity-backfill": "People and projects", "graph-backfill": "Wiki link review", "classification-backfill": "Classification"}.get(r["kind"], "Dreamer")
        if source == "ideator":
            job = "Ideator"
        if data.get("dry_run") is True:
            job = "Dreamer dry run"
        calls = r["calls"]
        row = dict(job=job, id=r["id"], trace=r["trace"], end=receipt_time(r["finishedAt"]).timestamp(),
                   duration=r["duration"], state=data["outcome"], calls=len(calls),
                   priced=sum(c["estimate"] is not None for c in calls))
        for key in ("input", "output", "estimate"):
            values = [c[key] for c in calls if c[key] is not None]
            if values:
                row["usd" if key == "estimate" else key] = sum(values)
    else:
        if source == "chat":
            job = "ChatGPT"
        elif data.get("extractor_schema") == 1:
            job = "Extractor " + data["source"]
        else:
            job = {"mail": "Mail", "portfolio": "Portfolio"}[data["source"]]
        end = receipt_time(data["ended_at"])
        outcome = data["outcome"]
        usage = data.get("usage", {})
        row = dict(id=data["id"], job=job, end=end.timestamp(), records=data.get("records"),
                   duration=(end - receipt_time(data["started_at"])).total_seconds(),
                   state={"published":"ok","failed":"error"}.get(outcome, outcome))
        for key in ("input", "output", "usd"):
            row[key] = usage.get(key)
        if "usd" in usage:
            row.update(calls=1, priced=1)
    return clean(row)


def collect(config, since):
    from .control_ui import DEFAULT_RECEIPTS, RECEIPT_ID
    sources = {"ideator":DEFAULT_STATE / "ideator/receipts", "dream":Path(config.get("BRAIN_STATE_DIR", DEFAULT_RECEIPTS)).expanduser() / "receipts",
               "chat":DEFAULT_STATE / "extractor-chatgpt/receipts", "local":Path(os.environ.get("BRAIN_EXTRACTOR_DIR", CONF / "extractors")) / "receipts"}
    rows, skipped = {}, 0
    for source, folder in sources.items():
        for path in folder.glob("*.json"):
            try:
                if not RECEIPT_ID.fullmatch(path.stem) or path.is_symlink() or path.stat().st_mtime < since:
                    continue
                if path.stat().st_size > 2000000:
                    raise ValueError
                row = event(json.loads(path.read_bytes()), source)
                if row["id"] != path.stem:
                    raise ValueError
                if row["end"] >= since:
                    rows[row["id"]] = row
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                skipped += 1
    return rows, skipped


def send(config, rows):
    from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest, ExportLogsServiceResponse
    env = inherited_settings(config)
    base = "OTEL_EXPORTER_OTLP"
    endpoint = env.get(base+"_LOGS_ENDPOINT") or env[base+"_ENDPOINT"].rstrip("/") + "/v1/logs"
    target = urlsplit(endpoint)
    if target.scheme != "https" or not (target.hostname or "").endswith(".grafana.net"):
        raise ValueError
    headers = {"Content-Type":"application/x-protobuf"}
    for pair in (env.get(base+"_LOGS_HEADERS") or env.get(base+"_HEADERS","")).split(","):
        key, _, val = pair.partition("=")
        if key.strip().lower() == "authorization":
            headers["Authorization"] = unquote(val.strip())
    request = ExportLogsServiceRequest()
    group = request.resource_logs.add()
    group.resource.attributes.add(key="service.name").value.string_value = "brain-runs"
    stream = group.scope_logs.add()
    stream.scope.name = "secondbrain.monitor"
    stamp = time.time_ns()
    for i, row in enumerate(rows):
        record = stream.log_records.add(time_unix_nano=stamp+i, observed_time_unix_nano=stamp+i)
        record.body.string_value = json.dumps(clean(row), separators=(",",":"))
    with httpx.Client(timeout=12, trust_env=False) as client:
        response = client.post(endpoint, headers=headers, content=request.SerializeToString())
        response.raise_for_status()
        if response.content and ExportLogsServiceResponse.FromString(response.content).partial_success.rejected_log_records:
            raise ValueError


def reader():
    # The same stack's read-only catalog credential, never the OTLP writer.
    path = CONF / "grafana-read.env"
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise PermissionError
    cfg = {}
    for line in path.read_text().splitlines():
        key, _, value = line.strip().removeprefix("export ").partition("=")
        cfg[key.strip()] = value.strip().strip("'\"")
    host = cfg["GRAFANA_LOKI_URL"].rstrip("/")
    if not re.fullmatch(r"https://logs-[a-zA-Z0-9.-]+\.grafana\.net", host):
        raise ValueError
    return host, (cfg["GRAFANA_LOKI_USER"], cfg["GRAFANA_READ_TOKEN"])


def query(now):
    host, auth = reader()
    params = {"query":'{service_name=~"brain-runs|brain-indexer"}',
              "start":str(int((now-7*DAY)*1e9)), "end":str(int(now*1e9)), "limit":5000}
    with httpx.Client(auth=auth, trust_env=False, timeout=18) as client:
        response = client.get(host + "/loki/api/v1/query_range", params=params)
        response.raise_for_status()
        streams = response.json()["data"]["result"]
    import hashlib
    runs, total = {}, 0
    for stream in streams:
        meta = stream["stream"]
        for value in stream["values"]:
            total += 1
            stamp, line = value[:2]
            try:
                if meta["service_name"] == "brain-indexer":
                    if line != "Indexer run completed":
                        continue
                    fields = {**meta, **(value[2] if len(value)>2 else {})}
                    row = clean(dict(job="Indexer", id=hashlib.sha256(stamp.encode()).hexdigest()[:32],
                                     end=int(stamp)/1e9, duration=float(fields["duration_seconds"]),
                                     state="error" if fields["outcome"]=="error" else "ok"))
                else:
                    row = clean(json.loads(line))
                if now-7*DAY <= row["end"] <= now+30:
                    if row["id"] not in runs or row.get("priced",0) > runs[row["id"]].get("priced",0):
                        runs[row["id"]] = row
            except (TypeError, ValueError, KeyError, AttributeError):
                continue
    return runs, total >= 5000


def retain(history, rows, now, zone="UTC"):
    """Keep 62 days of details and compact older days to per-job cost totals."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(zone)
    def day(ts):
        return datetime.fromtimestamp(ts, tz).date().isoformat()
    cutoff = day(now-62*DAY)
    oldest = day(now-400*DAY)
    totals = {(x["date"], x["job"]):dict(x) for x in history.get("daily", []) if x["date"] >= oldest}
    unique = {r["id"]:r for r in history.get("runs", [])}
    for r in rows:
        prior = unique.get(r["id"])
        if prior and (prior.get("priced",0)>r.get("priced",0) or
                      (prior.get("origin")=="Grafana" and r["origin"]=="Local")):
            continue
        unique[r["id"]] = r
    current = []
    for r in unique.values():
        stamp = day(r["end"])
        if stamp >= cutoff:
            current.append(r)
        elif stamp >= oldest:
            rec = totals.setdefault((stamp,r["job"]),dict(date=stamp, job=r["job"], n=0,
                 pricedRuns=0, usd=0, failed=0, failedUsd=0, tokens=0, priced=0))
            rec["n"] += 1
            rec["failed"] += int(r["state"]=="error")
            rec["pricedRuns"] += int("usd" in r)
            rec["usd"] += r.get("usd",0)
            rec["priced"] += r.get("priced",0)
            rec["tokens"] += r.get("input",0)+r.get("output",0)
            if r["state"]=="error":
                rec["failedUsd"] += r.get("usd",0)
    return {"runs":sorted(current,key=lambda r:r["end"],reverse=True), "daily":list(totals.values())}


def main():
    os.umask(0o077)
    config = private_settings(CONF / "jobs.json")
    now = time.time()
    rows, skipped = collect(config, now-7*DAY)
    journal = ROOT / "forwarded.json"
    sent = set(json.loads(journal.read_text())) if journal.exists() else set()
    # Re-emit enriched receipts once. Queries deduplicate on stable run ID.
    def delivery(row):
        return row["id"] + (":cost" if "usd" in row else "")
    pending = [row for row in rows.values() if delivery(row) not in sent]
    status = {"skipped":skipped, "at":now}
    try:
        for i in range(0,len(pending),200):
            batch = pending[i:i+200]
            send(config, batch)
            sent.update(delivery(r) for r in batch)
            atomic(journal, sorted(sent.intersection(delivery(row) for row in rows.values())))
        status["export"] = "OK"
    except Exception as exc:
        status["export"] = type(exc).__name__
    status["pending"] = sum(delivery(row) not in sent for row in rows.values())
    try:
        remote, limited = query(time.time())
        status.update(read="OK", limited=limited)
    except Exception as exc:
        status["read"] = type(exc).__name__
        remote = {}
    status["remote"] = len(remote)
    status["local"] = len(rows.keys()-remote.keys())
    print("Brain monitoring", json.dumps(status), flush=True)
    data = [dict(r, origin="Grafana" if k in remote else "Local") for k,r in (rows | remote).items()]
    target = ROOT / "monitoring.json"
    previous = json.loads(target.read_bytes()) if target.exists() else {}
    coverage = previous.get("coverageStart", min([now]+[r["end"] for r in data]))
    # Setup is an observed worker outcome. Credential storage is private to the collector.
    atomic(target, {**status, "coverageStart":coverage,
                    **retain(previous, data, now, config.get("BRAIN_MONITOR_TIMEZONE", "UTC"))})


if __name__ == "__main__":
    main()
