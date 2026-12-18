"""Stateless HTTP transport shared by the capture queue and the Memini CLI."""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import uuid
from urllib.parse import urlsplit

VERSION = "2026-07-28"
META = "io.modelcontextprotocol/"
REQUEST_LIMIT = 256 * 1024
RESPONSE_LIMIT = 16 * 1024
TIMEOUT = 15


def endpoint(url):
    try:
        if not isinstance(url, str) or not url or not url.isascii() or any(
            ord(ch) < 33 or ord(ch) == 127 for ch in url
        ):
            raise ValueError
        target = urlsplit(url)
        host, port = target.hostname, target.port
        if (not host or target.username is not None or target.password is not None
                or any(c in url for c in "?#\\") or port == 0):
            raise ValueError
        if target.scheme == "https":
            transport = http.client.HTTPSConnection
        elif target.scheme == "http" and host in ("127.0.0.1", "::1", "localhost"):
            transport = http.client.HTTPConnection
        else:
            raise ValueError
        return transport(host, port=port, timeout=TIMEOUT), target.path or "/"
    except ValueError:
        raise RuntimeError("Invalid MCP URL. Use HTTPS or an HTTP loopback endpoint.") from None


def request(url: str, token: str | None, method: str, *, tool=None, arguments=None,
            request_id=None, limit=16 * 1024 * 1024) -> dict:
    """Bound the wire payloads and keep remote error bodies out of logs."""
    anonymous = method == "server/discover" and token is None
    if not anonymous and (not isinstance(token, str) or not token or not token.isascii()
                          or any(ord(ch) < 33 or ord(ch) == 127 for ch in token)):
        label = "capture" if tool == "capture" else "access"
        raise RuntimeError(f"Missing or invalid MCP {label} token.")
    request_id = request_id or uuid.uuid4().hex
    params = {"_meta": {META + "protocolVersion": VERSION, META + "clientCapabilities": {}}}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": VERSION, "Mcp-Method": method}
    if token:
        headers["Authorization"] = "Bearer " + token
    if tool:
        params.update(name=tool, arguments=arguments)
        headers["Mcp-Name"] = tool
    try:
        data = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise RuntimeError("Invalid MCP request encoding.") from None
    if len(data) > REQUEST_LIMIT:
        raise RuntimeError("MCP request exceeds 256 KiB.")

    # http.client connects directly and never resends credentials on a redirect.
    connection, path = endpoint(url)
    try:
        connection.request("POST", path, body=data, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            hint = {401: " Check the access token and audience.", 403: " Check the required scope."}
            raise RuntimeError(f"MCP returned HTTP {response.status}." + hint.get(response.status, ""))
        if response.headers.get_content_type() != "application/json":
            raise RuntimeError("MCP returned an unsupported content type.")
        body = response.read(limit + 1)
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError("MCP transport failed. Check the endpoint, TLS and connectivity.") from None
    finally:
        connection.close()
    if len(body) > limit:
        raise RuntimeError("MCP response exceeds the size limit.")
    try:
        reply = json.loads(body)
        if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
                or reply.get("id") != request_id or "error" in reply):
            raise ValueError
        result = reply["result"]
        if result.get("resultType") != "complete":
            raise ValueError
        if result.get("isError", False) is not False:
            raise RuntimeError("MCP tool failed. Check the arguments, permissions and current revision.")
        if not tool:
            return result
        content = result["content"]
        if not isinstance(content, list) or len(content) != 1 or content[0].get("type") != "text":
            raise ValueError
        value = json.loads(content[0]["text"])
        if not isinstance(value, dict):
            raise TypeError
        return value
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError):
        raise RuntimeError("Invalid MCP response or JSON-RPC error.") from None


def capture(url: str, token: str, kind: str, key: str, payload: dict) -> dict:
    if not isinstance(key, str) or not key.strip() or len(key) > 256 or not isinstance(payload, dict):
        raise RuntimeError("Invalid MCP capture key or payload.")
    try:
        key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
    except UnicodeError:
        raise RuntimeError("Invalid MCP capture key encoding.") from None
    receipt = request(url, token, "tools/call", tool="capture", request_id="capture-" + key_hash,
                      arguments={"kind": kind, "key": key, "payload": payload}, limit=RESPONSE_LIMIT)
    evidence = receipt.get("evidence_id")
    sha = receipt.get("sha")
    if (isinstance(evidence, str) and re.fullmatch(r"mcp/[a-f0-9]{64}/" + key_hash, evidence)
            and receipt.get("path") == evidence + "/capture.json"
            and isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{40}", sha)
            and isinstance(receipt.get("created"), bool)):
        return receipt
    raise RuntimeError("MCP capture did not confirm the requested Git record.")
