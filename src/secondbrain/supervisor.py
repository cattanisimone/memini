"""Render macOS LaunchAgents or run one foreground job with its private settings."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

JOBS = ("dreamer", "indexer")
PREFIX = "com.memini."
DEFAULT_STATE = Path.home() / "Library" / "Application Support" / "Memini"
DEFAULT_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def private_settings(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError(f"{path} must be a regular file owned by you with mode 0600")
        settings = json.load(handle)
    if not isinstance(settings, dict) or not all(
        isinstance(key, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
        and isinstance(value, str) and "\x00" not in value for key, value in settings.items()
    ):
        raise ValueError("the settings file must be a JSON object of environment strings")
    return settings


def run_job(job: str, config: Path, state: Path, *, dry_run: bool = False, interpreter: Path | None = None) -> int:
    if job not in JOBS:
        raise ValueError("Invalid worker")
    if dry_run and job != "dreamer":
        raise ValueError("Only Dreamer supports a dry run")
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    env = {**os.environ, **private_settings(config)}
    env = {k: v for k, v in env.items() if not k.startswith("MEMINI_TOKEN")}
    command = [sys.executable] if interpreter is None else [str(interpreter), "-I"]
    with (state / f"supervisor-{job}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if interpreter is not None:
                raise RuntimeError(f"{job} is already running.") from None
            print(f"{job} is already running", file=sys.stderr)
            return 0
        # The child retains the advisory lock if the supervisor itself is interrupted.
        result = subprocess.run(
            [*command, "-m", f"secondbrain.{job}"] + (["--dry-run"] if dry_run else []), env=env,
            cwd=state if interpreter is not None else None,
            stdin=subprocess.DEVNULL, pass_fds=(lock.fileno(),), check=False,
        )
        return result.returncode if result.returncode >= 0 else 128 - result.returncode


def render(job: str, interval: int, config: Path, state: Path) -> bytes:
    if interval < 1:
        raise ValueError("interval must be a positive number of seconds")
    return plistlib.dumps({
        "Label": PREFIX + job,
        "ProgramArguments": [sys.executable, "-m", "secondbrain.supervisor", "run", job,
                             "--config", str(config), "--state", str(state)],
        "EnvironmentVariables": {"PATH": DEFAULT_PATH},
        "RunAtLoad": True, "StartInterval": interval, "ProcessType": "Background",
        "WorkingDirectory": str(state), "Umask": 0o077,
        "StandardOutPath": str(state / f"{job}.log"),
        "StandardErrorPath": str(state / f"{job}.error.log"),
    }, sort_keys=False)


def configure(config: Path, state: Path, output: Path, intervals: dict[str, int]) -> None:
    private_settings(config)
    plists = {job: render(job, seconds, config, state) for job, seconds in intervals.items()}
    for directory in (state, output):
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    for job, content in plists.items():
        dest = output / f"{PREFIX}{job}.plist"
        with tempfile.NamedTemporaryFile(dir=output, delete=False) as handle:
            stage = Path(handle.name)
            try:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(stage, dest)
            finally:
                stage.unlink(missing_ok=True)
        print(dest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run one job with its private environment")
    run.add_argument("job", choices=(*JOBS, "ideator"))
    setup = commands.add_parser("configure", help="write the two LaunchAgent property lists")
    setup.add_argument("--dream-interval", type=int, required=True, metavar="SECONDS")
    setup.add_argument("--index-interval", type=int, required=True, metavar="SECONDS")
    setup.add_argument("--output", type=Path, default=Path.home() / "Library" / "LaunchAgents")
    for command in (run, setup):
        command.add_argument("--config", type=Path, required=True, help="private JSON settings file")
        command.add_argument("--state", type=Path, default=DEFAULT_STATE)
    args = parser.parse_args(argv)
    config, state = args.config.expanduser().resolve(), args.state.expanduser().resolve()
    os.umask(0o077)
    try:
        if args.command == "configure":
            configure(config, state, args.output.expanduser().resolve(),
                      {"dreamer": args.dream_interval, "indexer": args.index_interval})
            return 0
        return run_job(args.job, config, state)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"secondbrain scheduler: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
