"""Configure and run native services for the Mac deployment (Python 3.11+)."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import plistlib
from pathlib import Path
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
import uuid
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RUNTIME = HERE / ".runtime"
PATH_DEFAULT = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def write_file(path: Path, content: str, mode: int = 0o600) -> None:
    with open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, mode)) as out:
        out.write(content)
    path.chmod(mode)


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def valid_url(value: str, *, allow_loopback: bool = False) -> str:
    parsed = urlsplit(value)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.fragment
            or "*" in value or any(c.isspace() for c in value)):
        raise ValueError(f"Invalid URL: {value!r}")
    if parsed.scheme != "https" and not (
        allow_loopback and parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1", "localhost"}
    ):
        raise ValueError("Use HTTPS; HTTP is supported only for loopback callback URLs")
    return value


def repo_slug(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*/[a-zA-Z0-9_.-]+", value):
        raise ValueError(f"Expected owner/repository, got {value!r}")
    return value


def scope(name: str) -> dict:
    return {"name": name, "protocol": "openid-connect", "attributes": {"include.in.token.scope": "true"}}


def oauth_client(client_id: str, secret: str, audience: str, scopes: list[str], callbacks: list[str]) -> dict:
    return {
        "clientId": client_id, "enabled": True, "protocol": "openid-connect",
        "publicClient": False, "clientAuthenticatorType": "client-secret", "secret": secret,
        "standardFlowEnabled": bool(callbacks), "serviceAccountsEnabled": not callbacks,
        "directAccessGrantsEnabled": False, "implicitFlowEnabled": False,
        "redirectUris": callbacks, "webOrigins": [],
        "attributes": {"pkce.code.challenge.method": "S256"} if callbacks else {},
        "defaultClientScopes": scopes, "optionalClientScopes": [],
        "protocolMappers": [{
            "name": "brain-subject", "protocol": "openid-connect",
            "protocolMapper": "oidc-sub-mapper",
            "config": {"access.token.claim": "true", "introspection.token.claim": "true"},
        }, {
            "name": "brain-resource-audience", "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {"included.custom.audience": audience, "access.token.claim": "true", "id.token.claim": "false"},
        }],
    }


def initialize(args: argparse.Namespace, runtime: Path = RUNTIME) -> None:
    """Stage atomically. Never reset passwords behind an existing volume."""
    if runtime.exists():
        raise ValueError(f"{runtime} already exists. Reuse its settings and secrets.")
    raw, wiki = repo_slug(args.raw_repo), repo_slug(args.wiki_repo)
    if raw.lower() == wiki.lower():
        raise ValueError("Choose distinct raw and wiki repositories")
    audience = valid_url(args.mcp_url)
    auth_origin = valid_url(args.auth_origin).rstrip("/")
    if urlsplit(auth_origin).path or urlsplit(auth_origin).query:
        raise ValueError("Use an HTTPS origin as --auth-origin")
    if urlsplit(audience).hostname == urlsplit(auth_origin).hostname:
        raise ValueError("The included tunnel configuration uses two separate hostnames")
    if urlsplit(audience).query or urlsplit(audience).path != "/mcp":
        raise ValueError("Use the configured HTTPS host followed by /mcp")
    callbacks = [valid_url(uri, allow_loopback=True) for uri in args.redirect_uri]
    key = Path(args.private_key_file).expanduser().resolve(strict=True)
    if not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Set the GitHub App PEM to mode 0600 and supply its absolute path")
    if args.app_id <= 0 or args.installation_id <= 0:
        raise ValueError("GitHub App and installation IDs must be positive integers")

    values = {name: secrets.token_urlsafe(48) for name in (
        "DB_ADMIN_PASSWORD", "INDEXER_PASSWORD", "REST_PASSWORD", "AUTH_DB_PASSWORD",
        "AUTH_ADMIN_PASSWORD", "REST_JWT_SECRET",
    )}
    values["AUTH_ORIGIN"] = auth_origin
    read_client_secret = secrets.token_urlsafe(48)
    smoke_secret = secrets.token_urlsafe(48)
    owner_password = secrets.token_urlsafe(24)
    owner_subject = str(uuid.uuid4())
    embedding_token = secrets.token_urlsafe(48)
    app_scopes = ["brain:read", "brain:capture"] if args.allow_capture else ["brain:read"]
    settings = {
        "mcp_url": audience, "auth_origin": auth_origin, "raw_repo": raw, "wiki_repo": wiki,
        "app_id": str(args.app_id), "installation_id": str(args.installation_id),
        "private_key_file": str(key),
    }
    realm = {
        "realm": "brain", "enabled": True, "sslRequired": "external",
        "registrationAllowed": False, "accessTokenLifespan": 900,
        "clientScopes": [scope("brain:read"), scope("brain:capture")],
        "clients": [
            oauth_client("brain-client", read_client_secret, audience, app_scopes, callbacks),
            oauth_client("brain-smoke", smoke_secret, audience, ["brain:read"], []),
        ],
        "users": [{"id": owner_subject, "username": "brain-owner", "enabled": True, "email": "owner@localhost.invalid",
                   "emailVerified": True, "firstName": "Brain", "lastName": "Owner",
                   "credentials": [{"type": "password", "value": owner_password, "temporary": True}]}],
    }
    writer_secret = None
    if getattr(args, "capture_worker", False):
        writer_secret = secrets.token_urlsafe(48)
        realm["clients"].append(oauth_client(
            "brain-capture-worker", writer_secret, audience, ["brain:capture"], []))
    common = {
        "BRAIN_RAW_REPO": raw, "BRAIN_WIKI_REPO": wiki, "BRAIN_GIT_BRANCH": "main",
        "BRAIN_DREAM_PROVIDER": "codex", "BRAIN_DREAM_MODEL": "gpt-6.2-sol",
        "BRAIN_GITHUB_APP_ID": str(args.app_id), "BRAIN_GITHUB_INSTALLATION_ID": str(args.installation_id),
        "BRAIN_GITHUB_PRIVATE_KEY_FILE": str(key),
        "BRAIN_DATABASE_URL": f"postgresql://brain_indexer:{values['INDEXER_PASSWORD']}@127.0.0.1:55432/brain",
        "BRAIN_EMBEDDING_TOKEN": embedding_token,
    }
    if args.allow_capture:
        common["BRAIN_FORGET_WRITERS"] = hashlib.sha256(
            (auth_origin + "/realms/brain\n" + owner_subject).encode()
        ).hexdigest()
    # Keep writable state out of the checkout except the private, ignored runtime directory.
    stage = Path(tempfile.mkdtemp(prefix=".brain-setup-", dir=runtime.parent))
    try:
        write_file(stage / "compose.env", "".join(f"{k}={v}\n" for k, v in values.items()))
        write_file(stage / "settings.json", json_text(settings))
        write_file(stage / "jobs.json", json_text(common))
        write_file(stage / "client.secret", read_client_secret + "\n")
        write_file(stage / "smoke.secret", smoke_secret + "\n")
        write_file(stage / "owner.password", owner_password + "\n")
        if writer_secret:
            write_file(stage / "capture-worker.secret", writer_secret + "\n")
            write_file(stage / "capture.json", json_text({
                "roots": {}, "mcp_url": audience, "token_file": str(runtime.resolve() / "capture.token"),
                "oauth": {"token_endpoint": auth_origin + "/realms/brain/protocol/openid-connect/token",
                          "client_id": "brain-capture-worker",
                          "client_secret_file": str(runtime.resolve() / "capture-worker.secret")},
            }))
        # Keycloak's container user needs read access; parent directory is 0700.
        write_file(stage / "brain-realm.json", json_text(realm), 0o644)
        stage.rename(runtime)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def load_config(runtime: Path = RUNTIME) -> tuple[dict, dict, dict]:
    for path in (runtime, runtime / "settings.json", runtime / "jobs.json", runtime / "compose.env"):
        if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise ValueError(f"Refusing group/world-accessible configuration: {path}")
    values = dict(line.split("=", 1) for line in (runtime / "compose.env").read_text().splitlines() if line)
    return (json.loads((runtime / "settings.json").read_text()),
            json.loads((runtime / "jobs.json").read_text()), values)


def reader_token(secret: str) -> str:
    """A read-only service credential on loopback, independent of expiring client OAuth tokens."""
    def encoded(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")
    now = int(time.time())
    header = encoded(b'{"alg":"HS256","typ":"JWT"}')
    payload = encoded(json.dumps({"role": "brain_reader", "aud": "brain-local-postgrest",
                                 "iat": now}).encode())
    signing_input = header + b"." + payload
    signature = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + encoded(signature)).decode()


def mcp_env(settings: dict, common: dict, values: dict) -> dict:
    env = {
        "BRAIN_MCP_URL": settings["mcp_url"], "BRAIN_OAUTH_AUDIENCE": settings["mcp_url"],
        "BRAIN_OAUTH_ISSUER": settings["auth_origin"] + "/realms/brain",
        "BRAIN_OAUTH_JWKS_URL": "http://127.0.0.1:51808/realms/brain/protocol/openid-connect/certs",
        "BRAIN_GITHUB_APP_ID": common["BRAIN_GITHUB_APP_ID"],
        "BRAIN_GITHUB_INSTALLATION_ID": common["BRAIN_GITHUB_INSTALLATION_ID"],
        "BRAIN_GITHUB_PRIVATE_KEY": Path(common["BRAIN_GITHUB_PRIVATE_KEY_FILE"]).read_text(),
        "BRAIN_RAW_REPO": common["BRAIN_RAW_REPO"], "BRAIN_WIKI_REPO": common["BRAIN_WIKI_REPO"],
        "BRAIN_GIT_BRANCH": common.get("BRAIN_GIT_BRANCH", "main"),
        "BRAIN_FORGET_WRITERS": common.get("BRAIN_FORGET_WRITERS", ""),
        "BRAIN_ALLOWED_ORIGINS": common.get("BRAIN_ALLOWED_ORIGINS", ""),
        "BRAIN_POSTGREST_URL": "http://127.0.0.1:53000",
        "BRAIN_POSTGREST_TOKEN": reader_token(values["REST_JWT_SECRET"]),
        "BRAIN_EMBED_URL": "http://127.0.0.1:8081/embed",
        "BRAIN_EMBED_TOKEN": common["BRAIN_EMBEDDING_TOKEN"],
    }
    for name in ("BRAIN_PROJECT_GITHUB_APP_ID", "BRAIN_PROJECT_GITHUB_INSTALLATION_ID",
                 "BRAIN_STORE_IDS", "BRAIN_PROJECT_OWNER", "BRAIN_PROJECT_EXCLUDE_REPOS", "BRAIN_SOURCE_REPO"):
        if name in common:
            env[name] = common[name]
    if "BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE" in common:
        path = Path(common["BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE"])
        if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("Project reader PEM must be a private regular file at an absolute path")
        env["BRAIN_PROJECT_GITHUB_PRIVATE_KEY"] = path.read_text()
    return env


def run(component: str, extras: list[str], runtime: Path = RUNTIME) -> None:
    settings, common, values = load_config(runtime)
    env = dict(os.environ)
    env.setdefault("PATH", PATH_DEFAULT)
    if component in {"mcp", "encoder"}:
        # These servers do not need the owner's CLI session or the index writer's credentials.
        permitted = {"PATH", "HOME", "USER", "LOGNAME", "LANG", "TMPDIR", "DENO_DIR",
                     "XDG_CACHE_HOME", "SSL_CERT_FILE", "HF_HOME", "HF_HUB_OFFLINE",
                     "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"}
        env = {key: value for key, value in env.items() if key in permitted or key.startswith("LC_")}
    if component == "mcp":
        if extras:
            raise ValueError("The MCP entry accepts no extra command-line options")
        env.update(mcp_env(settings, common, values))
        deno = shutil.which("deno", path=env["PATH"])
        if not deno:
            raise ValueError("Deno 2 is required for the local MCP server")
        argv = [deno, "run", "--allow-net", "--allow-env", str(HERE / "serve.ts")]
    else:
        if component == "encoder":
            env.update({k: v for k, v in common.items() if k.startswith("BRAIN_EMBEDDING_")})
        else:
            env.update(common)
        module = "secondbrain.embeddings" if component == "encoder" else f"secondbrain.{component}"
        argv = [sys.executable, "-m", module, *extras]
    os.execvpe(argv[0], argv, env)


def launch_agents(directory: Path, runtime: Path = RUNTIME) -> None:
    load_config(runtime)
    directory = directory.expanduser()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("mcp", "encoder"):
        label = "dev.memini.local." + name
        payload = plistlib.dumps({
            "Label": label,
            "ProgramArguments": [sys.executable, str(HERE / "manage.py"), "run", name],
            "WorkingDirectory": str(ROOT), "EnvironmentVariables": {"PATH": PATH_DEFAULT},
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
            "StandardOutPath": str(runtime / (name + ".log")),
            "StandardErrorPath": str(runtime / (name + ".err.log")),
        })
        dest = directory / (label + ".plist")
        if dest.exists():
            if dest.read_bytes() != payload:
                raise ValueError(f"{dest} already exists with different settings")
        else:
            write_file(dest, payload.decode())
        print(dest)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    for arg in ("mcp-url", "auth-origin", "private-key-file", "raw-repo", "wiki-repo"):
        init.add_argument("--" + arg, required=True)
    for arg in ("app-id", "installation-id"):
        init.add_argument("--" + arg, required=True, type=int)
    init.add_argument("--redirect-uri", action="append", required=True)
    init.add_argument("--allow-capture", action="store_true", help="Grant brain:capture to brain-client")
    init.add_argument("--capture-worker", action="store_true", help="Create a dedicated capture-only service account")
    service = commands.add_parser("launch-agents", help="Write plist files for local MCP and encoder")
    service.add_argument("--directory", type=Path, default=RUNTIME / "agents")
    runner = commands.add_parser("run")
    runner.add_argument("component", choices=("mcp", "encoder", "dreamer", "indexer", "ingest"))
    runner.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize(args)
            print(f"Configuration ready in {RUNTIME}. Secrets were written to private files.")
        elif args.command == "launch-agents":
            launch_agents(args.directory)
        else:
            run(args.component, args.arguments)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Local setup: {error}\n")


if __name__ == "__main__":
    main()
