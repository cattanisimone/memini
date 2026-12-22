"""Source commands. Only preview and run enter the live collection path."""
from .catalog import PROFILES, catalog, example
from .core.contracts import require


def arguments(command, commands):
    from pathlib import Path
    top = command(commands, "sources", "discover direct and agent connectors without opening accounts")
    actions = top.add_subparsers(dest="action", required=True)
    command(actions, "list", "show source profiles and binding requirements")
    command(actions, "example", "print a disabled instance").add_argument("name", choices=tuple(PROFILES))
    for action, help_text in (("validate", "validate configuration offline"), ("simulate", "inspect a plan offline"),
                              ("preview", "read and count without publishing"), ("run", "publish an enabled source")):
        item = command(actions, action, help_text)
        item.add_argument("--config", type=Path, required=True)
        if action != "validate":
            item.add_argument("id")
        if action in ("preview", "run"):
            item.add_argument("--local-root", type=Path, help="Use a local instance instead of the hosted Raw worker")
        if action == "preview":
            item.add_argument("--allow-external", action="store_true")
        if action == "run":
            item.add_argument("--if-due", action="store_true")


def dispatch(args):
    from ..extractors import runner
    require(not hasattr(args, "profile"))
    argv = ["--config", str(args.config)]
    if getattr(args, "local_root", None):
        argv.extend(["--local-root", str(args.local_root)])
    argv.append(args.action)
    if hasattr(args, "id"):
        argv.append(args.id)
    for flag in ("allow_external", "if_due"):
        if getattr(args, flag, False):
            argv.append("--" + flag.replace("_", "-"))
    return runner.main(argv, sources_only=True)


def manage(args):
    if hasattr(args, "profile"):
        raise ValueError("Sources are independent of gateway profiles")
    return ({"sources": catalog()} if args.action == "list"
            else {"version": 1, "extractors": [example(args.name)]})


def describe(data):
    import yaml
    if "sources" not in data:
        return yaml.safe_dump(data, sort_keys=False).strip()
    return "Profiles (disabled by default). Coverage is an upper bound.\n" + "\n".join(
        f"{r['source']:10} {r['id']:22} {r['method']:14} {r['coverage']:7} "
        + ("host binding required" if r["requires_binding"] else "existing gh login required")
        for r in data["sources"])
