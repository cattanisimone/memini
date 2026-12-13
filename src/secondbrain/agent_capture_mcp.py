"""Send one queued conversation fragment to the Memini's stateless MCP."""
from __future__ import annotations

import hashlib
import http.client
import json
import re
from urllib.parse import urlsplit


VERSION = "2026-07-28"
META = "io.modelcontextprotocol/"
REQUEST_LIMIT = 256 * 1024
RESPONSE_LIMIT = 16 * 1024
TIMEOUT = 15


def _endpoint(url):
    try:
        if not isinstance(url, str) or not url or not url.isascii() or any(
            ord(ch) < 33 or ord(ch) == 127 for ch in url
        ):
            raise ValueError
        target = urlsplit(url)
        host, port = target.hostname, target.port
        if not host or target.username is not None or target.password is not None or target.query or target.fragment:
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


def _confirmed(body, request_id, key_hash):
    try:
        reply = json.loads(body)
        if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0" or reply.get("id") != request_id or "error" in reply:
            return False
        result = reply["result"]
        if result.get("resultType") != "complete" or result.get("isError", False) is not False:
            return False
        content = result["content"]
        if not isinstance(content, list) or len(content) != 1 or content[0].get("type") != "text":
            return False
        receipt = json.loads(content[0]["text"])
        evidence = receipt["evidence_id"]
        return (
            isinstance(evidence, str) and re.fullmatch(r"mcp/[a-f0-9]{64}/" + key_hash, evidence) is not None
            and receipt["path"] == evidence + "/capture.json"
            and isinstance(receipt["sha"], str) and re.fullmatch(r"[a-f0-9]{40}", receipt["sha"]) is not None
            and isinstance(receipt["created"], bool)
        )
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError):
        return False


def send_capture(url: str, token: str, key: str, payload: dict) -> None:
    """Return only on a matching durable Git receipt, including an identical retry."""
    if not isinstance(token, str) or not token or not token.isascii() or any(
        ord(ch) < 33 or ord(ch) == 127 for ch in token
    ):
        raise RuntimeError("Missing or invalid MCP capture token.")
    if not isinstance(key, str) or not key.strip() or len(key) > 256 or not isinstance(payload, dict):
        raise RuntimeError("Invalid MCP capture key or payload.")
    try:
        key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
        request_id = "capture-" + key_hash
        request = {
            "jsonrpc": "2.0", "id": request_id, "method": "tools/call",
            "params": {
                "name": "capture",
                "arguments": {"kind": "conversation", "key": key, "payload": payload},
                "_meta": {META + "protocolVersion": VERSION, META + "clientCapabilities": {}},
            },
        }
        data = json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise RuntimeError("Invalid capture payload encoding.") from None
    if len(data) > REQUEST_LIMIT:
        raise RuntimeError("MCP capture request exceeds 256 KiB.")

    # http.client connects directly and never resends credentials on a redirect.
    connection, path = _endpoint(url)
    try:
        connection.request("POST", path, body=data, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": VERSION, "Mcp-Method": "tools/call", "Mcp-Name": "capture",
        })
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"MCP capture returned HTTP {response.status}.")
        if response.headers.get_content_type() != "application/json":
            raise RuntimeError("MCP capture returned an unsupported content type.")
        body = response.read(RESPONSE_LIMIT + 1)
        if len(body) > RESPONSE_LIMIT or not _confirmed(body, request_id, key_hash):
            raise RuntimeError("MCP capture did not confirm the requested Git record.")
    except (OSError, http.client.HTTPException, ValueError):
        # Transport errors and server-supplied messages may contain URL or user data.
        raise RuntimeError("MCP capture transport failed.") from None
    finally:
        connection.close()
