"""First-run checks use the installed CLI, offline, inside a fresh staging directory."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from . import installation
from .local import model_name


def local_command(root, *args, stdin=""):
    cmd = [sys.executable, "-I", "-m", "secondbrain.cli", "--json", "local", "--root", str(root), *args]
    try:
        env = dict(os.environ, HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        proc = subprocess.run(cmd, input=stdin, text=True, capture_output=True, timeout=90, check=True, env=env)
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError("Local check failed. Verify Git, Node.js 22+ and the installed package.") from None


def first_note(folder):
    note = "The Aurora buoy samples at dawn."
    saved = local_command(folder, "remember", note, "--key", "memini-welcome-v1")
    local_command(folder, "dream", "--provider", "offline")
    hits = local_command(folder, "search", "Aurora")["results"]
    if len(hits) != 1:
        raise RuntimeError("First note could not be retrieved.")
    page = local_command(folder, "fetch", hits[0]["id"])
    if note not in page["text"] or f"/git/local/raw/blob/{saved['sha']}/{saved['path']}" not in page["text"]:
        raise RuntimeError("First citation could not be verified.")
    return {"verified": True, "url": hits[0]["url"], "note": note}


def server(root, allow_capture=False):
    # Use this environment's entry point even if another tool with the same name is on PATH.
    executable = Path(sys.executable).with_name("memini")
    if not executable.is_file():
        raise RuntimeError("Install the Memini CLI in this Python environment first.")
    args = ["local", "--root", str(root), "mcp"]
    return {"command": str(executable), "args": args + (["--allow-capture"] if allow_capture else [])}


def connect_local(args):
    from .cli import register
    if not args.local or hasattr(args, "profile"):
        raise RuntimeError("Use --local without a hosted --profile.")
    root = installation.location(args.root, "local")
    installation.load(root, "local")
    spec = server(root, args.allow_capture)
    if args.client == "cursor":
        if args.apply:
            raise RuntimeError("Merge the preview into Cursor's mcp.json manually.")
        return {"mcpServers": {"memini-local": spec}}
    cmd = (["claude", "mcp", "add", "--transport", "stdio", "--scope", "user"]
           if args.client == "claude-code" else ["codex", "mcp", "add"])
    return register([*cmd, "memini-local", "--", spec["command"], *spec["args"]], args.apply)


def ask(prompt, default):
    print(f"{prompt} [{default}] ", file=sys.stderr, end="", flush=True)
    return input().strip() or default


def guide(args):
    mode = ask("Start on this computer (local), stage cloud files (hybrid), or use a gateway (url)?", "local")
    if mode == "url" or mode.startswith(("https://", "http://")):
        args.url = None if mode == "url" else mode
        return
    if mode not in {"local", "hybrid"}:
        raise RuntimeError("Choose local, hybrid or url.")
    args.local, args.hybrid = mode == "local", mode == "hybrid"
    args.root = Path(ask("Private directory outside code and sync folders", installation.location(None, mode)))
    if not args.local or args.root.expanduser().exists():
        return
    args.port = int(ask("Local UI port, also used in citations", installation.PORT))
    print("The example stays offline. A later dream --configured can send excerpts to your provider.",
          file=sys.stderr)
    args.provider = ask("Provider for --configured (offline, claude or codex)", "offline")
    if args.provider != "offline":
        args.model = ask("Model", model_name(args.provider, None))
    answer = ask("Save and verify a fictional Aurora note? (yes/no)", "yes").lower()
    if answer not in {"y", "yes", "n", "no"}:
        raise RuntimeError("Choose yes or no.")
    args.empty = answer in {"n", "no"}


def initialize(args):
    hosted = args.token_file is not None or hasattr(args, "profile") or args.url is not None
    local_options = args.port is not None or args.provider is not None or args.model is not None or args.empty
    if not args.local and not args.hybrid:
        if local_options or args.root is not None:
            raise RuntimeError("Use --local or --hybrid for an instance directory.")
        if hosted:
            return None
        if args.json or not sys.stdin.isatty():
            raise RuntimeError("Choose init --local, --hybrid or --url URL.")
        guide(args)
        if not args.local and not args.hybrid:
            return None
    if hosted or (args.hybrid and local_options):
        raise RuntimeError("Keep hosted credentials, hybrid staging and local settings separate.")
    if args.hybrid:
        return installation.setup(args)
    root = installation.location(args.root, "local")
    provider = args.provider or "offline"
    prefs = {"provider": provider, "model": model_name(provider, args.model)}
    client = server(root)
    sample = {}
    cfg = installation.setup(args, preferences=prefs, verify=None if args.empty else
                             lambda stage: sample.update(first_note(stage)))
    previous = cfg.get("provider", "offline")
    selected = {"provider": previous, "model": model_name(previous, cfg.get("model"))}
    if (args.provider or args.model) and prefs != selected:
        raise RuntimeError("Existing model choice preserved. Use dream --provider for a single pass.")
    return {**cfg, **selected, "sample": sample, "mcpServers": {"memini-local": client}}


def welcome(data):
    if data["mode"] == "hybrid":
        return installation.describe(data)
    root = shlex.quote(data["root"])
    lines = [("Created" if data["created"] else "Verified") + " local memory in " + root]
    if data["sample"]:
        lines += ["Saved and found the first note. Its Raw citation matches.",
                  data["sample"]["note"], data["sample"]["url"],
                  f"Try  memini local --root {root} search Aurora"]
    else:
        lines.append("No notes were added or processed.")
    if data["provider"] != "offline":
        lines.append(f"Only dream --configured uses your saved choice ({data['provider']} / {data['model']}). "
                     "This can send excerpts to the provider.")
    lines += [f"Check  memini doctor --local --root {root}",
              f"View   memini local --root {root} ui  (http://127.0.0.1:{data['port']}/)",
              "Read-only MCP configuration", json.dumps({"mcpServers": data["mcpServers"]}, indent=2)]
    return "\n".join(lines)
