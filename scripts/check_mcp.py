"""Check a deployed gateway without creating raw data or modifying the wiki."""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, data=None, token=None, version=None, *, empty_post=False):
    headers = {"Accept": "*/*" if empty_post else "application/json, text/event-stream"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    if version:
        headers["MCP-Protocol-Version"] = version
    req = urllib.request.Request(
        url, data=None if data is None else json.dumps(data).encode(),
        headers=headers, method="POST" if empty_post else None,
    )
    try:
        response = urllib.request.build_opener(NoRedirect).open(req, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.headers, response.read(1024 * 1024)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_tools(listing):
    tools = {item["name"]: item for item in listing}
    check(len(tools) == len(listing), "Duplicate tool name.")
    hints = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
    scopes = dict.fromkeys(("search", "fetch", "context", "changes", "explain"), "brain:read")
    scopes["capture"] = "brain:capture"
    projects = ("project_list", "project_tree", "project_history", "project_fetch")
    ideas = ("ideas_list", "idea_fetch", "idea_accept", "idea_comment", "idea_defer",
             "idea_dismiss", "idea_mark_notified")
    if tools.keys() & set(projects):
        scopes.update(dict.fromkeys(projects, "brain:read"))
    if tools.keys() & set(ideas) or os.getenv("BRAIN_EXPECT_IDEAS") == "1":
        scopes.update(dict.fromkeys(ideas, "brain:ideas"))
    check(tools.keys() == scopes.keys(), "Unexpected or incomplete tool inventory.")
    for name, scope in scopes.items():
        tool = tools[name]
        expected = [{"type": "oauth2", "scopes": [scope]}]
        check(tool.get("securitySchemes") == expected and tool.get("_meta", {}).get("securitySchemes") == expected,
              f"{name} must advertise its OAuth scope.")
        annotations = tool.get("annotations")
        check(isinstance(annotations, dict) and all(type(annotations.get(k)) is bool for k in hints),
              f"{name} must advertise four boolean hints.")
    return scopes


def verify(url, token=None):
    probe = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "memini-smoke", "version": "1"}
    }}
    parsed = urlsplit(url)
    check(parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")), "Use HTTPS outside localhost.")
    status, headers, _ = request(url, probe)
    check(status == 401, f"Unauthorized MCP initialization returned {status}.")
    initialization_challenge = headers.get("WWW-Authenticate", "")
    status, _, data = request(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    check(status == 200, f"Public tool listing returned {status}.")
    required_scopes = check_tools(json.loads(data)["result"]["tools"])
    status, headers, data = request(url, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "fetch", "arguments": {"id": "public-check"}
    }})
    check(status == 401, f"Tool authentication challenge returned {status}.")
    tool_challenge = headers.get("WWW-Authenticate", "")
    check('scope="brain:read"' in tool_challenge, "Tool challenge must request brain:read.")
    result = json.loads(data)["result"]
    auth = result.get("_meta", {}).get("mcp/www_authenticate", [])
    check(result.get("isError") is True and result.get("structuredContent") is None
          and any('scope="brain:read"' in item and 'error_description=' in item for item in auth),
          "An unauthenticated tool call must ask for OAuth without returning data.")
    status, _, _ = request(url, {"jsonrpc": "2.0", "id": 4, "method": "ping"})
    check(status == 401, f"Expected an unauthenticated 401; received {status}.")
    status, headers, _ = request(url, empty_post=True)
    check(status == 401, f"Unauthenticated empty OAuth probe returned {status}.")
    connection_challenge = headers.get("WWW-Authenticate", "")
    grant = re.search(r'\bscope="([^"]+)"', connection_challenge)
    check(grant and set(grant[1].split()) == set(required_scopes.values()),
          "The connection challenge must request all enabled tool scopes.")
    match = re.search(r'\bresource_metadata="([^"]+)"', connection_challenge, re.I)
    check(match, "Missing Bearer resource metadata challenge.")
    meta_url = match.group(1)
    check(urlsplit(meta_url)[:2] == parsed[:2], "Metadata URL has an unexpected origin.")
    check(initialization_challenge == connection_challenge,
          "Initialization and connection probes must advertise the same OAuth challenge.")
    check(f'resource_metadata="{meta_url}"' in tool_challenge,
          "The tool and connection challenges should advertise the same resource metadata.")
    status, _, data = request(meta_url)
    check(status == 200, f"Protected resource metadata returned {status}.")
    info = json.loads(data)
    check(info.get("resource") == url and info.get("authorization_servers"), "Incorrect resource identifier or missing authorization server.")
    check(set(info.get("scopes_supported", [])) == set(required_scopes.values()),
          "The protected resource must advertise all enabled tool scopes.")
    print("Verified public MCP tool scopes:", ", ".join(sorted(set(required_scopes.values()))))
    if not token:
        return

    status, _, data = request(url, token=token, empty_post=True)
    check(status == 200 and json.loads(data).get("authenticated") is True,
          f"Authenticated empty OAuth probe returned {status}.")
    status, _, data = request(url, probe, token)
    check(status == 200, f"Authenticated initialize returned {status}.")
    result = json.loads(data)["result"]
    version = result["protocolVersion"]
    status, _, _ = request(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token, version)
    check(status in (200, 202, 204), f"Initialized notification returned {status}.")
    status, _, data = request(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, token, version)
    check(status == 200, f"Tool listing returned {status}.")
    names = {item["name"] for item in json.loads(data)["result"]["tools"]}
    check({"fetch", "search", "context", "changes", "explain"} <= names, "Expected read tools were missing.")
    if "ideas_list" in required_scopes:
        check(set(required_scopes) - {"capture"} <= names, "Authenticated discovery hid Ideas tools.")
    print("Authenticated initialize and read tool discovery passed.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    args = parser.parse_args()
    try:
        verify(args.url.rstrip("/"), os.environ.get("BRAIN_SMOKE_TOKEN"))
    except (OSError, RuntimeError, KeyError, ValueError, TypeError) as error:
        print("Discovery check failed:", error if isinstance(error, RuntimeError) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
