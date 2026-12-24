"""Use a Memini gateway from a terminal or run a local worker."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import uuid
from importlib.metadata import version
from pathlib import Path

from . import mcp_client as mcp
from .cli_profiles import Profile, read_profiles, write_profiles
from .supervisor import run_job


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    shared.add_argument("--profile", metavar="NAME", help="select one gateway for this command")
    shared.add_argument("--json", action="store_true", help="emit one JSON object on stdout")

    def command(group, name, help_text, **kwargs):
        return group.add_parser(name, parents=[shared], help=help_text, description=help_text,
                                allow_abbrev=False, **kwargs)

    root = argparse.ArgumentParser(prog="memini", description=__doc__, parents=[shared], allow_abbrev=False,
                                   epilog="Try memini demo offline, then run memini init for guided setup.")
    root.add_argument("--version", action="version", version="%(prog)s " + version("memini-workbench"))
    commands = root.add_subparsers(dest="command", required=True, metavar="COMMAND")
    command(commands, "demo", "follow a fictional note to a cited passage offline")
    setup = command(commands, "setup", "create local stores or prepare a hybrid configuration")
    mode = setup.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true", help="private Git stores on this computer")
    mode.add_argument("--hybrid", action="store_true", help="stage worker and database files for hosted services")
    setup.add_argument("--root", type=Path, help="dedicated instance directory outside Git")
    setup.add_argument("--port", type=int, help="fixed local citation and UI port (default 8787)")
    from . import backup, export_policy
    backup.arguments(command, commands)
    export_policy.arguments(command, commands)
    from .connectors import cli as connector_cli
    connector_cli.arguments(command, commands)
    from .connectors.files.imports import CATALOG
    readers = command(commands, "collectors", "manage opt-in imports of selected files into local Raw")
    readers.add_argument("--root", type=Path, help="directory created by init --local")
    manage = readers.add_subparsers(dest="action", required=True)
    command(manage, "list", "show available readers and activation for this instance")
    for action, description in (("enable", "allow manual imports"), ("disable", "stop manual imports"),
                                ("preview", "validate one file without saving it"), ("run", "save one file to Raw")):
        reader = command(manage, action, description)
        reader.add_argument("name", choices=tuple(CATALOG))
        if action in ("preview", "run"):
            reader.add_argument("file", type=Path)
    local = command(commands, "local", "operate a standalone instance without a hosted gateway")
    local.add_argument("--root", type=Path, help="directory created by setup --local")
    actions = local.add_subparsers(dest="action", required=True)
    command(actions, "status", "verify private stores and show revisions")
    note = command(actions, "remember", "save a local note")
    note.add_argument("text", nargs="?")
    note.add_argument("--key", help="retry with the same key and text")
    check = command(actions, "check-project", "verify a project citation without inference or writes")
    check.add_argument("repo", metavar="OWNER/NAME")
    check.add_argument("--path", default="README.md")
    check.add_argument("--provider", choices=("claude", "codex"), help="match a Dreamer provider override")
    dream = command(actions, "dream", "publish cited notes offline or choose a model explicitly")
    choice = dream.add_mutually_exclusive_group()
    choice.add_argument("--provider", choices=("offline", "claude", "codex"), default="offline")
    choice.add_argument("--configured", action="store_true", help="use the provider chosen at init for this pass")
    dream.add_argument("--model", help="Claude model name or the supported Codex model")
    search = command(actions, "search", "search local Wiki passages")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=5)
    command(actions, "fetch", "read a cited Wiki page").add_argument("id")
    index = command(actions, "index", "enable or refresh local E5 and pgvector with Docker Compose")
    index.add_argument("--image", help="pin the pgvector/pgvector image by sha256 digest at first setup")
    command(actions, "stop-index", "stop the local database and return to lexical search")
    command(actions, "ui", "open the read-only Control room on loopback")
    server = command(actions, "mcp", "serve the local tools over stdio")
    server.add_argument("--allow-capture", action="store_true", help="allow writing new Raw notes")
    init = command(commands, "init", "start a local memory, stage a hybrid instance or connect to a gateway")
    target = init.add_mutually_exclusive_group()
    target.add_argument("--url", help="HTTPS gateway URL or HTTP loopback")
    target.add_argument("--local", action="store_true", help="create and test a standalone instance")
    target.add_argument("--hybrid", action="store_true", help="stage the hybrid project only")
    init.add_argument("--root", type=Path, help="private instance directory")
    init.add_argument("--port", type=int, help="fixed local port for UI and citations")
    init.add_argument("--empty", action="store_true", help="skip the fictional first note")
    init.add_argument("--provider", choices=("offline", "claude", "codex"), help="choice for dream --configured")
    init.add_argument("--model", help="optional model for the chosen provider")
    init.add_argument("--token-file", type=Path, help="read the OAuth token from a private file")
    profiles = command(commands, "profile", "manage saved gateways").add_subparsers(dest="action", required=True)
    command(profiles, "list", "show saved profiles and the active default")
    command(profiles, "use", "select the default profile").add_argument("name")
    remove = command(profiles, "remove", "remove a local profile and leave credentials and server data intact")
    remove.add_argument("name")
    remove.add_argument("--confirm", action="store_true", required=True)
    command(commands, "status", "show local configuration without reading tokens or calling the network")
    doctor = command(commands, "doctor", "check local stores, staged files or a gateway without writing")
    diagnostic = doctor.add_mutually_exclusive_group()
    diagnostic.add_argument("--local", action="store_true")
    diagnostic.add_argument("--hybrid", action="store_true", help="check the staged project only")
    doctor.add_argument("--root", type=Path, help="instance directory for --local or --hybrid")
    doctor.add_argument("--query", help="also test real search with this query and report diagnostics only")
    connect = command(commands, "connect", "preview client setup without credentials or hooks")
    connect.add_argument("client", choices=["claude-code", "codex", "cursor"])
    connect.add_argument("--local", action="store_true", help="register local stdio instead of a hosted profile")
    connect.add_argument("--root", type=Path)
    connect.add_argument("--allow-capture", action="store_true", help="enable Raw note writes for this local client")
    connect.add_argument("--apply", action="store_true", help="run the Claude Code or Codex registration command")

    search = command(commands, "search", "find cited Wiki passages", aliases=["recall"])
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=5)
    for field in ("context", "project", "type", "valid-at"):
        search.add_argument("--" + field)
    search.add_argument("--kind", choices=["decision", "preference"])
    search.add_argument("--mode", choices=["lexical", "hybrid"])
    search.add_argument("--group-by", choices=["page", "passage"])
    search.add_argument("--include-indexes", action="store_true", default=None)
    fetch = command(commands, "fetch", "read a search result ID, Wiki path or named model")
    fetch.add_argument("id")
    fetch.add_argument("--section")
    fetch.add_argument("--compact", action="store_true")
    context = command(commands, "context", "follow links from a pinned search result")
    context.add_argument("id")
    context.add_argument("--limit", type=int, default=8)
    changes = command(commands, "changes", "list Wiki changes after a full Git revision")
    changes.add_argument("--after", "--since", required=True, metavar="SHA")
    trace = command(commands, "trace", "inspect evidence for dated claims on a pinned Wiki page", aliases=["explain"])
    trace.add_argument("id")
    trace.add_argument("--claim-id", metavar="L42")
    trace.add_argument("--valid-at", metavar="YYYY-MM-DD")
    trace.add_argument("--history", action="store_true")

    note = command(commands, "remember", "save a UTF-8 note from text, file or stdin to Raw")
    source = note.add_mutually_exclusive_group()
    source.add_argument("text", nargs="?")
    source.add_argument("--file", type=Path)
    note.add_argument("--source", help="optional source label")
    forget = command(commands, "forget", "submit a withdrawal directive for later processing")
    target = forget.add_mutually_exclusive_group(required=True)
    for field in ("page-id", "evidence-id", "path"):
        target.add_argument("--" + field)
    forget.add_argument("--confirm", action="store_true", required=True)
    for sub in (note, forget):
        sub.add_argument("--key", help="stable event ID for safe retries, generated if omitted")

    ideas = command(commands, "ideas", "review private proposals").add_subparsers(dest="action", required=True)
    listing = command(ideas, "list", "list pending and due proposals")
    listing.add_argument("--status", choices=["all", "pending", "deferred", "accepted", "dismissed", "filtered"])
    listing.add_argument("--offset", type=int, default=0)
    command(ideas, "fetch", "read a proposal and its review history").add_argument("id")
    for action in ("comment", "accept", "dismiss", "defer", "mark-notified"):
        sub = command(ideas, action, action + " a proposal")
        sub.add_argument("id")
        sub.add_argument("--version", type=int, required=True, help="reviewed event count")
        sub.add_argument("--key", required=True, help="unique event ID, reused on retry")
        sub.add_argument("--feedback", required=action == "comment")
        if action == "defer":
            sub.add_argument("--until", required=True, help="future timestamp with time zone")
        if action in ("accept", "dismiss", "defer"):
            sub.add_argument("--confirm", action="store_true", required=True)

    for name in ("dream", "index"):
        job = command(commands, name, "run one local " + name + "er pass under the supervisor")
        job.add_argument("--config", type=Path, required=True, help="private worker settings")
        job.add_argument("--state", type=Path, required=True, help="same state directory as the scheduler")
        if name == "dream":
            job.add_argument("--dry-run", action="store_true", help="preview without publishing, may consume quota")
    return root


def profile_command(args):
    current, profiles = read_profiles()
    if args.command == "init":
        name = getattr(args, "profile", "default")
        url = args.url
        if not url and sys.stdin.isatty() and not args.json:
            print("Memini MCP URL: ", end="", file=sys.stderr, flush=True)
            url = input().strip()
        if not url:
            raise RuntimeError("Supply the gateway with --url.")
        profile = Profile(name, url, str(args.token_file.expanduser().absolute()) if args.token_file else None)
        if name in profiles and profiles[name] != profile:
            raise RuntimeError("Profile already exists with different settings. Choose another --profile.")
        profiles[name] = profile
        current = current or name
        write_profiles(current, profiles)
        return {**profile.summary(), "current": current}
    if args.command == "profile":
        if hasattr(args, "profile"):
            raise RuntimeError("Use 'profile use NAME' to switch or 'profile list' to inspect all profiles.")
        if args.action in ("use", "remove"):
            if args.name not in profiles:
                raise RuntimeError("Unknown profile. Run memini profile list.")
            if args.action == "use":
                current = args.name
            else:
                if current == args.name and len(profiles) > 1:
                    raise RuntimeError("Select another default with 'profile use NAME' before removing this one.")
                del profiles[args.name]
                if not profiles:
                    current = None
            write_profiles(current, profiles)
        return {"current": current, "profiles": [p.summary() for p in profiles.values()]}
    name = getattr(args, "profile", current)
    if name not in profiles:
        raise RuntimeError("No matching profile. Run memini init --url URL [--profile NAME].")
    return profiles[name]


def connect(profile, args):
    name = "memini" if profile.name == "default" else "memini-" + profile.name
    if args.client == "cursor":
        if args.apply:
            raise RuntimeError("Merge the preview into Cursor's mcp.json manually.")
        return {"mcpServers": {name: {"url": profile.url}}}
    if args.client == "claude-code":
        argv = ["claude", "mcp", "add", "--transport", "http", name, "--scope", "user", profile.url]
    else:
        argv = ["codex", "mcp", "add", name, "--url", profile.url]
    return register(argv, args.apply)


def register(argv, apply):
    if apply:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MEMINI_TOKEN")}
        try:
            subprocess.run(argv, check=True, env=env, stdout=sys.stderr)
        except (OSError, subprocess.CalledProcessError):
            raise RuntimeError("Client registration failed. Check the client installation and existing entry.") from None
    return {"command": shlex.join(argv), "registered": apply}


def note_payload(args):
    if args.text is not None:
        text = args.text
    else:
        if args.file:
            with args.file.expanduser().open("rb") as stream:
                raw = stream.read(mcp.REQUEST_LIMIT + 1)
        elif sys.stdin.isatty():
            raise RuntimeError("Pass note text, --file PATH or pipe UTF-8 to stdin.")
        else:
            raw = sys.stdin.buffer.read(mcp.REQUEST_LIMIT + 1)
        if len(raw) > mcp.REQUEST_LIMIT:
            raise RuntimeError("Note exceeds 256 KiB.")
        text = raw.decode("utf-8")
    if not text.strip():
        raise RuntimeError("Refusing to save an empty note.")
    return {"text": text, **({"source": args.source} if args.source else {})}


def fields(args, names):
    return {key: vars(args)[key] for key in names.split() if vars(args).get(key) is not None}


def operation(args):
    if args.command in ("search", "recall"):
        if not 1 <= args.limit <= 50:
            raise RuntimeError("Search limit must be 1–50.")
        filters = fields(args, "context project type valid_at limit kind mode group_by include_indexes")
        return "search", {"query": args.query, "filters": filters}
    if args.command == "fetch":
        return "fetch", {**fields(args, "id section"), **({"view": "compact"} if args.compact else {})}
    if args.command == "context":
        if not 1 <= args.limit <= 20:
            raise RuntimeError("Context limit must be 1–20.")
        return "context", fields(args, "id limit")
    if args.command == "changes":
        if not re.fullmatch("[a-f0-9]{40}", args.after):
            raise RuntimeError("Use a full 40-character Wiki commit SHA for --after.")
        return "changes", {"after": args.after}
    if args.command in ("trace", "explain"):
        return "explain", {**fields(args, "id claim_id valid_at"), "include_history": args.history}
    if args.command == "ideas":
        if args.action == "list":
            return "ideas_list", fields(args, "status offset")
        return "idea_" + args.action.replace("-", "_"), fields(args, "id version feedback key until")
    raise RuntimeError("Unknown operation.")


def gateway(profile, args):
    if args.command == "status":
        return profile.summary()
    if args.command == "connect":
        return connect(profile, args)
    if args.command == "doctor":
        token = profile.token()
        discovery = mcp.request(profile.url, None, "server/discover")
        if mcp.VERSION not in discovery.get("supportedVersions", []):
            raise RuntimeError("The gateway does not advertise this MCP version.")
        tools = mcp.request(profile.url, token, "tools/list").get("tools")
        if not isinstance(tools, list) or not tools:
            raise RuntimeError("No tool descriptors returned.")
        report = {"profile": profile.name, "protocol": mcp.VERSION, "authenticated": True,
                  "descriptors": [item["name"] for item in tools], "search": "untested"}
        if args.query:
            result = mcp.request(profile.url, token, "tools/call", tool="search",
                                 arguments={"query": args.query, "filters": {"limit": 1}})
            if not isinstance(result.get("results"), list) or result.get("mode") not in ("lexical", "hybrid"):
                raise RuntimeError("The gateway returned an invalid search result.")
            report["search"] = {"matches": len(result["results"]), "mode": result["mode"],
                                "fallback_reason": result.get("fallback_reason"), "wiki_sha": result.get("wiki_sha")}
        return report
    if args.command in ("remember", "forget"):
        token = profile.token()
        if args.command == "remember":
            kind, payload = "note", note_payload(args)
        else:
            kind = "forget"
            payload = {key + "s": [value] for key, value in fields(args, "page_id evidence_id path").items()}
        key = args.key if args.key is not None else uuid.uuid4().hex
        try:
            receipt = mcp.capture(profile.url, token, kind, key, payload)
        except RuntimeError as error:
            retry = f" Reuse --key {key} with identical input if retrying." if args.key is None else ""
            raise RuntimeError(str(error) + retry) from None
        return {**receipt, "key": key, "kind": kind, "profile": profile.name}
    tool, arguments = operation(args)
    return mcp.request(profile.url, profile.token(), "tools/call", tool=tool, arguments=arguments)


def render(args, data):
    if args.command == "sources":
        from .connectors.cli import describe
        return describe(data)
    if args.command == "demo":
        return ("Aurora · offline demo · scripted model reply\n\n"
                f"{data['question']}\n{data['excerpt']}\n\n"
                f"Raw → {data['page']}#{data['section']} → passage\n"
                "Citation verified against the original note in memory.")
    if args.command == "collectors":
        from .connectors.files.imports import describe
        return describe(data)
    if args.command == "profile":
        return "\n".join(f"{'*' if p['name'] == data['current'] else ' '} {p['name']}  {p['url']}"
                         for p in data["profiles"]) or "No profiles. Run memini init --url URL."
    if args.command in ("init", "status"):
        message = f"{data['name']}  {data['url']}\nToken source  {data['credential']}"
        if args.command == "init":
            message += f"\nDefault  {data['current']}\nCheck with memini --profile {data['name']} doctor"
        return message
    if args.command == "doctor":
        lines = [f"{data['profile']} · MCP {data['protocol']} · authenticated",
                 "Tool descriptions  " + ", ".join(data["descriptors"])]
        search = data["search"]
        if search == "untested":
            lines.append("Search untested. Add --query TEXT to test a read.")
        else:
            lines.append(f"Search  {search['mode']} · {search['matches']} match(es) with limit 1")
            if search["fallback_reason"]:
                lines.append("Fallback  " + search["fallback_reason"])
            if search["wiki_sha"]:
                lines.append("Revision  " + search["wiki_sha"])
        return "\n".join(lines)
    if args.command == "connect" and "command" in data:
        if not data["registered"]:
            return data["command"]
        return "Registered local stdio." if args.local else "Registered. Complete OAuth in the client."
    if args.command in ("search", "recall"):
        hits = data["results"]
        mode = data["mode"]
        if data.get("fallback_reason"):
            mode += " · " + data["fallback_reason"]
        lines = [f"{len(hits)} result(s) · {mode}"]
        for hit in hits:
            lines.extend(["", hit["title"], hit["id"], hit.get("excerpt") or "", hit["url"]])
        return "\n".join(lines)
    if args.command == "fetch":
        return f"{data['text']}\n\n{data['url']}"
    if args.command in ("remember", "forget"):
        action = "Saved" if data["created"] else "Already saved"
        next_step = ("Withdrawal awaits processing." if data["kind"] == "forget"
                     else "Check search after Dreamer and Indexer run.")
        return (f"{action} to Raw · {data['profile']}\n{data['evidence_id']}\n"
                f"Commit  {data['sha']}\nKey  {data['key']}\n{next_step}")
    if args.command == "context":
        lines = [f"{data['state']} · {data['wiki_sha']}"]
        for item in data["related"]:
            lines.append(f"{item['reason']} {item.get('relation', '')}  {item['title']}\n{item['id']}")
        return "\n".join(lines)
    if args.command == "changes":
        return "\n".join([f"{data['state']} · {data['wiki_sha']}"] +
                         [f"{item['status']}  {item['path']}" for item in data["changes"]])
    if args.command in ("trace", "explain"):
        lines = [data["id"]]
        for claim in data["claims"]:
            lines.append(f"\n{claim['claim_id']} · {claim['kind']} · {claim['state']}\n{claim['statement']}")
            lines.append(f"Valid from {claim['start']} until {claim['end'] or 'open end'}")
            for kind, label in (("direct_refs", "Evidence"), ("premises", "Premise")):
                lines += [f"{label}  {ref['key']}  {ref['resource']}" for ref in claim[kind]]
            if claim["unresolved"]:
                lines.append("Unresolved  " + ", ".join(claim["unresolved"]))
            if "previous" in claim:
                lines.append("Previous  " + (claim["previous"] or "unresolved"))
        if not data["claims"]:
            lines.append("No matching dated claims.")
        if data["truncated"]:
            lines.append("More claims available. Filter with --valid-at or --claim-id.")
        return "\n".join(lines)
    if args.command == "ideas" and args.action == "list":
        return "\n".join([f"{data['total']} proposal(s)"] + [
            f"{item['id']}  v{item['versionNumber']}  {item['status']}  {item['title']}" for item in data["items"]])
    return json.dumps(data, indent=2, ensure_ascii=False)


def main(argv=None, *, worker_python=None):
    args = parser().parse_args(argv)
    args.json = getattr(args, "json", False)
    try:
        if args.command in ("dream", "index"):
            if hasattr(args, "profile") or args.json:
                raise RuntimeError("Local jobs use --config and --state and keep native output. Omit --profile and --json.")
            previous = os.umask(0o077)
            try:
                state = args.state.expanduser().resolve()
                job = args.command + "er"
                options = {}
                if worker_python is not None:
                    python = worker_python(job, state)
                    if not isinstance(python, Path) or not python.is_absolute() or not python.is_file():
                        raise RuntimeError("The scheduled worker is not installed.")
                    options["interpreter"] = python
                return run_job(job, args.config.expanduser().resolve(), state,
                               dry_run=getattr(args, "dry_run", False), **options)
            finally:
                os.umask(previous)
        if args.command == "local":
            from .local import run
            return run(args)
        if args.command == "setup":
            from .installation import setup, describe
            result = setup(args)
            print(json.dumps(result) if args.json else describe(result))
            return 0
        if args.command == "doctor" and (args.local or args.hybrid or args.root is not None
                                         or (not hasattr(args, "profile") and not read_profiles()[0])):
            from .diagnostics import diagnose, report
            result = diagnose(args)
            print(json.dumps(result) if args.json else report(result))
            return 0 if result["ok"] else 1
        if args.command == "init":
            from .onboarding import initialize, welcome
            result = initialize(args)
            if result is not None:
                print(json.dumps(result) if args.json else welcome(result))
                return 0
        if args.command in ("classify", "export"):
            from .export_policy import run
            result = run(args)
        elif args.command == "backup":
            from .backup import run
            result = run(args)
        elif args.command == "collectors":
            from .connectors.files.imports import manage
            result = manage(args)
        elif args.command == "sources":
            from .connectors.cli import dispatch, manage
            if hasattr(args, "config"):
                return dispatch(args)
            result = manage(args)
        elif args.command == "connect" and (args.local or args.root is not None or args.allow_capture):
            from .onboarding import connect_local
            result = connect_local(args)
        elif args.command == "demo":
            from .cli_demo import demo
            result = demo()
        else:
            result = profile_command(args)
        if isinstance(result, Profile):
            result = gateway(result, args)
        if args.json:
            print(json.dumps(result, allow_nan=False, separators=(",", ":")))
        else:
            # Treat returned Wiki and Ideas text as untrusted terminal input.
            print(re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", render(args, result)))
        if args.command in ("context", "changes") and result.get("state") != "ready":
            return 3
        return 0
    except BrokenPipeError:
        return 1
    except KeyboardInterrupt:
        return 130
    except (OSError, EOFError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, RecursionError) as error:
        # Never echo credential contents, input paths, server bodies or arbitrary exception messages.
        message = str(error) if isinstance(error, RuntimeError) and not isinstance(error, RecursionError) else (
            "Check local files, permissions and UTF-8 input." if isinstance(error, (OSError, UnicodeError))
            else "Invalid configuration, input or gateway response.")
        print("memini: " + message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
