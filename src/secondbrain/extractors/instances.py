"""Parse declarative instances without importing code or accessing any sources."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import yaml

from .framework import instance_id


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate configuration key")
        return result


# Required and optional settings for the bundled adapters.
FIELDS = {"file-import": ({"path"}, set()), "database": ({"path"}, set()),
          "api-polling": ({"url"}, {"token_env"}), "git-snapshot": ({"repo", "path"}, set()),
          "agent-driven": ({"path"}, set())}


@dataclass(frozen=True)
class Instance:
    id: str
    type: str
    adapter: str
    options: dict
    directory: Path
    enabled: bool
    schedule: str | None
    timezone: str
    processing: dict

    def daily_time(self):
        if self.schedule is None:
            raise ValueError("No daily schedule configured")
        minute, hour = self.schedule.split()[:2]
        return int(hour), int(minute)

    def due(self, now: datetime):
        clock = now.astimezone(ZoneInfo(self.timezone))
        return self.enabled and bool(self.schedule) and (clock.hour, clock.minute) == self.daily_time()


def validate_options(kind, options):
    required, optional = FIELDS[kind]
    if (not required <= options.keys() <= required | optional
            or not all(isinstance(s, str) and s.strip() for s in options.values())):
        raise ValueError("Unexpected or missing adapter option")
    if kind == "api-polling":
        url = urlsplit(options["url"])
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.query or url.fragment or not re.fullmatch(r"[A-Z][A-Z_0-9]*", options.get("token_env", "X"))):
            raise ValueError("Expected HTTPS endpoint and optional environment variable name")
    if kind == "git-snapshot":
        path = Path(options["path"])
        if path.is_absolute() or ".." in path.parts or ":" in str(path):
            raise ValueError("Expected a repository-relative path")


def load_instances(path, *, adapters=None, providers=("codex",)):
    """Extra adapters are explicitly registered as name -> source family."""
    path = Path(path)
    config = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    if (not isinstance(config, dict) or set(config) != {"version", "extractors"}
            or type(config["version"]) is not int or config["version"] != 1
            or not isinstance(config["extractors"], list)):
        raise ValueError("Expected a version 1 extractor list")
    result = {}
    writers = set()
    for entry in config["extractors"]:
        if not isinstance(entry, dict) or entry.keys() - {
                "id", "type", "adapter", "options", "enabled", "schedule", "timezone", "processing"}:
            raise ValueError("Unexpected instance field")
        name = instance_id(entry.get("id"))
        kind = entry.get("type")
        adapter = entry.get("adapter", kind)
        options = entry.get("options", {})
        enabled = entry.get("enabled", False)
        if name in result or type(enabled) is not bool or not isinstance(options, dict):
            raise ValueError("Invalid or duplicate instance")
        if kind not in (*FIELDS, "source", "custom") or not isinstance(adapter, str):
            raise ValueError("Unknown extractor family")
        if kind == "source":
            from ..connectors.catalog import validate
            if entry.get("processing", {"mode": "deterministic"}) != {"mode": "deterministic"}:
                raise ValueError("Configure selection within the source")
            targets = validate(adapter, options)
            if enabled:
                if writers & targets:
                    raise ValueError("Multiple writers for one source")
                writers.update(targets)
        elif adapter == kind and kind in FIELDS:
            validate_options(kind, options)
        elif adapter in FIELDS or (adapters or {}).get(adapter) != kind:
            raise ValueError("Unregistered adapter for this family")
        schedule = entry.get("schedule")
        if schedule is not None and (not isinstance(schedule, str) or not re.fullmatch(
                r"(?:[0-5]?\d) (?:[01]?\d|2[0-3]) \* \* \*", schedule)):
            raise ValueError("Expected a daily minute and hour")
        zone = entry.get("timezone", "UTC")
        ZoneInfo(zone)
        processing = entry.get("processing", {"mode": "deterministic"})
        if not isinstance(processing, dict) or (processing != {"mode": "deterministic"} and not (
                processing.get("mode") == "ai-assisted" and isinstance(processing.get("provider"), str)
                and processing["provider"] in providers
                and processing.keys() <= {"mode", "provider", "prompt"}
                and isinstance(processing.get("prompt", ""), str))):
            raise ValueError("Invalid processing or unregistered AI provider")
        result[name] = Instance(name, kind, adapter, options, path.resolve().parent, enabled,
                                schedule, zone, processing)
    return result
