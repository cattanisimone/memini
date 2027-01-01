"""Owner-only, local Skill Extractor review. No store, network or model credentials."""
from datetime import datetime
import difflib
import fcntl
import json
import os
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from . import skill_extractor as worker, skill_curator, skill_sources
from .skill_evidence import digest

WEEK = re.compile(r"[0-9]{4}-W(?:0[1-9]|[1-4][0-9]|5[0-3])")
HASH = re.compile("[a-f0-9]{64}")
MODES = ("off", "observe", "review", "auto")
PUBLIC = ("week", "name", "status", "operation", "episodes", "mode", "calls", "raw_count",
          "static_check", "kind", "origins", "comparison", "blocked_sources", "refresh", "friction", "scores", "tokens", "passed", "improved_cases", "token_saving", "violations", "evidence", "withdraw", "at")


def read(path, default=None):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Invalid input")
    if not path.exists() and default is not None:
        return default
    if not path.is_file() or path.stat().st_size > 4_000_000:
        raise ValueError("Invalid file")
    return json.loads(path.read_bytes())


def settings(state, base):
    """Apply local restrictions within the operator's configured ceiling."""
    override = read(state / "preferences.json", {})
    allowed = MODES[:MODES.index(base.get("mode", "off")) + 1]
    mode = override.get("mode", allowed[-1])
    if mode not in MODES:
        raise ValueError("Bad preference")
    return {**base, "mode": MODES[min(MODES.index(mode), len(allowed)-1)],
            "read_raw": base.get("read_raw") is True and override.get("read_raw", True) is True}


def current_week():
    return datetime.now(ZoneInfo(os.environ.get("BRAIN_SKILL_ZONE", "UTC"))).strftime("%G-W%V")


def package(state, row, catalog):
    key, name, op = row["digest"], row["name"], row["operation"]
    if (not HASH.fullmatch(key) or not worker.NAME.fullmatch(name) or not row.get("passed")
            or op not in ("create", "improve", "simplify", "retire")
            or (op == "create") != (name not in catalog)):
        raise ValueError("Invalid proposal")
    old = catalog.get(name, "")
    folder = state / "packages" / key
    path = folder / "SKILL.md"
    if (folder.is_symlink() or folder.parent.is_symlink() or path.is_symlink()
            or not path.is_file() or path.stat().st_size > 16000):
        raise ValueError("Unsafe package")
    body = path.read_text(encoding="utf-8")
    if (digest(old) != row["base"] or digest(body) != row["content"]
            or digest(op + "\n" + body) != key or not body.startswith("---\nname: " + name + "\n")
            or (op == "retire" and body != old)):
        raise ValueError("Stale proposal")
    new = "" if op == "retire" else body
    attachments = {} if op == "retire" else skill_sources.assets(body, folder)
    return {"text": new, "attachments": attachments, "diff": list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                                          lineterm="", n=3))[2:]}


def inspect(state, plugin, base):
    cfg = settings(state, base)
    key = digest(json.dumps([base, cfg], sort_keys=True))
    catalog = worker.catalog_at(plugin / "skills")
    version = read(plugin / "plugin.json", {}).get("version")
    events = read(state / "observations.json", [])
    observations = worker.outcomes(events, catalog)
    impact = worker.impact(events, catalog)
    enabled = cfg.get("curation", {}).get("enabled") is True
    repos, trusted = skill_sources.policy(cfg) if enabled else ([], [])
    registry = {}
    lineage = {}
    checks = read(state / "clients.json", {})
    clients = [{k: c.get(k) for k in ("name", "version", "result", "at")}
               for c in checks.get("clients", [])[:20]]
    week = current_week()
    dispatch = os.environ.get("BRAIN_SKILL_DELIVERY") == "1"
    rows = []
    for path in sorted((state / "weeks").glob("*.json"), reverse=True):
        if not WEEK.fullmatch(path.stem):
            continue
        row = read(path)
        if row["week"] != path.stem:
            raise ValueError("Receipt mismatch")
        name = row.get("name")
        if (name in catalog and row.get("content") == digest(catalog[name])
                and row["status"] in ("ready", "approved") and row["operation"] != "retire"):
            lineage.setdefault(name, {k: row[k] for k in ("kind","origins","week") if k in row})
        if len(rows) >= 52:
            continue
        if enabled and not registry and row.get("registry"):
            registry = {r["repo"]: r for r in row["registry"]}
        item = {k: row[k] for k in PUBLIC if k in row}
        sent = read(state / "delivery" / path.name, {})
        item["delivery"] = {k: sent[k] for k in ("published", "revision", "checked_at") if k in sent}
        name = row.get("name")
        item["matches"] = bool(name in catalog and row.get("content") == digest(catalog[name])
                               and row.get("operation") != "retire")
        if row["status"] in ("review", "approved") and not sent.get("published"):
            if path.stem != week:
                item["blocked"] = "expired"
            else:
                try:
                    preview = package(state, row, catalog)
                    if row.get("origins"):
                        skill_curator.package_files(state / "packages" / row["digest"], preview["text"], row, cfg)
                    item.update(preview)
                except (ValueError, KeyError, OSError):
                    item["blocked"] = "changed"
                else:
                    item["digest"] = row["digest"]
                    if name in cfg.get("protected", []):
                        item["blocked"] = "protected"
                    elif cfg["mode"] not in ("auto", "review"):
                        item["blocked"] = "paused"
        rows.append(item)
    if enabled and not registry:
        registry = {r["repo"]: r for r in read(state / "registry.json", [])}
    initial = (["skills.sh"] if enabled and cfg["curation"].get("directory") else []) + repos
    sources = [dict(registry.get(repo, {"repo": repo, "status": "pending"}), automatic=repo in trusted)
               for repo in dict.fromkeys(initial + list(registry))]
    return dict(week=week, registry=sources, schedule=os.getenv("BRAIN_SKILL_SCHEDULE"), version=version,
                mode=cfg["mode"], modes=MODES[:MODES.index(base["mode"])+1], raw=cfg["read_raw"],
                allowRaw=base.get("read_raw") is True, topics=sorted(cfg.get("topics", {})),
                config=key, dispatch=dispatch, clients=clients, runs=rows,
                catalog=[dict(name=n, text=t, protected=n in cfg.get("protected", []),
                              content=digest(t), usage=observations.get(n, {}), impact=impact.get(n, {}), **lineage.get(n, {})) for n, t in catalog.items()])


def handle(data):
    if not isinstance(data, dict):
        raise ValueError()
    if not os.getenv("BRAIN_SKILL_STATE"):
        return {"configured": False}
    state = Path(os.environ["BRAIN_SKILL_STATE"])
    plugin = Path(os.environ["BRAIN_SKILL_PLUGIN"])
    if (state.is_symlink() or not state.is_dir() or state.stat().st_uid != os.getuid()
            or state.stat().st_mode & 0o077 or plugin.is_symlink() or not plugin.is_dir()):
        raise ValueError("Private inputs required")
    base = read(Path(os.environ["BRAIN_SKILL_CONFIG"]))
    def snapshot():
        return {"configured": True, **inspect(state, plugin, base)}
    if data == {"action": "read"}:
        return snapshot()
    with (state / "deployment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = snapshot()
        action = data.get("action")
        if action == "outcome" and set(data) == {"action", "name", "content", "task", "client", "result"}:
            if (not any(item["name"] == data["name"] and item["content"] == data["content"]
                        for item in current["catalog"]) or data["client"] not in ("codex", "claude-code", "claude-web", "other")
                    or data["result"] not in ("first_pass", "corrected", "failed", "false_trigger", "missed", "unknown")
                    or not isinstance(data["task"], str) or not re.fullmatch("[a-f0-9]{32}", data["task"])):
                raise ValueError("Invalid skill observation")
            target = state / "observations.json"
            events = read(target, [])
            if not any(e["task"] == data["task"] and e["client"] == data["client"]
                       and e["name"] == data["name"] for e in events):
                events.append({k: v for k, v in data.items() if k != "action"})
                worker.save(target, events[-10000:])
        elif action == "settings" and set(data) == {"action", "config", "mode", "raw"}:
            if (data["config"] != current["config"] or data["mode"] not in current["modes"]
                    or type(data["raw"]) is not bool or data["raw"] and not current["allowRaw"]):
                raise ValueError("Invalid settings")
            worker.save(state / "preferences.json", {"mode": data["mode"], "read_raw": data["raw"]})
        elif action in ("approve", "reject", "publish") and set(data) == {"week", "digest", "action"}:
            row = next((r for r in current["runs"] if r["week"] == current["week"]), None)
            if (not row or row.get("blocked") or row["week"] != data["week"]
                    or not row.get("digest") or row["digest"] != data["digest"]):
                raise ValueError("Stale review")
            if action == "publish":
                if not current["dispatch"] or row["status"] != "approved":
                    raise ValueError("Approval required")
                worker.save(state / "publish-requests" / "approved.json",
                            {"week": row["week"], "digest": row["digest"], "at": time.time_ns()})
            else:
                worker.decide(state, row["week"], row["digest"], action == "approve")
        else:
            raise ValueError("Unknown action")
        return snapshot()


def bridge(handler):
    from .ideas_host import owner
    headers = handler.headers
    host = headers.get("Host", "")
    if (handler.path != "/api/skills" or host.partition(":")[0].lower() not in handler.server.allowed_hosts
            or headers.get("Origin") != "http://" + host or headers.get("X-Brain-Review") != "1"
            or headers.get("Content-Type", "").split(";")[0] != "application/json"
            or headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or headers.get("Transfer-Encoding") or len(headers.get_all("Content-Length", [])) != 1):
        return handler.reply(403, {"error": "Origin denied"})
    try:
        size = int(headers["Content-Length"])
        address = handler.client_address[0]
        if not 0 < size <= 2048 or not (address == "127.0.0.1" or owner(address)):
            return handler.reply(403, {"error": "Owner device required"})
        result = handle(json.loads(handler.rfile.read(size)))
    except BlockingIOError:
        return handler.reply(423, {"error": "Busy"})
    except ValueError:
        return handler.reply(409, {"error": "Refresh required"})
    except Exception:
        return handler.reply(503, {"error": "Skills unavailable"})
    return handler.reply(200, result)
