"""Read-only end-to-end check of the configured local deployment."""
from __future__ import annotations

import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from manage import RUNTIME, load_config


def request(url, body=None, headers=None, status=200):
    req = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = response.status, response.read()
    except urllib.error.HTTPError as error:
        result = error.code, error.read()
    if result[0] != status:
        raise RuntimeError(f"Expected HTTP {status} from {urllib.parse.urlsplit(url).path}, got {result[0]}")
    return result[1]


def main() -> None:
    config, jobs, _ = load_config()
    issuer = config["auth_origin"] + "/realms/brain"
    mcp = config["mcp_url"]
    parsed = urllib.parse.urlsplit(mcp)
    metadata = json.loads(request(f"{parsed.scheme}://{parsed.netloc}/.well-known/oauth-protected-resource{parsed.path}"))
    if metadata.get("resource") != mcp or issuer not in metadata.get("authorization_servers", []):
        raise ValueError("MCP protected-resource metadata does not match the public URLs")
    discovery = json.loads(request(issuer + "/.well-known/openid-configuration"))
    if discovery["issuer"] != issuer:
        raise ValueError("OIDC issuer mismatch")
    secret = (RUNTIME / "smoke.secret").read_text().strip()
    basic = base64.b64encode(("brain-smoke:" + secret).encode()).decode()
    token = json.loads(request(discovery["token_endpoint"], b"grant_type=client_credentials", {
        "Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + basic,
    }))["access_token"]

    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    def rpc(method: str, params: dict, auth: bool = True, status: int = 200) -> dict:
        data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        extra = {"Authorization": "Bearer " + token} if auth else {}
        body = request(mcp, data, {**headers, **extra}, status)
        if status != 200:
            return {}
        # Streamable HTTP permits an SSE envelope as well as a plain JSON response.
        if body.lstrip().startswith(b"{"):
            reply = json.loads(body)
        else:
            reply = next(json.loads(line[5:].strip()) for line in body.splitlines() if line.startswith(b"data:"))
        if "error" in reply:
            raise ValueError(f"{method} returned JSON-RPC error {reply['error'].get('code')}")
        return reply["result"]

    rpc("tools/list", {}, auth=False, status=401)
    version = rpc("initialize", {"protocolVersion": "2025-11-25",
        "clientInfo": {"name": "brain-local-smoke", "version": "1"}, "capabilities": {}})["protocolVersion"]
    headers["MCP-Protocol-Version"] = version
    notification = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode()
    request(mcp, notification, {**headers, "Authorization": "Bearer " + token}, 202)
    offered = {tool["name"] for tool in rpc("tools/list", {})["tools"]}
    if not {"search", "fetch", "context", "changes", "explain"} <= offered:
        raise ValueError("Expected read tools were not available")
    print("Public MCP, OIDC issuer, read-only client and read tools verified")
    # Exercise the actual hybrid service without printing private content.
    answer = rpc("tools/call", {"name": "search", "arguments": {"query": "archivio / archive"}})
    if answer.get("isError"):
        raise ValueError("Search failed; check the current index, GitHub App and query encoder")
    vector = json.loads(request("http://127.0.0.1:8081/embed", b'{"text":"archivio"}', {
        "Authorization": "Bearer " + jobs["BRAIN_EMBEDDING_TOKEN"],
        "Content-Type": "application/json",
    }))
    if not vector.get("profile") or len(vector.get("embedding", [])) != 384:
        raise ValueError("Default query encoder did not return a 384-dimensional profile")
    print("Search completed; local multilingual encoder and profile verified")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        sys.exit(f"Smoke check failed: {error}")
