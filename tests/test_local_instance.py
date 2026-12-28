"""Fresh, disposable installations. Never load the developer's credentials."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest


def cli(*args, expected=0, stdin=None, env=None):
    command = [sys.executable, "-I", "-m", "secondbrain.cli", *map(str, args)]
    result = subprocess.run(command, input=stdin or "", capture_output=True, text=True, timeout=60, env=env)
    assert result.returncode == expected, (command, result.stderr, result.stdout)
    return result.stdout


def setup(folder, mode="local", *args):
    return json.loads(cli("setup", "--" + mode, "--root", folder, "--json", *args))


def test_install_private_git_and_repeat_without_overwriting(tmp_path):
    target = tmp_path / "Field notes"
    result = setup(target)
    assert result["mode"] == "local" and result["created"]
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    for name in ("raw", "wiki"):
        repo = target / (name + ".git")
        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()
        assert git("remote") == ""
        assert git("rev-parse", "--is-bare-repository") == "true"
        assert git("branch", "--show-current") == "main"
        assert git("rev-list", "--count", "HEAD") == "1"
    assert stat.S_IMODE((target / "instance.toml").stat().st_mode) == 0o600
    custom = '[agents.dreamer]\npage_limit=4\n'
    (target / "instance.toml").write_text(custom)
    assert not setup(target)["created"]
    assert (target / "instance.toml").read_text() == custom
    cli("setup", "--hybrid", "--root", target, expected=1)
    cli("setup", "--local", "--root", target, "--port", 12321, expected=1)
    assert not (target / "jobs.json").exists()


def test_refuse_unrelated_directories_and_store_links(tmp_path):
    target = tmp_path / "existing"
    target.mkdir()
    (target / "notes").write_text("untouched")
    cli("setup", "--local", "--root", target, expected=1)
    assert list(target.iterdir()) == [target / "notes"]
    link = tmp_path / "link"
    link.symlink_to(target)
    cli("setup", "--local", "--root", link, expected=1)
    home = tmp_path / "new"
    setup(home)
    (home / "raw.git").rename(home / "copy")
    (home / "raw.git").symlink_to(home / "copy")
    cli("setup", "--local", "--root", home, expected=1)


def local(root, *args, **kw):
    return json.loads(cli("local", "--json", "--root", root, *args, **kw))


def test_isolated_round_trip(tmp_path):
    root = tmp_path / "aurora"
    setup(root, "local", "--port", "18787")
    env = {**os.environ, "BRAIN_SOURCE_URL_BASE": "https://example.invalid",
           "BRAIN_DREAM_PROVIDER": "bad", "BRAIN_DATABASE_URL": "bad", "BRAIN_STATE_DIR": str(tmp_path / "other")}
    text = "Il faro di Aurora apre all'alba."
    first = local(root, "remember", text, "--key", "aurora", env=env)
    assert first["created"]
    assert local(root, "remember", text, "--key", "aurora") == {**first, "created": False}
    cli("local", "--root", root, "remember", "changed", "--key", "aurora", expected=1)
    assert local(root, "search", "Aurora")["results"] == []
    dream = local(root, "dream", env=env)
    assert dream["episodes_examined"] == 1
    assert not (tmp_path / "other").exists()
    result = local(root, "search", "faro Aurora")
    assert result["mode"] == "lexical" and not result.get("fallback_reason")
    hit, = result["results"]
    assert "faro di Aurora" in hit["title"]
    assert hit["url"].startswith("http://127.0.0.1:18787/git/local/wiki/blob/")
    page = local(root, "fetch", hit["id"])
    assert "faro" in page["text"] and ("/git/local/raw/blob/" + first["sha"]) in page["text"]
    assert local(root, "dream")["episodes_examined"] == 0
    assert local(root, "status")["wiki_sha"] == dream["wiki_sha"]
    assert "Aurora" not in cli("local", "--root", root, "status")
    cli("local", "--root", root, "dream", "--provider", "other", expected=2)


def test_related_notes_across_multiple_passes(tmp_path):
    root = tmp_path / "log"
    setup(root)
    for i in range(3):
        local(root, "remember", f"Boë à partir de la station 第{i}.", "--key", str(i))
    dream = local(root, "dream")
    assert dream["passes"] >= 2 and dream["episodes_examined"] == 3
    assert dream["wiki_sha"] == local(root, "status")["wiki_sha"]
    local(root, "remember", "Dernier départ de la station.", "--key", "last")
    assert local(root, "dream")["episodes_examined"] == 1
    assert len(local(root, "search", "station")["results"]) == 4
    assert local(root, "dream")["episodes_examined"] == 0


def test_identical_headings_remain_distinct(tmp_path):
    root = tmp_path / "readings"
    setup(root)
    for i, ending in enumerate((".", "!", " from the northernmost station " * 3 + "on Monday",
                                " from the northernmost station " * 3 + "on Tuesday")):
        local(root, "remember", "The buoy samples at dawn" + ending, "--key", str(i))
    assert local(root, "dream")["episodes_examined"] == 4
    hits = local(root, "search", "buoy")["results"]
    assert len({hit["id"] for hit in hits}) == len({hit["title"] for hit in hits}) == 4
    assert local(root, "dream")["episodes_examined"] == 0


def test_pasted_markdown_does_not_create_wiki_links_or_citations(tmp_path):
    from secondbrain.local_store import LocalStore
    root = tmp_path / "paste"
    setup(root)
    note = "A [manual](manual.md) [^other] <!-- dreamer:begin -->"
    local(root, "remember", note, "--key", "quoted")
    local(root, "remember", "*\u2028" * 5500 + "~~~\n" + note, "--key", "literal")
    assert local(root, "dream")["episodes_examined"] == 2
    wiki = LocalStore(root, "wiki")
    head = wiki.head()
    pages = [wiki.read(path, head) for path in wiki.files(head) if path.startswith("wiki/notes/")]
    assert len(pages) == 2
    for page in pages:
        assert b"manual.md" in page and b"[^other]" not in page
        assert page.count(b"<!-- dreamer:begin -->") == 1


def test_full_size_escaped_note_can_be_published(tmp_path):
    from secondbrain.local_store import LocalStore
    root = tmp_path / "quotes"
    setup(root)
    local(root, "remember", "*" * 11980 + "lastword", "--key", "full")
    assert local(root, "dream")["episodes_examined"] == 1
    assert local(root, "dream")["episodes_examined"] == 0
    assert "lastword" in local(root, "search", "lastword")["results"][0]["title"]
    wiki = LocalStore(root, "wiki")
    head = wiki.head()
    path, = [name for name in wiki.files(head) if name.startswith("wiki/notes/")]
    assert b"*" * 11980 + b"lastword" in wiki.read(path, head)


def request(i, method, params):
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}


def stdio(root, messages, *args):
    lines = "\n".join(json.dumps(m) for m in messages) + "\n"
    return [json.loads(line) for line in cli("local", "--root", root, "mcp", *args,
                                             stdin=lines).splitlines()]


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for stdio")
def test_stdio_only_grants_capture_on_request(tmp_path):
    root = tmp_path / "notes"
    setup(root)
    init = request(1, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                    "clientInfo": {"name": "demo", "version": "1"}})
    listing = request(2, "tools/list", {})
    save = request(3, "tools/call", {"name": "capture", "arguments": {
        "kind": "note", "key": "bravo", "payload": {"text": "Blue buoy"}}})
    before = local(root, "status")
    hello, tools, denied = stdio(root, [init, listing, save])
    assert hello["result"]["protocolVersion"] == "2025-11-25"
    assert {t["name"] for t in tools["result"]["tools"]} == {"search", "fetch", "explain", "changes"}
    assert "error" in denied or denied["result"]["isError"]
    assert local(root, "status") == before
    _, tools, saved = stdio(root, [init, listing, save], "--allow-capture")
    descriptor, = [t for t in tools["result"]["tools"] if t["name"] == "capture"]
    schema = descriptor["inputSchema"]["properties"]
    assert schema["kind"]["const"] == "note" and schema["payload"]["required"] == ["text"]
    for tool in tools["result"]["tools"]:
        assert tool["annotations"] == {
            "readOnlyHint": tool["name"] != "capture", "destructiveHint": False,
            "idempotentHint": True, "openWorldHint": False,
        }
        assert "securitySchemes" not in tool
        assert "securitySchemes" not in tool.get("_meta", {})
    assert json.loads(saved["result"]["content"][0]["text"])["created"]
    assert not local(root, "remember", "Blue buoy", "--key", "bravo")["created"]
    local(root, "dream")
    lookup = request(4, "tools/call", {"name": "search", "arguments": {"query": "buoy"}})
    _, response = stdio(root, [init, lookup])
    hit, = json.loads(response["result"]["content"][0]["text"])["results"]
    assert "Blue buoy" in hit["excerpt"]


def test_no_implicit_provider_or_global_environment_change(tmp_path, monkeypatch):
    from secondbrain import cli
    root = tmp_path / "aurora"
    setup(root)
    monkeypatch.setenv("BRAIN_DREAM_PROVIDER", "unrelated")
    assert cli.main(["local", "--root", str(root), "status"]) == 0
    assert os.getenv("BRAIN_DREAM_PROVIDER") == "unrelated"
    with pytest.raises(SystemExit):
        cli.main(["local", "--root", str(root), "dream", "--provider", "unknown"])


def test_local_search_respects_forget(tmp_path):
    from secondbrain.local_store import LocalStore
    root = tmp_path / "archive"
    setup(root)
    local(root, "remember", "Northwind field notes")
    local(root, "dream")
    page, = local(root, "search", "Northwind")["results"]
    wiki = LocalStore(root, "wiki", write=True)
    mask = {"version": 1, "entries": [{"id": "redaction", "paths": [page["path"]], "page_ids": [], "evidence_ids": []}]}
    wiki.commit(wiki.head(), {".brain/forget.json": json.dumps(mask).encode()}, "Withdraw")
    assert local(root, "search", "Northwind")["results"] == []
    cli("local", "--root", root, "fetch", page["id"], expected=1)


def test_hybrid_stages_only_templates_and_preserves_settings(tmp_path):
    home = tmp_path / "hosted"
    data = setup(home, "hybrid")
    assert data["mode"] == "hybrid" and data["stage"] == "configuration"
    assert not (home / "raw.git").exists()
    project = home / "supabase"
    assert (project / "config.toml").exists()
    entry = (project / "functions/memini-mcp/index.ts").read_text()
    assert '../_shared/memini/mod.ts' in entry
    assert (project / "functions/_shared/memini/mod.ts").is_file()
    assert not (project / "functions/_shared/memini/standalone.mjs").exists()
    jobs = home / "jobs.json"
    assert json.loads(jobs.read_text())["BRAIN_RAW_REPO"].endswith("/memini-raw")
    assert stat.S_IMODE(jobs.stat().st_mode) == 0o600
    assert (home / "schema.sql").read_bytes() == (Path(__file__).parents[1] / "src/secondbrain/sql/schema.sql").read_bytes()
    jobs.write_text('{"custom": true}')
    assert not setup(home, "hybrid")["created"]
    assert json.loads(jobs.read_text()) == {"custom": True}
    cli("setup", "--local", "--root", home, expected=1)


def test_local_store_pins_compare_and_swap_and_private_only(tmp_path, monkeypatch):
    from secondbrain.local_store import LocalStore
    from secondbrain.gitstore import GitError, Conflict
    home = tmp_path / "lab"
    setup(home)
    monkeypatch.setenv("GIT_DIR", str(home / "wiki.git"))
    store = LocalStore(home, "raw", write=True)
    before = store.head()
    path = "inbox/a note.md"
    after = store.commit(before, {path: b"one"}, "Observe")
    assert store.commit(after, {path: b"one"}, "Repeat") == after
    with pytest.raises(Conflict):
        store.commit(before, {path: b"two"}, "Overwrite")
    with pytest.raises(GitError):
        LocalStore(home, "raw").commit(after, {path: None}, "Delete")
    with pytest.raises(ValueError):
        store.commit(after, {"../escape": b"data"}, "Unsafe")
    last = store.commit(after, {path: None}, "Remove")
    assert store.read(path, after) == b"one" and path not in store.files(last)
    entry, = store.history(path, sha=after)
    assert entry["sha"] == after and entry["message"] == "Observe" and "+one" in entry["patch"]
    assert entry["author"] == entry["committer"] == "Memini" and not entry["verified"]
    assert store.history(path, limit=1)[0]["sha"] == last
    with pytest.raises(ValueError):
        store.history(path, limit=101)
    with pytest.raises(ValueError):
        store.history("../unsafe")
    subprocess.run(["git", "--git-dir", home / "raw.git", "remote", "add",
                    "unexpected", "https://example.invalid/repo"], check=True)
    with pytest.raises(GitError):
        store.commit(last, {path: b"three"}, "Unsafe")
    cli("setup", "--local", "--root", home, expected=1)
