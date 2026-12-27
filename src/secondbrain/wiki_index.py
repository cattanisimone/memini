"""Convert one immutable wiki Git tree into a reproducible search corpus."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Collection, Iterable
from urllib.parse import unquote, urlsplit

import yaml

from .source_urls import SOURCE_URL_PATTERN
from .dreamer_policy import TODO_STATES, load_metadata, page_classification, page_relations
from .dreamer_publish import dated_fact, FOOTNOTE, MANAGED_END, MANAGED_START, NAV_END, NAV_START


CHUNKER = "okf-heading-v4-1100"
MAX_CHARS = 1100
EMPTY_HASH = hashlib.sha256(b"").hexdigest()
LEDGER_PATH = ".brain/forget.json"


LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))")
FENCE = re.compile(r"^ {0,3}([~]{3,}|[\x60]{3,})(.*)$")
CODE = re.compile(r"(\x60+).*?\1")


def links(body):
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    fence = ""
    for line in body.splitlines():
        marker = FENCE.match(line)
        if marker:
            mark, rest = marker.groups()
            if not fence:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not rest.strip():
                fence = ""
            continue
        if not fence and not line.startswith(("    ", "\t")):
            for match in LINK.finditer(CODE.sub("", line)):
                try:
                    url = urlsplit(match[1] or match[2])
                except ValueError:
                    continue
                if not url.scheme and not url.netloc and url.path.endswith(".md"):
                    yield unquote(url.path)


def resolved_links(path, body):
    for target in links(body):
        if target.startswith("/"):
            yield posixpath.normpath(target.lstrip("/"))
        else:
            yield posixpath.normpath(posixpath.join(posixpath.dirname(path), target))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key(*pieces: str) -> str:
    return digest(json.dumps(pieces, ensure_ascii=False, separators=(",", ":")).encode())


def string_ids(value, name: str, keys: tuple[str, ...] = ()) -> set[str]:
    if value is None:
        return set()
    values = value if isinstance(value, list) else [value]
    result = set()
    for item in values:
        if isinstance(item, str) and item.strip():
            result.add(item.strip())
        elif isinstance(item, dict) and keys:
            found = {item[k].strip() for k in keys if isinstance(item.get(k), str) and item[k].strip()}
            if name == "sources":
                for field in ("evidence_ids", "origin_ids"):
                    found.update(string_ids(item.get(field), f"source {field}"))
            if not found:
                raise ValueError(f"{name} requires an identifier or path")
            result.update(found)
        else:
            raise ValueError(f"Invalid {name}")
    return result


@dataclass(frozen=True)
class Forget:
    hash: str
    paths: set[str]
    pages: set[str]
    evidence: set[str]

    @classmethod
    def parse(cls, raw: bytes | None) -> Forget:
        if raw is None:
            return cls(EMPTY_HASH, set(), set(), set())
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("version") != 1 or not isinstance(payload.get("entries"), list):
            raise ValueError("Invalid forget ledger version or entries")
        paths, pages, evidence = set(), set(), set()
        for rule in payload["entries"]:
            if not isinstance(rule, dict) or not isinstance(rule.get("id"), str) or not rule["id"]:
                raise ValueError("Invalid forget instruction ID")
            rule_paths = string_ids(rule.get("paths"), "paths")
            rule_pages = string_ids(rule.get("page_ids"), "page_ids")
            rule_evidence = string_ids(rule.get("evidence_ids"), "evidence_ids")
            if not (rule_paths or rule_pages or rule_evidence):
                raise ValueError("Forget instruction has no recognized target")
            paths.update(rule_paths)
            pages.update(rule_pages)
            evidence.update(rule_evidence)
        return cls(digest(raw), paths, pages, evidence)


def split_frontmatter(text: str, *, native: bool = False) -> tuple[dict, str]:
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        return {}, text
    close = re.search(r"^(?:---|\.\.\.)[ \t]*$", text[4:], flags=re.MULTILINE)
    if not close:
        raise ValueError("Unterminated YAML frontmatter")
    metadata = load_metadata(text[4:4 + close.start()], native=native) or {}
    if not isinstance(metadata, dict):
        raise ValueError("Expected a mapping in frontmatter")
    return metadata, text[4 + close.end():].lstrip("\n")


def github_slug(heading: str) -> str:
    # Preserve Unicode letters, marks, digits, hyphens and underscores.
    return "".join("-" if char == " " else char for char in heading.lower()
                   if char in "-_ " or unicodedata.category(char)[0] in "LMN")


def divide(text: str) -> Iterable[str]:
    while len(text) > MAX_CHARS:
        cut = text.rfind("\n", MAX_CHARS // 2, MAX_CHARS)
        if cut < 0:
            cut = text.rfind(" ", MAX_CHARS // 2, MAX_CHARS)
        if cut < 0:
            cut = MAX_CHARS
        chunk = text[:cut].strip()
        if chunk:
            yield chunk
        text = text[cut:].lstrip()
    if text.strip():
        yield text.strip()


def sections(body: str, generated_definitions: Collection[str] = (), *, facts=None) -> tuple[str | None, list[dict]]:
    output, stack, lines = [], [], []
    ids = set()
    anchor, fence, first_title = "", "", None
    heading_line = None
    managed = has_content = False

    def flush() -> None:
        breadcrumb = " / ".join(name for _, name in stack)
        if has_content:
            # Preserve the input of existing prose chunks where possible. Very
            # long headings already occur in the breadcrumb and cannot stand alone.
            prefix = [heading_line] if heading_line and len(heading_line) < MAX_CHARS else []
            for part in divide("\n".join(prefix + lines)):
                if heading_line is None or part != heading_line.strip():
                    output.append({"anchor": anchor, "heading": breadcrumb, "text": part})
        elif heading_line is not None:
            # Keep link targets even when this section only groups child sections.
            output.append({"anchor": anchor, "heading": breadcrumb, "text": ""})
        lines.clear()

    for line in body.splitlines():
        fence_marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})(.*)$", line)
        if fence_marker:
            mark, rest = fence_marker.groups()
            if not fence:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not rest.strip():
                fence = ""
            lines.append(line)
            continue
        if not fence:
            if facts is not None and (fact := dated_fact(line)):
                facts.append({**fact, "anchor": anchor})
            if line in (MANAGED_START, MANAGED_END):
                managed = line == MANAGED_START
                continue
            if line in (NAV_START, NAV_END):
                continue
            if managed and line.startswith("[^"):
                if line in generated_definitions or not FOOTNOTE.sub("", line).strip():
                    continue
        heading = None if fence else re.match(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$", line)
        if heading:
            flush()
            depth, label = len(heading[1]), re.sub(r"[ \t]+#+$", "", heading[2]).strip()
            while stack and stack[-1][0] >= depth:
                stack.pop()
            stack.append((depth, label))
            if first_title is None and depth == 1:
                first_title = label
            base = github_slug(label)
            anchor, occurrence = base, 0
            while anchor in ids:
                occurrence += 1
                anchor = f"{base}-{occurrence}"
            ids.add(anchor)
            heading_line, has_content = line, False
            continue
        if line.strip():
            has_content = True
        lines.append(line)
    flush()
    return first_title, output


def passage_pins(body, items, sources, parts):
    """Bind cited text to immutable resources by position in the existing source list."""
    if len(parts) != 1 or body.count(MANAGED_START) != 1 or body.count(MANAGED_END) != 1:
        return []
    before, _, managed = body.partition(MANAGED_START)
    managed, _, after = managed.partition(MANAGED_END)
    text = parts[0]["text"]
    if (before.strip() or after.strip() or not text or
            re.search(r"@valid\[|@supersedes\[|<!--|\x60|~~~|\\", managed)):
        return []
    keys = sorted(set(FOOTNOTE.findall(text)))
    if not 1 <= len(keys) <= 2 or len(items) != len(keys):
        return []
    # The entire body must be the returned passage followed only by its definitions.
    definitions, pins = [], []
    for key in keys:
        match = [i for i in items if isinstance(i, dict) and i.get("id") == key]
        if len(match) != 1 or not re.fullmatch(r"src-[0-9a-f]{20}", key):
            return []
        item = match[0]
        resource = item.get("resource")
        if not isinstance(resource, str) or len(resource) > 400:
            return []
        url = re.fullmatch(SOURCE_URL_PATTERN + r"/[\w-]+/[\w.-]+/blob/([0-9a-f]{40})/([^?#\s<>]+)"
                           r"(?:#L([1-9]\d*)(?:-L([1-9]\d*))?)?", resource, re.ASCII)
        if (not url or item.get("sha") != url[1] or item.get("path") != url[2] or
                (url[4] and int(url[4]) < int(url[3])) or
                any(t in ("", ".", "..", ".git") for t in url[2].split("/"))):
            return []
        definitions.append(f"[^{key}]: <{resource}>")
        pins.append([sources.index(key), sources.index(resource)])
    content = managed.strip()
    if not content.startswith(text) or FOOTNOTE.sub("", text).find("[^") != -1:
        return []
    tail = content[len(text):]
    if not tail.startswith("\n") or sorted(tail.strip().splitlines()) != sorted(definitions):
        return []
    if re.search(r"(?m)^\s*\[\^.+?\]:", text):
        return []
    return pins


def parse_page(path: str, raw: bytes, *, native: bool = False) -> dict:
    try:
        meta, body = split_frontmatter(raw.decode("utf-8"), native=native)
        declared = meta.get("sources")
        source_items = declared if isinstance(declared, list) else [declared]
        generated_definitions = {
            f"[^{source['id']}]: <{source['resource']}>" for source in source_items
            if isinstance(source, dict) and "id" in source and "resource" in source
        }
        facts = []
        heading, parts = sections(body, generated_definitions, facts=facts)
        definitions = set(re.findall(r"^\[\^([a-zA-Z0-9._:-]+)\]:\s*\S", body, re.MULTILINE))
        anchors = {part["anchor"] for part in parts}
        facts = [fact for fact in facts if set(fact["citations"]) <= definitions
                 and (not fact["supersedes"] or fact["supersedes"] in anchors - {fact["anchor"]})]
        page_id = meta.get("id", meta.get("page_id", path))
        title = meta.get("title", heading or PurePosixPath(path).stem)
        context = meta.get("context")
        if not isinstance(page_id, str) or not page_id.strip() or not isinstance(title, str):
            raise ValueError("id and title must be strings")
        if context is not None and (not isinstance(context, str) or not context.strip()):
            raise ValueError("context must be a non-empty string")
        sources = string_ids(meta.get("sources"), "sources", ("evidence_id", "id", "path", "url", "fingerprint", "resource", "page_id"))
        dependencies = string_ids(meta.get("depends_on"), "depends_on", ("page_id", "id", "path"))
        ordered = sorted(sources)
        pins = []
        if (not facts and not path.endswith("/index.md") and meta.get("type") in ("project", "concept", "person", "event", "entity", "note")
                and meta.get("status", "active") in ("active", "current")):
            pins = passage_pins(body, source_items, ordered, parts)
        if meta.get("type") == "todo" and meta.get("status") in TODO_STATES:
            # Even a match in the historical section must carry today's disposition.
            for part in parts:
                part["text"] = f"[todo:{meta['status']}] " + part["text"]
        return {"id": page_id, "title": title, "context": context, "sources": ordered,
                **({"answer_pins": pins} if pins else {}),
                "type": meta.get("type") if isinstance(meta.get("type"), str) else None,
                "projects": page_classification(meta).get("project", []),
                "relations": page_relations(meta),
                "links": sorted(set(resolved_links(path, body))), "facts": facts,
                "depends_on": sorted(dependencies), "parts": parts}
    except (ValueError, TypeError, yaml.YAMLError) as exc:
        # Attach the path, not private page content, to the operator-facing error.
        raise ValueError(f"Cannot index Markdown page {path}") from exc


def visible_pages(pages: dict[str, dict], ledger: Forget) -> dict[str, dict]:
    blocked = ledger.pages | ledger.paths
    known_ids = set()
    for path, page in pages.items():
        pid = page["id"]
        if pid in known_ids:
            raise ValueError(f"Duplicate wiki page ID at {path}")
        known_ids.add(pid)
        if path in ledger.paths or pid in ledger.pages or set(page["sources"]) & (ledger.evidence | ledger.paths):
            blocked.update((path, pid))
    # Propagate through explicit dependencies until closure, including old paths
    # already recorded by the Dreamer in the durable ledger.
    while True:
        before = len(blocked)
        for path, page in pages.items():
            if page["id"] in blocked or path in blocked or set(page["depends_on"]) & blocked:
                blocked.update((path, page["id"]))
        if len(blocked) == before:
            break
    return {path: page for path, page in pages.items() if path not in blocked and page["id"] not in blocked}


def page_context(path: str, page: dict, pages: dict[str, dict]) -> str:
    if page["context"]:
        return page["context"]
    p = PurePosixPath(path)
    for folder in p.parents:
        index = pages.get(str(folder / "index.md"))
        if index and index["context"]:
            return index["context"]
    return p.parts[1] if len(p.parts) > 2 else "wiki"


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    page_id: str
    path: str
    anchor: str
    title: str
    excerpt: str
    context: str
    content_hash: str
    payload: str


def chunks(pages: dict[str, dict]) -> Iterable[Chunk]:
    for path in sorted(pages):
        page = pages[path]
        context = page_context(path, page, pages)
        for index, piece in enumerate(page["parts"]):
            if not piece["text"]:
                continue
            title = page["title"]
            # Keep the section's Markdown and its full location in the page.
            payload = "\n".join(x for x in (title, piece["heading"], piece["text"]) if x)
            yield Chunk(key(path, str(index)), page["id"], path, piece["anchor"], title,
                        piece["text"], context, digest(payload.encode()), payload)
