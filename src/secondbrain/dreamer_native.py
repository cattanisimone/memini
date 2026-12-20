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


@contextmanager
def _control(tools):
    env = subscription_environment()
    with tempfile.TemporaryDirectory(prefix="dreamer-documents-") as workdir:
        try:
            require_claude_subscription(workdir, env, 15)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise ValueError("No Claude subscription") from exc
        args = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json",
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


def _verify(channel, server, *required):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        status = channel.request("mcp_status", deadline)
        matches = [s for s in status["mcpServers"] if _slug(s["name"]) == _slug(server)]
        if not matches or (len(matches) == 1 and matches[0]["status"] == "pending"):
            time.sleep(0.25)
            continue
        if (len(matches) != 1 or matches[0].get("source") != "claudeai"
                or matches[0]["status"] != "connected"):
            break
        if all(_read_only(matches[0]["tools"], tool) for tool in required):
            return
        break
    raise ValueError("No unique, read-only Claude connector tool")


def _page_id(url, hosts):
    """Notion may drop a title or change its own hostname when returning a page."""
    if not isinstance(url, str):
        return None
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc not in hosts or parts.query or parts.fragment
            or parts.netloc not in {"www.notion.so", "www.notion.com", "app.notion.com", "notion.so"}):
        return None
    match = re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)?(?:[a-zA-Z0-9_-]+-)?([0-9a-fA-F]{32})", parts.path)
    return match[1].lower() if match else None


class NativeSession:
    """Only DocumentChecks selects arguments. Open the client on the first approved lookup."""

    def __init__(self, spec, stack):
        self.server = spec["server"]
        self.hosts = spec["hosts"]
        self.stack = stack
        self.reads = {op: spec[op] for op in ("read", "search") if spec.get(op)}
        self.tools = {op: f'mcp__{_slug(self.server)}__{rule["tool"]}' for op, rule in self.reads.items()}
        self.channel = None

    def call(self, operation, value, *, expected_url=None):
        rule = self.reads[operation]
        if not claude_only() or (operation == "read" and expected_url != value):
            raise ValueError("Native sources require the Claude route")
        if self.channel is None:
            self.channel = self.stack.enter_context(_control(self.tools.values()))
        # Do not send search terms to a connector that cannot also read its hits.
        _verify(self.channel, self.server, self.reads["read"]["tool"], rule["tool"])
        result = self.channel.request("mcp_call", time.monotonic() + 20, tool=self.tools[operation],
                                      arguments={rule["argument"]: value}, check_permissions=True)
        data = decode_result(result, rule, None)
        if expected_url and isinstance(data, dict) and data.get("url", expected_url) != expected_url:
            page = _page_id(expected_url, self.hosts)
            if not page or page != _page_id(data["url"], self.hosts):
                raise ValueError("Conflicting document URL")
        return data
