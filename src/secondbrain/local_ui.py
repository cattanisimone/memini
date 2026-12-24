"""Read the current Wiki directly. There is no remote mirror or status sampler."""
import html
import json
import os
import re
import sys
from urllib.parse import unquote, urlsplit

from .control_graph import Checkout
from .control_ui import Handler, Reader, Server, timestamp
from .indexer import read_snapshot
from .local_store import LocalStore
from .source_urls import SOURCE_URL_BASE


class LocalCheckout(Checkout):
    def __init__(self, root):
        self.store = LocalStore(root, "wiki")
        super().__init__(self.store.path, self.store.repo)

    def git(self, *args, input_data=b""):
        return self.store.git(*args, input_data=input_data)


class LocalReader(Reader):
    def __init__(self, root):
        from .control_graph import WikiReader
        self.root = root
        state = root / "state"
        super().__init__({"BRAIN_STATE_DIR": str(state)})
        self.dreamer_lock = state / "dreamer.lock"
        self._wiki = WikiReader(LocalCheckout(root), "local/raw", self.verified_wiki_head)

    def verified_wiki_head(self):
        return LocalStore(self.root, "wiki").head()

    def graph(self, *, for_layout=False):
        with self.lock:
            graph = self._wiki.graph()
            return {key: graph[key] for key in ("revision", "nodes", "edges", "communities",
                                                "classification_coverage")} | {"topics": None, "affinity": None}

    def status(self):
        observed = timestamp()
        revisions = {name: LocalStore(self.root, name).head() for name in ("raw", "wiki")}
        signals = [{"key": name, "label": name.capitalize(), "tone": "ok", "source": "Local Git",
                    "state": "Readable", "detail": "Verified main revision.", "observedAt": observed}
                   for name in revisions]
        return {"observedAt": observed, "timezone": "UTC", "signals": signals, "revisions": revisions,
                "monitoring": self.monitoring, "schedules": {}, "extractorHistory": []}

    def source(self, url):
        match = re.fullmatch(r"/git/local/(raw|wiki)/blob/([0-9a-f]{40})/(.+)", url)
        if not match:
            raise ValueError()
        kind, sha, encoded = match.groups()
        path = unquote(encoded, errors="strict")
        wiki = LocalStore(self.root, "wiki")
        active = wiki.head()
        view = read_snapshot(wiki, active, {})
        if kind == "wiki":
            if sha != active:
                if view.ledger.paths or view.ledger.evidence or view.ledger.pages:
                    raise ValueError()
                view = read_snapshot(wiki, sha, {})
            if path not in view.pages:
                raise ValueError()
            data = wiki.read(path, sha)
        else:
            link = SOURCE_URL_BASE.removesuffix("/git") + url
            if (not re.fullmatch(r"mcp/[0-9a-f]{64}/[0-9a-f]{64}/capture.json", path)
                    or not any(link in page["sources"] for page in view.pages.values())):
                raise ValueError()
            data = LocalStore(self.root, "raw").read(path, sha)
        if wiki.head() != active:
            raise ValueError()
        return data


class LocalHandler(Handler):
    def do_POST(self):
        self.reply(405, {"error": "Read-only resource"})

    def do_GET(self):
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or
                self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")):
            return self.reply(403, {"error": "Origin denied"})
        path = urlsplit(self.path).path
        if path == "/api/mac-inventory":
            return self.reply(404, {"error": "Unavailable"})
        if path.startswith("/git/"):
            try:
                content = self.server.reader.source(path)
            except (OSError, ValueError, RuntimeError):
                return self.reply(404, {"error": "Source unavailable"})
            return self.reply(200, content, "text/plain; charset=utf-8")
        super().do_GET()


def architecture(root):
    """Describe existing local processes. No code, URLs, credentials or inferred status."""
    from .agent_capture import check_private
    path = root / "architecture.json"
    if not os.path.lexists(path):
        return {}
    st = path.lstat()
    check_private(st)
    if st.st_size > 8192:
        raise ValueError("Oversized architecture description")
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or type(data.get("format")) is not int or data.pop("format") != 1
            or not data or set(data) - {"reader", "consumer"}):
        raise ValueError("Unsupported architecture description")
    fields = {"name": 14, "action": 32, "detail": 400}
    for node in data.values():
        if not isinstance(node, dict) or node.keys() != fields.keys():
            raise ValueError("Unexpected component fields")
        for key, text in node.items():
            if (not isinstance(text, str) or not text.strip() or len(text) > fields[key]
                    or not text.isprintable() or "<" in text or ">" in text):
                raise ValueError("Invalid component label")
    return data


def serve_ui(root, cfg):
    from . import backup, export_policy
    from .connectors.files.imports import catalog
    active = [item["name"] for item in catalog(root) if item["enabled"] and item["installed"]]
    readers = b' data-imports="' + ", ".join(active).encode("ascii") + b'"' if active else b""
    extra = architecture(root)
    if extra:
        readers += b' data-components="' + html.escape(json.dumps(extra), quote=True).encode("ascii") + b'"'
    if (root / export_policy.POLICY).exists() and export_policy.load(root).get("targets"):
        readers += b' data-exports="configured"'
    if (root / "projects.json").is_file():
        readers += b' data-projects="present"'
    if (root / backup.SETTINGS).is_file():
        readers += b' data-backup="configured"'
    with Server("127.0.0.1", cfg["port"], LocalReader(root), handler=LocalHandler) as server:
        mode = b"vector" if (root / "vector.active").is_file() else b"lexical"
        tag = b'<html lang="en" data-standalone="' + mode + b'"' + readers + b'>'
        server.document = server.document.replace(b'<html lang="en">', tag, 1)
        print(f"Memini on http://127.0.0.1:{cfg['port']}/  (Ctrl-C to stop)", file=sys.stderr, flush=True)
        server.serve_forever()
