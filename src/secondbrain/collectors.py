"""Fixed local readers. No plugins from config, accounts, remote calls or scheduled jobs."""
import hashlib
import json
import os
import stat

from .agent_capture import check_private
from .installation import _write, load, location
from .local import capture
from .local_store import LocalStore

CATALOG = {
    "text": ("One UTF-8 note", (".txt", ".md")),
    "whatsapp": ("Selected text transcript, all speakers", (".txt",)),
    "chatgpt": ("Your text on one conversation's active branch", (".json",)),
    "mail": ("Plain body only, requires the optional Mail package", (".eml",)),
}
MAX_BYTES = 2 * 1024 * 1024


def available(name):
    if name != "mail":
        return True
    try:
        from memini_collector_mail import exported_note
        return callable(exported_note)
    except ImportError:
        return False


def enabled(root, name):
    marker = root / f"collector-{name}.json"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return False
    check_private(info)
    if info.st_size > 128 or marker.read_bytes() != b'{"enabled":true}\n':
        raise ValueError("Invalid collector marker")
    return True


def catalog(root):
    return [{"name": name, "description": desc, "installed": available(name),
             "enabled": enabled(root, name)} for name, (desc, _) in CATALOG.items()]


def chat_text(data):
    doc = json.loads(data)
    if isinstance(doc, list):
        doc, = doc
    nodes = doc["mapping"]
    current = doc["current_node"]
    seen, notes = set(), []
    while current is not None:
        if not isinstance(current, str) or current in seen:
            raise ValueError("Invalid conversation branch")
        seen.add(current)
        node = nodes[current]
        message = node.get("message")
        if (message and message["author"]["role"] == "user"
                and not (message.get("metadata") or {}).get("is_visually_hidden_from_conversation")):
            content = message["content"]
            if content.get("content_type") == "text":
                parts = content["parts"]
                if not isinstance(parts, list):
                    raise ValueError("Invalid text message")
                notes.extend(p for p in reversed(parts) if isinstance(p, str))
        current = node["parent"]
    return "\n\n".join(reversed(notes))


def selected(name, path):
    path = path.expanduser()
    if path.suffix.lower() not in CATALOG[name][1] or not stat.S_ISREG(path.lstat().st_mode):
        raise RuntimeError("Select one regular export file with the expected extension.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise RuntimeError("Select a regular file.")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError("Select a single export of at most 2 MiB.")
    try:
        if name == "chatgpt":
            text = chat_text(data)
        elif name == "mail":
            from memini_collector_mail import exported_note
            text = exported_note(data)
        else:
            text = data.decode("utf-8-sig")
        text = text.strip()
        if not text or "\x00" in text:
            raise ValueError("Empty note")
        text.encode()
    except (KeyError, AttributeError, IndexError, ValueError, TypeError, RecursionError):
        raise RuntimeError("Check file format and encoding. Select one export containing plain text.") from None
    note = f"Imported from {name}\n\n{text}"
    if len(json.dumps({"text": note}, ensure_ascii=False)) > 12000:
        raise RuntimeError("Select a smaller excerpt. The serialized note must fit in 12000 characters.")
    return note


def import_selected(name, path, *, enabled, writer=None, accept=None):
    """Use a trusted instance writer. Preview and run share format, size and policy checks."""
    if name not in CATALOG or enabled is not True:
        raise RuntimeError("Enable this collector for this instance before selecting a file.")
    if not available(name):
        raise RuntimeError("Install the matching collector package first.")
    note = selected(name, path)
    if accept is not None and accept(note) is not True:
        raise RuntimeError("The instance rejected this note.")
    if writer is None:
        return {"name": name, "characters": len(note), "saved": False}
    key = "collector-" + name + "-" + hashlib.sha256(note.encode()).hexdigest()
    return writer(key, {"text": note})


def manage(args):
    if hasattr(args, "profile"):
        raise RuntimeError("Local imports use --root without a hosted profile.")
    root = location(args.root, "local")
    if args.action == "list" and not root.exists():
        return {"collectors": catalog(root), "initialized": False}
    load(root, "local")
    if args.action == "list":
        return {"collectors": catalog(root), "initialized": True}
    name = args.name
    active = enabled(root, name)
    if args.action != "disable" and not available(name):
        raise RuntimeError("Install the matching memini-collector-mail package alongside Memini first.")
    if args.action in ("enable", "disable"):
        allow = args.action == "enable"
        marker = f"collector-{name}.json"
        if active != allow:
            if allow:
                _write(root, marker, b'{"enabled":true}\n')
            else:
                (root / marker).unlink()
        return {"name": name, "enabled": allow, "changed": active != allow}
    def write(key, data):
        return capture(LocalStore(root, "raw", write=True), key, data)

    receipt = import_selected(name, args.file, enabled=active, writer=write if args.action == "run" else None)
    if args.action == "preview":
        return receipt
    return {"name": name, "created": receipt["created"], "sha": receipt["sha"]}


def describe(data):
    if "collectors" in data:
        lines = [] if data["initialized"] else ["Create a local instance before enabling imports."]
        for item in data["collectors"]:
            state = "enabled" if item["enabled"] else "disabled"
            if not item["installed"]:
                state = "needs package"
            lines.append(f"{item['name']:10}  {state:14}  {item['description']}")
        return "\n".join(lines)
    if "enabled" in data:
        return data["name"] + (" enabled for manual imports." if data["enabled"] else " disabled.")
    if "characters" in data:
        return f"Preview only · {data['characters']} characters · nothing saved."
    action = "Saved" if data["created"] else "Already saved"
    return f"{action} in Raw at {data['sha']}. Run local dream with the same root to publish."
