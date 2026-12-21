"""Check the real local UI and source policy on a temporary loopback port."""
import json
import re
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx
import pytest

from secondbrain.local_store import LocalStore


def test_local_ui_and_citations(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    home = tmp_path / "example"
    cli = [sys.executable, "-I", "-m", "secondbrain.cli"]
    subprocess.run([*cli, "setup", "--local", "--root", home, "--port", str(port)], check=True)
    local = [*cli, "local", "--root", home]
    subprocess.run([*local, "remember", "Daybreak at the harbor."], check=True)
    subprocess.run([*local, "dream"], check=True)
    with subprocess.Popen([*local, "ui"]) as server, httpx.Client(
            base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
        try:
            for _ in range(120):
                assert server.poll() is None
                try:
                    if client.get("/healthz").is_success:
                        break
                except httpx.ConnectError:
                    time.sleep(.1)
            else:
                pytest.fail("No local UI")
            assert 'data-standalone="lexical"' in client.get("/").text
            assert 'data-imports="' not in client.get("/").text
            assert client.get("/api/graph").json()["nodes"]
            assert client.get("/api/status").json()["revisions"]["wiki"]
            assert client.get("/api/mac-inventory").status_code == 404
            assert client.post("/api/ideas").status_code == 405
            wiki = LocalStore(home, "wiki", write=True)
            sha = wiki.head()
            page, = [name for name in wiki.files(sha) if name.startswith("wiki/notes/")]
            source = f"/git/local/wiki/blob/{sha}/{page}"
            result = client.get(source)
            assert result.headers["content-type"].startswith("text/plain")
            path = re.search(r"/git/local/raw/blob/[\da-f]{40}/mcp/[\da-f/]+/capture.json", result.text)[0]
            assert "Daybreak" in client.get(path).text
            assert client.get(path, headers={"Host": "unknown.invalid"}).status_code == 403
            assert client.get(source, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
            assert client.get(source.replace(page, ".brain/dreamer-state.json")).status_code == 404
            mask = {"version": 1, "entries": [{"id": "test", "paths": [page]}]}
            wiki.commit(sha, {".brain/forget.json": json.dumps(mask).encode()}, "Withdraw")
            assert client.get(source).status_code == client.get(path).status_code == 404
        finally:
            server.terminate()
            server.wait(timeout=10)
