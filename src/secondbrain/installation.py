"""Create a private instance outside the installed package, never over existing data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import runpy
import tempfile

from .agent_capture import check_private
from .local_store import LocalStore

PRIVATE = "memini.json"
PORT = 8787
BASE = Path(__file__).parent
PROFILE = b"""format = 1

[agents.dreamer]
# page_limit = 6
# review_when_idle = true
# guidance_file = "preferences.md"
"""
SEEDS = {
    "raw": {"mcp/README.md": b"# Raw evidence\n\nOne directory per local writer.\n"},
    "wiki": {"wiki/index.md": b"---\nid: wiki-index\ntitle: Memini\ntype: index\nsources: []\n---\n# Memini\n",
             ".brain/forget.json": b'{"version":1,"entries":[]}\n'},
}


def resource(folder, name):
    """Use the packaged assets, or the same inputs during editable development."""
    installed = BASE / folder / name
    if installed.is_file():
        return installed
    if BASE.parent.name == "src" and (BASE.parents[1] / "pyproject.toml").is_file():
        return BASE.parents[1] / folder / name
    raise RuntimeError("Missing installation resources. Reinstall Memini.")


def location(root, mode):
    path = (root or Path.home() / ".local/share/memini" / mode).expanduser().absolute()
    if path.is_symlink() or ".." in path.parts:
        raise RuntimeError("Choose a dedicated directory without symlinks or parent traversal.")
    return path.resolve()


def load(root, mode):
    check_private(root.lstat(), directory=True)
    file = root / PRIVATE
    if not file.exists():
        raise RuntimeError("Choose an unused directory or an existing Memini instance.")
    check_private(file.lstat())
    cfg = json.loads(file.read_bytes())
    if cfg.get("format") != 1 or cfg.get("mode") != mode:
        raise RuntimeError("Instance type or format differs. Choose a separate directory.")
    check_private((root / "instance.toml").lstat())
    if mode == "local":
        if type(cfg.get("port")) is not int or not 1024 <= cfg["port"] <= 65535:
            raise RuntimeError("Invalid local UI port.")
        for kind in SEEDS:
            LocalStore(root, kind).head()
    else:
        for name in ("jobs.json", "schema.sql", "supabase/config.toml", "supabase/functions/memini-mcp/index.ts"):
            check_private((root / name).lstat())
    return cfg


def _write(root, name, data):
    with (root / name).open("xb") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(data)


def setup(args, *, preferences=None, verify=None):
    if hasattr(args, "profile"):
        raise RuntimeError("Gateway profiles are separate from installation directories.")
    mode = "local" if args.local else "hybrid"
    if args.port is not None and (not args.local or not 1024 <= args.port <= 65535):
        raise RuntimeError("Use --port 1024–65535 with --local.")
    root = location(args.root, mode)
    created = not root.exists()
    if created:
        # Never put private notes or job settings into a code checkout.
        if any((parent / ".git").exists() for parent in root.parents):
            raise RuntimeError("Choose a directory outside any Git checkout.")
        root.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=".memini-") as stage:
            folder = Path(stage)
            cfg = {"format": 1, "mode": mode}
            if args.local:
                cfg["port"] = args.port or PORT
                if preferences:
                    cfg.update(preferences)
                for kind, seed in SEEDS.items():
                    LocalStore.create(folder, kind, seed)
            else:
                _write(folder, "jobs.json", resource("config", "jobs.example.json").read_bytes())
                _write(folder, "schema.sql", (BASE / "sql/schema.sql").read_bytes())
                # Use precisely the same function allowlist and import rewrite as manual deployment.
                stage_gateway = runpy.run_path(str(resource("deploy/supabase", "stage.py")))["stage"]
                stage_gateway(folder)
                for item in (folder / "supabase").rglob("*"):
                    item.chmod(0o700 if item.is_dir() else 0o600)
            _write(folder, "instance.toml", PROFILE)
            _write(folder, PRIVATE, (json.dumps(cfg, indent=2) + "\n").encode())
            load(folder, mode)
            if verify:
                verify(folder)
            if root.exists() or root.is_symlink():
                raise RuntimeError("Destination appeared during setup. Retry.")
            folder.rename(root)
    cfg = load(root, mode)
    if args.port and args.port != cfg["port"]:
        raise RuntimeError("Keep the original port for pinned Git links.")
    return {**cfg, "root": str(root), "created": created, "stage": "stores" if args.local else "configuration"}


def describe(data):
    import shlex
    root = data["root"]
    state = "Created" if data["created"] else "Verified"
    if data["mode"] == "hybrid":
        return (f"{state} hybrid configuration in {root}\n"
                "Prepared jobs.json, schema.sql and the Supabase functions. Provision GitHub, Supabase and OAuth separately.\n"
                "https://github.com/cattanisimone/memini/blob/main/docs/setup.md")
    return (f"{state} local Raw and Wiki in {root}\n"
            f"Next run memini local --root {shlex.quote(root)} status")
