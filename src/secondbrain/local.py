"""Commands for one local instance, independent of hosted profiles."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from functools import partial

from .gitstore import Conflict
from .installation import load, location
from .local_store import LocalStore

ISSUER = "urn:memini:local"
WRITER = hashlib.sha256((ISSUER + "\nowner").encode()).hexdigest()


def capture_record(key, payload):
    """Build the same checked note for single writes and atomic source batches."""
    if not isinstance(key, str) or not key.strip() or len(key) > 256:
        raise RuntimeError("Provide a nonempty key of at most 256 characters.")
    if not isinstance(payload, dict) or set(payload) != {"text"} or not isinstance(payload["text"], str):
        raise RuntimeError("Use a note payload with a text field.")
    if not payload["text"].strip() or len(json.dumps(payload, ensure_ascii=False)) > 12000:
        raise RuntimeError("Provide a nonempty note of at most 12000 serialized characters.")
    digest = hashlib.sha256(key.encode()).hexdigest()
    evidence = f"mcp/{WRITER}/{digest}"
    path = evidence + "/capture.json"
    record = {"version": 1, "evidence_id": evidence, "writer": WRITER, "kind": "note",
              "key_hash": digest, "payload": payload}
    return path, record


def capture(store, key, payload):
    """Retry a Raw write under the same identity, including through stdio."""
    path, record = capture_record(key, payload)
    digest = record["key_hash"]
    receipt = {"evidence_id": record["evidence_id"], "path": path}
    for _ in range(5):
        head = store.head()
        if path in store.files(head):
            saved = json.loads(store.read(path, head))
            if any(saved.get(field) != value for field, value in record.items()):
                raise RuntimeError("This capture key belongs to a different note.")
            sha = store.git("log", "-1", "--format=%H", head, "--", path).decode().strip()
            return {**receipt, "sha": sha, "created": False}
        body = {**record, "created_at": datetime.now(timezone.utc).isoformat()}
        try:
            sha = store.commit(head, {path: json.dumps(body).encode()}, "Capture " + digest[:12])
            return {**receipt, "sha": sha, "created": True}
        except Conflict:
            continue
    raise RuntimeError("Concurrent writes. Retry with the same key.")


def quoted_note(text, key):
    """Keep the entire note and its citation within the publisher's body limit."""
    citation = f"\n\nSource [^{key}]"
    content = re.sub(r"([\\\x60*_\[\]()<>#!|~])", r"\\\1", text)
    quote = "\n".join("> " + line for line in content.splitlines())
    body = "## Note\n\n" + quote + citation
    if len(body) <= 24000:
        return body
    # Fenced text needs no per-character Markdown escaping. The publisher
    # still recognizes control markers, dated facts and citations in code.
    literal = text.replace("<!--", r"<\!--").replace("[^", r"[\^")
    lines = [("\\" if re.match(r" {0,3}~~~|- \[", line) else "") + line
             for line in literal.splitlines()]
    return "## Note\n\n~~~text\n" + "\n".join(lines) + "\n~~~" + citation


def offline_notes(prompt):
    """One cited page per plain note. No inference, instructions or external tools."""
    actions = []
    for row in prompt["episodes"]:
        source = row["source"]
        if not source["path"].startswith("mcp/"):
            raise RuntimeError("The offline writer only processes plain local notes.")
        payload = json.loads(row["text"])
        text = payload["text"].strip()
        label = hashlib.sha256(source["evidence_id"].encode()).hexdigest()[:20]
        heading = " ".join(re.findall(r"[\w'-]+", text))[:72].strip(" '-_") or "Note"
        title = f"{heading} · {label[:12]}"
        key = source["id"]
        actions.append({"op": "write", "path": f"wiki/notes/{label}.md", "id": "note-" + label,
                        "type": "observation", "title": title, "context": "notes",
                        "source_keys": [key], "body": quoted_note(text, key)})
    return {"actions": actions}


def model_name(provider, model):
    if provider == "offline" and model is None:
        return None
    from .dreamer_model import SOL_MODEL
    options = {"claude": ("opus", "sonnet", "haiku"), "codex": (SOL_MODEL,)}
    if provider not in options or (model is not None and model not in options[provider]):
        raise RuntimeError("Unsupported provider and model combination.")
    return model or options[provider][0]


def project_settings(root):
    path = root / "projects.json"
    if path.exists() or path.is_symlink():
        os.environ["BRAIN_PROJECTS_FILE"] = str(path)
        os.environ.update(BRAIN_RAW_REPO="local/raw", BRAIN_WIKI_REPO="local/wiki")


def publish(root, args):
    from . import dreamer, dreamer_model, dreamer_profile
    profile = dreamer_profile.load(root / "instance.toml")
    model = offline_notes
    name = model_name(args.provider, args.model)
    if args.provider != "offline":
        project_settings(root)
        os.environ.update(BRAIN_DREAM_PROVIDER=args.provider, BRAIN_DREAM_MODEL=name)
        model = partial(dreamer_model.call_subscription, provider=args.provider, model=name,
                        guidance=profile.guidance)
    with dreamer.local_lock() as notes:
        return dreamer.run_pending(LocalStore(root, "raw"), LocalStore(root, "wiki", write=True),
                                   project_scope=dreamer.open_project_scope,
                                   model=model, chunk_chars=16000, batch_size=2, body_limit=24000,
                                   review_when_idle=args.provider != "offline" and profile.review_when_idle,
                                   page_limit=profile.page_limit, review_path=notes)


def execute(root, cfg, args):
    if args.action == "check-project":
        from .project_providers import check_project
        project_settings(root)
        provider = args.provider or cfg.get("provider", "offline")
        model = model_name(provider, None if args.provider else cfg.get("model"))
        if model:
            os.environ.update(BRAIN_DREAM_PROVIDER=provider, BRAIN_DREAM_MODEL=model)
        return check_project(args.repo, args.path)
    if args.action == "status":
        return {"root": str(root), "mode": "local", "port": cfg["port"],
                "search": "vector" if (root / "vector.active").is_file() else "lexical",
                "wiki_sha": LocalStore(root, "wiki").head(), "raw_sha": LocalStore(root, "raw").head()}
    if args.action == "remember":
        note = args.text if args.text is not None else sys.stdin.read(12001)
        key = args.key if args.key is not None else uuid.uuid4().hex
        return {**capture(LocalStore(root, "raw", write=True), key, {"text": note}), "key": key}
    if args.action == "dream":
        if args.configured:
            if args.model:
                raise RuntimeError("Use --provider to override the configured model.")
            args.provider, args.model = cfg.get("provider", "offline"), cfg.get("model")
        return publish(root, args)
    if args.action in ("index", "stop-index"):
        from .local_vectors import index
        return index(root, args)
    if args.action == "ui":
        from .local_ui import serve_ui
        return serve_ui(root, cfg)
    from .local_gateway import serve
    return serve(root, args)


def run(args):
    if hasattr(args, "profile"):
        raise RuntimeError("Use --root for local instances. Profiles are for hosted gateways.")
    root = location(args.root, "local")
    cfg = load(root, "local")
    # Local workers have their own process. Ignore unrelated hosted configuration.
    isolated = ("BRAIN_", "OTEL_", "PGSERVICE", "PGHOST", "PGOPTIONS")
    saved = {k: v for k, v in os.environ.items() if k.startswith(isolated)}
    for key in saved:
        del os.environ[key]
    os.environ.update(BRAIN_SOURCE_URL_BASE=f"http://127.0.0.1:{cfg['port']}/git",
                      BRAIN_STATE_DIR=str(root / "state"), BRAIN_OTEL_ENABLED="0",
                      BRAIN_INSTANCE_FILE=str(root / "instance.toml"))
    previous = os.umask(0o077)
    try:
        result = execute(root, cfg, args)
    finally:
        os.umask(previous)
        for key in list(os.environ):
            if key.startswith(isolated):
                del os.environ[key]
        os.environ.update(saved)
    if result is not None:
        if not args.json and args.action in ("search", "fetch"):
            from .cli import render
            args.command = args.action
            print(re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", render(args, result)))
        else:
            print(json.dumps(result, indent=None if args.json else 2, allow_nan=False))
    return 0
