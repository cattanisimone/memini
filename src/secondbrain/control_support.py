"""Ephemeral support for one policy-filtered Wiki page. No repository reads."""
import re
from collections import defaultdict

from .dreamer_publish import FOOTNOTE
from .wiki_index import CODE, FENCE, sections


def _references(body):
    """Exclude definitions, comments and examples from the direct citation set."""
    direct, definitions = {}, defaultdict(set)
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
        if fence or line.startswith(("    ", "\t")):
            continue
        definition = re.fullmatch(r" {0,3}\[\^([\w.:-]+)\]:\s*(.*)", line)
        if definition:
            definitions[definition[1]].add(definition[2].strip().removeprefix("<").removesuffix(">"))
            continue
        direct.update(dict.fromkeys(FOOTNOTE.findall(CODE.sub("", line))))
    return list(direct), definitions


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
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    direct, definitions = _references(body)
    items = defaultdict(list)
    for source in sources if isinstance(sources, list) else [sources]:
        if isinstance(source, dict) and isinstance(source.get("id"), str):
            if source not in items[source["id"]]:
                items[source["id"]].append(source)

    raw, premises, unknown = {}, [], set()
    for key in direct:
        item = items[key][0] if len(items[key]) == 1 else None
        pin = parse_pin(item)
        if not pin or (definitions[key] and definitions[key] != {item["resource"]}):
            unknown.add(key)
        elif pin[0] == repo and pin[2].startswith("wiki/"):
            premises.append(key)
        elif pin[0] == raw_repo:
            raw[key] = item
        else:
            unknown.add(key)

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

    facts = []
    _, parts = sections(body, facts=facts)
    anchors = {p["anchor"] for p in parts}
    claims = []
    for fact in facts:
        if fact["supersedes"] and fact["supersedes"] not in anchors - {fact["anchor"]}:
            continue
        if all(key in direct and definitions[key] for key in fact["citations"]):
            claims.append({k: v for k, v in fact.items() if k != "text"})
    return {"direct": direct, "claims": claims, "groups": list(groups.values()),
            "unknown": [key for key in direct if key in unknown], "premises": premises}
