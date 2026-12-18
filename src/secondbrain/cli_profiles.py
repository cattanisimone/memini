"""Private per-user gateway profiles. Persist references, never token values."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .agent_capture import check_private
from .agent_capture_worker import private_text
from .mcp_client import endpoint


def directory() -> Path:
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not root.is_absolute():
        raise RuntimeError("Use an absolute XDG_CONFIG_HOME.")
    return root / "memini"


def profile_name(name: str) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name):
        raise RuntimeError("Choose a profile name with 1–40 lowercase letters, digits or hyphens, starting with a letter.")
    return name


@dataclass(frozen=True)
class Profile:
    name: str
    url: str
    token_file: str | None = None

    def __post_init__(self):
        profile_name(self.name)
        connection, _ = endpoint(self.url)
        connection.close()
        if self.token_file is not None and not Path(self.token_file).is_absolute():
            raise RuntimeError("Use an absolute token path.")

    @property
    def variable(self):
        return "MEMINI_TOKEN" if self.name == "default" else "MEMINI_TOKEN_" + self.name.upper().replace("-", "_")

    def token(self) -> str:
        if self.token_file:
            try:
                value = private_text(Path(self.token_file), 32 * 1024).strip()
            except (OSError, ValueError):
                raise RuntimeError("Cannot read the profile token. Use an owner-only file (0600).") from None
        else:
            value = os.getenv(self.variable)
        if not value:
            source = "the configured token file" if self.token_file else self.variable
            raise RuntimeError(f"Provide an OAuth access token in {source} for profile {self.name}.")
        return value

    def summary(self):
        return {"name": self.name, "url": self.url, "credential": "file" if self.token_file else self.variable}


def read_profiles() -> tuple[str | None, dict[str, Profile]]:
    root = directory()
    try:
        check_private(root.lstat(), directory=True)
        data = json.loads(private_text(root / "profiles.json", 128 * 1024))
        profiles = {key: Profile(**value) for key, value in data["profiles"].items()}
        if data["current"] not in profiles and (profiles or data["current"] is not None):
            raise ValueError
        if any(k != v.name for k, v in profiles.items()):
            raise ValueError
        return data["current"], profiles
    except FileNotFoundError:
        return None, {}
    except (OSError, TypeError, KeyError, ValueError, AttributeError, RecursionError):
        raise RuntimeError("Check profiles.json, the private directory (0700) and file permissions (0600).") from None


def write_profiles(current: str | None, profiles: dict[str, Profile]):
    root = directory()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_private(root.lstat(), directory=True)
    data = {"current": current, "profiles": {key: asdict(value) for key, value in profiles.items()}}
    content = json.dumps(data, indent=2) + "\n"
    if len(content) > 128 * 1024:
        raise RuntimeError("Profile configuration exceeds 128 KiB.")
    with tempfile.NamedTemporaryFile(dir=root, mode="w", delete=False) as out:
        stage = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.replace(stage, root / "profiles.json")
        finally:
            stage.unlink(missing_ok=True)
