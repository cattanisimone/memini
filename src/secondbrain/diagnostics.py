"""Read-only local and staged checks. Do not echo evidence, settings or subprocess output."""
from importlib.metadata import version
from importlib.util import find_spec
import json
import os
import shutil
import socket
import subprocess
import tomllib

from . import dreamer_profile, installation
from .local import model_name
from .local_store import LocalStore
from .onboarding import local_command
from .supervisor import private_settings


def stores(root):
    for kind in ("raw", "wiki"):
        store = LocalStore(root, kind)
        store.git("fsck", "--connectivity-only", "--no-dangling")
        store.files(store.head())


def node():
    result = subprocess.run(["node", "--version"], capture_output=True, check=True, text=True,
                            timeout=10, env={"PATH": os.environ["PATH"]})
    return int(result.stdout.removeprefix("v").split(".")[0]) >= 22


def tools(root, vector):
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    response = local_command(root, "mcp", stdin=json.dumps(request) + "\n")
    expected = {"search", "fetch", "explain", "changes"}
    if vector:
        expected.add("context")
    return {entry["name"] for entry in response["result"]["tools"]} == expected


def staged(root):
    jobs = private_settings(root / "jobs.json")
    project = root / "supabase"
    config = tomllib.loads((project / "config.toml").read_text())
    return bool(jobs and config and (root / "schema.sql").stat().st_size
                and (project / "functions/memini-mcp/index.ts").stat().st_size
                and (project / "functions/_shared/memini/mod.ts").stat().st_size)


def diagnose(args):
    if hasattr(args, "profile") or (args.hybrid and args.query is not None):
        raise RuntimeError("Run gateway checks separately. A staged hybrid project cannot search.")
    mode = "hybrid" if args.hybrid else "local"
    checks = {}
    result = {"mode": mode, "ok": True, "version": version("memini-workbench"), "checks": checks,
              "search": "untested"}

    def check(name, run, advice, *, optional=False):
        try:
            value = run()
            if value is False:
                raise ValueError()
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError,
                OSError, subprocess.SubprocessError):
            checks[name] = {"state": "warn" if optional else "fail", "advice": advice}
            if not optional:
                result["ok"] = False
            return None
        checks[name] = {"state": "ok"}
        return value

    def load():
        root = installation.location(args.root, mode)
        return root, installation.load(root, mode)

    if mode == "local":
        check("git", lambda: bool(shutil.which("git")), "Install Git and check PATH.")
        check("node", node, "Install Node.js 22+ for stdio, search and fetch.")
    loaded = check("instance", load, f"Check --root, private permissions and mode. For a new instance use init --{mode}.")
    if mode == "hybrid":
        result["deployment"] = "untested"
    if not loaded:
        return result
    root, cfg = loaded
    check("dreamer", lambda: dreamer_profile.load(root / "instance.toml"),
          "Check instance.toml and the optional guidance file.")
    if mode == "hybrid":
        check("files", lambda: staged(root), "Check jobs.json, schema.sql and the staged Supabase project.")
        return result
    check("stores", lambda: stores(root), "Check both private Git stores. Use a verified backup for recovery.")
    from . import backup, export_policy
    if os.path.lexists(root / "architecture.json"):
        from .local_ui import architecture
        check("architecture", lambda: architecture(root), "Check the local component descriptions and permissions.")
    if os.path.lexists(root / export_policy.POLICY):
        check("policy", lambda: export_policy.load(root),
              "Check the private policy file, target names and allowed labels.")
    if (root / backup.SETTINGS).exists():
        hours = check("backup", lambda: backup.age_hours(root),
                      "Check the backup key, disk and archive. Run backup create.", optional=True)
        if hours is not None:
            checks["backup"]["age_hours"] = round(hours, 2)
            if hours >= 36:
                checks["backup"].update(state="warn", advice="Backup is stale. Run backup create.")
    from .connectors.files.imports import catalog
    check("collectors", lambda: all(item["installed"] or not item["enabled"] for item in catalog(root)),
          "Check private collector flags and the installed Memini readers.")
    provider = cfg.get("provider", "offline")
    check("model", lambda: model_name(provider, cfg.get("model")), "Check the saved provider and model.")
    if provider in ("codex", "claude"):
        check("provider_cli", lambda: bool(shutil.which(provider)), "Install the selected CLI before --configured.",
              optional=True)

    def port():
        with socket.socket() as test:
            test.bind(("127.0.0.1", cfg["port"]))

    check("ui_port", port, "The UI port is busy or unavailable. Check for an existing viewer.", optional=True)
    check("ui", lambda: find_spec("shapely") is not None, "Install the local extra for the map.", optional=True)
    vector = (root / "vector.active").is_file()
    check("mcp", lambda: tools(root, vector), "Check Node.js and the installed stdio gateway.")
    if vector:
        def index_port():
            from .local_vectors import config, port
            return bool(port(config(root))) and find_spec("sentence_transformers") is not None
        check("index_port", index_port, "Check Docker and embeddings. Run local index or local stop-index.")

    if args.query is not None:
        def search():
            response = local_command(root, "search", "--limit", "1", "--", args.query)
            hits = response["results"]
            fetched = False
            if hits:
                page = local_command(root, "fetch", hits[0]["id"])
                fetched = bool(page["text"])
            result["search"] = {"mode": response["mode"], "matches": len(hits), "fetched": fetched}
            return (not hits or fetched) and (not vector or response["mode"] == "hybrid")

        check("query", search, "Check local search, fetch and any active vector index.")
    return result


def report(result):
    lines = [f"Memini {result['version']} · {result['mode']}"]
    for name, item in result["checks"].items():
        detail = f"{item['age_hours']} hours ago " if "age_hours" in item else ""
        lines.append(f"{item['state'].upper():4}  {name}  {detail}{item.get('advice', '')}".rstrip())
    search = result["search"]
    if result["mode"] == "hybrid":
        lines.append("Staging only. Deployment and authentication untested.")
    elif search == "untested":
        lines.append("Search untested. Add --query TEXT for a read and fetch check.")
    else:
        lines.append(f"Search  {search['mode']} · {search['matches']} match(es) · fetched {search['fetched']}")
    return "\n".join(lines)
