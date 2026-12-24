"""Small Streamable HTTP client for the Dreamer's operator-selected read tools."""
from __future__ import annotations

import json
import re
import time

import httpx

from .project_reader import SECRET_TEXT

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
LIMIT = 256 * 1024
FAILURES = (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, LookupError, TypeError, AttributeError,
            RecursionError, OverflowError)


def _messages(response):
    """Bound JSON and SSE equally. Ignore empty SSE pings and notifications."""
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind not in ("application/json", "text/event-stream"):
        raise ValueError("Unsupported MCP response")
    deadline = time.monotonic() + 8
    buf = bytearray()
    size = 0
    for part in response.iter_bytes():
        size += len(part)
        if size > LIMIT or time.monotonic() > deadline:
            raise ValueError("MCP response exceeded budget")
        buf.extend(part)
        if kind == "text/event-stream":
            while match := re.search(rb"\r?\n\r?\n", buf):
                event = buf[:match.start()]
                del buf[:match.end()]
                data = b"\n".join(line[5:].lstrip() for line in event.splitlines()
                                  if line.startswith(b"data:"))
                if data:
                    yield json.loads(data)
    if kind == "application/json":
        yield json.loads(buf)


class ReadSession:
    """One trusted endpoint per pass. The model never receives this object."""

    def __init__(self, client, url, token):
        endpoint = httpx.URL(url)
        if (endpoint.userinfo or endpoint.query or endpoint.fragment or not endpoint.host
                or not (endpoint.scheme == "https" or (
                    endpoint.scheme == "http" and endpoint.host in {"127.0.0.1", "::1"}))):
            raise ValueError("Unsupported MCP endpoint")
        self.client, self.url = client, endpoint
        self.headers = {"Accept": "application/json, text/event-stream", "Cache-Control": "no-store",
                        "Accept-Encoding": "identity"}
        if token is not None:
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
                raise ValueError("Invalid MCP token")
            self.headers["Authorization"] = "Bearer " + token
        self.sequence = 0
        self.reads = {}

    def _send(self, method, params):
        self.sequence += 1
        data = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            data["id"] = self.sequence
        with self.client.stream("POST", self.url, headers=self.headers, json=data) as response:
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError("Unexpected content encoding")
            if "id" not in data:
                return
            if method == "initialize" and (sid := response.headers.get("Mcp-Session-Id")):
                if not re.fullmatch(r"[!-~]{1,512}", sid):
                    raise ValueError("Invalid session ID")
                self.headers["Mcp-Session-Id"] = sid
            for message in _messages(response):
                if message.get("jsonrpc") != "2.0" or "error" in message:
                    break
                if "id" not in message and "method" in message:
                    continue
                if (type(message.get("id")) is int and message["id"] == self.sequence
                        and isinstance(message.get("result"), dict) and "method" not in message):
                    return message["result"]
                break
        raise ValueError("Invalid MCP response")

    def tools(self):
        init = self._send("initialize", {"protocolVersion": VERSIONS[0], "capabilities": {},
                                        "clientInfo": {"name": "dreamer", "version": "1"}})
        if init["protocolVersion"] not in VERSIONS or "tools" not in init["capabilities"]:
            raise ValueError("No compatible tools")
        self.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        self._send("notifications/initialized", {})
        tools, params = {}, {}
        for _ in range(3):
            page = self._send("tools/list", params)
            for tool in page["tools"]:
                if tool["name"] in tools:
                    raise ValueError("Ambiguous MCP tool")
                tools[tool["name"]] = tool
            if not page.get("nextCursor"):
                break
            params = {"cursor": page["nextCursor"]}
        return tools

    def discover(self, spec):
        tools = self.tools()
        for op in ("read", "search"):
            rule = spec.get(op)
            if not rule or rule["tool"] not in tools:
                continue
            tool = tools[rule["tool"]]
            hints = tool.get("annotations") or {}
            schema = tool.get("inputSchema", {})
            field, fixed = rule["argument"], rule.get("fixed", {})
            if (hints.get("readOnlyHint") is True and not hints.get("destructiveHint")
                    and schema.get("type") == "object" and isinstance(fixed, dict)
                    and field not in fixed and set(schema.get("required", [])) <= {field, *fixed}
                    and schema.get("properties", {}).get(field, {}).get("type") == "string"):
                self.reads[op] = rule

    def call_tool(self, name, arguments):
        return self._send("tools/call", {"name": name, "arguments": arguments})

    def call(self, operation, value, *, expected_url=None):
        rule = self.reads[operation]
        arguments = {**rule.get("fixed", {}), rule["argument"]: value}
        result = self.call_tool(rule["tool"], arguments)
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        return decode_result(result, rule, expected_url, token)


def decode_result(result, rule, expected_url, token=""):
    """Apply identical response checks before either transport can supply evidence."""
    if result.get("isError", False) is not False:
        raise ValueError("MCP read failed")
    value = result.get("structuredContent")
    if value is None:
        value = "\n".join(item["text"] for item in result["content"] if item.get("type") == "text")
        if value.lstrip().startswith(("{", "[")):
            value = json.loads(value)
    # A nested selector must not bypass an error or a conflicting canonical URL.
    for key in [*rule.get("field", []), None]:
        if isinstance(value, dict) and ("error" in value or value.get("isError")
                or (expected_url and value.get("url", expected_url) != expected_url)):
            raise ValueError("MCP read failed")
        if key is not None:
            value = value[key]
    serialized = json.dumps(value, ensure_ascii=False)
    if (token and token in serialized) or SECRET_TEXT.search(serialized):
        raise ValueError("Ineligible MCP content")
    return value
