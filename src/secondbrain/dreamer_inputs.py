"""Pin Git inputs; build bounded, source-attributed context for one model run."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import quote

from .source_urls import SOURCE_URL_BASE
from .dreamer_policy import (KEY, checked_request, digest, page_id, references, page_relations,
                             page_classification, classification_owner_managed)
from .raw_layout import legacy_raw_path, raw_path_aliases


def raw_paths(files):
    return sorted(p for p in files
                  if (p.startswith("mcp/") and p.endswith("/capture.json"))
                  or (p.startswith("extractors/") and p.endswith(".md")))


def collect_requests(raw, raw_sha, files, state, entries, writers):
    """Prioritize trusted controls across all pending paths before data work."""
    known = {item["id"] for item in entries}
    inspected = state.setdefault("checked_captures", {})
    for path in sorted(files):
        pieces = path.split("/")
        if (len(pieces) != 4 or pieces[0] != "mcp" or pieces[1] not in writers
                or pieces[3] != "capture.json" or inspected.get(path) == files[path]):
            continue
        data = json.loads(raw.read(path, raw_sha))
        if data.get("kind") == "forget":
            if data.get("writer") != pieces[1]:
                raise ValueError(f"capture attribution mismatch: {path}")
            request_id = "/".join(pieces[:-1])
            if data.get("evidence_id") != request_id:
                raise ValueError("invalid forget request identity")
            if request_id not in known:
                entry = checked_request(data.get("payload"))
                entries.append({"id": request_id, "raw_sha": raw_sha, **entry})
                known.add(request_id)
        inspected[path] = files[path]


EPISODE = re.compile(r"(?im)^(?:#{1,6}\s+)(?:[*_\x60\[]*)([CM]\d{1,5})(?!\w)")
EPISODE_CONTEXT_CHARS = 1500

FOOTER = re.compile(r"(?im)^#{1,2}\s+(?:knowledge connections|linked context|gaps|lacune)\b")
CHAT_LINK = re.compile(r"https?://(?:chatgpt\.com|chat\.openai\.com)/c/([a-f0-9-]{15,64})\b", re.I)


def conversation_sources(content, export_id):
    """Only explicit references to conversations in this export carry provenance."""
    field = re.compile(r"(?im)^[-*]?[ \t]*source_reference:[ \t]*`?(" +
                       re.escape(export_id) + r"#C\d{1,5})(?=[` \t\r\n,(]|$)")
    return {match for match in field.findall(content) if match.startswith(export_id + "#C")}


def evidence_units(raw, raw_sha, files, path):
    """Expose typed episodes as units while preserving offsets into the original file."""
    from .dreamer_state import daily_metadata, origins as daily_origins
    daily = {}
    data = raw.read(path, raw_sha)
    if path.startswith("mcp/"):
        obj = json.loads(data)
        if obj["kind"] == "forget":
            return "", []
        text = json.dumps(obj["payload"], ensure_ascii=False, sort_keys=True)
        event_id = obj["evidence_id"]
        parts = [(0, len(text), event_id, [event_id], None)]
        who, when = obj.get("writer"), obj.get("created_at")
        if isinstance(obj["payload"], dict):
            if when:
                daily["acquired_at"] = when
            from datetime import datetime
            stamp = obj["payload"].get("observed_at")
            if isinstance(stamp, str):
                try:
                    if datetime.fromisoformat(stamp).utcoffset() is not None:
                        when = stamp
                except ValueError:
                    pass
    else:
        text = data.decode("utf-8-sig")
        manifest_path = str(PurePosixPath(path).with_name("manifest.json"))
        meta = json.loads(raw.read(manifest_path, raw_sha)) if manifest_path in files else {}
        aliases = raw_path_aliases(path) | {PurePosixPath(path).name}
        docs = [item for item in meta.get("documents", []) if item.get("path") in aliases]
        if len(docs) > 1:
            raise ValueError(f"duplicate manifest entry for {path}")
        doc = docs[0] if docs else {}
        logical_path = legacy_raw_path(path)
        event_id = doc.get("evidence_id", logical_path)
        export_id = meta.get("export_id")
        who = logical_path.split("/")[1]
        # extracted_at records when the extractor observed a document, not when
        # any event described in it occurred. Older manifests stored it on the batch.
        metadata = doc.get("metadata")
        when = metadata.get("extracted_at") if isinstance(metadata, dict) else None
        if not isinstance(when, str) or not when.strip():
            when = meta.get("extracted_at")
        if not isinstance(when, str) or not when.strip():
            when = None
        if not meta:
            daily = daily_metadata(path, text)
            when = daily.pop("observed_at", None)
        elif when:
            daily = {"acquired_at": when}
        marks = list(EPISODE.finditer(text)) if export_id else []
        if not marks:
            parts = [(0, len(text), event_id, [event_id, *doc.get("evidence_ids", [])], None)]
        else:
            parts = []
            if marks[0].start():
                parts.append((0, marks[0].start(), event_id, [event_id], None))
            for i, marker in enumerate(marks):
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                footer = FOOTER.search(text, marker.end(), end)
                section_end = footer.start() if footer else end
                local_id = marker.group(1).upper()
                qualified = f"{export_id}#{local_id}"
                ids = [qualified, event_id]
                if local_id.startswith("M"):
                    ids.extend(conversation_sources(text[marker.start():section_end], export_id))
                parts.append((marker.start(), section_end, qualified, ids, local_id))
                if footer:
                    # Cross-links may restate any episode mentioned in this section.
                    linked = {f"{export_id}#{x.upper()}" for x in
                              re.findall(r"\b([CM]\d{1,5})\b", text[section_end:end], re.I)}
                    parts.append((section_end, end, event_id, sorted({event_id, *linked}), None))
    result = []
    for start, end, eid, ids, local_id in parts:
        if not isinstance(eid, str) or not all(isinstance(item, str) for item in ids):
            raise ValueError("invalid evidence identifiers")
        content = text[start:end]
        fingerprint_text = content
        if local_id:
            # An exporter can number exactly the same episode differently in an
            # overlapping batch. Normalize only the record label, never its facts.
            fingerprint_text = EPISODE.sub("## Episode", content, count=1)
        fp = "content-" + digest(" ".join(fingerprint_text.split()))
        thread_ids = set(CHAT_LINK.findall(content)) if local_id else set()
        origins = ["chat-" + digest(next(iter(thread_ids)).lower())] if len(thread_ids) == 1 else []
        if "source_id" in daily:
            origins = daily_origins(daily, who)
            daily["blob"] = files[path]
        record = {**daily, "evidence_id": eid, "evidence_ids": sorted(set(ids)),
                  "path": path, "sha": raw_sha, "author": who, "observed_at": when,
                  "origin_ids": origins, "fingerprint": fp}
        result.append((start, end, record))
    return text, result


def evidence_cursor(files, path, done):
    """Match the current evidence and manifest blobs to the durable text offset."""
    manifest_path = str(PurePosixPath(path).with_name("manifest.json"))
    version = files[path] + ":" + files.get(manifest_path, "")
    logical_path = legacy_raw_path(path)
    previous = done.get(logical_path, {})
    offset = previous.get("offset", 0) if previous.get("version") == version else 0
    return logical_path, version, offset


def scheduled_batch_size(files, state):
    """Use the larger measured batch only for a queue of pending MCP captures."""
    completed = state.get("processed", {})
    captures = 0
    for path in raw_paths(files):
        if evidence_cursor(files, path, completed)[2] == -1:
            continue
        if path.startswith("extractors/"):
            return 4
        captures += 1
    return 8 if captures >= 8 else 4


def _capture(source):
    parts = source["path"].split("/")
    return (len(parts) == 4 and parts[0] == "mcp" and parts[3] == "capture.json"
            and bool(parts[1] and parts[2]) and source["author"] == parts[1]
            and source["evidence_id"] == "/".join(parts[:3]))


def record_handling(rows, before, state, referenced):
    """Fold only validated fragments into a version-specific historical outcome."""
    for row in rows:
        source = row["source"]
        if not _capture(source):
            continue
        path = source["path"]
        record = state["processed"][path]
        current = "referenced" if source["id"] in referenced else "reviewed"
        start = source["span"][0]
        if start:
            prior = record.get("handling")
            if prior is None:
                previous = before.get("processed", {}).get(path, {})
                if previous.get("version") == record["version"] and previous.get("offset") == start:
                    prior = previous.get("handling")
            if prior not in ("reviewed", "referenced", "mixed"):
                continue  # Older partial checkpoint. The prefix is unknown.
            if prior != current:
                current = "mixed"
        record["handling"] = current


def collect_evidence(raw, sha, files, state, entries, limit, chunk_size):
    done = state.setdefault("processed", {})
    seen = set(state.setdefault("seen_content", []))
    excluded = set().union(*(set(entry["evidence_ids"]) for entry in entries)) if entries else set()
    rows = []
    # Keep fragments from one channel together for context. Give the other channel
    # first choice on the next committed pass, even if a large file is unfinished.
    preferred = state.get("next_evidence_channel", "mcp")
    paths = raw_paths(files)
    paths.sort(key=lambda path: not path.startswith(preferred + "/"))
    for path in paths:
        logical_path, version, offset = evidence_cursor(files, path, done)
        if offset == -1:
            continue
        text, parts = evidence_units(raw, sha, files, path)
        duplicate = False
        for start, stop, source in parts:
            if stop <= offset:
                continue
            keys = {*raw_path_aliases(path), source["fingerprint"], *source["evidence_ids"], *source["origin_ids"]}
            # Distinct captures from different actors may use identical words.
            # Collapse exact repeats within one actor/extractor, preserve attribution.
            corpus_key = digest(str(source["author"]) + "\n" + source["fingerprint"])
            if keys & excluded or corpus_key in seen:
                duplicate = offset == 0 and keys.isdisjoint(excluded) and _capture(source)
                offset = stop
                continue
            offset = max(offset, start)
            while offset < stop and len(rows) < limit:
                end = min(offset + chunk_size, stop)
                key = "src-" + digest(f"{sha}:{path}:{offset}:{end}")[:20]
                first = text.count("\n", 0, offset) + 1
                last = first + text.count("\n", offset, end)
                resource = f"{SOURCE_URL_BASE}/{raw.repo}/blob/{sha}/{quote(path)}#L{first}-L{last}"
                if path.endswith(".json"):
                    resource = resource.split("#")[0]
                record = {**source, "id": key, "resource": resource, "span": [offset, end]}
                row = {"source": record, "text": text[offset:end]}
                # Context never crosses the current evidence unit (which has
                # already passed the forgetting and deduplication checks).
                # The citation and durable cursor still refer only to the chunk.
                if offset > start:
                    row["context_before"] = text[max(start, offset - EPISODE_CONTEXT_CHARS):offset]
                if end < stop:
                    row["context_after"] = text[end:min(stop, end + EPISODE_CONTEXT_CHARS)]
                rows.append(row)
                offset = end
            if offset >= stop:
                seen.add(corpus_key)
            if len(rows) == limit:
                break
        done[logical_path] = {"version": version, "offset": -1 if offset >= len(text) else offset}
        if duplicate:
            done[logical_path]["handling"] = "duplicate"
        if len(rows) == limit:
            break
    if rows:
        first_path = rows[0]["source"]["path"]
        state["next_evidence_channel"] = "extractors" if first_path.startswith("mcp/") else "mcp"
    state["seen_content"] = sorted(seen)
    return rows


def normalized_words(text):
    # Ignore invisible formatting and normalize compatibility characters in
    # comparison only. Preserve original source text and canonical page titles.
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    return re.findall(r"\w+", normalized)


def review_pairs(pages, sweep):
    """Find same-scope review candidates without treating title matches as identity."""
    groups = {}
    for path, (meta, _) in pages.items():
        if path.endswith("/index.md") or meta.get("type") == "index":
            continue
        title = tuple(normalized_words(str(meta.get("title") or "")))
        if not title:
            continue
        tags = page_classification(meta)
        # A specific secondary tag can connect notes from different sources.
        anchors = {t for t in tags.get("domain", []) if "/" in t}
        groups[path] = (meta.get("context", "general"), title, anchors, set(tags.get("project", [])))
    frequency = Counter(w for _, title, _, _ in groups.values() for w in set(title))
    # Reordering and function words can hide equivalent titles. Require rare
    # anchors without project context. This is a review hint only.
    glue = {"the", "of", "a", "in", "di", "e", "il", "la", "del", "della", "da", "su", "per"}
    signatures = {p: sorted(w for w in title if w not in glue)
                  for p, (_, title, _, _) in groups.items()}
    # Compare bounded prose only for candidates with a distinctive title
    # term. Exclude headings, generated source URLs and citation labels.
    prose = {}

    def overlapping(a, b):
        for path in (a, b):
            if path not in prose:
                lines = (line for line in pages[path][1][:3000].splitlines()
                         if not line.lstrip().startswith(("#", "[^", "<!--")))
                text = re.sub(r"\[\^[^\]]+\]|https?://\S+", "", " ".join(lines))
                prose[path] = {w for w in normalized_words(text) if len(w) >= 4}
        both = len(prose[a] & prose[b])
        return both >= 8 and both * 2 >= min(len(prose[a]), len(prose[b]))

    pairs = {}
    for seed in sweep:
        if seed not in groups:
            continue
        scope, title, tags, projects = groups[seed]
        terms = {w for w in title if len(w) >= 4 and frequency[w] <= 12}
        for path, (ctx, other, domains, memberships) in groups.items():
            if ctx != scope or path == seed:
                continue
            shared = terms.intersection(other)
            if title == other:
                reason = "same title"
            elif (len(signatures[seed]) >= 3 and shared and signatures[seed] == signatures[path]
                  and (projects & memberships or (not projects and not memberships and len(shared) >= 2))):
                reason = "check reordered title"
            elif (shared and (len(shared) >= 2 or projects & memberships)
                  and (pages[seed][0].get("type") == "todo") == (pages[path][0].get("type") == "todo")
                  and page_id(path, pages[path][0]) not in page_relations(pages[seed][0])
                  and page_id(seed, pages[seed][0]) not in page_relations(pages[path][0])
                  and overlapping(seed, path)):
                reason = "check overlapping evidence"
            elif (projects & memberships and path.startswith("wiki/projects/")
                  and PurePosixPath(path).stem in projects & memberships
                  and page_id(path, pages[path][0]) not in page_relations(pages[seed][0])
                  and page_id(seed, pages[seed][0]) not in page_relations(pages[path][0])):
                reason = "check project link"
            elif (bool(projects) != bool(memberships) and shared and
                  (tags & domains or any(shared.intersection(p.split("-")) for p in projects | memberships))):
                reason = "check project membership"
            else:
                continue
            priority = ({"same title": 0, "check reordered title": 1, "check overlapping evidence": 1,
                         "check project membership": 2, "check project link": 3}[reason],
                        -len(shared), seed, reason)
            if path not in pairs or priority < pairs[path]:
                pairs[path] = priority
    return pairs


def context_pages(pages, sha, wiki, state, evidence_rows, max_pages, body_limit, blocked=False,
                  requested_paths=(), candidate_lookup=None, covered=()):
    """Combine topical matches and a rotating sweep, including no-ingest runs."""
    from .dreamer_policy import NAV, TODO_INDEX

    # Generated answers never become premises, merge targets or ordinary edits.
    pages = {p: row for p, row in pages.items() if not row[0].get("reflection_topic")}
    paths = sorted(set(pages) - {NAV, TODO_INDEX})
    if not paths:
        return [], set(), {}
    cursor = state.get("cursor", "")
    split = next((i for i, p in enumerate(paths) if p > cursor), 0)
    rotated = paths[split:] + paths[:split]
    # Half of every window rotates so a busy topic cannot starve quiet pages.
    sweep = rotated[:max(1, max_pages // 2)]
    state["cursor"] = sweep[-1]
    # The optional lookup sees only the current, already filtered page set.
    candidates = candidate_lookup(sweep) if candidate_lookup is not None else []
    semantic_rank = {path: rank for rank, path in enumerate(dict.fromkeys(candidates)) if path in pages}
    episode_words = [normalized_words(" ".join(
        row.get(field, "") for field in ("context_before", "text", "context_after")))
        for row in evidence_rows]
    words = {word for episode in episode_words for word in episode if len(word) >= 4}
    phrases = [" " + " ".join(episode) + " " for episode in episode_words]
    ids = {ref for row in evidence_rows for ref in row["source"]["evidence_ids"]}
    episodes = {key for key in ids if re.search(r"#[CM]\d{1,5}$", key)}
    # A container ID from a multi-episode export is weak evidence. Keep
    # individual captures and explicitly referenced episodes ahead of titles.
    direct = {row["source"].get("evidence_id") for row in evidence_rows} - {None}
    pairs = review_pairs(pages, sweep)
    from .dreamer_entities import entity_candidates
    entity_peers = entity_candidates(pages, sweep, evidence_rows)

    def rank(path):
        meta, body = pages[path]
        title = normalized_words(str(meta.get("title") or ""))
        title_terms = {word for word in title if len(word) >= 4}
        terms = {word for word in normalized_words(path + " " + body[:900]) if len(word) >= 4}
        phrase = " " + " ".join(title) + " "
        exact = bool(title) and (len(title) > 1 or len(title[0]) >= 4) and any(
            phrase in episode for episode in phrases)
        # A likely canonical title is a retrieval candidate, never a merge
        # decision. Keep the existing rotation and evidence-origin priority.
        refs = references(meta)
        return (-bool(refs & episodes), -bool(refs & direct), -int(exact), path not in entity_peers,
                path not in semantic_rank, semantic_rank.get(path, 0),
                -bool(refs & ids), pairs.get(path, (4,))[:2],
                -len(title_terms & words), -len(terms & words), path)

    # After validation rejected an edit to an existing page outside the window,
    # give the next proposal its full body when it fits. Keep the rotating sweep.
    preferred = [p for p in dict.fromkeys(requested_paths)
                 if p in pages and p not in {NAV, TODO_INDEX} and p not in sweep and len(pages[p][1]) <= body_limit]
    selected = sweep + preferred[:max_pages - len(sweep)]
    # Reserve part of an idle review for missed tags. Keep ingestion, retry
    # context, the rotating half and the total model input budget unchanged.
    if not evidence_rows:
        # One slot for reconciliation, preserving the sweep and semantic lookup.
        matches = [p for p in pairs if p not in selected and len(pages[p][1]) <= body_limit]
        if matches and len(selected) < max_pages:
            selected.append(min(matches, key=lambda p: (pairs[p][:2], rank(p))))
    vacancies = min(max_pages - len(selected) - bool(semantic_rank), max_pages // 4)
    if not evidence_rows and vacancies > 0:
        for path in sorted(rotated[len(sweep):], key=lambda p: semantic_rank.get(p, float("inf"))):
            meta, body = pages[path]
            if (path in selected or path.endswith("/index.md") or meta.get("type") == "index"
                    or len(body) > body_limit
                    or "classification" in meta or classification_owner_managed(meta)):
                continue
            selected.append(path)
            vacancies -= 1
            if not vacancies:
                break
    # Preserve mandatory coverage, validation retries and reserved review slots.
    if not evidence_rows and len(selected) < max_pages:
        peers = [p for p in entity_peers if p not in selected and len(pages[p][1]) <= body_limit]
        if peers:
            selected.append(min(peers, key=lambda p: (pages[p][0].get("type") != "person",
                                                       digest(p) in covered, rank(p))))
    remaining = sorted(set(paths) - set(selected), key=rank)
    if covered and not evidence_rows and not requested_paths:
        # Keep reserved slots, the first two available hits and the tier
        # boundary. Only diversify hits 3–6. Never promote a filler over a hit.
        hits = [path for path in remaining if path in semantic_rank]
        shortlist = set(hits[2:6])
        upcoming = set(rotated[len(sweep):4 * len(sweep)])

        def idle_priority(path):
            if path in semantic_rank:
                if path in shortlist:
                    return (1, digest(path) in covered)
                return (0 if path in hits[:2] else 2,)
            if path in pairs:
                return (3,)
            # With no vector match, prefer a fresh filler that will not
            # immediately appear in the next mandatory sweep.
            return (4, digest(path) in covered, path in upcoming)

        remaining.sort(key=idle_priority)
    selected += remaining[:max_pages - len(selected)]
    return page_rows(selected, pages, sha, wiki, body_limit, blocked=blocked,
                     entity_peers=entity_peers, semantic_rank=semantic_rank, pairs=pairs)


def page_rows(selected, pages, sha, wiki, body_limit, *, blocked, history=True,
              entity_peers=(), semantic_rank=(), pairs=()):
    """Build the same pinned citation and edit scope for both initial and requested pages."""
    from .dreamer_entities import is_owner, aliases
    extended = os.getenv("BRAIN_EXTENDED_REVIEW") == "1"
    if extended:
        from .extended_review import reading_copy, topics
    rows, editable, sources = [], set(), {}
    for path in selected:
        meta, body = pages[path]
        pid = page_id(path, meta)
        original = body
        if extended:
            body = reading_copy(meta, body, body_limit)
        complete = len(body) <= body_limit
        if complete:
            editable.add(path)
        # Historical patches may contain actively forgotten text. Current content
        # and commit attribution still provide context after a forget command.
        revisions = wiki.history(path, limit=3, sha=sha) if history else []
        hist = [{k: item.get(k) for k in ("sha", "author", "committer", "verified", "date")}
                for item in revisions]
        if not blocked:
            for dest, old in zip(hist, revisions):
                dest["patch"] = (old.get("patch") or "")[:900]
        key = "wiki-" + digest(f"{sha}:{path}")[:20]
        sources[key] = {"id": key, "resource": f"{SOURCE_URL_BASE}/{wiki.repo}/blob/{sha}/{quote(path)}",
                        "path": path, "sha": sha, "wiki_page_id": pid}
        for item in meta.get("sources", []):
            if isinstance(item, dict) and KEY.fullmatch(str(item.get("id", ""))) and item.get("resource"):
                sources[item["id"]] = item
        row = {"id": pid, "title": meta.get("title"), "path": path, "editable": complete,
               "source_key": key, "sources": meta.get("sources", []),
               "depends_on": meta.get("depends_on", []),
               "relations": page_relations(meta),
               "body": body[:body_limit], "history": hist,
               "classification": page_classification(meta),
               "classification_reviewed": "classification" in meta,
               "classification_owner_managed": classification_owner_managed(meta)}
        if extended and complete and len(body) > 3500 and (summary := topics(body)):
            row["section_review"] = summary
        if body != original:
            row["generated_references_omitted"] = True
        row.update(type=meta.get("type"), context=meta.get("context", "general"))
        if is_owner(path, meta):
            row["owner_profile"] = True
        if names := aliases(meta, body):
            row["aliases"] = names
        if path in entity_peers and entity_peers[path][0]:
            peer, reason = entity_peers[path]
            row["review_with"] = {"path": peer, "reason": reason}
        if path in semantic_rank:
            row["retrieval_hint"] = "vector candidate, not confirmed identity or a duplicate"
        if path in pairs:
            _, _, peer, reason = pairs[path]
            row["review_with"] = {"path": peer, "reason": reason}
        if meta.get("type") == "todo":
            row.update(status=meta.get("status"), status_date=meta.get("status_date"))
            if "assessment" in meta:
                row["assessment"] = meta["assessment"]
        rows.append(row)
    return rows, editable, sources
