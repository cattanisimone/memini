"""Inert source profiles. Credentials, callbacks and all authority stay with the host."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Profile:
    source: str
    service: str
    method: str
    # At most this coverage. An installation can impose a narrower limit.
    coverage: str = "full"
    implementation: str = "binding"


PROFILES = {
    "github-gh": Profile("projects", "github", "gh", implementation="builtin"),
    "gmail-api": Profile("mail", "gmail", "api", implementation="google"),
    "google-calendar-api": Profile("calendar", "google", "api", implementation="google"),
    "google-calendar-mcp": Profile("calendar", "google", "agent_mcp", implementation="google"),
    "gmail-mcp": Profile("mail", "gmail", "agent_mcp", implementation="google"),
    "outlook-calendar": Profile("calendar", "outlook", "agent_mcp"),
    "outlook-mail": Profile("mail", "outlook", "agent_mcp"),
    "slack-search": Profile("chat", "slack", "agent_mcp", "partial"),
    "slack-history": Profile("chat", "slack", "agent_mcp"),
    "teams-chat": Profile("chat", "teams", "agent_mcp"),
    "notion-notes": Profile("meetings", "notion", "agent_mcp"),
    "granola-notes": Profile("meetings", "granola", "agent_mcp"),
    "github-projects": Profile("projects", "github", "agent_mcp"),
    "linear-issues": Profile("projects", "linear", "agent_mcp"),
    "chatgpt-browser": Profile("ai", "chatgpt", "agent_browser", "partial"),
}

# Scope key, per-container rule key, fictional container.
SCOPES = {"chat": ("channels", "channel", "C_ORBIT"),
          "mail": ("labels", "label", "INBOX"),
          "calendar": ("calendars", "calendar", "primary"),
          "meetings": ("collections", "collection", "lab-notes"),
          "projects": ("boards", "board", "example-org/1"),
          "ai": ("projects", "project", "research")}
SECTIONS = {"notes", "summary", "transcript"}
LIMITS = {"max_pages": 20, "max_records": 1000, "max_chars": 200000}
EXTRA = {"meetings": {"sections", "settle_minutes"}, "calendar": {"past_days", "future_days"},
         "chat": {"quiet_minutes"}, "projects": {"fields", "query"}, "mail": set(), "ai": set()}


def catalog():
    return [{"id": name, **vars(profile), "enabled": False,
             "requires_binding": profile.implementation != "builtin"} for name, profile in PROFILES.items()]


def example(name):
    profile = PROFILES[name]
    access = {"method": profile.method, "tool_profile": name, "binding": "example-reader"}
    if profile.method.startswith("agent_"):
        access["agent_profile"] = "reader"
    plural, _, sample = SCOPES[profile.source]
    return {"id": "sample-" + profile.source, "type": "source", "adapter": profile.source,
            "enabled": False, "options": {"access": access, "service": profile.service,
                "scope": {plural: [sample], "never_read": []},
                "ai": {"classify": False, "summarize": False}}}


def require(condition):
    if not condition:
        raise ValueError("Invalid source contract")


def name_ok(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}", value)


def strings(values, *, identifiers=False):
    require(isinstance(values, list) and len(values) <= 100 and
            all(isinstance(s, str) and 0 < len(s) <= 256 and s.strip() == s and s.isprintable()
                and (not identifiers or (s not in (".", "..") and not any(c in s for c in "*?"))) for s in values))
    require(len(set(values)) == len(values))


def validate(source, opts):
    require(source in SCOPES and opts.keys() <= {"service", "access", "scope", "rules", "ai", "limits"} | EXTRA[source])
    access = opts.get("access")
    require(isinstance(access, dict) and name_ok(access.get("binding")) and
            name_ok(access.get("tool_profile")) and access["tool_profile"] in PROFILES)
    profile = PROFILES[access["tool_profile"]]
    require((profile.source, profile.service, profile.method) ==
            (source, opts.get("service"), access.get("method")))
    agent = profile.method.startswith("agent_")
    require(set(access) == {"binding", "method", "tool_profile"} | ({"agent_profile"} if agent else set()))
    require(not agent or name_ok(access["agent_profile"]))
    plural, single, _ = SCOPES[source]
    scope = opts.get("scope")
    require(isinstance(scope, dict) and scope.keys() <= {plural, "never_read"} | (
        {"direct_messages", "group_messages"} if source == "chat" else set()))
    include = scope.get(plural)
    strings(include, identifiers=True)
    strings(scope.get("never_read", []), identifiers=True)
    require(include and not set(include).intersection(scope.get("never_read", [])))
    require(all(type(scope.get(k, False)) is bool for k in ("direct_messages", "group_messages")))
    ai = opts.get("ai", {})
    require(isinstance(ai, dict) and ai.keys() <= {"classify", "summarize", "instructions"})
    for key in ("classify", "summarize"):
        require(ai.get(key, False) is False or name_ok(ai[key]))
    require(isinstance(ai.get("instructions", ""), str) and len(ai.get("instructions", "")) <= 2000)
    rules = opts.get("rules", [])
    require(isinstance(rules, list))
    covered = set()
    filters = {"include", "exclude"}
    if source == "mail":
        filters.update({"senders", "exclude_senders"})
    for rule in rules:
        require(isinstance(rule, dict) and rule.keys() <= {single, "priority", "select", "output"} | filters)
        name = rule.get(single)
        require(name in include and name not in covered)
        covered.add(name)
        for key in filters:
            strings(rule.get(key, []))
        require(rule.get("priority", "normal") in ("normal", "high"))
        select = rule.get("select", "all")
        require(select == "all" or (source == "chat" and select == "mentions_or_followed_threads"))
        output = rule.get("output", "excerpts")
        require(output in ("original", "excerpts", "summary"))
        if output == "original":
            require(profile.coverage == "full" and not ai.get("classify")
                    and not any(rule.get(k) for k in filters) and select == "all")
    require(bool(ai.get("summarize")) == any(r.get("output") == "summary" for r in rules))
    limits = opts.get("limits", {})
    require(isinstance(limits, dict) and limits.keys() <= LIMITS.keys())
    for key, value in limits.items():
        require(type(value) is int and 1 <= value <= LIMITS[key])
    for key, maximum in (("past_days", 90), ("future_days", 90), ("settle_minutes", 1440),
                         ("quiet_minutes", 1440)):
        if key in opts:
            require(type(opts[key]) is int and 0 <= opts[key] <= maximum)
    if source == "meetings":
        sections = opts.get("sections", ["notes", "summary"])
        strings(sections)
        require(sections and set(sections) <= SECTIONS)
    if source == "projects":
        fields = opts.get("fields", ["Status"])
        strings(fields)
        require(len(fields) <= 10 and isinstance(opts.get("query", ""), str)
                and len(opts.get("query", "")) <= 500)
        if profile.method == "gh":
            require(all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[1-9][0-9]{0,8}", b)
                        for b in include))
    # A binding alias identifies a stable account across API and agent paths.
    return {(source, profile.service, access["binding"], group) for group in include}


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
    from . import runner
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
