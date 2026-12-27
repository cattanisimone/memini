"""Find possible event threads inside the worker's existing evidence budget."""
from __future__ import annotations

from collections import Counter
from itertools import combinations
import re

from .dreamer_entities import independent
from .dreamer_inputs import normalized_words
from .dreamer_policy import page_id, page_relations
from .dreamer_state import _scope, stale_keys


FILLER = frozenset("""that this with from have been will were they their there about some which
                      sono alla dalle della nella alle degli delle nelle come anche fatto perché
                      viene siamo hanno stato questa questo senza ancora""".split())


def words(text):
    return {w for w in normalized_words(text) if 4 <= len(w) <= 48 and w.isalpha() and w not in FILLER}


def years(text):
    return set(re.findall(r"\b(?:19|20)\d\d\b", text))


def compatible(a, b):
    return not a or not b or not a.isdisjoint(b)


def signals(row):
    source = row["source"]
    body = row["text"].split("---", 2)[-1].strip()
    label = re.match(r"«([^»]{1,160})»\s*·", body)
    topic = body[label.end():] if label else body
    return (source, _scope(source), label[1].casefold() if label else "",
            words(topic[:1800]), years(topic))


def related(a, b):
    # A couple of shared terms in different named conversations can be
    # misleading. Cross-connector support still needs the same explicit scope.
    if a[2] and b[2] and a[0]["author"] == b[0]["author"] and a[2] != b[2]:
        return False
    same = bool(a[2] and a[2] == b[2] and a[0]["author"] == b[0]["author"])
    return len(a[3] & b[3]) >= (1 if same else 2)


def clusters(rows, prior):
    """Offer hints, never merge on a label or use a date as a completion signal."""
    pool = [signals(row) for row in rows + prior if row["source"].get("source_id")]
    fresh = {row["source"]["id"] for row in rows}
    pairs = []
    for a, b in combinations(pool, 2):
        left, scope, label, tokens, dates = a
        right = b[0]
        if scope != b[1] or not compatible(dates, b[4]) or not independent([left, right]):
            continue
        same = bool(label and label == b[2] and left["author"] == right["author"])
        shared = tokens & b[3]
        if not related(a, b):
            continue
        current = len({left["id"], right["id"]} & fresh)
        pairs.append(((current, same, len(shared)), a, b))

    used = set()
    for _, first, second in sorted(pairs, key=lambda x: x[0], reverse=True):
        if any(item[0]["id"] in used for item in (first, second)):
            continue
        group = [first, second]
        for item in pool:
            src, scope, label, _, dates = item
            if (src["id"] in used or scope != first[1]
                    or not all(compatible(dates, x[4]) and independent([src, x[0]]) for x in group)):
                continue
            # A common room with no common topic must not join an event.
            if (any(related(item, x) for x in (first, second))
                    and all(not label or not x[2] or src["author"] != x[0]["author"]
                            or label == x[2] for x in group)):
                group.append(item)
        used.update(x[0]["id"] for x in group)
        yield group


def prepare(pages, rows, prior):
    """Rank canonical events and tasks before the ordinary rotating page selection."""
    plans, preferred = [], []
    for group in clusters(rows, prior):
        sources = [x[0] for x in group]
        paths = {s["path"] for s in sources}
        terms = Counter(t for x in group for t in x[3])
        dates = set().union(*(x[4] for x in group))
        contexts = {s["context"] for s in sources if s.get("context")}
        anchors = set()
        ranked = []
        for path, (meta, body) in pages.items():
            kind = meta.get("type")
            if kind not in ("event", "todo") or meta.get("reflection_topic"):
                continue
            ctx = meta.get("context", "general")
            if contexts and ctx not in contexts:
                continue
            refs = {s["path"] for s in meta.get("sources", [])
                    if isinstance(s, dict) and isinstance(s.get("path"), str)}
            common = len(paths & refs)
            title = str(meta.get("title", ""))
            overlap = words(title) & terms.keys()
            if not compatible(dates, years(title)):
                continue
            if common:
                anchors.update(overlap)
            # A common word alone must not crowd a relevant task out of the
            # window or suggest updating a different edition in another town.
            repeated = any(terms[t] >= 2 for t in overlap)
            supported = repeated and len((words(body[:900]) | overlap) & terms.keys()) >= 2
            if common or len(overlap) >= 2 or supported:
                ranked.append((not common, -common, overlap, path))
        ranked.sort(key=lambda r: (r[0], r[1], -len(anchors & r[2]), -len(r[2]), r[3]))
        # A note with no explicit context may borrow a scope from an exact citation,
        # never from a title match in an unrelated notebook.
        if not contexts:
            contexts = {pages[p][0].get("context", "general") for weak, _, _, p in ranked if not weak}
        if len(contexts) > 1:
            continue
        context = next(iter(contexts), None)
        candidates = [p for _, _, _, p in ranked if context and pages[p][0].get("context", "general") == context]
        events = [p for p in candidates if pages[p][0]["type"] == "event"]
        links = {k for p in events for k in page_relations(pages[p][0])}
        tasks = [p for p in candidates if pages[p][0]["type"] == "todo"]
        related = [p for p, (m, _) in pages.items() if m.get("type") == "todo"
                   and m.get("context", "general") == context and page_id(p, m) in links]
        targets = events[:2] + list(dict.fromkeys(tasks + related))[:3]
        preferred.extend(targets)
        plans.append(dict(sources=[s["id"] for s in sources],
                          terms=sorted((t for t in terms if terms[t] > 1), key=lambda t: (-terms[t], t))[:8],
                          context=context, targets=targets, event_paths=events))
        if len(plans) == 2:
            break
    return plans, preferred


def reviews(plans, wiki_rows):
    """Only expose identifiers from the actual window. Flag unavailable matches."""
    visible = {p["path"]: p for p in wiki_rows}
    for plan in plans:
        hint = {k: v for k, v in plan.items() if k not in ("targets", "event_paths")}
        for kind, field in (("event", "events"), ("todo", "tasks")):
            hint[field] = [visible[p]["id"] for p in plan["targets"]
                           if p in visible and visible[p]["type"] == kind and visible[p]["editable"]]
        if len(hint["events"]) < len(plan["event_paths"]):
            hint["incomplete_events"] = True
        yield hint


def validate(actions, pages, sources, files):
    """Keep automatic summaries grounded and guard against renamed duplicates."""
    from .dreamer_publish import ProposalRejected
    existing = [(p, m) for p, (m, _) in pages.items() if m.get("type") == "event"]
    for action in actions:
        if not isinstance(action, dict) or action.get("op") != "write":
            continue
        old = action.get("from", action.get("path"))
        if not isinstance(old, str):
            continue
        previous = pages.get(old, ({}, ""))[0]
        if previous.get("type") == "event" and (action.get("type") != "event" or old != action["path"]):
            raise ProposalRejected("event_history", "Keep the existing event type, path and ID")
        if action.get("type") != "event":
            continue
        ctx = action.get("context", previous.get("context", "general"))
        keys = action.get("source_keys", [])
        if not isinstance(keys, list) or not all(isinstance(k, str) and k in sources for k in keys):
            continue  # The ordinary citation validator reports missing or unknown keys.
        evidence = [sources[k] for k in keys]
        primary = [s for s in evidence if not s.get("wiki_page_id")]
        origins = {s.get("path") for s in primary} - {None}
        scopes = {_scope(s) for s in primary if s.get("source_id") and s.get("author")}
        if (len(scopes) > 1 or stale_keys({"sources": primary}, files) or any(s.get("context") and s["context"] != ctx
                for s in primary) or not independent(primary)):
            raise ProposalRejected("event_evidence", "Use current independent primary sources in one context or defer")
        if previous:
            before = {s.get("path") for s in previous.get("sources", []) if isinstance(s, dict)}
            if (previous.get("type") != "event" or previous.get("context", "general") != ctx or
                    (before & files.keys()) - origins):
                raise ProposalRejected("event_history", "Keep event identity, context and live primary citations")
        for path, meta in existing:
            if old == path or meta.get("context", "general") != ctx:
                continue
            refs = {s.get("path") for s in meta.get("sources", []) if isinstance(s, dict)}
            title = str(action.get("title", "")).casefold().strip()
            if len(refs & origins) >= 2 or (title and title == str(meta.get("title", "")).casefold().strip()):
                raise ProposalRejected("event_collision", "Compare the existing event and update it or defer", path=path)
        existing.append((action["path"], dict(context=ctx, sources=primary, title=action.get("title"))))
