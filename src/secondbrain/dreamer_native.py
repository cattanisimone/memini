"""Use Claude Code's permission-checked MCP control channel, without a model turn."""
import json
import os
import re
import selectors
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .dreamer_mcp import LIMIT, decode_result
from .dreamer_subscriptions import claude_only, require_claude_subscription, subscription_environment

PERMISSIONS = "mcp_call_check_permissions_v1"


def _slug(name):
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


class _Channel:
    """One outstanding request. Discard notifications and never echo CLI diagnostics."""

    def __init__(self, process):
        self.process = process
        self.buffer = bytearray()

    def request(self, subtype, deadline, **args):
        key = uuid.uuid4().hex
        message = {"type": "control_request", "request_id": key, "request": {"subtype": subtype, **args}}
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()
        limit = (LIMIT if subtype == "mcp_call" else 4 * LIMIT) - len(self.buffer)
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while limit >= 0 and time.monotonic() < deadline:
                if b"\n" not in self.buffer:
                    if not selector.select(deadline - time.monotonic()):
                        break
                    chunk = os.read(self.process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    self.buffer.extend(chunk)
                    limit -= len(chunk)
                    if limit < 0:
                        break
                    continue
                line, _, self.buffer = self.buffer.partition(b"\n")
                event = json.loads(line)
                if event.get("type") == "system":
                    continue
                if event.get("type") != "control_response":
                    break
                reply = event["response"]
                if (reply["request_id"] == key and reply["subtype"] == "success"
                        and isinstance(reply.get("response"), dict)):
                    return reply["response"]
                break
        raise ValueError("Claude Code control request unavailable")


def _strict_args(workdir, server, connector):
    # This is Claude Code's own cloud transport. Never accept a command, headers or a
    # caller-selected MCP type. Keep private connector metadata out of process arguments.
    path = Path(workdir) / "connector.json"
    config = {"type": "claudeai-proxy", "id": connector["id"], "url": connector["url"]}
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        json.dump({"mcpServers": {server: config}}, stream)
    return ["--strict-mcp-config", "--mcp-config", str(path)]


@contextmanager
def _control(tools, server, connector):
    env = subscription_environment()
    with tempfile.TemporaryDirectory(prefix="dreamer-documents-") as workdir:
        try:
            require_claude_subscription(workdir, env, 15)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise ValueError("No Claude subscription") from exc
        selection = _strict_args(workdir, server, connector) if connector is not None else []
        args = ["claude", "-p", *selection, "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--no-session-persistence", "--disable-slash-commands", "--tools", "",
                "--setting-sources", "user", "--settings", '{"forceLoginMethod":"claudeai","fastMode":false}',
                "--permission-mode", "dontAsk", "--allowedTools", *tools]
        with subprocess.Popen(args, cwd=workdir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True) as process:
            try:
                channel = _Channel(process)
                capabilities = channel.request("initialize", time.monotonic() + 15).get("capabilities")
                # Older clients ignore check_permissions and would silently skip policy checks.
                if not isinstance(capabilities, list) or PERMISSIONS not in capabilities:
                    raise ValueError("Missing permission checks")
                yield channel
            finally:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()


def _read_only(tools, name):
    matches = [t for t in tools if _slug(t["name"]) == name]
    if len(matches) != 1 or matches[0]["name"] != name:
        return False
    hints = matches[0].get("annotations") or {}
    return hints.get("readOnly") is True and hints.get("destructive", False) is False


def _verify(channel, server, connector, *required, source="claudeai"):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        servers = channel.request("mcp_status", deadline)["mcpServers"]
        matches = [s for s in servers if _slug(s["name"]) == _slug(server)]
        if connector is not None and len(servers) != len(matches):
            break  # Unexpected server in a strict session. Do not send the argument.
        if not matches or (len(matches) == 1 and matches[0]["status"] == "pending"):
            time.sleep(0.25)
            continue
        if len(matches) != 1 or matches[0]["status"] != "connected":
            break
        entry = matches[0]
        if connector is None:
            if entry.get("source") != source or (source == "user" and entry["name"] != server):
                break
        else:
            # --mcp-config entries report source=dynamic, including native cloud connectors.
            config = entry.get("config") or {}
            if (entry["name"] != server or entry.get("source") != "dynamic"
                    or config.get("type") != "claudeai-proxy"
                    or config.get("id") != connector["id"] or config.get("url") != connector["url"]):
                break
        if all(_read_only(entry["tools"], tool) for tool in required):
            return
        break
    raise ValueError("No unique, read-only Claude connector tool")


def _page_id(url, hosts):
    """Notion may drop a title or change its own hostname when returning a page."""
    if (not isinstance(url, str) or not url.startswith("https://") or not url.isprintable()
            or "?" in url or "#" in url):
        return None
    parts = urlsplit(url)
    if (parts.netloc not in hosts
            or parts.netloc not in {"www.notion.so", "www.notion.com", "app.notion.com", "notion.so"}):
        return None
    match = re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)?(?:[a-zA-Z0-9_-]+-)?([0-9a-fA-F]{32})", parts.path)
    return match[1].lower() if match else None


def _response_url(url, hosts):
    """Only a Notion response may add its numeric page-view parameter."""
    if isinstance(url, str):
        page, _, query = url.partition("?")
        if re.fullmatch(r"pvs=[0-9]+", query) and _page_id(page, hosts):
            return page
    return url


class NativeSession:
    """Only DocumentChecks selects arguments. Open the client on the first approved lookup."""

    def __init__(self, spec, stack):
        self.server = spec["server"]
        self.hosts = spec["hosts"]
        self.connector = spec.get("connector")
        self.stack = stack
        self.reads = {op: spec[op] for op in ("read", "search") if spec.get(op)}
        self.tools = {op: f'mcp__{_slug(self.server)}__{rule["tool"]}' for op, rule in self.reads.items()}
        self.channel = None

    def call(self, operation, value, *, expected_url=None):
        rule = self.reads[operation]
        if not claude_only() or (operation == "read" and expected_url != value):
            raise ValueError("Native sources require the Claude route")
        if self.channel is None:
            self.channel = self.stack.enter_context(_control(self.tools.values(), self.server, self.connector))
        # Do not send search terms to a connector that cannot also read its hits.
        _verify(self.channel, self.server, self.connector, self.reads["read"]["tool"], rule["tool"])
        result = self.channel.request("mcp_call", time.monotonic() + 20, tool=self.tools[operation],
                                      arguments={rule["argument"]: value}, check_permissions=True)
        data = decode_result(result, rule, None)
        if operation == "search":
            hits = data.get("results") if isinstance(data, dict) else data
            if isinstance(hits, list):
                for hit in hits:
                    if isinstance(hit, dict) and "url" in hit:
                        hit["url"] = _response_url(hit["url"], self.hosts)
        elif expected_url and isinstance(data, dict) and data.get("url", expected_url) != expected_url:
            page = _page_id(expected_url, self.hosts)
            returned = _response_url(data["url"], self.hosts)
            if not page or page != _page_id(returned, self.hosts):
                raise ValueError("Conflicting document URL")
        return data
