"""Versioned, private, single-branch storage for a standalone instance."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

from .agent_capture import check_private
from .gitstore import Conflict, GitError, git_blob_id, oid, valid_path


def _git(path, *args, data=b"", index=None):
    # A caller inside another checkout can inherit Git's own object store and index.
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
           "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": ""}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    command = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
               "-c", "user.name=Memini", "-c", "user.email=memini" + "@localhost.invalid",
               "--literal-pathspecs", "-C", str(path), *args]
    try:
        proc = subprocess.run(command, input=data, capture_output=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise GitError("Check Git and access to this local instance.") from None
    if proc.returncode:
        raise GitError(f"Local Git {args[0]} failed.")
    return proc.stdout


class LocalStore:
    """The same immutable reads and atomic commit contract as the hosted store."""

    def __init__(self, root: Path, kind: str, *, write=False):
        if kind not in {"raw", "wiki"}:
            raise ValueError("Invalid store")
        self.repo = "local/" + kind
        self.path = root / (kind + ".git")
        self.write = write
        self._revision = None
        self._check()

    @classmethod
    def create(cls, root, kind, seed):
        if kind not in {"raw", "wiki"}:
            raise ValueError("Invalid store")
        path = root / (kind + ".git")
        path.mkdir(mode=0o700)
        _git(path, "init", "--bare", "--template=", "--initial-branch=main", "--object-format=sha1")
        store = cls(root, kind, write=True)
        store._publish(None, seed, "Initialize " + kind)
        return store

    def _check(self):
        check_private(self.path.lstat(), directory=True)
        for name in ("config", "HEAD", "objects", "refs"):
            if (self.path / name).is_symlink() or not (self.path / name).exists():
                raise GitError("Invalid local Git store.")
        if ((self.path / "objects/info/alternates").exists() or
                self.git("rev-parse", "--is-bare-repository").strip() != b"true" or
                self.git("symbolic-ref", "HEAD").strip() != b"refs/heads/main" or
                self.git("remote").strip()):
            raise GitError("Expected a bare main repository without remotes or alternate stores.")

    def git(self, *args, input_data=b""):
        return _git(self.path, *args, data=input_data)

    def head(self):
        return oid(self.git("rev-parse", "--verify", "refs/heads/main^{commit}").decode().strip())

    def is_ancestor(self, older, newer):
        return self.git("merge-base", oid(older), oid(newer)).decode().strip() == older

    def files(self, sha):
        if oid(sha) != self._revision:
            if self.git("cat-file", "-t", sha).strip() != b"commit":
                raise GitError("Expected a local commit.")
            entries = {}
            sizes = {}
            for entry in self.git("ls-tree", "-rlz", sha).split(b"\0"):
                if not entry:
                    continue
                meta, name = entry.split(b"\t", 1)
                mode, kind, blob, length = meta.decode().split()
                if mode != "100644" or kind != "blob":
                    raise GitError("Local stores may only contain regular data files.")
                path = valid_path(name.decode())
                entries[path], sizes[path] = oid(blob), int(length)
            self._revision, self._entries, self._sizes = sha, entries, sizes
        return self._entries.copy()

    def sizes(self, sha):
        self.files(sha)
        return self._sizes.copy()

    def read(self, path, sha):
        if oid(sha) != self._revision:
            self.files(sha)
        blob = self._entries.get(valid_path(path))
        if blob is None:
            raise FileNotFoundError(path)
        data = self.git("cat-file", "blob", blob)
        if git_blob_id(data) != blob:
            raise GitError("Content differs from its Git identifier.")
        return data

    def history(self, path, limit=10, *, sha=None):
        """Read only this file's history at the revision selected by Dreamer."""
        if not 1 <= limit <= 100:
            raise ValueError("History limit must be between 1 and 100")
        self._check()
        start = oid(sha) if sha is not None else self.head()
        revisions = self.git("log", f"-n{limit}", "--format=%H", start, "--", valid_path(path))
        entries = []
        for revision in revisions.decode().splitlines():
            detail = self.git("show", "--no-ext-diff", "--no-textconv", "--no-color",
                              "--format=%cI%x00%an%x00%cn%x00%B%x00", "--patch",
                              oid(revision), "--", path)
            date, author, committer, message, patch = detail.decode("utf-8", "replace").split("\0", 4)
            entries.append({"sha": revision, "message": message.rstrip("\n"), "date": date,
                            "author": author or None, "committer": committer or None,
                            "verified": False, "patch": patch.lstrip("\n")[:16000] or None})
        return entries

    def commit(self, base_sha, changes, message):
        if not self.write:
            raise GitError("Read-only local store.")
        self._check()
        if self.head() != oid(base_sha):
            raise Conflict("Branch moved. Reread before retrying.")
        return self._publish(base_sha, changes, message)

    def _publish(self, parent, changes, message):
        previous = self.files(parent) if parent else {}
        entries = bytearray()
        for path, data in sorted(changes.items()):
            valid_path(path)
            if data is None:
                if path not in previous:
                    continue
                line = "0 " + "0" * 40
            else:
                if not isinstance(data, bytes):
                    raise TypeError("Git updates require bytes.")
                if git_blob_id(data) == previous.get(path):
                    continue
                blob = self.git("hash-object", "-w", "--stdin", input_data=data).decode().strip()
                line = "100644 " + oid(blob)
            entries.extend(f"{line}\t{path}\0".encode())
        if not entries:
            return parent
        with tempfile.TemporaryDirectory(dir=self.path) as scratch:
            index = Path(scratch) / "index"
            _git(self.path, "read-tree", parent or "--empty", index=index)
            _git(self.path, "update-index", "-z", "--index-info", data=bytes(entries), index=index)
            tree = oid(_git(self.path, "write-tree", index=index).decode().strip())
        args = ["-p", parent] if parent else []
        new = oid(self.git("commit-tree", tree, *args, input_data=message.encode()).decode().strip())
        try:
            self.git("update-ref", "refs/heads/main", new, parent or "0" * 40)
        except GitError:
            if parent and self.head() == parent:
                raise
            raise Conflict("Branch moved. Reread before retrying.") from None
        return new
