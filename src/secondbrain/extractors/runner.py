"""Validate, preview or publish a single instance. No background scheduler."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import uuid

from . import codex_selector
from .adapters import collector, select_text
from .framework import prepare, prepare_local, private_write, publish
from .instances import load_instances


def execute(spec, collect, now, folder, *, local_root=None):
    import fcntl

    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / (spec.id + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Instance is already running", file=sys.stderr)
            return 1
        codex_selector.USAGE.clear()
        receipt = {"extractor_schema": 1, "id": uuid.uuid4().hex, "source": spec.id, "started_at": now.isoformat(),
                   "outcome": "failed", "records": None}
        try:
            opts = {"local_root": local_root} if local_root else {}
            receipt["records"] = publish(spec, collect, now, folder, **opts)
            receipt["outcome"] = "published"
        except Exception as exc:
            receipt["error"] = type(exc).__name__
        receipt["ended_at"] = datetime.now(timezone.utc).isoformat()
        receipt["usage"] = dict(codex_selector.USAGE)
        serialized = json.dumps(receipt)
        print(serialized)
        private_write(folder / "receipts" / (receipt["id"] + ".json"), serialized + "\n")
        return int(receipt["outcome"] != "published")


def main(argv=None, *, adapters=None, processors=None, bindings=None, models=None, sources_only=False):
    """adapters maps a name to (family, read callback). processors maps a provider to a callback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--local-root", type=Path, help="Local instance for source jobs only")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("validate")
    commands.add_parser("simulate", help="Inspect a source plan offline").add_argument("id")
    preview = commands.add_parser("preview")
    preview.add_argument("id")
    preview.add_argument("--allow-external", action="store_true",
                         help="Permit network, AI and custom callbacks during preview")
    run = commands.add_parser("run")
    run.add_argument("id")
    run.add_argument("--if-due", action="store_true", help="Skip outside the scheduled local minute")
    args = parser.parse_args(argv)
    adapters = adapters or {}
    processors = {"codex": select_text, **(processors or {})}
    local_root = None
    previous = os.environ.get("BRAIN_INSTANCE_FILE")
    try:
        specs = load_instances(args.config, adapters={k: v[0] for k, v in adapters.items()},
                               providers=processors)
        if args.action == "validate":
            print(json.dumps([{"id": s.id, "type": s.type, "enabled": s.enabled,
                               "schedule": s.schedule, "timezone": s.timezone} for s in specs.values()]))
            return 0
        spec = specs[args.id]
        if (sources_only or args.local_root) and spec.type != "source":
            parser.error("Choose a source profile")
        if args.action == "simulate":
            from ..connectors.core.collection import simulate
            if spec.type != "source":
                parser.error("Choose a source profile")
            print(json.dumps(simulate(spec)))
            return 0
        if spec.type == "source" and args.action == "preview" and not args.allow_external:
            parser.error("Source preview requires --allow-external")
        if args.action == "run" and not spec.enabled:
            parser.error("Instance is disabled")
        if args.local_root:
            from ..installation import location, load
            local_root = location(args.local_root, "local")
            load(local_root, "local")
            os.environ["BRAIN_INSTANCE_FILE"] = str(local_root / "instance.toml")
        now = datetime.now(timezone.utc)
        if args.action == "run" and args.if_due and not spec.due(now):
            print("Not due")
            return 0
        if spec.type == "source":
            from ..connectors.core.collection import source_collector
            if (spec.options["access"]["method"] != "gh" and
                    (spec.id, spec.options["access"]["binding"]) not in (bindings or {})):
                print("Missing source binding. Use an authorized instance launcher.", file=sys.stderr)
                return 2
            collect = source_collector(spec, bindings=bindings, models=models)
        else:
            collect = collector(spec, adapters={k: v[1] for k, v in adapters.items()}, processors=processors)
        if args.action == "preview":
            if not args.allow_external and (spec.type == "api-polling" or spec.adapter in adapters
                                             or spec.processing["mode"] == "ai-assisted"):
                parser.error("Remote or custom preview requires --allow-external")
            records, _ = collect(now - timedelta(days=1), now, {})
            encode = prepare_local if local_root else prepare
            print(json.dumps({"source": spec.id, "preview": len(encode(spec.id, records))}))
            return 0
        root = Path(os.environ.get("BRAIN_EXTRACTOR_DIR", Path.home() / ".config/memini/extractors"))
        if local_root:
            root = local_root / "source-state"
        return execute(spec, collect, now, root, local_root=local_root)
    except Exception as exc:
        print("Extractor command failed (" + type(exc).__name__ + ")", file=sys.stderr)
        return 2
    finally:
        if local_root is not None:
            if previous is None:
                os.environ.pop("BRAIN_INSTANCE_FILE", None)
            else:
                os.environ["BRAIN_INSTANCE_FILE"] = previous
