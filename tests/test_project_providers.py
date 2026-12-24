"""Exercise configured routes with real local commits, a fake gh executable and synthetic MCP peers."""
import json
import os
import subprocess
from contextlib import closing, nullcontext
from unittest.mock import patch

import httpx
import pytest

from secondbrain import cli, dreamer_model
from secondbrain.dreamer import run_once
from secondbrain.gitstore import Conflict, GitError, git_blob_id
from secondbrain.local_store import LocalStore
from secondbrain.project_mcp import TOOLS
from secondbrain.project_providers import check_project, configured_reader
from secondbrain.project_reader import ProjectReader, ProjectUnavailable
from test_dreamer import MemoryGit, capture, write

OWNER = "example-team"
REPO = OWNER + "/sample"
SHA, ROOT = "1" * 40, "2" * 40
TEXT = "Verified project\n"
BLOB = git_blob_id(TEXT.encode())
TREE = {"tool": "project_tree", "repo": REPO}
READ = {"tool": "project_fetch", "repo": REPO, "path": "README.md"}
HISTORY = {**READ, "tool": "project_history"}
CLI = {"type": "github-cli", "owner": OWNER, "repos": ["sample"], "login": "tester"}
MCP = {"type": "github-mcp", "owner": OWNER, "repos": ["sample"], "transport": "http",
       "url": "http://127.0.0.1:19876/mcp"}
META = {"id": 8, "default_branch": "main", "fork": False, "full_name": REPO, "owner": {"login": OWNER}}
ENTRY = {"mode": "100644", "type": "blob", "path": "README.md", "size": len(TEXT), "sha": BLOB}


def config(folder, *specs, **policy):
    path = folder / "projects.json"
    path.write_text(json.dumps({"providers": specs, **policy}))
    path.chmod(0o600)
    return path


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, "-c", "user.name=Tester",
                                    "-c", "user.email=demo" + "@localhost.invalid",
                                    "-c", "commit.gpgsign=false", *args]).decode().strip()


@pytest.fixture
def checkout(tmp_path):
    folder = tmp_path / "Sample"
    folder.mkdir()
    git(folder, "init", "-q", "--initial-branch=main")
    readme = folder / "README.md"
    readme.write_text("Old design\n")
    (folder / "other").symlink_to(readme)
    (folder / "config.token.txt").write_text("excluded")
    (folder / "docs").mkdir()
    (folder / "docs" / "plan.md").write_text("A plan\n")
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "first")
    readme.write_text(TEXT)
    git(folder, "commit", "-qam", "second")
    readme.write_text("Unpublished changes")
    (folder / "new.md").write_text("Untracked")
    return {"type": "local-git", "owner": OWNER, "repos": ["Sample"], "root": str(tmp_path)}


def test_mixed_catalog_bounded_reads_and_changed_head(tmp_path, checkout, monkeypatch):
    folder = tmp_path / "Sample"
    head = git(folder, "rev-parse", "HEAD")
    prev = git(folder, "rev-parse", "HEAD~")
    other = {**CLI, "repos": ["extra"]}
    path = config(tmp_path, checkout, other)
    monkeypatch.setenv("BRAIN_PROJECTS_FILE", str(path))
    with closing(ProjectReader.from_env()) as reader:
        assert reader.lookup({"tool": "project_list"})["repositories"] == [
            {"repo": REPO, "provider": "local-git"}, {"repo": OWNER + "/extra", "provider": "github-cli"}]
        monkeypatch.setenv("GIT_DIR", str(tmp_path))
        assert reader.lookup(TREE)["entries"] == [
            {"name": "README.md", "type": "file"}, {"name": "docs", "type": "directory"}]
        assert reader.lookup({**READ, "path": "docs/plan.md"})["text"] == "A plan"
        data = reader.lookup(READ)
        assert data["sha"] == head and data["text"] == TEXT.strip() and data["blob_sha"] == BLOB
        assert data["url"] == f"git-local://{REPO}/blob/{head}/README.md#L1-L1"
        for path in ("../README.md", ".git/config", "other", "config.token.txt", "new.md"):
            with pytest.raises(ProjectUnavailable):
                reader.lookup({**READ, "path": path})
        with pytest.raises(ProjectUnavailable):
            reader.lookup({**READ, "sha": prev})
        history = reader.lookup({**HISTORY, "sha": head})
        assert [row["sha"] for row in history["commits"]] == [head, prev]
        assert reader.lookup({**READ, "sha": prev})["text"] == "Old design"
        reader.verify()
        monkeypatch.delenv("GIT_DIR")
        git(folder, "commit", "-qam", "new version")
        with pytest.raises(Conflict):
            reader.verify()


def test_no_fallback_or_cross_instance_reads(tmp_path, checkout):
    for specs in ([checkout, CLI], [checkout, {**CLI, "repos": ["memini-wiki"]}],
                  [{**checkout, "repos": [".."]}], [{**checkout, "unexpected": True}], []):
        with pytest.raises(ValueError):
            configured_reader(config(tmp_path, *specs))
    with pytest.raises(ValueError):
        configured_reader(config(tmp_path, checkout, exclude=["SAMPLE"]))
    path = config(tmp_path, checkout, {**CLI, "repos": ["other"]})
    path.chmod(0o644)
    with pytest.raises(ValueError):
        configured_reader(path)
    path.chmod(0o600)
    (tmp_path / "Sample").rename(tmp_path / "renamed")
    (tmp_path / "Sample").symlink_to(tmp_path / "renamed", target_is_directory=True)
    with closing(configured_reader(path)) as reader, patch("secondbrain.project_commands._output") as command:
        for repo in (REPO, OWNER + "/unknown", "another/sample"):
            with pytest.raises(ProjectUnavailable):
                reader.lookup({**READ, "repo": repo})
        command.assert_not_called()
        def model(payload):
            replies = payload["project_access"]["results"]
            if not replies:
                return {"actions": [], "project_lookups": [READ]}
            assert replies[-1]["result"] == {"unavailable": True}
            return {"actions": []}
        run_once(MemoryGit(dict([capture("test", "one", "Review the sample project")]), "raw"),
                 MemoryGit(), projects=reader, model=model)
        command.assert_not_called()


def test_standalone_instance_check_and_real_publication(tmp_path, checkout, monkeypatch, capsys):
    root = tmp_path / "instance"
    assert cli.main(["setup", "--local", "--root", str(root)]) == 0
    args = ["local", "--root", str(root)]
    monkeypatch.setenv("BRAIN_PROJECTS_FILE", "/must/not/load")
    assert cli.main([*args, "check-project", REPO]) == 1
    config(root, checkout)
    capsys.readouterr()
    assert cli.main([*args, "check-project", REPO]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {"verified": True, "sha": git(tmp_path / "Sample", "rev-parse", "HEAD"), "blob_sha": BLOB}
    assert cli.main([*args, "remember", "Verify the sample project."]) == 0

    def model(payload, **_):
        replies = payload["project_access"]["results"]
        if not replies:
            return {"actions": [], "project_lookups": [READ]}
        source = replies[0]["result"]["source"]
        assert source["blob_sha"] == BLOB
        return {"actions": [write(source["id"])]}

    monkeypatch.setattr(dreamer_model, "call_subscription", model)
    capsys.readouterr()
    assert cli.main([*args, "dream", "--provider", "claude"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["project_lookups"] == summary["project_fetched"] == 1
    assert summary["project_unavailable"] == 0
    wiki = LocalStore(root, "wiki")
    page = wiki.read("wiki/concepts/backup.md", wiki.head()).decode()
    assert f"git-local://{REPO}/blob/" in page
    assert TEXT.strip() not in page and str(tmp_path) not in page
    assert os.environ["BRAIN_PROJECTS_FILE"] == "/must/not/load"
    (root / "projects.json").write_text("broken")
    assert cli.main([*args, "remember", "Second note"]) == 0
    assert cli.main([*args, "dream"]) == 0


def test_github_cli_only_fixed_get_and_expected_account(tmp_path, monkeypatch):
    prefix = "/repos/" + REPO
    cases = {"/user": {"login": "tester"}, prefix: META,
             prefix + "/git/ref/heads/main": {"ref": "refs/heads/main", "object": {"type": "commit", "sha": SHA}},
             prefix + "/git/commits/" + SHA: {"sha": SHA, "tree": {"sha": ROOT}},
             prefix + "/git/trees/" + ROOT: {"sha": ROOT, "tree": [ENTRY], "truncated": False},
             prefix + "/git/blobs/" + BLOB: {"sha": BLOB, "encoding": "base64", "size": len(TEXT),
                                             "content": "VmVyaWZpZWQgcHJvamVjdAo="}}
    exe = tmp_path / "gh"
    exe.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                   "assert sys.argv[1:-1] == ['api','--hostname','github.com','--method','GET']\n"
                   "assert not {'GITHUB_TOKEN', 'GH_TOKEN', 'GH_HOST', 'BRAIN_SECRET'} & os.environ.keys()\n"
                   f"print(json.dumps({cases!r}[sys.argv[-1]]))\n")
    exe.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    for key in ("GH_HOST", "GITHUB_TOKEN", "GH_TOKEN", "BRAIN_SECRET"):
        monkeypatch.setenv(key, "ignored")
    path = config(tmp_path, CLI)
    monkeypatch.setenv("BRAIN_PROJECTS_FILE", str(path))
    assert check_project(REPO, "README.md")["blob_sha"] == BLOB
    config(tmp_path, {**CLI, "login": "other"})
    with pytest.raises(GitError):
        check_project(REPO, "README.md")
    config(tmp_path, CLI, store_ids=[META["id"]])
    with pytest.raises(GitError):
        check_project(REPO, "README.md")


def mcp_reply(name, args, data=TEXT):
    if name == "search_repositories":
        assert args == {"query": f"repo:{REPO} fork:true", "perPage": 1}
        return {"structuredContent": {"items": [META]}}
    assert (args["owner"], args["repo"]) == (OWNER, "sample")
    if name == "list_commits":
        row = {"sha": SHA, "html_url": f"https://github.com/{REPO}/commit/{SHA}",
               "commit": {"committer": {"date": "2025-01-02T03:04:05Z"}}}
        return {"content": [{"type": "text", "text": json.dumps([row])}]}
    if name == "get_repository_tree":
        assert args["tree_sha"] == SHA
        return {"structuredContent": {**args, "sha": ROOT, "truncated": False,
                                      "recursive": False, "tree": [ENTRY]}}
    assert name == "get_file_contents" and args["path"] == "README.md" and args["sha"] == SHA
    return {"content": [{"type": "text", "text": "Status only"},
                        {"type": "resource", "resource": {"text": data}}]}


@pytest.mark.parametrize("failure", ["", "permissions", "content", "denied"])
def test_direct_mcp_discovery_and_verified_history(tmp_path, failure):
    called = []

    def endpoint(request):
        frame = json.loads(request.content)
        if frame["method"] == "initialize":
            result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}}
        elif frame["method"] == "notifications/initialized":
            return httpx.Response(202)
        elif frame["method"] == "tools/list":
            result = {"tools": [{"name": t, "annotations": {"readOnlyHint": failure != "permissions"},
                                 "inputSchema": {"type": "object", "properties": dict.fromkeys(fields, {})}}
                                for t, fields in TOOLS.items()]}
        else:
            assert frame["method"] == "tools/call"
            name = frame["params"]["name"]
            called.append(name)
            result = mcp_reply(name, frame["params"]["arguments"], "X" * len(TEXT) if failure == "content" else TEXT)
            if failure == "denied":
                result = {"isError": True, "content": [{"type": "text", "text": "private diagnostic"}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": frame["id"], "result": result})

    client = httpx.Client(transport=httpx.MockTransport(endpoint))
    with closing(configured_reader(config(tmp_path, MCP))) as reader, patch(
            "secondbrain.project_mcp.httpx.Client", return_value=client):
        if failure:
            with pytest.raises(ProjectUnavailable, match="project read unavailable"):
                reader.lookup(READ)
            if failure == "permissions":
                assert not called
        else:
            assert reader.lookup(READ)["text"] == TEXT.strip()
            hist = reader.lookup({**HISTORY, "sha": SHA})
            assert hist["commits"][0]["blob_sha"] == BLOB
            reader.verify()
            assert set(called) == set(TOOLS)
    assert client.is_closed


def test_native_mcp_uses_checked_claude_account_and_tools(tmp_path, monkeypatch):
    spec = {**MCP, "transport": "claude", "server": "github", "source": "user"}
    del spec["url"]
    path = config(tmp_path, spec)
    monkeypatch.setenv("BRAIN_PROJECTS_FILE", str(path))
    monkeypatch.setenv("BRAIN_DREAM_PROVIDER", "codex")
    with pytest.raises(ValueError):
        configured_reader(path)
    monkeypatch.setenv("BRAIN_DREAM_PROVIDER", "claude")
    monkeypatch.setenv("BRAIN_DREAM_MODEL", "sonnet")
    server = {"name": "github", "source": "user", "status": "connected",
              "tools": [{"name": name, "annotations": {"readOnly": True}} for name in TOOLS]}

    class Channel:
        def request(self, method, deadline, **args):
            if method == "mcp_status":
                return {"mcpServers": [server]}
            assert method == "mcp_call" and args["check_permissions"]
            assert args["tool"].startswith("mcp__github__")
            return mcp_reply(args["tool"].removeprefix("mcp__github__"), args["arguments"])

    with patch("secondbrain.dreamer_native._control", return_value=nullcontext(Channel())):
        assert check_project(REPO, "README.md")["verified"]
        server["source"] = "project"
        with pytest.raises(ProjectUnavailable):
            check_project(REPO, "README.md")


def test_configuration_revocation_and_cross_route_withdrawal(tmp_path, checkout):
    from secondbrain.dreamer_projects import withdrawn_url
    with closing(configured_reader(config(tmp_path, checkout))) as reader:
        data = reader.lookup(READ)
        assert withdrawn_url(data["url"], [data["url"].replace("git-local://", "https://github.com/")])
        assert not withdrawn_url(data["url"], [data["url"].replace("README.md", "other.md")])
        config(tmp_path, CLI)
        with pytest.raises(Conflict):
            reader.verify()


def test_explicit_app_scope_and_isolated_credentials(tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text("fixture")
    key.chmod(0o600)
    app = {"type": "github-app", "owner": OWNER, "repos": ["sample"],
           "app_id": "44", "installation_id": "45", "key_file": str(key)}
    with patch("secondbrain.project_reader.httpx.Client"), closing(configured_reader(config(tmp_path, app))) as router:
        reader = router.routes[REPO]
        assert isinstance(reader, ProjectReader) and reader.owner == OWNER
        with pytest.raises(ProjectUnavailable):
            router.lookup({**READ, "repo": OWNER + "/another"})
        assert reader.budget.used == 0
    monkeypatch.setenv("BRAIN_GITHUB_APP_ID", "44")
    with pytest.raises(ValueError):
        configured_reader(config(tmp_path, app))
