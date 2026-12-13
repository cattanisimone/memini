"""GitHub App access to a private, versioned Git repository."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt


class GitError(RuntimeError):
    """The operation did not complete as requested."""


class Conflict(GitError):
    """The destination branch moved after its base revision was observed."""


_OID = re.compile(r"[0-9a-f]{40}\Z")
_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+\Z")
_WRITE = """
mutation CommitFiles($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}
"""


def valid_path(path: str) -> str:
    if (not isinstance(path, str) or not path or "\\" in path
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
            or any(part in {"", ".", "..", ".git"} for part in path.split("/"))):
        raise ValueError(f"Invalid Git path: {path!r}")
    return path


def oid(value: str) -> str:
    if not isinstance(value, str) or not _OID.fullmatch(value):
        raise ValueError("An immutable, 40-character Git SHA is required")
    return value


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


class GitStore:
    """All reads take an immutable commit SHA. Writes compare against an exact branch head."""

    def __init__(self, repo: str, branch: str, app_id: str, installation_id: str,
                 private_key_file: str, *, client: httpx.Client | None = None, read_only: bool = False,
                 wait_for_rate_limit: bool = False):
        if not _REPO.fullmatch(repo) or repo.split("/")[1] in {".", ".."}:
            raise ValueError("Expected owner/repository")
        if not branch or branch.startswith("-") or ".." in branch or any(
                char.isspace() or char in "~^:?*[\\" for char in branch):
            raise ValueError("Invalid branch name")
        if not app_id or not installation_id.isdecimal():
            raise ValueError("Set the GitHub App ID and numeric installation ID")
        self.repo = repo
        self.branch = branch
        self._read_only = read_only
        self._wait_for_rate_limit = wait_for_rate_limit
        self._app_id = app_id
        self._installation = installation_id
        self._key = Path(private_key_file)
        self._client = client if client is not None else httpx.Client(
            base_url="https://api.github.com", follow_redirects=False, timeout=30)
        self._token: str | None = None
        self._expires = 0.0
        self._private = False
        self._sizes: dict[str, dict[str, int]] = {}
        self._trees: dict[str, dict[str, str]] = {}
        self._links: dict[str, set[str]] = {}

    @classmethod
    def from_env(cls, kind: str, *, read_only: bool = False,
                 wait_for_rate_limit: bool = False) -> GitStore:
        if kind not in {"raw", "wiki", "source"}:
            raise ValueError("Expected raw, wiki or source")
        return cls(os.environ[f"BRAIN_{kind.upper()}_REPO"],
                   os.environ.get(f"BRAIN_{kind.upper()}_BRANCH",
                                  os.environ.get("BRAIN_GIT_BRANCH", "main")),
                   os.environ["BRAIN_GITHUB_APP_ID"],
                   os.environ["BRAIN_GITHUB_INSTALLATION_ID"],
                   os.environ["BRAIN_GITHUB_PRIVATE_KEY_FILE"], read_only=read_only,
                   wait_for_rate_limit=wait_for_rate_limit)

    def close(self) -> None:
        self._client.close()

    def _installation_token(self) -> str:
        now = int(time.time())
        if self._token and now + 60 < self._expires:
            return self._token
        assertion = jwt.encode({"iss": self._app_id, "iat": now - 60, "exp": now + 480},
                               self._key.read_bytes(), algorithm="RS256")
        scope = {"repositories": [self.repo.split("/")[1]]}
        if self._read_only:
            scope["permissions"] = {"contents": "read"}
        reply = self._send("POST", f"/app/installations/{self._installation}/access_tokens",
                           assertion, json=scope)
        if reply.status_code != 201:
            self._raise(reply)
        data = reply.json()
        self._token = data["token"]
        self._expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00")).timestamp()
        return self._token

    def _send(self, method: str, path: str, token: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._client.request(method, path, headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "secondbrain-gitstore",
            }, **kwargs)
        except httpx.RequestError as exc:
            # Never include headers, repository contents, request bodies or tokens in errors.
            raise GitError(f"GitHub transport failure: {type(exc).__name__}") from None

    @staticmethod
    def _raise(reply: httpx.Response) -> None:
        request_id = reply.headers.get("x-github-request-id", "unknown")
        retry_at = reply.headers.get("retry-after") or reply.headers.get("x-ratelimit-reset")
        delay = f"; retry hint {retry_at}" if retry_at else ""
        raise GitError(f"GitHub HTTP {reply.status_code} (request {request_id}{delay})")

    @staticmethod
    def _rate_wait(response: httpx.Response) -> float | None:
        if response.status_code not in (403, 429):
            return None
        retry = response.headers.get("retry-after")
        exhausted = response.headers.get("x-ratelimit-remaining") == "0"
        try:
            if retry:
                delay = int(retry) if retry.isdecimal() else parsedate_to_datetime(retry).timestamp() - time.time()
            elif exhausted:
                delay = int(response.headers["x-ratelimit-reset"]) - time.time()
            else:
                return None
        except (ValueError, KeyError, TypeError, OverflowError):
            return None
        # The installation's primary quota resets hourly. Allow clock skew but
        # do not hold the Mac job indefinitely on an implausible server timestamp.
        return max(1, delay + 1) if delay <= 3660 else None

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._send(method, path, self._installation_token(), **kwargs)
        if self._wait_for_rate_limit and method == "GET":
            delay = self._rate_wait(response)
            if delay is not None:
                time.sleep(delay)
                response = self._send(method, path, self._installation_token(), **kwargs)
        if response.status_code == 401:
            self._token = None
            response = self._send(method, path, self._installation_token(), **kwargs)
        if response.is_error or response.is_redirect:
            self._raise(response)
        return response.json()

    def _require_private(self, *, refresh: bool = False) -> None:
        if refresh or not self._private:
            metadata = self._request("GET", f"/repos/{self.repo}")
            self._private = metadata.get("private") is True
            if not self._private:
                raise GitError(f"Refusing a non-private repository: {self.repo}")

    def head(self) -> str:
        self._require_private()
        ref = self._request("GET", f"/repos/{self.repo}/git/ref/heads/{quote(self.branch, safe='/')}")
        return oid(ref["object"]["sha"])

    def is_ancestor(self, older: str, newer: str) -> bool:
        """Check the relationship of two immutable revisions, including force-pushes."""
        self._require_private()
        comparison = self._request("GET", f"/repos/{self.repo}/compare/{oid(older)}...{oid(newer)}",
                                   params={"per_page": 1})
        return comparison["status"] in {"ahead", "identical"}

    def files(self, sha: str) -> dict[str, str]:
        oid(sha)
        self._require_private()
        if sha not in self._trees:
            self._load_tree(sha)
        return self._trees[sha].copy()

    def sizes(self, sha: str) -> dict[str, int]:
        """Sizes from the pinned tree. Never fetch blob bodies for metrics."""
        self.files(sha)
        return self._sizes[sha].copy()

    def revision_at(self, sha: str, until: str) -> str | None:
        self._require_private()
        rows = self._request("GET", f"/repos/{self.repo}/commits",
                             params={"sha": oid(sha), "until": until, "per_page": 1})
        return oid(rows[0]["sha"]) if rows else None

    def _load_tree(self, sha: str) -> None:
        prefix = f"/repos/{self.repo}/git"
        tree_sha = oid(self._request("GET", f"{prefix}/commits/{sha}")["tree"]["sha"])
        result = self._request("GET", f"{prefix}/trees/{tree_sha}", params={"recursive": "1"})
        files: dict[str, str] = {}
        sizes: dict[str, int] = {}
        special: set[str] = set()

        def collect(entry: dict[str, Any], path: str) -> None:
            valid_path(path)
            if entry["type"] == "blob" and entry["mode"] in {"100644", "100755"}:
                files[path] = oid(entry["sha"])
                if type(entry.get("size")) is int and entry["size"] >= 0:
                    sizes[path] = entry["size"]
            elif entry["type"] != "tree":
                special.add(path)  # symlinks, submodules and unsupported modes

        if result.get("truncated"):
            pending = [("", tree_sha)]
            while pending:
                directory, subtree = pending.pop()
                listing = self._request("GET", f"{prefix}/trees/{subtree}")
                if listing.get("truncated"):
                    raise GitError("GitHub truncated a single-directory tree; refusing partial data")
                for entry in listing["tree"]:
                    path = directory + entry["path"]
                    if entry["type"] == "tree":
                        pending.append((valid_path(path) + "/", oid(entry["sha"])))
                    else:
                        collect(entry, path)
        else:
            for entry in result["tree"]:
                collect(entry, entry["path"])
        if len(self._trees) >= 3:
            oldest = next(iter(self._trees))
            self._trees.pop(oldest)
            self._links.pop(oldest)
            self._sizes.pop(oldest, None)
        self._sizes[sha] = sizes
        self._trees[sha], self._links[sha] = files, special

    def read(self, path: str, sha: str) -> bytes:
        valid_path(path)
        oid(sha)
        if sha not in self._trees:
            self.files(sha)
        blob_id = self._trees[sha].get(path)
        if blob_id is None:
            if path in self._links[sha]:
                raise GitError("Reading symlinks or submodules is unsupported")
            raise FileNotFoundError(path)
        blob = self._request("GET", f"/repos/{self.repo}/git/blobs/{blob_id}")
        if blob.get("encoding") != "base64":
            raise GitError("Unsupported GitHub blob encoding")
        data = base64.b64decode("".join(blob["content"].split()), validate=True)
        if len(data) != blob["size"] or git_blob_id(data) != blob_id:
            raise GitError("Blob content did not match its Git identifier")
        return data

    def commit(self, base_sha: str, changes: dict[str, bytes | None], message: str) -> str:
        oid(base_sha)
        if self._read_only:
            raise GitError("This Git store is read-only")
        headline, _, body = message.strip().partition("\n")
        if not headline:
            raise ValueError("A commit headline is required")
        self._require_private(refresh=True)
        if self.head() != base_sha:
            raise Conflict("Branch moved; retry from fresh inputs")
        previous = self.files(base_sha)
        additions = []
        deletions = []
        for path, data in sorted(changes.items()):
            valid_path(path)
            pieces = path.split("/")
            if any("/".join(pieces[:i]) in self._links[base_sha] for i in range(1, len(pieces)+1)):
                raise GitError("Refusing to replace or write through a symlink or submodule")
            if data is None:
                if path in previous:
                    deletions.append({"path": path})
            elif not isinstance(data, bytes):
                raise TypeError("Git file updates take bytes or None")
            elif previous.get(path) != git_blob_id(data):
                additions.append({"path": path, "contents": base64.b64encode(data).decode("ascii")})
        if not additions and not deletions:
            return base_sha
        input_data = {"branch": {"repositoryNameWithOwner": self.repo, "branchName": self.branch},
                      "message": {"headline": headline, "body": body.lstrip()},
                      "expectedHeadOid": base_sha,
                      "fileChanges": {"additions": additions, "deletions": deletions}}
        # GitHub compares expectedHeadOid atomically and signs for the authenticated App.
        response = self._request("POST", "/graphql",
                                 json={"query": _WRITE, "variables": {"input": input_data}})
        if response.get("errors"):
            if self.head() != base_sha:
                raise Conflict("Branch moved during commit; reread before retrying")
            kinds = [item.get("type", "GRAPHQL_ERROR") for item in response["errors"]]
            raise GitError("GitHub rejected commit: " + ", ".join(kinds))
        return oid(response["data"]["createCommitOnBranch"]["commit"]["oid"])

    def history(self, path: str, limit: int = 10, *, sha: str | None = None) -> list[dict]:
        valid_path(path)
        if not 1 <= limit <= 100:
            raise ValueError("History limit must be between 1 and 100")
        self._require_private()
        records = self._request("GET", f"/repos/{self.repo}/commits",
                                params={"path": path, "sha": oid(sha) if sha else self.branch,
                                        "per_page": limit})
        history = []
        for item in records:
            revision = oid(item["sha"])
            detail = self._request("GET", f"/repos/{self.repo}/commits/{revision}")
            commit = detail["commit"]
            file = next((f for f in detail.get("files", []) if f["filename"] == path), {})
            history.append({"sha": revision, "message": commit["message"],
                            "date": commit["committer"]["date"],
                            "author": (detail.get("author") or {}).get("login"),
                            "committer": (detail.get("committer") or {}).get("login"),
                            "verified": bool(commit.get("verification", {}).get("verified")),
                            "patch": (file.get("patch") or "")[:16000] or None})
        return history
