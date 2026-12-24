"""GitHub MCP Server adapter. Only fixed read tools can supply Git objects."""
import base64
import os
import re
import time
from contextlib import ExitStack

import httpx

from . import dreamer_native as native
from .dreamer_mcp import FAILURES, ReadSession, decode_result
from .dreamer_subscriptions import claude_only
from .gitstore import GitError
from .project_reader import ProjectSession, committer_date, remote_oid

TOOLS = {
    "search_repositories": {"query", "perPage"},
    "list_commits": {"owner", "repo", "sha", "path", "perPage"},
    "get_repository_tree": {"owner", "repo", "tree_sha"},
    "get_file_contents": {"owner", "repo", "path", "sha"},
}


class GitHubMCP(ProjectSession):
    def __init__(self, owner, excluded, spec):
        super().__init__(owner, excluded)
        self.stack = ExitStack()
        self.session = None
        self.spec = spec
        if spec.get("transport") == "claude":
            if (set(spec) - {"transport", "server", "source"} or not claude_only()
                    or spec.get("source") not in ("claudeai", "user")
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._-]{0,80}", spec["server"])
                    or "__" in spec["server"]):
                raise ValueError("invalid native project server or Claude route")
        elif (spec.get("transport") != "http" or set(spec) - {"transport", "url", "token_env"}
              or not isinstance(spec.get("url"), str)
              or ("token_env" in spec and not re.fullmatch(r"[A-Z_][A-Z_0-9]{0,127}", spec["token_env"]))):
            raise ValueError("invalid HTTP project server")

    def close(self):
        self.stack.close()

    def _http(self):
        token = os.environ[self.spec["token_env"]] if "token_env" in self.spec else None
        client = self.stack.enter_context(httpx.Client(timeout=5, follow_redirects=False, trust_env=False))
        session = ReadSession(client, self.spec["url"], token)
        if not token and session.url.scheme != "http":
            raise ValueError("remote project server requires a token")
        tools = session.tools()
        for name, fields in TOOLS.items():
            hints = tools[name].get("annotations") or {}
            schema = tools[name]["inputSchema"]
            if (hints.get("readOnlyHint") is not True or hints.get("destructiveHint")
                    or schema.get("type") != "object" or not fields <= schema["properties"].keys()
                    or set(schema.get("required", [])) - fields):
                raise ValueError("incompatible project tool")
        return session

    def _call(self, name, **args):
        self._charge()
        if name not in TOOLS or set(args) - TOOLS[name]:
            raise GitError("invalid project operation")
        try:
            token = ""
            if self.spec["transport"] == "claude":
                server = self.spec["server"]
                prefix = "mcp__" + native._slug(server) + "__"
                if self.session is None:
                    allowed = [prefix + key for key in TOOLS]
                    self.session = self.stack.enter_context(native._control(allowed, server, None))
                native._verify(self.session, server, None, *TOOLS, source=self.spec["source"])
                reply = self.session.request("mcp_call", time.monotonic() + 20,
                                             tool=prefix + name, arguments=args, check_permissions=True)
            else:
                if self.session is None:
                    self.session = self._http()
                reply = self.session.call_tool(name, args)
                token = self.session.headers.get("Authorization", "").removeprefix("Bearer ")
            if reply.get("isError", False) is not False or "error" in reply:
                raise ValueError("MCP read failed")
            if name == "get_file_contents":
                # Older servers supply a resource beside an informational text block.
                content = reply.get("structuredContent") or reply
                if "error" in content or content.get("isError"):
                    raise ValueError("MCP file unavailable")
                blocks = content["content"]
                resource, = [b["resource"] for b in blocks if b.get("type") == "resource"]
                if ("text" in resource) == ("blob" in resource):
                    raise ValueError("ambiguous file response")
                raw = (resource["text"].encode() if "text" in resource else
                       base64.b64decode(resource["blob"], validate=True))
                if token and token.encode() in raw:
                    raise ValueError("ineligible file")
                return raw
            data = decode_result(reply, {}, None, token)
            # Some SDKs wrap a top-level result array.
            if name == "list_commits" and isinstance(data, dict):
                data = data["result"]
            if isinstance(data, list if name == "list_commits" else dict):
                return data
        except FAILURES:
            pass
        raise GitError("GitHub MCP project read failed or incompatible response")

    def _commits(self, repo, limit, **params):
        rows = self._call("list_commits", owner=self.owner, repo=repo.split("/")[1],
                          perPage=limit, **params)
        if len(rows) > limit:
            raise GitError("invalid MCP history length")
        for row in rows:
            sha = remote_oid(row.get("sha"))
            if row.get("html_url", "").casefold() != f"https://github.com/{repo}/commit/{sha}":
                raise GitError("MCP commit identity mismatch")
        return rows

    def _head(self, repo):
        response = self._call("search_repositories", query=f"repo:{repo} fork:true", perPage=1)
        if response.get("incomplete_results") or len(response["items"]) != 1:
            raise GitError("MCP repository not uniquely identified")
        meta = response["items"][0]
        if meta.get("fork") is not False or not meta.get("default_branch"):
            raise GitError("MCP requires a non-fork with a default branch")
        # Minimal search rows carry full_name, but may omit the nested owner.
        owner = meta["full_name"].partition("/")[0]
        self._allowed_meta({"owner": {"login": owner}, **meta}, repo)
        row, = self._commits(repo, 1)
        return meta["id"], meta["full_name"], meta["default_branch"], row["sha"]

    def _load_tree(self, repo, key):
        data = self._call("get_repository_tree", owner=self.owner, repo=repo.split("/")[1], tree_sha=key)
        if (data.get("tree_sha") != key or data.get("truncated") is not False
                or (data["owner"] + "/" + data["repo"]).casefold() != repo
                or data.get("recursive") is not False or not isinstance(data["tree"], list)):
            raise GitError("MCP tree mismatch")
        sha = remote_oid(data.get("sha"))
        self.trees[repo, sha] = {row["path"]: row for row in data["tree"]}
        return sha

    def _root(self, repo, revision):
        return self._load_tree(repo, revision)

    def _tree(self, repo, tree):
        if (repo, tree) not in self.trees and self._load_tree(repo, tree) != tree:
            raise GitError("MCP directory mismatch")
        return self.trees[repo, tree]

    def _blob(self, repo, blob_sha, size, revision, path):
        return self._call("get_file_contents", owner=self.owner, repo=repo.split("/")[1],
                          sha=revision, path=path)

    def _versions(self, repo, head, path):
        for row in self._commits(repo, 5, sha=head, path=path):
            yield row["sha"], self._root(repo, row["sha"]), committer_date(row["commit"])
