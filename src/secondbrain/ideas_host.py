"""Private host observations and same-owner review bridge."""
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .supervisor import private_settings

HOME = Path.home()


def output(*args):
    # The macOS GUI binary needs explicit CLI mode in a launchd session.
    return subprocess.check_output(args, env={**os.environ,"TAILSCALE_BE_CLI":"1"}, timeout=4, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")


def owner(address):
    # Never trust a client-supplied forwarding or identity header.
    cli = next((p for p in ("/opt/homebrew/bin/tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                            shutil.which("tailscale")) if p and os.access(p, os.X_OK)), None)
    if not cli:
        return False
    local = json.loads(output(cli, "status", "--json"))["Self"]
    if address in local.get("TailscaleIPs", []):
        return bool(local.get("UserID") and not local.get("Tags"))
    remote = json.loads(output(cli, "whois", "--json", address))["Node"]
    return bool(local.get("UserID") and local["UserID"] == remote.get("UserID", remote.get("User"))
                and not local.get("Tags") and not remote.get("Tags"))


def bridge(handler):
    host = handler.headers.get("Host", "")
    if (handler.path != "/api/ideas" or host.partition(":")[0].lower() not in handler.server.allowed_hosts
            or handler.headers.get("Origin") != "http://" + host
            or handler.headers.get("X-Brain-Review") != "1"):
        return handler.reply(403, {"error": "Origin denied"})
    stage = "identity"
    try:
        size = int(handler.headers.get("Content-Length", "0"))
        if not 0 < size <= 16000 or not owner(handler.client_address[0]):
            return handler.reply(403, {"error": "Owner device required"})
        stage = "request"
        data = json.loads(handler.rfile.read(size))
        stage = "configuration"
        cfg = private_settings(HOME / ".config/memini/ideas-ui.json")
        stage = "gateway"
        response = httpx.post(cfg["URL"], headers={"Authorization": "Bearer " + cfg["TOKEN"],
                              "X-Brain-Ideas": "ui"}, json=data, timeout=45, trust_env=False)
        return handler.reply(response.status_code, response.json())
    except (OSError, KeyError, ValueError, httpx.HTTPError, subprocess.SubprocessError) as exc:
        return handler.reply(503, {"error": "Ideas unavailable", "stage":stage, "category":type(exc).__name__})


def inventory():
    if platform.system() != "Darwin":
        return {"available": False}
    ps = {}
    for line in output("/bin/ps", "-axo", "pid=,ppid=,%cpu=,rss=").splitlines():
        fields = line.split()
        if len(fields) == 4:
            ps[int(fields[0])] = (int(fields[1]), fields[2], int(fields[3]))
    jobs = []
    loaded = {}
    for line in output("/bin/launchctl", "list").splitlines():
        parts = line.split()
        if len(parts) == 3:
            loaded[parts[2]] = parts[:2]
    def safe(path):
        return str(path).replace(str(HOME), "~") if str(path).startswith("/") else ""
    for path in sorted((HOME / "Library/LaunchAgents").glob("com.memini.*.plist")):
        if path.is_symlink() or not re.fullmatch(r"com\.memini\.[\w.-]+", path.stem):
            continue
        try:
            item = plistlib.loads(path.read_bytes())
        except (ValueError, OSError, plistlib.InvalidFileException):
            continue
        label = path.stem
        pid, code = loaded.get(label, ("-", None))
        ids = {int(pid)} if pid.isdigit() else set()
        while ids:
            children = {p for p, row in ps.items() if row[0] in ids} - ids
            if not children:
                break
            ids.update(children)
        args = item.get("ProgramArguments") or [item.get("Program", "")]
        module = next((a for a in args if re.fullmatch(r"secondbrain\.[\w.]+", a)), "")
        schedule = item.get("StartCalendarInterval") or (
            str(item["StartInterval"])+"s" if item.get("StartInterval") else
            "KeepAlive" if item.get("KeepAlive") else "At login" if item.get("RunAtLoad") else "On demand")
        release = Path(args[0]).parent.parent
        revision = ""
        if (release/"revision").is_file() and release.is_relative_to(HOME/"Library/Application Support/Memini/ideator/releases"):
            candidate = (release/"revision").read_text().strip()
            if re.fullmatch(r"[a-f0-9]{40}", candidate):
                revision = candidate[:12]
        elif re.fullmatch("[a-f0-9]{12}-.+", release.name):
            revision = release.name[:12]
        elif str(release).startswith(str(HOME/"Automation/memini")):
            try:
                revision = output("/usr/bin/git", "-C", str(release), "rev-parse", "--short=12", "HEAD").strip()
            except (OSError, subprocess.SubprocessError):
                pass
        jobs.append(dict(label=label, revision=revision, loaded=label in loaded, pid=pid, exit=code, processes=sorted(ids),
                         rss=sum(ps[i][2] for i in ids if i in ps)//1024, cpu=ps.get(int(pid) if ids else 0, (0,None))[1],
                         folder=safe(item.get("WorkingDirectory","")), plist=safe(path), executable=safe(args[0]),
                         module=module, log=safe(item.get("StandardOutPath","")), schedule=schedule,
                         config=next((safe(a) for a in args if a.startswith(str(HOME)+"/.config/memini/") and a.endswith(".json")), "")))
    return dict(available=True, jobs=jobs, os=platform.mac_ver()[0], arch=platform.machine(),
                uptime=output("/usr/bin/uptime").split("user")[0].rsplit(",",1)[0].strip(),
                at=datetime.now(timezone.utc).isoformat())
