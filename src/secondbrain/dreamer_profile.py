"""Load opt-in agent preferences. No code, templates or nested includes."""
from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Profile:
    page_limit: int = 6
    review_when_idle: bool = True
    guidance: str = field(default="", repr=False)
    ideator: str = field(default="", repr=False)
    reviewer: str = field(default="", repr=False)

    def fingerprint(self, instructions):
        material = f"{self.page_limit}\0{self.review_when_idle}\0{instructions}\0{self.guidance}"
        return hashlib.sha256(material.encode()).hexdigest()


def read_text(path, limit):
    if not path.is_file():
        raise ValueError("Expected a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not data.strip() or len(data) > limit or b"\0" in data:
        raise ValueError("Invalid file length or contents")
    return data.decode("utf-8")


def load(path=None, *, page_limit=None):
    settings, other = {}, {}
    if path is not None:
        path = Path(path).resolve(strict=True)
        config = tomllib.loads(read_text(path, 65536))
        version = config.get("format", 1)
        agents = config.get("agents", {})
        if type(version) is not int or version != 1 or not isinstance(agents, dict) or set(agents) - {"dreamer", "ideator", "reviewer"}:
            raise ValueError("Unsupported instance format or agent")
        for key in ("ideator", "reviewer"):
            opts = agents.get(key, {})
            if not isinstance(opts, dict) or set(opts) - {"guidance_file"}:
                raise ValueError("Unexpected idea agent settings")
            other[key] = guidance_for(opts, path)
        settings = agents.get("dreamer", {})
        if not isinstance(settings, dict) or set(settings) - {"page_limit", "review_when_idle", "guidance_file"}:
            raise ValueError("Unexpected Dreamer settings")
    limit = settings.get("page_limit", 6)
    idle = settings.get("review_when_idle", True)
    if type(idle) is not bool or type(limit) is not int or not 2 <= limit <= 16:
        raise ValueError("Invalid Dreamer options")
    if page_limit is not None:
        if type(page_limit) is not int or not 2 <= page_limit <= 16:
            raise ValueError("Invalid Dreamer page limit")
        limit = page_limit
    return Profile(limit, idle, guidance_for(settings, path), **other)


def guidance_for(settings, path):
    guidance = ""
    if "guidance_file" in settings:
        name = settings["guidance_file"]
        if not isinstance(name, str) or Path(name).is_absolute() or Path(name).suffix != ".md" or ".." in Path(name).parts:
            raise ValueError("Expected a relative Markdown path")
        file = (path.parent / name).resolve(strict=True)
        if not file.is_relative_to(path.parent) or file.suffix != ".md":
            raise ValueError("Guidance must stay inside the instance")
        guidance = read_text(file, 4096).strip()
        if not guidance:
            raise ValueError("Empty guidance")
    return guidance
