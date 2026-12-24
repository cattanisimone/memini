"""Fixed, noninteractive Git and GitHub CLI reads. Never invoke a shell or fetch a clone."""
import json
import os
import selectors
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from .gitstore import GitError
from .project_reader import GitHubAPI, ProjectSession, remote_oid


def _output(argv, env):
    """Bound output during the read, including unexpectedly large trees and CLI errors."""
    deadline = time.monotonic() + 15
    output = bytearray()
    try:
        with subprocess.Popen(argv, env=env, cwd=os.path.sep, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    while selector.select(max(0, deadline - time.monotonic())):
                        chunk = os.read(proc.stdout.fileno(), 65536)
                        if not chunk:
                            if proc.wait(timeout=max(0, deadline - time.monotonic())) == 0:
                                return bytes(output)
                            break
                        output.extend(chunk)
                        if len(output) > 1024 * 1024 or time.monotonic() >= deadline:
                            break
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.TimeoutExpired):
        pass
    raise GitError("project command failed or exceeded its limit")


class LocalGit(ProjectSession):
    base_url = "git-local:/"

    def __init__(self, owner, excluded, root, names):
        super().__init__(owner, excluded)
        self.root = Path(root).expanduser()
        if not self.root.is_absolute() or ".." in self.root.parts or self.root == Path("/"):
            raise ValueError("use a dedicated absolute project root")
        self.names = {name.casefold(): name for name in names}

    def _git(self, repo, *args):
        self._charge()
        folder = self.root / self.names[repo.split("/")[1]]
        git = folder / ".git"
        # Require a normal, self-contained checkout. Do not follow worktree pointers or
        # borrow objects from other repositories. Never read a file from the worktree.
        if (self.root.is_symlink() or folder.is_symlink() or not git.is_dir()
                or any((git / name).is_symlink() for name in
                       ("", "config", "HEAD", "objects", "objects/info", "refs", "commondir"))
                or any((git / name).exists() for name in
                       ("objects/info/alternates", "objects/info/http-alternates", "commondir", "info/grafts"))):
            raise GitError("expected an approved, self-contained Git checkout")
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "",
               "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0"}
        return _output(["git", "--no-pager", "--literal-pathspecs", "--git-dir", str(git),
                        "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args], env)

    def _head(self, repo):
        head = self._git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        return None, repo, "HEAD", remote_oid(head)

    def _root(self, repo, revision):
        return remote_oid(self._git(repo, "rev-parse", "--verify", revision + "^{tree}").decode().strip())

    def _tree(self, repo, tree):
        if (repo, tree) not in self.trees:
            entries = {}
            for row in self._git(repo, "ls-tree", "-lz", tree).split(b"\0"):
                if not row:
                    continue
                metadata, name = row.split(b"\t", 1)
                mode, kind, sha, size = metadata.decode().split()
                try:
                    path = name.decode()
                except UnicodeError:
                    continue
                entries[path] = {"mode": mode, "type": kind, "sha": remote_oid(sha),
                                 "size": None if size == "-" else int(size)}
            self.trees[repo, tree] = entries
        return self.trees[repo, tree]

    def _blob(self, repo, blob_sha, size, revision, path):
        return self._git(repo, "cat-file", "blob", blob_sha)

    def _versions(self, repo, head, path):
        rows = self._git(repo, "log", "--no-show-signature", "--no-patch", "--no-notes",
                         "--format=%H %T %ct", "-5", head, "--", path)
        for row in rows.decode().splitlines():
            sha, tree, stamp = row.split()
            date = datetime.fromtimestamp(int(stamp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            yield remote_oid(sha), remote_oid(tree), date


class GitHubCLI(GitHubAPI):
    def __init__(self, owner, excluded, login):
        super().__init__(owner, excluded)
        self.login = login
        self.checked = False

    def _api(self, path, expected):
        self._charge()
        # Only the stored login. Ignore token overrides, custom hosts and debug output.
        env = {k: os.environ[k] for k in ("PATH", "HOME", "XDG_CONFIG_HOME", "GH_CONFIG_DIR",
                                         "USER", "TMPDIR", "SSL_CERT_FILE") if k in os.environ}
        env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
        wire = _output(["gh", "api", "--hostname", "github.com", "--method", "GET", path], env)
        try:
            obj = json.loads(wire)
            if isinstance(obj, expected):
                return obj
        except (ValueError, RecursionError):
            pass
        raise GitError("invalid GitHub CLI response")

    def _head(self, repo):
        self.checked = False
        return super()._head(repo)

    def _get(self, path, params=None, *, expected=dict):
        if not self.checked:
            login = self._api("/user", dict).get("login")
            if not isinstance(login, str) or login.casefold() != self.login.casefold():
                raise GitError("unexpected GitHub CLI account")
            self.checked = True
        return self._api(path + ("?" + urlencode(params) if params else ""), expected)
