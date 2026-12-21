"""Owner decisions for explicit local exports. No remote writers or model calls."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile
import tomllib
import unicodedata

import yaml

from . import backup, installation
from .agent_capture import check_private
from .agent_capture_redaction import redact_text
from .dreamer_policy import checked_classification
from .local_store import LocalStore

POLICY = "policy.toml"
LABELS = "classifications.json"
DIMENSIONS = ("sensitivity", "ownership")
BLOCK = re.compile(
    r"(?i)(?:[a-z][\w+.-]*://|www\.|[\w.+-]+@[\w.-]+|(?:\d{1,3}\.){3}\d{1,3}\b"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|(?:^|[\s(])(?:wiki|mcp|raw)/|\]\s*\(|\[\[|<!--"
    r"|\b[0-9a-f]{40,64}\b|\[\^|(?:^|\s)(?:/|~[/\\])\w+[/\\])"
)


def arguments(command, commands):
    mark = command(commands, "classify", "attach an owner decision to one revision of a local Wiki page")
    mark.add_argument("--root", type=Path)
    mark.add_argument("--page", required=True)
    mark.add_argument("--revision", required=True, help="current Wiki commit")
    for dimension in DIMENSIONS:
        mark.add_argument("--" + dimension, required=True)
    export = command(commands, "export", "preview or approve classified plain text for one configured folder")
    export.add_argument("--root", type=Path)
    export.add_argument("--target", required=True, help="name in the instance policy")
    action = export.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="counts and approval digest only (default)")
    action.add_argument("--review", action="store_true", help="write the required preview inside the private root")
    action.add_argument("--approve", metavar="DIGEST", help="publish this exact proposal")


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def load(root):
    path = root / POLICY
    check_private(path.lstat())
    if path.stat().st_size > 65536:
        raise ValueError("Oversized policy")
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    if (type(cfg.get("format")) is not int or cfg["format"] != 1
            or set(cfg) - {"format", "targets", "deny_terms", "model_providers"}):
        raise ValueError("Unsupported policy")
    terms, providers = cfg.get("deny_terms", []), cfg.get("model_providers", [])
    if (not isinstance(terms, list) or not all(isinstance(t, str) and t.strip() for t in terms)
            or not isinstance(providers, list) or any(p not in ("claude", "codex") for p in providers)):
        raise ValueError("Invalid terms or provider list")
    targets = cfg.get("targets", {})
    if not isinstance(targets, dict):
        raise ValueError("Invalid targets")
    for name, spec in targets.items():
        if (not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name) or not isinstance(spec, dict)
                or set(spec) != {"directory", *DIMENSIONS} or not Path(spec["directory"]).is_absolute()):
            raise ValueError("Invalid target")
        checked_classification({k: spec[k] for k in DIMENSIONS})
    return cfg


def input_strings(value):
    """Match original keys and values before JSON escaping adds backslashes."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from input_strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from input_strings(child)
    else:
        yield str(value)


def check_model(provider, payload, guidance=""):
    """An instance policy blocks subscription calls unless the owner trusted this provider."""
    instance = os.getenv("BRAIN_INSTANCE_FILE")
    if not instance:
        return
    root = Path(instance).expanduser().resolve().parent
    if not os.path.lexists(root / POLICY):
        return
    try:
        cfg = load(root)
        terms = [normalized(term.strip()) for term in cfg.get("deny_terms", [])]
        if provider in cfg.get("model_providers", []) and not any(
                term in text for text in map(normalized, input_strings((payload, guidance))) for term in terms):
            return
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    raise RuntimeError("The instance policy blocked this model request.")


def blocked(text, terms):
    """Match literal private terms, recognizable secrets and common contact or source identifiers."""
    if redact_text(text) != text:
        return True
    text = normalized(text)
    if (not text.strip() or BLOCK.search(text) or redact_text(text) != text
            or any(normalized(t.strip()) in text for t in terms)
            or any(unicodedata.category(c) in {"Cf", "Cc"} and c not in "\t\n" for c in text)):
        return True
    for candidate in re.findall(r"[0-9a-f:]{2,}", text):
        if candidate.count(":") >= 2:
            try:
                ipaddress.IPv6Address(candidate)
                return True
            except ValueError:
                continue
    return False


def excerpt(body):
    from .dreamer_publish import MANAGED_END, MANAGED_START
    lines = []
    for line in body.splitlines():
        if line in (MANAGED_START, MANAGED_END) or re.match(r"^\[\^[^]]+\]:", line):
            continue
        line = re.sub(r"\[\^[A-Za-z0-9._:/#@+-]+\]", "", line).rstrip()
        if line == "Source":
            continue
        if line.startswith("> "):
            line = re.sub(r"\\([\\\x60*_\[\]()<>#!|~])", r"\1", line[2:])
        lines.append(line)
    return "\n".join(lines).strip() + "\n"


def eligible(store, view, labels, spec, terms):
    """Use only the current, withdrawal-filtered view and propagate refusals to dependents."""
    # Resolve citation patterns only after the local CLI has selected its own source URL.
    from .wiki_index import split_frontmatter
    candidates = {}
    for path, page in view.pages.items():
        if page["type"] in ("index", "person", "todo") or path.startswith(("wiki/people/", "wiki/todos/")):
            continue
        raw = store.read(path, view.revision)
        meta, body = split_frontmatter(raw.decode("utf-8"))
        try:
            values = checked_classification(meta.get("classification", {}))
            mark = labels.get(path)
            if mark and mark["blob"] == view.tree[path]:
                for dim, tags in checked_classification(mark["classification"]).items():
                    values.setdefault(dim, []).extend(tags)
        except (ValueError, KeyError, TypeError):
            continue
        if any(not values.get(dim) or not set(values[dim]) <= set(spec[dim]) for dim in DIMENSIONS):
            continue
        text = excerpt(body)
        if not blocked(text, terms):
            candidates[path] = text
    while True:
        valid = set(candidates) | {view.pages[p]["id"] for p in candidates}
        rejected = [p for p in candidates if not set(view.pages[p]["depends_on"]) <= valid]
        if not rejected:
            return candidates
        for path in rejected:
            del candidates[path]


def publish(directory, token, texts, unchanged, *, check_only=False):
    target = directory / ("memini-" + token)
    files = {f"note-{i:04}.txt": text.encode("utf-8") for i, text in enumerate(texts, 1)}
    if target.is_symlink():
        raise ValueError("Unsafe target")
    if check_only or target.exists():
        check_private(target.lstat(), directory=True)
        if ({p.name for p in target.iterdir()} != set(files)
                or any((target / n).is_symlink() or not (target / n).is_file()
                       or (target / n).read_bytes() != content for n, content in files.items())):
            raise ValueError("Existing output changed")
        return 0
    if not unchanged():
        raise ValueError("Stale approval")
    with tempfile.TemporaryDirectory(dir=directory, prefix=".export-") as work:
        folder = Path(work) / "notes"
        folder.mkdir(mode=0o700)
        for name, content in files.items():
            installation._write(folder, name, content)
        if not unchanged():
            raise ValueError("Stale approval")
        target.mkdir(mode=0o700)
        folder.rename(target)
    return len(files)


def execute(root, args):
    from .indexer import read_snapshot

    wiki = LocalStore(root, "wiki")
    head = wiki.head()
    view = read_snapshot(wiki, head, {})
    labels = backup.read(root, LABELS) if os.path.lexists(root / LABELS) else {}
    if args.command == "classify":
        if args.revision != head or args.page not in view.pages:
            raise ValueError("Check page and revision")
        values = checked_classification({dim: [getattr(args, dim)] for dim in DIMENSIONS})
        labels[args.page] = {"blob": view.tree[args.page], "classification": values}
        if wiki.head() != head:
            raise ValueError("Wiki moved")
        if len(json.dumps(labels).encode()) > 1024 * 1024:
            raise ValueError("Classification store full")
        backup.save(root, LABELS, labels)
        return {"classified": True, "revision": head}
    cfg = load(root)
    spec = cfg["targets"][args.target]
    dest = backup.resolve(spec["directory"])
    if root.is_relative_to(dest) or dest.is_relative_to(root):
        raise ValueError("Keep the target separate")
    backup.outside_git(dest)
    check_private(dest.lstat(), directory=True)
    notes = eligible(wiki, view, labels, spec, cfg.get("deny_terms", []))
    texts = [notes[path] for path in sorted(notes)]
    material = [head, args.target, str(dest), cfg, labels, notes]
    token = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()

    def unchanged():
        current = backup.read(root, LABELS) if os.path.lexists(root / LABELS) else {}
        return (head == wiki.head() and labels == current and cfg == load(root)
                and dest == backup.resolve(spec["directory"]))
    if not unchanged() or (args.approve is not None and args.approve != token):
        raise RuntimeError("Approval changed. Review the export again.")
    report = {"approval": token, "eligible": len(notes), "excluded": len(view.pages) - len(notes),
              "published": 0}
    if notes and (args.review or args.approve):
        if args.approve:
            publish(root, token, texts, unchanged, check_only=True)
        count = publish(root if args.review else dest, token, texts, unchanged)
        report["reviewed" if args.review else "published"] = count
    return report


def run(args):
    if hasattr(args, "profile"):
        raise RuntimeError("Classification and export use a local instance only.")
    try:
        root = installation.location(args.root, "local")
        installation.load(root, "local")
        with backup.locked(root):
            return execute(root, args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, RuntimeError, yaml.YAMLError):
        raise RuntimeError("Export policy check failed. Verify the policy, target, labels and revision.") from None
