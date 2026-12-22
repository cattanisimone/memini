"""Opt-in age archives. Only committed main history and explicit preferences travel."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import tempfile
import tomllib
import uuid
import zipfile

from . import dreamer_profile, installation
from .agent_capture import check_private
from .gitstore import oid
from .local_store import _git

SETTINGS = "backup.json"
RECEIPTS = "backup-history.json"
STORES = ("ideas", "wiki", "raw")
LOCAL = ("wiki", "raw")


def arguments(command, commands):
    group = command(commands, "backup", "save and check encrypted Git snapshots with age")
    group.add_argument("--root", type=Path, help="local instance or private settings directory")
    actions = group.add_subparsers(dest="action", required=True)
    setup = command(actions, "configure", "select an existing folder and a separate age identity")
    setup.add_argument("--destination", required=True, type=Path)
    setup.add_argument("--identity", required=True, type=Path)
    setup.add_argument("--generate-key", action="store_true", help="create a fresh identity, never replace one")
    setup.add_argument("--keep-daily", type=int, default=7)
    setup.add_argument("--keep-monthly", type=int, default=2)
    for name in STORES:
        setup.add_argument(f"--{name}-repo", type=Path, help="managed mode only, committed local main branch")
    command(actions, "create", "encrypt, restore temporarily, verify, then rotate")
    command(actions, "list", "show verified archive receipts for this configuration")
    verify = command(actions, "verify", "check an archive using the configured identity")
    verify.add_argument("archive", type=Path)
    restore = command(actions, "restore", "verify offline and restore only to a new directory")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--identity", type=Path, required=True)
    output = restore.add_mutually_exclusive_group(required=True)
    output.add_argument("--check", action="store_true")
    output.add_argument("--to", type=Path)
    job = command(actions, "schedule", "write a daily launchd job for review, without loading it")
    job.add_argument("--output", type=Path, required=True)
    job.add_argument("--hour", type=int, choices=range(24), default=3)
    job.add_argument("--minute", type=int, choices=range(60), default=0)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def outside_git(path):
    if any((p / ".git").exists() or ((p / "HEAD").exists() and (p / "objects").is_dir())
           for p in (path, *path.parents)):
        raise ValueError("Choose a directory outside Git")


def resolve(path):
    path = Path(path).expanduser().absolute()
    if path.is_symlink() or ".." in path.parts:
        raise ValueError("Unsafe path")
    return path.resolve()


def tool(*args, output=subprocess.PIPE):
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.PIPE,
                              check=True, timeout=1800, env={"PATH": os.environ["PATH"]}).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Backup failed. Check age, the identity, the archive and available space.") from None


def recipient(key):
    check_private(key.lstat())
    if key.stat().st_nlink != 1:
        raise ValueError("Choose a dedicated identity")
    public = tool("age-keygen", "-y", key).decode().strip()
    if not re.fullmatch("age1[a-z0-9]+", public):
        raise ValueError("Use one native age identity")
    return public


def sources(root, cfg):
    if cfg["repos"]:
        if set(cfg["repos"]) not in (set(LOCAL), set(STORES)):
            raise ValueError("Select Raw and Wiki, optionally Ideas")
        repos = {kind: resolve(cfg["repos"][kind]) for kind in STORES if kind in cfg["repos"]}
        if len(set(repos.values())) != len(repos):
            raise ValueError("Use distinct Git stores")
        for path in repos.values():
            if not (path / ".git").is_dir() and not (path / "objects").is_dir():
                raise ValueError("Expected a Git repository")
            if _git(path, "rev-parse", "--is-shallow-repository").strip() != b"false":
                raise ValueError("Full history required")
            _git(path, "rev-parse", "--verify", "refs/heads/main^{commit}")
        return repos
    installation.load(root, "local")
    return {kind: root / (kind + ".git") for kind in LOCAL}


def validate(root, cfg):
    if cfg["format"] != 1 or not 1 <= cfg["daily"] <= 3650 or not 0 <= cfg["monthly"] <= 120:
        raise ValueError("Invalid retention")
    repos = sources(root, cfg)
    dest, key = resolve(cfg["destination"]), resolve(cfg["identity"])
    if not dest.is_dir():
        raise RuntimeError("Connect the configured backup folder first.")
    for path in (root, dest, key.parent):
        outside_git(path)
    for private in (root, *repos.values()):
        if dest.is_relative_to(private) or private.is_relative_to(dest) or key.is_relative_to(private):
            raise ValueError("Separate backup locations required")
    if key.is_relative_to(dest):
        raise ValueError("Store the identity outside the destination")
    return repos, dest, key


def save(root, name, data):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as handle:
        path = Path(handle.name)
        try:
            handle.write(json.dumps(data, sort_keys=True).encode())
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(path, root / name)
        finally:
            path.unlink(missing_ok=True)


def read(root, name):
    file = root / name
    check_private(file.lstat())
    return json.loads(file.read_bytes())


def configure(root, args):
    cfg = {"format": 1, "destination": str(resolve(args.destination)), "identity": str(resolve(args.identity)),
           "daily": args.keep_daily, "monthly": args.keep_monthly,
           "repos": {name: str(resolve(p)) for name in STORES if (p := getattr(args, name + "_repo"))}}
    _, _, key = validate(root, cfg)
    if args.generate_key:
        if key.exists():
            raise RuntimeError("Choose an unused identity path.")
        tool("age-keygen", "-o", key)
    cfg["recipient"] = recipient(key)
    old = read(root, SETTINGS) if (root / SETTINGS).exists() else {}
    same = all(cfg[k] == old.get(k) for k in ("destination", "repos", "recipient"))
    cfg["id"] = old["id"] if same else uuid.uuid4().hex
    save(root, SETTINGS, cfg)
    return {"configured": True, "key_generated": args.generate_key, "scheduled": False}


def preferences(root):
    from .connectors.files.imports import CATALOG, enabled
    files = {installation.PRIVATE, "instance.toml"}
    files.update(f"collector-{name}.json" for name in CATALOG if enabled(root, name))
    for optional in ("policy.toml", "classifications.json", "architecture.json"):
        if (root / optional).exists():
            files.add(optional)
    agents = tomllib.loads((root / "instance.toml").read_text()).get("agents", {})
    for settings in agents.values():
        if "guidance_file" in settings:
            path = Path(settings["guidance_file"])
            if path.is_absolute() or ".." in path.parts or path.suffix != ".md":
                raise ValueError("Invalid guidance")
            files.add(path.as_posix())
    for name in files:
        file = root / name
        if file.resolve() != file or not file.is_file() or file.stat().st_size > 1024 * 1024:
            raise ValueError("Invalid preference file")
    dreamer_profile.load(root / "instance.toml")
    return files


def snapshot(root, cfg, repos, scratch):
    # Read dependents first. Abort if any branch changed during the snapshot.
    heads = {k: oid(_git(repo, "rev-parse", "refs/heads/main").decode().strip()) for k, repo in repos.items()}
    mode = "managed" if cfg["repos"] else "local"
    archive = scratch / "snapshot.zip"
    with zipfile.ZipFile(archive, "x") as out:
        for kind, path in repos.items():
            bundle = scratch / (kind + ".bundle")
            _git(path, "bundle", "create", str(bundle), "refs/heads/main")
            out.write(bundle, bundle.name)
            bundle.unlink()
        for name in (preferences(root) if mode == "local" else []):
            out.write(root / name, "config/" + name)
        out.writestr("manifest.json", json.dumps({"format": 1, "mode": mode, "heads": heads}))
    for kind, path in repos.items():
        if _git(path, "rev-parse", "refs/heads/main").decode().strip() != heads[kind]:
            raise RuntimeError("Git history moved during backup. Retry.")
    return archive


def unpack(plain, folder):
    with zipfile.ZipFile(plain) as data:
        if data.getinfo("manifest.json").file_size > 4096:
            raise ValueError("Invalid manifest")
        meta = json.loads(data.read("manifest.json"))
        heads, mode = meta["heads"], meta["mode"]
        if (meta["format"] != 1 or mode not in ("local", "managed") or not isinstance(heads, dict)
                or set(heads) not in (set(LOCAL), set(STORES)) or (mode == "local" and set(heads) != set(LOCAL))):
            raise ValueError("Invalid snapshot")
        expected = {"manifest.json", *(kind + ".bundle" for kind in heads)}
        if mode == "local":
            for entry in data.infolist():
                if not entry.filename.startswith("config/"):
                    continue
                path = Path(entry.filename.removeprefix("config/"))
                if (path.is_absolute() or ".." in path.parts or entry.file_size > 1024 * 1024
                        or (path.suffix != ".md" and not re.fullmatch(
                            r"(memini\.json|instance\.toml|policy\.toml|classifications\.json|architecture\.json|collector-[a-z]+\.json)",
                            path.as_posix()))):
                    raise ValueError("Unexpected preference")
                target = folder / path
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                installation._write(folder, path, data.read(entry))
            expected.update("config/" + name for name in preferences(folder))
        if set(data.namelist()) != expected or len(data.namelist()) != len(expected):
            raise ValueError("Unexpected archive member")
        for kind, sha in heads.items():
            bundle = plain.parent / (kind + ".bundle")
            with data.open(bundle.name) as src, bundle.open("xb") as dest:
                shutil.copyfileobj(src, dest)
            repo = folder / (kind + ".git")
            repo.mkdir(mode=0o700)
            _git(repo, "init", "--bare", "--template=", "--initial-branch=main", "--object-format=sha1")
            _git(repo, "bundle", "verify", str(bundle))
            if _git(repo, "bundle", "unbundle", str(bundle)).strip() != f"{oid(sha)} refs/heads/main".encode():
                raise ValueError("Unexpected branch")
            _git(repo, "update-ref", "refs/heads/main", sha)
            _git(repo, "fsck", "--full", "--no-dangling")
            bundle.unlink()
        if mode == "local":
            installation.load(folder, "local")
        return mode, heads


def restore(archive, key, target=None, *, expected=None):
    if not stat.S_ISREG(archive.lstat().st_mode):
        raise ValueError("Choose a regular archive")
    recipient(key)
    if target:
        outside_git(target)
        if target.exists() or target.is_symlink():
            raise RuntimeError("Restore requires a new directory.")
    with tempfile.TemporaryDirectory(dir=target.parent if target else None) as temp:
        scratch = Path(temp).resolve()
        plain = scratch / "check.zip"
        with plain.open("xb") as stream:
            tool("age", "-d", "-i", key, archive, output=stream)
        if expected and digest(plain) != expected:
            raise ValueError("Snapshot changed")
        folder = scratch / "recovered"
        folder.mkdir(mode=0o700)
        mode, heads = unpack(plain, folder)
        if target:
            # Reserve the destination before replacing our own empty directory.
            target.mkdir(mode=0o700)
            folder.rename(target)
    return {"mode": mode, "verified": True, "stores": list(heads), "restored": bool(target)}


def history(root, cfg):
    if not (root / RECEIPTS).exists():
        return []
    value = read(root, RECEIPTS)
    if value["id"] != cfg["id"]:
        return []
    for item in value["archives"]:
        if not re.fullmatch(r"memini-[0-9a-f]{32}\.age", item["name"]):
            raise ValueError("Invalid archive name")
    return value["archives"]


def record(root, cfg, dest, path):
    now = datetime.now(timezone.utc)
    rows = [{"name": path.name, "time": now.isoformat(), "sha256": digest(path)}, *history(root, cfg)]
    keep, days, months = [], set(), set()
    for item in rows:
        day = datetime.fromisoformat(item["time"]).date().isoformat()
        month = day[:7]
        daily = day not in days and len(days) < cfg["daily"]
        monthly = month < now.date().isoformat()[:7] and month not in months and len(months) < cfg["monthly"]
        if daily or monthly:
            keep.append(item)
            days.add(day)
            if monthly:
                months.add(month)
    # Never use a directory glob for retention. Publish a receipt before any deletion.
    save(root, RECEIPTS, {"id": cfg["id"], "archives": rows})
    for item in rows:
        previous = dest / item["name"]
        if item not in keep and previous.exists() and stat.S_ISREG(previous.lstat().st_mode):
            if digest(previous) == item["sha256"]:
                previous.unlink()
    save(root, RECEIPTS, {"id": cfg["id"], "archives": keep})


def create(root, cfg):
    repos, dest, key = validate(root, cfg)
    if recipient(key) != cfg["recipient"]:
        raise RuntimeError("Backup identity changed. Check your key before reconfiguring.")
    with tempfile.TemporaryDirectory() as temp:
        source = snapshot(root, cfg, repos, Path(temp))
        with tempfile.TemporaryDirectory(dir=dest, prefix=".memini-") as stage:
            encrypted = Path(stage) / "snapshot.age"
            with encrypted.open("xb") as stream:
                tool("age", "-e", "-r", cfg["recipient"], source, output=stream)
                stream.flush()
                os.fsync(stream.fileno())
            result = restore(encrypted, key, expected=digest(source))
            path = dest / f"memini-{uuid.uuid4().hex}.age"
            if path.exists() or path.is_symlink():
                raise ValueError("Unexpected existing archive")
            encrypted.rename(path)
    record(root, cfg, dest, path)
    return {**result, "name": path.name}


def age_hours(root):
    cfg = read(root, SETTINGS)
    rows = history(root, cfg)
    if not rows:
        raise ValueError("Missing receipt")
    item = rows[0]
    age = datetime.now(timezone.utc) - datetime.fromisoformat(item["time"])
    archive = Path(cfg["destination"]) / item["name"]
    if (age.total_seconds() < 0 or not stat.S_ISREG(archive.lstat().st_mode)
            or digest(archive) != item["sha256"] or recipient(Path(cfg["identity"])) != cfg["recipient"]):
        raise ValueError("Cannot verify latest receipt")
    return age.total_seconds() / 3600


def schedule(root, cfg, args):
    executable = shutil.which("memini")
    if not executable:
        raise RuntimeError("Put the installed memini command on PATH first.")
    job = {"Label": "org.memini.backup." + cfg["id"],
           "ProgramArguments": [str(Path(executable).absolute()), "backup", "--root", str(root), "create"],
           "StartCalendarInterval": {"Hour": args.hour, "Minute": args.minute},
           "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}, "Umask": 0o077}
    installation._write(args.output.expanduser().parent, args.output.name, plistlib.dumps(job))
    return {"written": True, "loaded": False}


@contextmanager
def locked(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def run(args):
    if hasattr(args, "profile"):
        raise RuntimeError("Backups never use gateway profiles.")
    try:
        if args.action == "restore":
            if args.to and resolve(args.to).is_relative_to(resolve(args.archive).parent):
                raise RuntimeError("Restore outside the archive directory.")
            return restore(resolve(args.archive), resolve(args.identity), resolve(args.to) if args.to else None)
        root = installation.location(args.root, "local")
        check_private(root.lstat(), directory=True)
        with locked(root):
            if args.action == "configure":
                return configure(root, args)
            cfg = read(root, SETTINGS)
            if args.action == "create":
                return create(root, cfg)
            if args.action == "verify":
                return restore(resolve(args.archive), resolve(cfg["identity"]))
            if args.action == "schedule":
                return schedule(root, cfg, args)
            return {"archives": history(root, cfg)}
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, EOFError,
            zipfile.BadZipFile, OverflowError, NotImplementedError):
        raise RuntimeError("Backup operation failed. Check age, private paths, identity and store integrity.") from None
