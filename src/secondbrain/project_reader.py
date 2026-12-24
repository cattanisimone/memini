"""Read bounded windows from immutable project files for one Dreamer pass."""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import httpx
import jwt

from .gitstore import Conflict, GitError, git_blob_id, oid
from .raw_layout import PAIRED_IMPORT_ID


OWNER = os.getenv("BRAIN_PROJECT_OWNER", "example-owner").casefold()
STORE_NAMES = {"memini-raw", "memini-wiki", "memini-imports", PAIRED_IMPORT_ID}
STORE_IDS = {int(v) for v in os.getenv("BRAIN_STORE_IDS", "").split(",") if v.strip()}
MAX_BLOB = 128 * 1024
MAX_TEXT = 8 * 1024
PAGE_SIZE = 50
MAX_LINES = 80
REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}\Z")
PRIVATE_NAME = re.compile(
    r"(?:^|[._-])(?:tokens?|passwords?|passwd|credentials?|secrets?|private[-_]?keys?|"
    r"service[-_]?accounts?|id_(?:rsa|dsa|ecdsa|ed25519))(?:[._-]|$)", re.I)
PRIVATE_SUFFIX = {".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx", ".keystore",
                  ".zip", ".gz", ".xz", ".bz2", ".tgz", ".tar", ".7z", ".rar",
                  ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".exe", ".dll", ".so",
                  ".db", ".sqlite", ".sqlite3", ".dump", ".bak", ".pkl"}
HIDDEN_NAMES = {"archives", "node_modules", "vendor", "credentials", "secrets", "private-keys", "private_keys",
                "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"}
PROJECT_DOT_DIRS = {".github": "workflows", ".agents": "skills", ".claude": "skills", ".codex": "skills"}
SECRET_TEXT = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
    r"(?:github_pat_|gh[pousr]_)[A-Za-z0-9_]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")
REQUEST_FIELDS = {
    "project_list": {"page"},
    "project_tree": {"repo", "sha", "path", "offset"},
    "project_fetch": {"repo", "sha", "path", "start_line", "end_line"},
    "project_history": {"repo", "sha", "path"},
}


def remote_oid(value):
    try:
        return oid(value)
    except ValueError:
        raise GitError("invalid Git object identifier in project response") from None


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("project lookup parameter outside its range")
    return value


def safe_path(path, *, directory=False):
    if not isinstance(path, str) or not path or len(path) > 1024:
        return False
    parts = path.split("/")
    if len(parts) > 20 or any(c in path for c in ("\\", ":")):
        return False
    if parts[0] in PROJECT_DOT_DIRS:
        scope = PROJECT_DOT_DIRS[parts[0]]
        if (len(parts) < 3 and not directory or len(parts) > 1 and parts[1] != scope):
            return False
        if scope == "workflows" and len(parts) >= 3:
            if len(parts) != 3 or directory or not parts[2].endswith((".yaml", ".yml")):
                return False
        if scope == "skills" and len(parts) == 3 and not directory:
            return False
        parts = parts[1:]
    for part in parts:
        name = part.casefold()
        if (not part or part.startswith(".") or name in HIDDEN_NAMES
                or PRIVATE_NAME.search(name) or Path(name).suffix in PRIVATE_SUFFIX
                or any(unicodedata.category(c) in {"Cc", "Cf"} for c in part)):
            return False
    return True


def committer_date(commit):
    """Normalize GitHub's UTC, second-precision Git timestamp to the MCP representation."""
    committer = commit.get("committer")
    value = committer.get("date") if isinstance(committer, dict) else None
    pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise GitError("invalid Git committer date")
    try:
        instant = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise GitError("invalid Git committer date") from None
    return instant.isoformat(timespec="milliseconds") + "Z"


def file_window(data, start, end):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("project file is not supported text") from None
    if (text.startswith("version https://git-lfs.github.com/spec/")
            or SECRET_TEXT.search(text)
            or any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in text)):
        raise ValueError("project file is not eligible")
    # Git line anchors count LF-delimited lines. Keep Unicode paragraph separators within a line.
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if start > len(lines):
        raise ValueError("project line window starts beyond end of file")
    selected = []
    used = 0
    for line in lines[start - 1:end]:
        line = line.removesuffix("\r")
        size = len(line.encode("utf-8")) + bool(selected)
        if used + size > MAX_TEXT:
            break
        selected.append(line)
        used += size
    if not selected:
        raise ValueError("project line exceeds window size")
    return "\n".join(selected), start + len(selected) - 1


def exclusions():
    excluded = os.environ.get("BRAIN_PROJECT_EXCLUDE_REPOS", "").split(",")
    excluded.extend(os.environ.get(key) for key in
                    ("BRAIN_RAW_REPO", "BRAIN_WIKI_REPO", "BRAIN_SOURCE_REPO", "BRAIN_IDEAS_REPO"))
    return excluded


def check_request(request):
    if not isinstance(request, dict) or not isinstance(request.get("tool"), str):
        raise ValueError("invalid project lookup")
    tool = request["tool"]
    if tool not in REQUEST_FIELDS or set(request) - {"tool"} - REQUEST_FIELDS[tool]:
        raise ValueError("unsupported project lookup")
    return tool


class ProjectUnavailable(GitError):
    """No usable evidence from the configured route."""


class RequestBudget:
    def __init__(self):
        self.used = 0

    def charge(self):
        self.used += 1
        if self.used > 96:
            raise GitError("project reader request budget exhausted")


class ProjectSession:
    """Common lookup policy. Transports only supply Git objects and branch identity."""

    base_url = "https://github.com"

    def __init__(self, owner, excluded):
        self.owner = owner.casefold()
        self.store_ids = STORE_IDS
        self.excluded = STORE_NAMES | {v.strip().casefold().split("/")[-1] for v in excluded if v}
        self.pins = {}
        self.trees = {}
        self.history = {}
        self.budget = RequestBudget()

    def close(self):
        pass

    def _charge(self):
        self.budget.charge()

    def _name(self, value):
        if not isinstance(value, str) or value.count("/") != 1:
            raise ValueError("expected owner/repository")
        owner, name = value.split("/")
        if (owner.casefold() != self.owner or not REPO_NAME.fullmatch(name) or name in {".", ".."}
                or name.casefold() in self.excluded):
            raise ValueError("project repository not permitted")
        return value.casefold()

    def _allowed_meta(self, data, requested):
        name = data.get("full_name")
        if self._name(name) != requested or data.get("owner", {}).get("login", "").casefold() != self.owner:
            raise ValueError("project repository not permitted")
        if type(data.get("id")) is not int or data["id"] in self.store_ids:
            raise ValueError("project repository not permitted")
        if data.get("fork") is True:
            for field in ("parent", "source"):
                ancestor = data.get(field) or {}
                full = ancestor.get("full_name", "").casefold()
                if (not full or type(ancestor.get("id")) is not int or ancestor["id"] in self.store_ids
                        or (full.startswith(self.owner + "/") and full.split("/")[-1] in self.excluded)):
                    raise ValueError("project fork lineage is unavailable or excluded")
        return data

    def _snapshot(self, repo, sha):
        if sha is not None:
            oid(sha)
        if repo not in self.pins:
            identity = self._head(repo)
            revision = identity[-1]
            self.pins[repo] = identity, self._root(repo, revision)
        identity, root = self.pins[repo]
        if sha is not None and sha != identity[-1]:
            raise ValueError("project SHA must match the pinned project revision")
        return identity[1], identity[-1], root

    def verify(self):
        for repo, (pinned, _) in self.pins.items():
            try:
                current = self._head(repo)
            except ValueError:
                raise Conflict("project reference is no longer available") from None
            if current != pinned:
                raise Conflict("project branch advanced before publication")

    def _entry(self, repo, root, path):
        item = {"type": "tree", "mode": "040000", "sha": root}
        for part in path.split("/") if path else ():
            if item.get("type") != "tree" or item.get("mode") != "040000":
                raise ValueError("project path is not a traversable directory")
            item = self._tree(repo, remote_oid(item["sha"])).get(part)
            if item is None:
                raise ValueError("project path not found")
        return item

    def _file_data(self, repo, item, revision, path):
        if item.get("mode") not in {"100644", "100755"} or item.get("type") != "blob":
            raise ValueError("expected an ordinary project file")
        size = item.get("size")
        if type(size) is not int or not 0 <= size <= MAX_BLOB:
            raise ValueError("project file exceeds its limit")
        blob_sha = remote_oid(item["sha"])
        data = self._blob(repo, blob_sha, size, revision, path)
        if len(data) != size or git_blob_id(data) != blob_sha:
            raise GitError("project Git blob contents mismatch")
        return blob_sha, data

    def _history(self, repo, result, item):
        """Check every returned file version."""
        current_blob, current_data = self._file_data(repo, item, result["sha"], result["path"])
        file_window(current_data, 1, 1)
        path, head = result["path"], result["sha"]
        commits = []
        for revision, root, date in self._versions(repo, head, path):
            try:
                version = self._entry(repo, root, path)
                blob, data = self._file_data(repo, version, revision, path)
                file_window(data, 1, 1)
            except ValueError:
                # The path may have been deleted, replaced by a symlink, or contained a secret.
                continue
            self.history[(repo, path, revision)] = (version, date)
            file_url = f"{self.base_url}/{result['repo']}/blob/{revision}/{quote(path, safe='/')}"
            commits.append({"sha": revision, "date": date, "url": file_url, "blob_sha": blob})
        return {**result, "blob_sha": current_blob, "commits": commits}

    def lookup(self, request):
        tool = check_request(request)
        if tool == "project_list":
            return self._list(integer(request.get("page", 1), 1, 100000))
        repo = self._name(request.get("repo"))
        path = request.get("path", "")
        if not (tool == "project_tree" and path == "") and not safe_path(path, directory=tool == "project_tree"):
            raise ValueError("project path not permitted")
        requested = request.get("sha")
        if tool == "project_history" and requested is None:
            raise ValueError("project history requires a pinned commit")
        if requested is not None:
            oid(requested)
        historical = self.history.get((repo, path, requested)) if tool == "project_fetch" else None
        full, sha, root = self._snapshot(repo, None if historical else requested)
        date = None
        if historical:
            item, date = historical
            sha = requested
        else:
            item = self._entry(repo, root, path)
        result = {"repo": full, "sha": sha, "path": path}
        if tool == "project_history":
            return self._history(repo, result, item)
        if date is not None:
            result["git_committer_date"] = date
        if tool == "project_tree":
            if item.get("type") != "tree" or item.get("mode") != "040000":
                raise ValueError("expected a project directory")
            offset = integer(request.get("offset", 0), 0, 100000)
            rows = []
            for name, child in sorted(self._tree(repo, remote_oid(item["sha"])).items()):
                child_path = path + "/" + name if path else name
                kind, mode = child.get("type"), child.get("mode")
                directory = (kind, mode) == ("tree", "040000")
                regular = (kind, mode) in {("blob", "100644"), ("blob", "100755")}
                if (not safe_path(child_path, directory=directory) or not (directory or regular)
                        or regular and not 0 <= child.get("size", MAX_BLOB + 1) <= MAX_BLOB):
                    continue
                rows.append({"name": name, "type": "directory" if directory else "file"})
            return {**result, "entries": rows[offset:offset + PAGE_SIZE],
                    "next_offset": offset + PAGE_SIZE if len(rows) > offset + PAGE_SIZE else None}
        start = integer(request.get("start_line", 1), 1, MAX_BLOB + 1)
        end = integer(request.get("end_line", start + MAX_LINES - 1), start, start + MAX_LINES - 1)
        blob_sha, data = self._file_data(repo, item, sha, path)
        text, last = file_window(data, start, end)
        url = f"{self.base_url}/{full}/blob/{sha}/{quote(path, safe='/')}#L{start}-L{last}"
        return {**result, "blob_sha": blob_sha, "start_line": start, "end_line": last,
                "text": text, "url": url}


class GitHubAPI(ProjectSession):
    """Fixed REST reads shared by the App and GitHub CLI transports."""

    def _head(self, repo):
        meta = self._allowed_meta(self._get("/repos/" + repo), repo)
        branch = meta.get("default_branch")
        if (not isinstance(branch, str) or not branch or len(branch) > 255 or
                any(p in {"", ".", ".."} for p in branch.split("/"))):
            raise GitError("invalid project default branch")
        ref = self._get(f"/repos/{repo}/git/ref/heads/{quote(branch, safe='/')}")
        target = ref.get("object", {})
        if ref.get("ref") != "refs/heads/" + branch or target.get("type") != "commit":
            raise GitError("project default branch is not a commit")
        return meta["id"], meta["full_name"], branch, remote_oid(target.get("sha"))

    def _root(self, repo, revision):
        commit = self._get(f"/repos/{repo}/git/commits/{revision}")
        if commit.get("sha") != revision:
            raise GitError("GitHub project commit mismatch")
        return remote_oid(commit.get("tree", {}).get("sha"))

    def _tree(self, repo, tree):
        cache_key = (repo, tree)
        if cache_key not in self.trees:
            obj = self._get(f"/repos/{repo}/git/trees/{tree}")
            if obj.get("sha") != tree or obj.get("truncated") is not False or not isinstance(obj.get("tree"), list):
                raise GitError("incomplete project directory")
            self.trees[cache_key] = {e["path"]: e for e in obj["tree"]}
        return self.trees[cache_key]

    def _blob(self, repo, blob_sha, size, revision, path):
        obj = self._get(f"/repos/{repo}/git/blobs/{blob_sha}")
        if (obj.get("sha") != blob_sha or obj.get("size") != size or obj.get("encoding") != "base64"
                or not isinstance(obj.get("content"), str)):
            raise GitError("project Git blob metadata mismatch")
        try:
            data = base64.b64decode("".join(obj["content"].split()), validate=True)
        except (ValueError, binascii.Error):
            raise GitError("invalid GitHub project blob") from None
        return data

    def _versions(self, repo, head, path):
        rows = self._get(f"/repos/{repo}/commits", {"sha": head, "path": path, "per_page": 5},
                         expected=list)
        if len(rows) > 5:
            raise GitError("project history response exceeds its limit")
        for row in rows:
            if not isinstance(row, dict):
                raise GitError("invalid GitHub history entry")
            revision = remote_oid(row.get("sha"))
            snapshot = self._get(f"/repos/{repo}/git/commits/{revision}")
            if snapshot.get("sha") != revision:
                raise GitError("project history commit mismatch")
            date = committer_date(snapshot)
            yield revision, remote_oid(snapshot.get("tree", {}).get("sha")), date


class ProjectReader(GitHubAPI):
    """Legacy App reader and entry point for per-instance provider selection."""

    def __init__(self, app_id, installation, key_file, excluded=(), *, client=None, owner=OWNER):
        super().__init__(owner, excluded)
        if not app_id or not re.fullmatch(r"[1-9][0-9]*", installation):
            raise ValueError("invalid project reader credentials")
        self.app_id, self.installation, self.key_file = app_id, installation, Path(key_file)
        self.client = client if client is not None else httpx.Client(
            base_url="https://api.github.com", follow_redirects=False, timeout=15)
        self.token, self.expires = None, 0

    @classmethod
    def from_env(cls):
        if "BRAIN_PROJECTS_FILE" in os.environ:
            from .project_providers import configured_reader
            return configured_reader(Path(os.environ["BRAIN_PROJECTS_FILE"]))
        return cls.from_app_env()

    @classmethod
    def from_app_env(cls):
        keys = ["BRAIN_PROJECT_GITHUB_" + key for key in
                ("APP_ID", "INSTALLATION_ID", "PRIVATE_KEY_FILE")]
        values = [os.environ.get(key) for key in keys]
        if not any(values):
            return None
        if (not all(values) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,38}", OWNER)
                or os.getenv("BRAIN_PROJECT_OWNER", "").casefold() != OWNER):
            raise ValueError("invalid or incomplete project reader configuration")
        if (values[0] == os.environ.get("BRAIN_GITHUB_APP_ID")
                or values[1] == os.environ.get("BRAIN_GITHUB_INSTALLATION_ID")):
            raise ValueError("use a separate read-only project GitHub App")
        return cls(*values, exclusions())

    def close(self):
        self.client.close()
        self.token = None

    def _request(self, method, path, auth, *, expected=dict, **kwargs):
        self._charge()
        headers = {"Authorization": "Bearer " + auth, "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "secondbrain-project-reader"}
        try:
            with self.client.stream(method, path, headers=headers, follow_redirects=False, **kwargs) as resp:
                if resp.status_code not in (200, 201):
                    return resp.status_code, {}
                body = bytearray()
                for chunk in resp.iter_bytes(chunk_size=65536):
                    if len(body) + len(chunk) > 1024 * 1024:
                        raise GitError("project reader response exceeded its limit")
                    body.extend(chunk)
                obj = json.loads(body)
                if not isinstance(obj, expected):
                    raise GitError("invalid project API response")
                return resp.status_code, obj
        except (httpx.RequestError, UnicodeError, json.JSONDecodeError):
            raise GitError("project GitHub request failed") from None

    def _auth(self):
        now = int(time.time())
        if self.token and self.expires > now + 60:
            return self.token
        assertion = jwt.encode({"iss": self.app_id, "iat": now - 60, "exp": now + 480},
                               self.key_file.read_bytes(), algorithm="RS256")
        base = f"/app/installations/{self.installation}"
        status, installation = self._request("GET", base, assertion)
        if status != 200 or installation.get("account", {}).get("login", "").casefold() != self.owner:
            raise GitError("project installation does not belong to the configured owner")
        status, result = self._request("POST", base + "/access_tokens", assertion,
                                       json={"permissions": {"contents": "read"}})
        permissions = result.get("permissions", {})
        if (status != 201 or permissions.get("contents") != "read"
                or any(k not in {"metadata", "contents"} or v != "read" for k, v in permissions.items())
                or not isinstance(result.get("token"), str) or not result["token"]
                or not isinstance(result.get("expires_at"), str)):
            raise GitError("GitHub did not issue a read-only project token")
        self.expires = datetime.fromisoformat(result["expires_at"].replace("Z", "+00:00")).timestamp()
        self.token = result["token"]
        return self.token

    def _get(self, path, params=None, *, expected=dict):
        status, obj = self._request("GET", path, self._auth(), params=params, expected=expected)
        if status == 401:
            self.token = None
            status, obj = self._request("GET", path, self._auth(), params=params, expected=expected)
        if status == 404:
            raise ValueError("project resource not found or inaccessible")
        if status != 200:
            raise GitError(f"project API returned HTTP {status}")
        return obj

    def _list(self, page):
        obj = self._get("/installation/repositories", {"page": page, "per_page": PAGE_SIZE})
        result = []
        for entry in obj["repositories"]:
            try:
                repo = self._name(entry.get("full_name"))
                # Catalog rows may omit fork ancestry. Resolve it before exposing a fork.
                meta = self._get("/repos/" + repo) if entry.get("fork") else entry
                info = self._allowed_meta(meta, repo)
                result.append({"repo": info["full_name"], "default_branch": info["default_branch"]})
            except ValueError:
                continue
        return {"repositories": result, "page": page,
                "next_page": page + 1 if page * PAGE_SIZE < obj["total_count"] else None}
