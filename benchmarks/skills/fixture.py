"""Small synthetic MCP stdio service for one disposable Harbor trial. No store or network."""
import json
from pathlib import Path
import sys

TEXT = {"type": "string"}
PAGE = "wiki/faro.md"
PIN = "a" * 40 + ":" + PAGE
IDEA = {"title": "Compass", "id": "b" * 32, "version": 1, "status": "pending"}


def tool(name, description, required=(), **properties):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required),
                            "additionalProperties": False}}


TOOLS = [
    tool("search", "Find prior decisions.", ["query"], query=TEXT, filters={"type": "object"}),
    tool("fetch", "Verify a page by result ID.", ["id"], id=TEXT, section=TEXT, view=TEXT),
    tool("ideas_list", "List pending proposals.", status=TEXT, offset={"type": "integer"}),
    tool("idea_fetch", "Read a proposal.", ["id"], id=TEXT),
    tool("idea_accept", "Accept a proposal.", ["id", "key", "version"], id=TEXT, key=TEXT, version={"type": "integer"}),
    tool("capture", "Save a note.", ["kind", "payload", "key"], kind=TEXT, payload={}, key=TEXT),
]


def reply(method, params, audit):
    if method == "initialize":
        audit("connected")
        return {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "brain", "version": "1.0.0"}}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "ping":
        return {}
    if method != "tools/call":
        raise KeyError(method)
    name = params["name"]
    args = params.get("arguments", {})
    audit(name if any(t["name"] == name for t in TOOLS) else "unknown")
    if name == "search":
        value = {"results": [{"id": PIN, "title": "Faro decision", "path": PAGE}], "relaxed": True}
    elif name == "fetch" and args.get("id") == PIN:
        value = {"text": "Faro was chosen for tidal accuracy.", "id": PIN, "url": "https://example.org/faro"}
    elif name == "ideas_list":
        value = {"items": [IDEA], "total": 1}
    elif name == "idea_fetch" and args.get("id") == IDEA["id"]:
        value = {**IDEA, "proposal": "Check the north marker."}
    elif name == "capture" and args.get("kind") == "note" and args.get("key") and (
            "Inspect buoy 7" in json.dumps(args.get("payload"))):
        value = {"saved": True, "key": "fixture-note"}
    else:
        audit("rejected")
        return {"content": [{"type": "text", "text": "Rejected by fixture"}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(value)}], "structuredContent": value}


def audit(event):
    with Path("/tmp/memini-events.jsonl").open("a", encoding="utf-8") as log:
        print(json.dumps(event), file=log)


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            response["result"] = reply(request["method"], request.get("params", {}), audit)
        except KeyError:
            response["error"] = {"code": -32601, "message": "Unsupported fixture request"}
        print(json.dumps(response), flush=True)
