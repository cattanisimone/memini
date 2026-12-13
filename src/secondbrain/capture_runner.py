"""Run one capture drain, optionally renewing its dedicated OAuth writer token."""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import time
from urllib import error, parse, request

from .agent_capture import main as capture_main
from .agent_capture_worker import private_text


class TokenError(RuntimeError):
    """Report a credential setup problem without including a request or response body."""


def atomic_text(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        stage = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            stage.unlink(missing_ok=True)
            raise
    try:
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request_token(settings):
    endpoint = settings["token_endpoint"]
    uri = parse.urlsplit(endpoint)
    if uri.scheme != "https" or not uri.hostname or uri.username or uri.password or uri.fragment:
        raise TokenError("Use the issuer's HTTPS token endpoint")
    secret = private_text(Path(settings["client_secret_file"]), 65536).strip()
    if not secret or not settings["client_id"]:
        raise TokenError("Missing OAuth client credentials")
    form = {"grant_type": "client_credentials", "scope": "brain:capture"}
    for key in ("resource", "audience"):
        if settings.get(key):
            form[key] = settings[key]
    # OAuth client_secret_basic escapes each component before Basic encoding.
    cred = parse.quote_plus(settings["client_id"]) + ":" + parse.quote_plus(secret)
    auth = base64.b64encode(cred.encode()).decode("ascii")
    req = request.Request(endpoint, data=parse.urlencode(form).encode(), headers={
        "Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    })
    try:
        with request.build_opener(NoRedirect()).open(req, timeout=12) as result:
            data = result.read(65537)
    except (error.URLError, OSError):
        raise TokenError("Writer OAuth token request failed") from None
    if len(data) > 65536:
        raise TokenError("Writer token response exceeded size limit")
    try:
        reply = json.loads(data)
        token = reply["access_token"]
        lifetime = float(reply["expires_in"])
        if (str(reply["token_type"]).lower() != "bearer" or not isinstance(token, str)
                or not token or any(ord(c) < 33 or ord(c) >= 127 for c in token)
                or not math.isfinite(lifetime) or lifetime <= 0):
            raise ValueError
        if "scope" in reply and "brain:capture" not in reply["scope"].split():
            raise ValueError
    except (TypeError, KeyError, ValueError, AttributeError):
        raise TokenError("Issuer returned an unusable writer token") from None
    return token, lifetime


def renew(config, now=time.time, acquire=request_token):
    if "oauth" not in config:
        return
    path = Path(config["token_file"])
    settings = config["oauth"]
    if not path.is_absolute() or not isinstance(settings, dict):
        raise TokenError("Check capture token path and OAuth settings")
    state_path = path.with_name(path.name + ".expiry.json")
    key = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    stamp = now()
    try:
        saved = json.loads(private_text(state_path, 65536))
        token = private_text(path, 65536).strip()
        if (saved["key"] == key and stamp < float(saved["refresh_at"])
                and saved["token_hash"] == hashlib.sha256(token.encode()).hexdigest()):
            return
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    token, ttl = acquire(settings)
    atomic_text(path, token + "\n")
    atomic_text(state_path, json.dumps({
        "key": key, "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "refresh_at": stamp + ttl - min(60.0, ttl / 5),
    }) + "\n")


def run_once(config_path):
    settings = json.loads(private_text(config_path, 65536))
    # launchd serializes launches of a label. The lock also covers manual invocations.
    lock_path = config_path.with_name(config_path.name + ".worker.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        renew(settings)
        return capture_main(["drain", "--config", str(config_path)])


def render(config_path, interval, state_dir=None):
    if interval < 1:
        raise ValueError("Interval must be positive")
    item = {
        "Label": "com.memini.agent-capture",
        "ProgramArguments": [sys.executable, "-I", "-m", "secondbrain.capture_runner", "run",
                             "--config", str(config_path)],
        "RunAtLoad": True, "StartInterval": interval, "ProcessType": "Background", "Umask": 0o077,
    }
    if state_dir:
        item["EnvironmentVariables"] = {"BRAIN_CAPTURE_STATE_DIR": str(state_dir)}
    return plistlib.dumps(item, sort_keys=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_subparsers(dest="cmd", required=True)
    run = choices.add_parser("run", help="renew credentials if needed, then drain once")
    plist = choices.add_parser("plist", help="write a macOS LaunchAgent to stdout")
    plist.add_argument("--interval", type=int, default=60, help="seconds between drains")
    plist.add_argument("--state-dir", type=Path, help="match any state location used by hooks")
    for item in (run, plist):
        item.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = args.config.expanduser().absolute()
        if args.cmd == "plist":
            state = args.state_dir.expanduser().resolve() if args.state_dir else None
            sys.stdout.buffer.write(render(config, args.interval, state))
            return 0
        return run_once(config)
    except (OSError, KeyError, TypeError, ValueError, TokenError) as exc:
        # Some transport/configuration errors contain URLs or secrets.
        print(f"Capture worker could not start ({type(exc).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
