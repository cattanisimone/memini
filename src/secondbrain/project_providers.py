"""Explicit per-instance routing for Dreamer. The model never chooses an account."""
import hashlib
import json
import os
import re
from contextlib import ExitStack, closing
from pathlib import Path

from .agent_capture import check_private
from .gitstore import Conflict, GitError
from .project_commands import GitHubCLI, LocalGit
from .project_mcp import GitHubMCP
from .project_reader import (
    PAGE_SIZE, ProjectReader, ProjectUnavailable, RequestBudget, check_request, exclusions, integer,
)

ACCOUNT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}")
COMMON = {"type", "owner", "repos"}


def _provider(spec, excluded):
    kind, owner, names = spec["type"], spec["owner"], spec["repos"]
    options = {k: v for k, v in spec.items() if k not in COMMON}
    if not ACCOUNT.fullmatch(owner) or not isinstance(names, list) or not names or not all(
            isinstance(name, str) and name and "/" not in name for name in names):
        raise ValueError("invalid project scope")
    if kind == "local-git" and set(options) == {"root"}:
        return LocalGit(owner, excluded, options["root"], names)
    if kind == "github-cli" and set(options) == {"login"} and ACCOUNT.fullmatch(options["login"]):
        return GitHubCLI(owner, excluded, options["login"])
    if kind == "github-mcp":
        return GitHubMCP(owner, excluded, options)
    if kind == "github-app":
        if not options:
            reader = ProjectReader.from_app_env()
            if reader is not None:
                if reader.owner == owner.casefold():
                    return reader
                reader.close()
        elif set(options) == {"app_id", "installation_id", "key_file"}:
            key = Path(options["key_file"]).expanduser()
            app = options["app_id"]
            if (key.is_absolute() and re.fullmatch(r"[1-9][0-9]*", app)
                    and app != os.getenv("BRAIN_GITHUB_APP_ID")
                    and options["installation_id"] != os.getenv("BRAIN_GITHUB_INSTALLATION_ID")):
                check_private(key.lstat())
                return ProjectReader(app, options["installation_id"], key, excluded, owner=owner)
    raise ValueError("invalid project provider or credentials")


class ProjectRouter:
    def __init__(self, path, config, fingerprint, stack):
        if not isinstance(config, dict) or set(config) - {"providers", "exclude", "store_ids"}:
            raise ValueError("invalid project configuration")
        specs = config["providers"]
        blocked, ids = config.get("exclude", []), config.get("store_ids", [])
        if (not isinstance(specs, list) or not 1 <= len(specs) <= 16
                or not isinstance(blocked, list) or not all(isinstance(s, str) and s for s in blocked)
                or not isinstance(ids, list) or not all(type(v) is int and v > 0 for v in ids)):
            raise ValueError("invalid project policy")
        self.stack = stack
        self.path = path
        self.fingerprint = fingerprint
        self.stats = {"project_lookups": 0, "project_fetched": 0, "project_unavailable": 0}
        self.routes = {}
        self.readers = []
        self.catalog = []
        budget = RequestBudget()
        for spec in specs:
            reader = _provider(spec, exclusions() + blocked)
            self.stack.callback(reader.close)
            reader.budget = budget
            reader.store_ids = reader.store_ids.union(ids)
            reader.excluded.update(s.casefold().split("/")[-1] for s in blocked)
            self.readers.append(reader)
            for name in spec["repos"]:
                repo = reader._name(spec["owner"] + "/" + name)
                if repo in self.routes:
                    raise ValueError("ambiguous project route")
                self.routes[repo] = reader
                self.catalog.append({"repo": repo, "provider": spec["type"]})

    def lookup(self, request):
        tool = check_request(request)
        self.stats["project_lookups"] += 1
        if tool == "project_list":
            page = integer(request.get("page", 1), 1, 100000)
            end = page * PAGE_SIZE
            return {"repositories": self.catalog[end - PAGE_SIZE:end], "page": page,
                    "next_page": page + 1 if end < len(self.catalog) else None}
        repo = request.get("repo")
        if not isinstance(repo, str) or repo.casefold() not in self.routes:
            self.stats["project_unavailable"] += 1
            raise ProjectUnavailable("no authorized project route")
        # A denial, timeout, invalid object or missing clone never changes the route.
        try:
            result = self.routes[repo.casefold()].lookup(request)
        except (GitError, ValueError, LookupError, TypeError, AttributeError, OSError, OverflowError):
            self.stats["project_unavailable"] += 1
            raise ProjectUnavailable("project read unavailable") from None
        self.stats["project_fetched"] += int(tool == "project_fetch")
        return result

    def verify(self):
        for reader in self.readers:
            reader.verify()
        if hashlib.sha256(_private_bytes(self.path)).hexdigest() != self.fingerprint:
            raise Conflict("project configuration changed before publication")

    def close(self):
        self.stack.close()


def _private_bytes(path):
    if not path.is_absolute():
        raise ValueError("project settings require an absolute path")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        check_private(os.fstat(stream.fileno()))
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("oversized settings")
    return raw


def configured_reader(path):
    try:
        raw = _private_bytes(path)
        with ExitStack() as stack:
            reader = ProjectRouter(path, json.loads(raw), hashlib.sha256(raw).hexdigest(), stack)
            reader.stack = stack.pop_all()
            return reader
    except (OSError, ValueError, LookupError, TypeError, RecursionError, AttributeError):
        raise ValueError("check private project file, routes and provider settings") from None


def check_project(repo, path):
    reader = ProjectReader.from_env()
    if reader is None:
        raise GitError("No project reader configured.")
    with closing(reader):
        tree = reader.lookup({"tool": "project_tree", "repo": repo})
        file = reader.lookup({"tool": "project_fetch", "repo": repo, "sha": tree["sha"], "path": path,
                              "start_line": 1, "end_line": 1})
        reader.verify()
        return {"verified": True, "sha": tree["sha"], "blob_sha": file["blob_sha"]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check one project using the scheduled worker environment")
    parser.add_argument("repo")
    parser.add_argument("--path", default="README.md")
    args = parser.parse_args()
    try:
        print(json.dumps(check_project(args.repo, args.path)))
    except (ValueError, RuntimeError, LookupError, AttributeError, OSError, TypeError):
        parser.exit(1, "Project check failed. Verify the route, permissions and pinned file.\n")
