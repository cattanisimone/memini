"""Bind the shared MCP service to local Git and a policy-filtered search snapshot."""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys

import yaml

from .indexer import read_snapshot
from .installation import resource
from .local import ISSUER, WRITER, capture
from .local_store import LocalStore
from .mcp_client import REQUEST_LIMIT


def lexical(wiki, args):
    snapshot = read_snapshot(wiki, wiki.head(), {})
    if args["p_forget_hash"] != snapshot.ledger.hash:
        raise RuntimeError("The withdrawal ledger changed.")
    filters = args["p_filters"]
    if "valid_at" in filters or "kind" in filters:
        raise RuntimeError("Dated claim filters require the vector database.")
    words = set(re.findall(r"\w+", args["p_query"].casefold()))
    matches = []
    for item in snapshot.passages:
        page = snapshot.pages[item.path]
        if (not filters.get("include_indexes") and item.path.endswith("/index.md") or
                args["p_context"] and args["p_context"] != item.context or
                "project" in filters and filters["project"] not in page["projects"] or
                "type" in filters and filters["type"] != page["type"]):
            continue
        tokens = set(re.findall(r"\w+", item.payload.casefold()))
        score = len(words & tokens)
        if score:
            matches.append({"wiki_sha": snapshot.revision, "path": item.path, "title": item.title,
                            "anchor": item.anchor, "excerpt": item.excerpt, "context": item.context,
                            "type": page["type"], "score": score})
    best = []
    seen = set()
    for hit in sorted(matches, key=lambda x: -x["score"]):
        if filters.get("group_by") == "passage" or hit["path"] not in seen:
            best.append(hit)
            seen.add(hit["path"])
    return {"wiki_sha": snapshot.revision, "results": best[:args["p_limit"]], "metadata_ready": False}


class Backend:
    def __init__(self, root, allow_capture):
        self.vector = None
        if (root / "vector.active").is_file():
            from .local_vectors import VectorReader
            self.vector = VectorReader(root)
        self.wiki = LocalStore(root, "wiki")
        self.raw = LocalStore(root, "raw", write=True) if allow_capture else None

    def call(self, op, args):
        if op == "head":
            return self.wiki.head()
        if op == "read":
            path, sha, limit = args
            if path not in self.wiki.files(sha):
                return None
            if self.wiki.sizes(sha)[path] > (limit or 1024 * 1024):
                raise ValueError("File too large.")
            return base64.b64encode(self.wiki.read(path, sha)).decode()
        if op == "compare":
            base, tip = args
            old, new = self.wiki.files(base), self.wiki.files(tip)
            if self.wiki.git("merge-base", base, tip).decode().strip() != base:
                return None
            changes = [{"filename": name, "status": "added" if name not in old else
                        "removed" if name not in new else "modified"}
                       for name in sorted(old.keys() | new.keys()) if old.get(name) != new.get(name)]
            return changes if len(changes) < 300 else None
        if op == "yaml":
            return yaml.safe_load(args[0])
        if op == "capture" and self.raw and args[:2] == [WRITER, "note"]:
            return capture(self.raw, *args[2:])
        if self.vector and op in {"search", "embed", "context"}:
            return self.vector.query(op, args[0])
        if op == "search":
            return lexical(self.wiki, args[0])
        raise ValueError("Unsupported local operation.")


def send(proc, frame):
    proc.stdin.write(json.dumps(frame, ensure_ascii=True, allow_nan=False, default=str) + "\n")
    proc.stdin.flush()


def dispatch(proc, backend, message):
    send(proc, {"message": message})
    for line in proc.stdout:
        frame = json.loads(line)
        if "response" in frame:
            return frame["response"]
        try:
            send(proc, {"value": backend.call(frame["op"], frame["args"])})
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, yaml.YAMLError, RecursionError):
            send(proc, {"error": True})
    raise RuntimeError("Local gateway stopped. Check Node.js 22+ and the installed package.")


def stdio(proc, backend):
    while line := sys.stdin.buffer.readline(REQUEST_LIMIT + 2):
        if len(line.rstrip(b"\r\n")) > REQUEST_LIMIT:
            while line and not line.endswith(b"\n"):
                line = sys.stdin.buffer.readline(REQUEST_LIMIT)
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Request too large."}}
        else:
            try:
                response = dispatch(proc, backend, json.loads(line))
            except (ValueError, RecursionError):
                response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON."}}
        if response is not None:
            print(json.dumps(response, separators=(",", ":")), flush=True)


def serve(root, args):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Install Node.js 22+ for local search and stdio.")
    backend = Backend(root, getattr(args, "allow_capture", False))
    with subprocess.Popen([node, resource("mcp", "standalone.mjs")], env={"PATH": os.environ["PATH"]},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
        send(proc, {"issuer": ISSUER, "sourceBase": os.environ["BRAIN_SOURCE_URL_BASE"],
                    "capture": backend.raw is not None, "vector": backend.vector is not None})
        if args.action == "mcp":
            return stdio(proc, backend)
        fields = {"query": args.query, "filters": {"limit": args.limit}} if args.action == "search" else {"id": args.id}
        if args.action == "search" and not backend.vector:
            fields["filters"]["mode"] = "lexical"
        response = dispatch(proc, backend, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                            "params": {"name": args.action, "arguments": fields}})
        result = response.get("result")
        if not result or result.get("isError"):
            raise RuntimeError("Local request failed. Check the query, page and withdrawal policy.")
        return json.loads(result["content"][0]["text"])
