"""Validate and apply the agent's bounded edit proposals to a pinned wiki tree."""
from __future__ import annotations

from collections import Counter
import posixpath
import re
from datetime import date
from urllib.parse import quote, unquote

from .dreamer_entities import PEOPLE, aliases, independent, is_owner, norm
from .dreamer_policy import (
    KEY, NAV, TODO_INDEX, TODO_INDEX_ID, TODO_PREFIX, TODO_STATES,
    digest, page_id, string_list, wiki_path, checked_classification,
    classification_digest, classification_owner_managed, page_relations,
)

FOOTNOTE = re.compile(r"\[\^([a-zA-Z0-9._:-]+)\]")
DEFINITION = re.compile(r"^\[\^[a-zA-Z0-9._:-]+\]:.*$", re.MULTILINE)
NAV_START = "<!-- brain:pages -->"
NAV_END = "<!-- /brain:pages -->"
MANAGED_START = "<!-- dreamer:begin -->"
MANAGED_END = "<!-- dreamer:end -->"


class ProposalRejected(ValueError):
    """A proposal can be corrected without weakening publication rules."""

    def __init__(self, rule, message, **details):
        super().__init__(message)
        self.rule = rule
        self.feedback = {"rule": rule, "message": message, **details}


FACT_PREFIX = re.compile(r"^- \[(decision|preference)\] @valid")
FACT_LINE = re.compile(
    r"^- \[(decision|preference)\] @valid\[(\d{4}-\d\d-\d\d),(\d{4}-\d\d-\d\d)?\)"
    r"(?: @supersedes\[#([\w-]+)\])? (.+)$"
)


def dated_fact(line, *, strict=False):
    """Only explicit, directly cited, half-open effective dates are queryable."""
    if not FACT_PREFIX.match(line):
        return None
    match = FACT_LINE.fullmatch(line)
    if match and len(line) <= 480:
        kind, start, end, previous, text = match.groups()
        citations = FOOTNOTE.findall(text)
        try:
            first = date.fromisoformat(start)
            if (not end or date.fromisoformat(end) > first) and citations and FOOTNOTE.sub("", text).strip():
                return {"kind": kind, "start": start, "end": end, "citations": citations,
                        "supersedes": previous, "text": line}
        except ValueError:
            pass
    if strict:
        raise ProposalRejected("invalid_validity", "Use a cited decision/preference with an explicit ISO date "
                               "and optional later exclusive end date, up to 480 characters")
    return None


def manual_body(meta, body):
    """Treat edits outside the generated block, or to the block itself, as manual."""
    if body.count(MANAGED_START) != 1 or body.count(MANAGED_END) != 1:
        return body.strip()
    prefix, _, tail = body.partition(MANAGED_START)
    managed, _, suffix = tail.partition(MANAGED_END)
    expected = meta.get("dreamer_body_sha256")
    if not expected or expected != digest(managed.strip()):
        # An owner edited the block since we published it. Keep the actual
        # material in the next revision, even if the model's rewrite omits it.
        return "\n\n".join(x.strip() for x in (prefix, managed, suffix) if x.strip())
    return "\n\n".join(x.strip() for x in (prefix, suffix) if x.strip())


def resolve_redirect(path, redirects):
    seen = set()
    while path in redirects:
        if path in seen:
            raise ValueError("redirect cycle")
        seen.add(path)
        path = redirects[path]
    return path


def local_link(page, target):
    return quote(posixpath.relpath(target, posixpath.dirname(page)), safe="/-._~")


def navigation_block(text, items):
    if text.count(NAV_START) != text.count(NAV_END) or text.count(NAV_START) > 1:
        raise ValueError("ambiguous generated navigation block")
    block = "\n".join([NAV_START, *items, NAV_END])
    old = re.compile(re.escape(NAV_START) + r".*?" + re.escape(NAV_END), re.DOTALL)
    return old.sub(lambda _: block, text) if NAV_START in text else text.rstrip() + "\n\n" + block


def navigation_item(path, meta, index):
    title = str(meta.get("title") or path[5:-3]).replace("\n", " ")
    title = title.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    return f"- [{title}]({local_link(index, path)})"


def navigation(pages):
    meta, text = pages.get(NAV, ({"id": "brain-index", "type": "index", "title": "Wiki"}, "# Wiki"))
    paths = [p for p in sorted(pages) if p != NAV and not p.startswith(TODO_PREFIX)]
    items = [navigation_item(TODO_INDEX, pages[TODO_INDEX][0], NAV)] if TODO_INDEX in pages else []
    # The fallback is derived from existing navigation links only. It never
    # changes a classification, an evidence edge or a project's membership.
    incoming = Counter((pages[p][0].get("context", "general"), target)
                       for p in paths for target in page_relations(pages[p][0])
                       if target != page_id(p, pages[p][0]))

    def count(path):
        fields = pages[path][0]
        return incoming[fields.get("context", "general"), page_id(path, fields)]

    hubs = sorted((p for p in paths if pages[p][0].get("type") == "project" and count(p) >= 3),
                  key=lambda p: (-count(p), p))[:12]
    if hubs:
        items.extend(["", "## Project overviews", ""])
        items.extend(navigation_item(p, pages[p][0], NAV) for p in hubs)
        items.extend(["", "## Other pages", ""])
    items.extend(navigation_item(p, pages[p][0], NAV) for p in paths if p not in hubs)
    return meta, navigation_block(text, items)


def todo_navigation(pages):
    meta, text = pages.get(TODO_INDEX, (
        {"id": TODO_INDEX_ID, "title": "Todo", "type": "index", "sources": []},
        "# Todo\n\nImpegni e azioni emersi dalle fonti acquisite dal Memini.",
    ))
    groups = {status: [] for status in TODO_STATES}
    for path, (task, _) in sorted(pages.items()):
        status = task.get("status")
        if path.startswith(TODO_PREFIX) and task.get("type") == "todo" and status in TODO_STATES:
            groups[status].append(navigation_item(path, task, TODO_INDEX))
    items = []
    for status, title in zip(TODO_STATES, ("Da fare", "Completati", "Annullati", "Obiettivo raggiunto",
                                          "Ritirati", "Storico", "In conflitto")):
        if status not in TODO_STATES[:3] and not groups[status]:
            continue
        items.extend([f"## {title}", "", *(groups[status] or ["Nessuna voce."]), ""])
    return meta, navigation_block(text, items)


def refresh_navigation(pages, entries):
    blocked_paths = {path for entry in entries for path in entry["paths"]}
    blocked_ids = {pid for entry in entries for pid in entry["page_ids"]}
    if TODO_INDEX not in blocked_paths and TODO_INDEX_ID not in blocked_ids:
        pages[TODO_INDEX] = todo_navigation(pages)
    if NAV not in blocked_paths and "brain-index" not in blocked_ids:
        pages[NAV] = navigation(pages)


def todo_fields(action, meta):
    previous_status = meta.get("status", "open")
    status = action.get("status", previous_status)
    if status not in TODO_STATES:
        raise ProposalRejected("invalid_todo_status", "unknown todo status")
    previous_date = meta.get("status_date")
    status_date = action.get("status_date")
    if status_date is not None:
        try:
            if date.fromisoformat(status_date).isoformat() != status_date:
                raise ValueError()
        except (TypeError, ValueError):
            raise ProposalRejected("invalid_todo_date", "use YYYY-MM-DD or omit the status date") from None
    if isinstance(previous_date, date):
        previous_date = previous_date.isoformat()
    if isinstance(previous_date, str) and (status_date is None or status_date < previous_date):
        if status != previous_status:
            raise ProposalRejected("stale_todo_status", "retain the status supported by the newer evidence",
                                   path=action["path"], status=previous_status, status_date=previous_date)
        status_date = previous_date
    return {"status": status, **({"status_date": status_date} if status_date else {})}


def fix_links(body, base_old, base_new, redirects, pages):
    """Update inline relative wiki links when a source, its target, or both move."""
    pattern = re.compile(r"(?<!!)\]\(([^()\s]+)\)")
    def replace(match):
        value = match.group(1)
        if value.startswith(("#", "/", "//")) or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", value):
            return match.group()
        path, sep, fragment = value.partition("#")
        target = posixpath.normpath(posixpath.join(posixpath.dirname(base_old), unquote(path)))
        resolved = resolve_redirect(target, redirects)
        if resolved not in pages or (target == resolved and base_old == base_new):
            return match.group()
        return "](" + local_link(base_new, resolved) + sep + fragment + ")"
    # Code fences are examples, not links. Preserve them byte-for-byte.
    lines = []
    marker = None
    for line in body.splitlines(keepends=True):
        fence = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if fence:
            if marker is None:
                marker = fence.group(1)
            elif fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker):
                marker = None
            lines.append(line)
        else:
            lines.append(line if marker is not None else pattern.sub(replace, line))
    return "".join(lines)


def cited_page_aliases(evidence, pages, redirects, known_ids):
    """Match retired citation IDs to their current Git wiki pages."""
    successors = {}
    for item in evidence:
        old_id, old_path = item.get("wiki_page_id"), item.get("path")
        if not isinstance(old_id, str) or old_id in known_ids or not isinstance(old_path, str):
            continue
        target = redirects.get(old_path)
        if target in pages:
            successors.setdefault(old_id, set()).add(page_id(target, pages[target][0]))
    return {old_id: next(iter(candidates)) for old_id, candidates in successors.items() if len(candidates) == 1}


def apply_classification(action, meta):
    if "classification" not in action:
        return
    try:
        value = checked_classification(action["classification"])
    except ValueError as exc:
        raise ProposalRejected("invalid_classification", str(exc)) from None
    # Owner-authored or owner-corrected metadata is authoritative.
    if classification_owner_managed(meta):
        return
    meta["classification"] = value
    meta["dreamer_classification_sha256"] = classification_digest(value)


def publish_relations(pages, pending, substitutions, supplied, retired):
    """Validate all endpoints against the final tree, including same-pass moves."""
    if not pending and not substitutions:
        return
    targets = {page_id(p, m): m["context"] for p, (m, _) in pages.items()
               if m.get("context") and m.get("type") != "index" and not p.endswith("/index.md")}
    inherited = {}
    for previous, meta in retired.items():
        successor = substitutions[previous]
        if successor in targets and meta.get("context") == targets[successor]:
            inherited.setdefault(successor, {}).update(page_relations(meta))
    for path, (meta, body) in pages.items():
        pid = page_id(path, meta)
        old = page_relations(meta)
        links = dict(old)
        for target, kind in inherited.get(pid, {}).items():
            dest = substitutions.get(target, target)
            if dest != pid and targets.get(dest) == targets[pid]:
                links.setdefault(dest, kind)
        for previous in old.keys() & substitutions.keys():
            dest = substitutions[previous]
            kind = links.pop(previous)
            if dest != pid and pid in targets and targets.get(dest) == targets[pid]:
                links.setdefault(dest, kind)
        if path in pending:
            requested = pending[path]
            if (pid not in targets or not isinstance(requested, dict) or not 1 <= len(requested) <= 6
                    or page_relations({"semantic_links": requested}) != requested
                    or meta.get("semantic_links", {}) != old):
                raise ProposalRejected("invalid_relation", "Use 1..6 typed links on an ordinary page")
            for target, kind in requested.items():
                if (target == pid or target not in supplied or target not in targets
                        or targets[target] != targets[pid] or links.get(target, kind) != kind):
                    raise ProposalRejected("invalid_relation", "Use supplied same-context targets and retain existing kinds")
                links[target] = kind
        if links != old:
            pages[path] = {**meta, "semantic_links": dict(sorted(links.items()))}, body


def check_new_titles(initial, pages, moved):
    """Ask for comparison or disambiguation. Never merge by title."""
    from .dreamer_inputs import normalized_words

    def identity(meta):
        return (meta.get("context", "general"), meta.get("type") == "todo",
                tuple(normalized_words(str(meta.get("title") or ""))))

    new = {p for p, (meta, _) in pages.items()
           if meta.get("type") != "index" and not p.endswith("/index.md")
           and (moved.get(p, p) not in initial
                or identity(meta) != identity(initial[moved.get(p, p)][0]))}
    if not new:
        return
    occupied = {}
    for path in sorted(pages.keys() - new):
        meta = pages[path][0]
        if meta.get("type") != "index" and not path.endswith("/index.md"):
            occupied.setdefault(identity(meta), path)
    for path in sorted(new):
        key = identity(pages[path][0])
        if not key[-1]:
            continue
        if key in occupied:
            # A derived page may cite the snapshot of a document being moved
            # in this proposal. Its dependency is required by provenance.
            origin = occupied[key]
            if origin in moved:
                pid = page_id(origin, pages[origin][0])
                meta = pages[path][0]
                if pid in meta.get("depends_on", []) and any(
                        isinstance(src, dict) and src.get("wiki_page_id") == pid
                        and src.get("path") == moved[origin] for src in meta.get("sources", [])):
                    continue
            raise ProposalRejected("title_collision",
                                   "Compare the existing page. Update it or give a distinct subject a specific title.",
                                   path=occupied[key], proposed=path)
        occupied[key] = path


def person_path(path, kind):
    if path.startswith(PEOPLE) != (kind == "person") or (
            kind == "person" and path.endswith("/index.md")):
        raise ProposalRejected("invalid_person_path", "Use wiki/people/ exclusively for person pages")


def person_claims(path, action, meta, body, evidence, initial):
    if is_owner(path, meta):
        if path not in initial and any(is_owner(p, m) for p, (m, _) in initial.items()):
            raise ProposalRejected("invalid_person_path", "Preserve the existing owner profile")
        return
    title = action["title"]
    for line in body.splitlines():
        if line.strip() and line.strip() != "# " + title and not FOOTNOTE.search(line):
            raise ProposalRejected("uncited_person_fact", "Cite every profile line including aliases")
    if path not in initial and not independent(evidence) and not (
            meta.get("context") == "personal" and action.get("explicit_relationship") is True
            and re.search(r"(?m)^- \[relationship\] ", body)):
        raise ProposalRejected("insufficient_person_evidence", "Use independent cited episodes or defer")
    for p, (other, prose) in initial.items():
        if p == path or other.get("type") != "person":
            continue
        if other.get("context", "general") != meta.get("context", "general") and not is_owner(p, other):
            continue
        if norm(title) in {norm(v) for v in [str(other.get("title", "")), *aliases(other, prose)]}:
            raise ProposalRejected("title_collision", "Compare the existing person and reuse the canonical page",
                                   path=p, proposed=path)


def apply_actions(response, pages, editable, sources, entries, redirects, max_actions=14):
    actions = response.get("actions")
    if not isinstance(actions, list) or len(actions) > max_actions:
        raise ProposalRejected("invalid_action_count", "invalid action count")
    blocked_paths = {p for item in entries for p in item["paths"]}
    blocked_ids = {p for item in entries for p in item["page_ids"]}
    blocked_evidence = {p for item in entries for p in item["evidence_ids"]}
    initial = dict(pages)
    touched, moved = set(), {}
    retirements = []
    cited_pages, required_links = {}, {}
    pending = {}
    supplied = {page_id(p, initial[p][0]) for p in editable if p in initial}
    for action in actions:
        if not isinstance(action, dict):
            raise ProposalRejected("invalid_action", "expected an action object")
        path = wiki_path(action["path"])
        old = wiki_path(action.get("from", path))
        if {old, path} & (touched | blocked_paths | {NAV, TODO_INDEX}):
            raise ProposalRejected("protected_or_duplicate_page", "protected or duplicate page action")
        if old in initial and old not in editable:
            raise ProposalRejected("page_not_editable",
                                   "proposal would overwrite a page outside the editable context", path=old)
        if old != path:
            if old not in initial:
                raise ProposalRejected("invalid_move", "move source does not exist",
                                       reason="missing_source", path=path, source_path=old)
            if path in initial:
                raise ProposalRejected("invalid_move", "move destination is already occupied",
                                       reason="occupied_destination", path=path, source_path=old)
        if path in redirects:
            raise ProposalRejected("path_alias", "a prior path alias cannot be reused")
        touched.update((old, path))
        if "relations" in action:
            if action["op"] not in ("write", "relate"):
                raise ProposalRejected("invalid_relation", "Use write or relate to add relations")
            pending[path] = action["relations"]
        if action["op"] == "relate":
            if (set(action) != {"op", "path", "id", "relations"} or path not in initial
                    or action["id"] != page_id(path, initial[path][0]) or action["id"] in blocked_ids):
                raise ProposalRejected("invalid_relation", "Relate requires an existing editable page and its ID")
            continue
        if action["op"] == "retire":
            replacement = wiki_path(action["replacement"])
            if old != path or old not in initial or replacement == path or replacement in blocked_paths:
                raise ProposalRejected("invalid_retirement", "invalid retirement")
            if path.startswith(TODO_PREFIX) != replacement.startswith(TODO_PREFIX):
                raise ProposalRejected("invalid_todo_path", "merge a todo into another todo")
            if (path.startswith(PEOPLE) != replacement.startswith(PEOPLE)
                    or is_owner(path, initial[path][0]) or is_owner(replacement, initial.get(replacement, ({},))[0])):
                raise ProposalRejected("invalid_person_path", "Keep people and the owner distinct")
            del pages[path]
            redirects[path] = replacement
            retirements.append((path, page_id(path, initial[path][0]), replacement))
            continue
        if action["op"] == "classify":
            if (set(action) != {"op", "path", "id", "classification"} or old != path
                    or path not in initial or path not in editable):
                raise ProposalRejected("invalid_classification", "classification requires an existing editable page")
            meta, body = initial[path]
            if action["id"] != page_id(path, meta) or action["id"] in blocked_ids:
                raise ProposalRejected("invalid_classification", "classification must retain the page ID")
            if meta.get("type") == "index":
                raise ProposalRejected("invalid_classification", "do not classify index pages")
            meta = dict(meta)
            apply_classification(action, meta)
            pages[path] = meta, body
            continue
        if action["op"] != "write":
            raise ProposalRejected("unsupported_operation", "unsupported operation")
        meta = dict(initial.get(old, ({}, ""))[0])
        pid = action["id"]
        if not isinstance(pid, str) or not KEY.fullmatch(pid) or pid in blocked_ids:
            raise ProposalRejected("invalid_page_id", "invalid or suppressed page id")
        if old in initial and pid != page_id(old, meta):
            raise ProposalRejected("page_id_changed", "a wiki revision must retain its page id")
        title, kind = action["title"], action["type"]
        supplied.add(pid)
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200 or "\n" in title:
            raise ProposalRejected("invalid_title", "invalid title")
        if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", kind):
            raise ProposalRejected("invalid_page_type", "invalid page type")
        if (path.startswith(TODO_PREFIX) != (kind == "todo")
                or (old in initial and old.startswith(TODO_PREFIX) != path.startswith(TODO_PREFIX))):
            raise ProposalRejected("invalid_todo_path", "use wiki/todos/ for individual todo pages")
        person_path(path, kind)
        if old in initial and old != path and (
                old.startswith(PEOPLE) or kind == "person" or is_owner(old, meta)):
            raise ProposalRejected("invalid_person_path", "Retain the canonical person path and ID")
        if pid == TODO_INDEX_ID:
            raise ProposalRejected("invalid_page_id", "reserved todo index id")
        body = action["body"]
        if not isinstance(body, str) or not 2 <= len(body.strip()) <= 24000 or body.lstrip().startswith("---"):
            raise ProposalRejected("invalid_page_body", "invalid page body")
        if any(marker in body for marker in (MANAGED_START, MANAGED_END, NAV_START, NAV_END)):
            raise ProposalRejected("reserved_control_marker", "agent body contains a reserved control marker")
        body = DEFINITION.sub("", body).strip()
        keys = sorted(set(string_list(action["source_keys"], "source_keys")))
        used = set(FOOTNOTE.findall(body))
        if not keys or set(keys) != used or not used <= sources.keys():
            raise ProposalRejected("invalid_citations", "every citation must resolve to a supplied source")
        for line in body.splitlines():
            dated_fact(line, strict=True)
        evidence = [sources[k] for k in keys]
        if kind == "todo":
            previous = meta.get("status")
            fields = todo_fields(action, meta)
            if ("observations" in action or "assessment" in meta or fields["status"] not in TODO_STATES[:3]
                    or any("/daily/" in s.get("path", "") for s in evidence)):
                from .dreamer_state import reconcile
                try:
                    observations = action["observations"]
                    if not isinstance(observations, list) or not 1 <= len(observations) <= 32:
                        raise ValueError
                    if any(row["object"] != action["object"] for row in observations):
                        raise ValueError
                    if any(s.get("context") and s["context"] != action.get("context", meta.get("context", "general"))
                           for s in evidence):
                        raise ValueError
                    assessment = reconcile(observations, action["object"], today=date.today(),
                                           sources={s["id"]: s for s in evidence})
                except (KeyError, TypeError, ValueError):
                    raise ProposalRejected("invalid_observations", "Cite classified observations for one object") from None
                if (fields["status"] != assessment["status"] or (old not in initial and
                        (fields["status"] != "open" or not assessment["assigned"]))):
                    raise ProposalRejected("unsupported_status", "Review assignment and outcome or omit this todo",
                                           expected=assessment["status"])
                if previous and previous != "open" and fields["status"] == "open":
                    before = str(meta.get("status_date") or "")
                    if not any(o["kind"] == "assignment" and o.get("effective", "") > before
                               and o.get("effective") == fields.get("status_date") for o in observations):
                        raise ProposalRejected("stale_todo_status", "Reopening requires a newer dated assignment")
                if previous == "open" and fields["status"] == "withdrawn" and meta.get("assessment"):
                    prior = meta["assessment"]
                    if not isinstance(prior, dict) or (prior.get("assigned") and not any(
                            o["kind"] == "correction" and o["source"] not in prior.get("support", [])
                            for o in observations)):
                        raise ProposalRejected("unsupported_withdrawal", "Cite a correction to an accepted assignment")
                meta["assessment"] = assessment
            meta.update(fields)
        suggested = set(string_list(action.get("depends_on", []), "depends_on"))
        required = set()
        for item in evidence:
            wiki_id = item.get("wiki_page_id")
            if (item.get("evidence_id") in blocked_evidence or item.get("fingerprint") in blocked_evidence
                    or set(item.get("evidence_ids", [])) & blocked_evidence
                    or set(item.get("origin_ids", [])) & blocked_evidence
                    or (wiki_id and (wiki_id in blocked_ids or item.get("path") in blocked_paths))):
                raise ValueError("suppressed evidence")
            if wiki_id and wiki_id != pid:
                required.add(wiki_id)
        # Link to a past wiki version only for a real manual correction. Its
        # provenance is the pinned immutable commit rather than a moving HEAD.
        definitions = "\n".join(f"[^{item['id']}]: <{item['resource']}>" for item in evidence)
        # A summary citing a wiki snapshot inherits its raw evidence. This keeps
        # a later source-level forget effective across iterative rewrites.
        inherited = {item["id"]: item for item in evidence}
        for item in evidence:
            old_path = item.get("path")
            if item.get("wiki_page_id") and old_path in initial:
                for source in initial[old_path][0].get("sources") or []:
                    if isinstance(source, dict) and source.get("evidence_id") and source.get("id"):
                        inherited.setdefault(source["id"], source)
        context = action.get("context", meta.get("context", "general"))
        if not isinstance(context, str) or len(context) > 160:
            raise ProposalRejected("invalid_context", "invalid page context")
        previous_body = initial.get(old, ({}, ""))[1]
        manual = manual_body(meta, previous_body)
        if manual:
            # Existing source declarations include support for the preserved
            # hand-written content. They may include unkeyed OKF source entries.
            previous_sources = meta.get("sources") or []
            prior_keys = {src.get("id") for src in previous_sources if isinstance(src, dict)}
            combined = list(previous_sources) + [v for k, v in inherited.items() if k not in prior_keys]
            required.update(string_list(meta.get("depends_on", []), "depends_on"))
        else:
            combined = list(inherited.values())
        managed = body + "\n\n" + definitions
        fields = {"title": title, "type": kind, "context": context}
        last_fields = meta.get("dreamer_fields", {})
        owned = set(string_list(meta.get("dreamer_preserve_fields", []), "preserved fields"))
        for field in fields:
            if field in meta and ((manual and field not in last_fields)
                                  or (field in last_fields and last_fields[field] != meta[field])):
                owned.add(field)
        fields.update({field: meta[field] for field in owned if field in fields and field in meta})
        person_path(path, fields["type"])
        if kind == "person":
            if old in initial and meta.get("context", "general") != fields["context"]:
                raise ProposalRejected("invalid_context", "Keep the person in the same context")
            person_claims(path, action, {**meta, **fields, "id": pid}, body, evidence, initial)
        cited_pages[path] = evidence
        required_links[path] = required - {pid}
        meta.update(id=pid, **fields, dreamer_fields=fields,
                    dreamer_preserve_fields=sorted(owned), sources=combined,
                    depends_on=sorted((suggested | required) - {pid}), dreamer_body_sha256=digest(managed.strip()))
        if meta.get("type") != "index":
            apply_classification(action, meta)
        rendered = "\n".join([MANAGED_START, managed, MANAGED_END])
        pages[path] = meta, (manual + "\n\n" if manual else "") + rendered + "\n"
        if old != path:
            del pages[old]
            redirects[old] = path
            moved[path] = old

    known_ids = {page_id(p, m) for p, (m, _) in pages.items()}
    if len(known_ids) != len(pages):
        raise ProposalRejected("duplicate_page_ids", "duplicate wiki page ids")
    check_new_titles(initial, pages, moved)
    people = [(p, m, b) for p,(m,b) in pages.items() if m.get("type") == "person"]
    for path, meta, body in people:
        if path not in cited_pages or path in initial:
            continue
        label = norm(str(meta.get("title", "")))
        for peer, m, other in people:
            if (peer != path and meta.get("context", "general") == m.get("context", "general")
                    and label in {norm(name) for name in aliases(m, other)}):
                raise ProposalRejected("title_collision", "Check the existing cited alias", path=peer, proposed=path)
    substitutions = {}
    for previous_path, previous_id, replacement in retirements:
        result = resolve_redirect(replacement, redirects)
        if result not in pages or result in {NAV, TODO_INDEX}:
            raise ProposalRejected("missing_retirement_successor", "retirement requires an existing successor")
        previous, target = initial[previous_path][0], pages[result][0]
        if previous.get("context", "general") != target.get("context", "general"):
            raise ProposalRejected("merge_context", "Keep different contexts separate")
        retained = target.get("sources") or []
        if any(source not in retained for source in previous.get("sources") or []):
            raise ProposalRejected("merge_evidence", "Retain every source record or leave both pages active",
                                   path=previous_path, replacement=result)
        manual = manual_body(*initial[previous_path])
        if manual and manual not in pages[result][1]:
            raise ProposalRejected("manual_content_missing", "a merge must retain the predecessor's hand-written content")
        substitutions[previous_id] = page_id(result, pages[result][0])
    retired = {pid: initial[path][0] for path, pid, _ in retirements}
    publish_relations(pages, pending, substitutions, supplied, retired)
    for old in list(redirects):
        dest = resolve_redirect(old, redirects)
        if dest not in pages or old in blocked_paths:
            del redirects[old]
        else:
            redirects[old] = dest
    for path, (meta, body) in list(pages.items()):
        dependencies = set(string_list(meta.get("depends_on", []), "depends_on"))
        revisions = substitutions
        if path in required_links:
            past_ids = cited_page_aliases(cited_pages[path], pages, redirects, known_ids)
            revisions = {**past_ids, **substitutions}
            required = {revisions.get(dep, dep) for dep in required_links[path]}
            unresolved = required - known_ids
            if unresolved:
                invalid_ids = sorted(ref for ref in unresolved if KEY.fullmatch(ref))
                raise ProposalRejected("unresolved_wiki_dependency", "unresolved wiki-page dependency",
                                       path=path, dependency_ids=invalid_ids)
        deps = {revisions.get(dep, dep) for dep in dependencies}
        if path in required_links:
            # Suggested graph links have authority only when the target exists.
            # Citations and existing hand-written links were checked above.
            deps.intersection_update(known_ids)
            deps.discard(page_id(path, meta))
        if deps != dependencies:
            meta = {**meta, "depends_on": sorted(deps)}
        if redirects:
            original = body
            body = fix_links(body, moved.get(path, path), path, redirects, pages)
            if body != original and MANAGED_START in body and MANAGED_END in body:
                old_managed = original.split(MANAGED_START, 1)[1].split(MANAGED_END, 1)[0].strip()
                if meta.get("dreamer_body_sha256") == digest(old_managed):
                    managed = body.split(MANAGED_START, 1)[1].split(MANAGED_END, 1)[0].strip()
                    meta = {**meta, "dreamer_body_sha256": digest(managed)}
        pages[path] = meta, body
    # Use the same Markdown semantics as the reader, after resolving moves.
    # An existing broken link must not block an unrelated repair.
    from .wiki_index import resolved_links
    for path in cited_pages:
        old = moved.get(path, path)
        previous = initial.get(old, ({}, ""))[1]
        # An untouched manual link moves with its page. Only destinations
        # that were actually missing can qualify for the exemption.
        prior = set()
        for original, relocated in zip(resolved_links(old, previous),
                                       resolved_links(path, previous), strict=True):
            if original.startswith("wiki/") and original not in initial and original not in (NAV, TODO_INDEX):
                prior.update((original, relocated))
        missing = {dest for dest in resolved_links(path, pages[path][1])
                   if dest.startswith("wiki/") and dest not in pages
                   and dest not in (NAV, TODO_INDEX) and dest not in prior}
        if missing:
            raise ProposalRejected("missing_link_target", "Link to an existing wiki page",
                                   path=path, target=min(missing))
    # Only explicit, validated source keys on changed pages. Exclude inherited
    # dependencies, the rest of the batch and writes superseded in this pass.
    return {item["id"] for path, evidence in cited_pages.items()
            if path in pages and pages[path] != initial.get(path) for item in evidence}
