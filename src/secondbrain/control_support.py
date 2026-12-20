"""Ephemeral support for one policy-filtered Wiki page. No repository reads."""
import re
from collections import defaultdict
from urllib.parse import unquote

from .source_urls import SOURCE_URL_BASE
from .dreamer_publish import FOOTNOTE, dated_fact
from .wiki_index import CODE, FENCE, sections


def _references(body):
    """Exclude definitions, comments and examples from the direct citation set."""
    direct, definitions = {}, {}
    fence = ""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        marker = FENCE.match(line)
        if marker:
            mark, rest = marker.groups()
            if not fence:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not rest.strip():
                fence = ""
            continue
        if fence or line.startswith(("    ", "\t")):
            continue
        definition = re.fullmatch(r" {0,3}\[\^([a-zA-Z0-9._:-]+)\]:\s*(.*)", line)
        if definition:
            key, target = definition.groups()
            continued = i + 1 < len(lines) and lines[i + 1].startswith(("    ", "\t"))
            definitions[key] = None if key in definitions or continued else target.strip()
            continue
        direct.update(dict.fromkeys(FOOTNOTE.findall(CODE.sub("", line))))
    return list(direct), definitions


def _support_pin(item, parse_pin):
    """Match explain's exact Git URL syntax without changing withdrawal lookups."""
    pin = parse_pin(item)
    if not pin:
        return None
    resource = item["resource"]
    if (len(resource) > 2048 or not resource.startswith(f"{SOURCE_URL_BASE}/{pin[0]}/blob/")
            or resource.partition("#")[0].endswith("/") or resource.endswith("#")
            or not pin[3].isascii() or re.search(r"\s|\?|%(?![0-9a-fA-F]{2})", resource)):
        return None
    try:
        unquote(resource, errors="strict")
    except UnicodeDecodeError:
        return None
    if "-L" in pin[3]:
        start, end = pin[3][1:].split("-L")
        if (len(start), start) > (len(end), end):
            return None
    return pin


def _tokens(item, conversations):
    """Only explicit identifiers join passages. Never infer independence."""
    event = item.get("evidence_id")
    if not isinstance(event, str) or not event:
        return []
    tokens = [("event", event)]
    origins = item.get("origin_ids") or []
    if not isinstance(origins, list) or len(origins) > 1:
        return []
    if origins and isinstance(origins[0], str) and origins[0]:
        tokens.append(("origin", origins[0]))
    fingerprint = item.get("fingerprint")
    if isinstance(fingerprint, str) and fingerprint:
        tokens.append(("fingerprint", fingerprint))
    ids = item.get("evidence_ids", [])
    if not isinstance(ids, list):
        return []
    parents = {v for v in ids if isinstance(v, str) and re.search(r"#[CM]", v) and v != event}
    if parents and re.fullmatch(r"[^#]+#C\d{1,5}", event):
        return []
    memory = re.fullmatch(r"([^#]+)#M\d{1,5}", event)
    if memory:
        if len(parents) != 1:
            return []
        parent, = parents
        if parent not in conversations or parent.split("#")[0] != memory[1]:
            return []
        tokens.append(("event", parent))
    return tokens


def page_support(body, sources, repo, raw_repo, parse_pin):
    """Separate page-wide dependencies from directly cited passages and dated claims."""
    # Keep line boundaries so comments never join tokens across Markdown lines.
    body = re.sub(r"<!--.*?(?:-->|\Z)", lambda m: re.sub(r"[^\n]+", " ", m[0]), body, flags=re.DOTALL)
    direct, definitions = _references(body)
    facts, claims = [], []
    sections(body, facts=facts)
    required = set()
    for fact in facts:
        prose = dated_fact(CODE.sub("", fact["text"]))
        if prose is None:
            continue
        keys = list(dict.fromkeys(prose["citations"]))
        required.update(keys)
        claims.append({**{k: v for k, v in fact.items() if k != "text"}, "citations": keys})

    # Resolve one unambiguous earlier line. Keep the claim and its sources
    # even when the declared history is unusable.
    by_anchor = defaultdict(list)
    for claim in claims:
        by_anchor[claim["anchor"]].append((claim["start"], claim["supersedes"]))
    for claim in claims:
        prior = claim["supersedes"]
        if not prior:
            continue
        targets = by_anchor[prior]
        if (len(targets) != 1 or targets[0][0] >= claim["start"]
                or targets[0][1] == claim["anchor"]):
            claim.update(supersedes=None, history_unresolved=True)

    items = {}
    for source in sources if isinstance(sources, list) else [sources]:
        if isinstance(source, dict) and isinstance(source.get("id"), str):
            key = source["id"]
            items[key] = None if key in items else source

    raw, premises, projects, unresolved = {}, [], [], set()
    for key in direct:
        item = items.get(key)
        pin = _support_pin(item, parse_pin)
        # Ordinary legacy prose can carry metadata-only references. Dated
        # statements always need one unambiguous inline definition as well.
        if not pin or ((key in required or key in definitions) and
                       definitions.get(key) not in (item["resource"], f'<{item["resource"]}>')):
            unresolved.add(key)
        elif pin[0] == repo:
            if (pin[2].startswith("wiki/") and pin[2].endswith(".md")
                    and not any(part.startswith(".") for part in pin[2].split("/"))):
                premises.append(key)
            else:
                unresolved.add(key)
        elif pin[0] == raw_repo:
            raw[key] = item
        elif key.startswith("project-"):
            projects.append(key)
        else:
            unresolved.add(key)

    # A valid pin can have an unknown episode. Keep these questions separate.
    unknown = set(unresolved)
    # A parent must be an unambiguous original among the cited passages.
    conversations = set()
    for item in raw.values():
        event = item.get("evidence_id")
        if isinstance(event, str) and re.fullmatch(r"[^#]+#C\d{1,5}", event):
            if _tokens(item, set()):
                conversations.add(event)

    # Connected components over shared identity, not a count of votes.
    parent, known = {}, {}

    def root(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for key, item in raw.items():
        tokens = _tokens(item, conversations)
        if not tokens:
            unknown.add(key)
            continue
        parent[key] = key
        for token in tokens:
            parent[root(key)] = root(known.setdefault(token, key))
    groups = defaultdict(list)
    for key in parent:
        groups[root(key)].append(key)

    return {"direct": direct, "claims": claims, "groups": list(groups.values()),
            "unknown": [key for key in direct if key in unknown], "premises": premises,
            "unresolved": [key for key in direct if key in unresolved], "projects": projects}
