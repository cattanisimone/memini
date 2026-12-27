"""Reconcile classified evidence, independently of batch and arrival order."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
import math
import re

import yaml

from .dreamer_policy import FRONT, digest, load_metadata
from .raw_layout import raw_path_aliases

POLICY = 1
DAILY = re.compile(r"extractors/([^/]+)/daily/\d{4}/\d\d/\d\d/[^/]+\.md$")
KINDS = {"correction", "proposal", "assignment", "context", "arranged", "use", "fulfilled",
         "cancelled", "released", "expires", "due", "conflict"}
BACKFILL = 12
HITS = 6


def daily_metadata(path, text):
    """Accept only flat, bounded headers. Never treat extraction time as validity."""
    match = DAILY.fullmatch(path)
    header = FRONT.match(text[:8192])
    if not match or not header:
        return {}
    try:
        data = load_metadata(header[1])
    except (yaml.YAMLError, ValueError, RecursionError, OverflowError):
        return {}
    if not isinstance(data, dict) or data.get("source") != match[1]:
        return {}
    keep = {}
    for key in ("source_id", "version", "kind", "reference", "context"):
        value = data.get(key)
        if isinstance(value, str) and 0 < len(value) <= 1024 and value.isprintable():
            keep[key] = value
    if not {"source_id", "version"} <= keep.keys():
        return {}
    for key in ("observed_at", "acquired_at", "effective_at", "starts_at", "ends_at", "due_at"):
        value = data.get(key)
        if isinstance(value, datetime):
            value = value.isoformat()
        if isinstance(value, str) and len(value) <= 40:
            try:
                if datetime.fromisoformat(value).utcoffset() is not None:
                    keep[key] = value
            except ValueError:
                pass
    return keep


def origins(meta, author):
    if not meta:
        return []
    keys = [author + "/" + meta["source_id"]]
    if ref := meta.get("reference"):
        # A change in the supporting excerpts does not create another witness.
        keys.append(ref.partition(":context:")[0])
    return ["origin-" + digest(k) for k in keys]


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("invalid effective day")
    return value


def reconcile(events, subject, *, today, sources=None):
    """Only explicit classified transitions carry dates. Missing order stays unknown."""
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 160:
        raise ValueError("missing object")
    rows = []
    for item in events:
        if not isinstance(item, dict) or set(item) - {"source", "kind", "object", "effective", "actor"}:
            raise ValueError("bad observation")
        if item.get("object") != subject:
            continue
        key, kind = item["source"], item["kind"]
        if kind not in KINDS or item.get("actor", "unknown") not in {"owner", "other", "unknown"}:
            raise ValueError("bad classification")
        if sources is not None and (key not in sources or sources[key].get("wiki_page_id")):
            raise ValueError("use a cited primary source")
        if item.get("actor", "unknown") != "unknown" and kind != "fulfilled":
            raise ValueError("execution needs a separate outcome")
        if sources is not None:
            src = sources[key]
            if src.get("kind") == "appointment" and kind in {"assignment", "fulfilled", "use", "released"}:
                raise ValueError("a schedule alone cannot establish performance")
            if ":primary:other:" in src.get("reference", "") and kind == "assignment":
                raise ValueError("a different speaker cannot accept for the owner")
        day = _day(item["effective"]) if "effective" in item else ""
        if day > today.isoformat() and kind not in {"expires", "due"}:
            continue
        rows.append((kind, key, day, item.get("actor", "unknown")))
    if not rows:
        raise ValueError("no applicable observation")
    by_kind = {}
    for kind, key, day, actor in sorted(set(rows)):
        by_kind.setdefault(kind, []).append((key, day, actor))

    def later(new, old):
        return bool(new and old and all(d for _, d, _ in old) and
                    max(d for _, d, _ in new) > max(d for _, d, _ in old))

    def independent(a, b):
        if sources is None:
            return a != b
        from .dreamer_entities import independent as separate
        return separate([sources[a], sources[b]])

    accepted = by_kind.get("assignment", [])
    completed = by_kind.get("fulfilled", [])
    withdrawn = by_kind.get("released", [])
    negative = by_kind.get("cancelled", [])
    inferred = any(independent(a[0], b[0]) for a in by_kind.get("arranged", [])
                   for b in by_kind.get("use", []))
    positive = completed or (by_kind["use"] + by_kind["arranged"] if inferred else [])
    actors = {a for _, _, a in completed if a != "unknown"}
    actor = next(iter(actors)) if len(actors) == 1 else "unknown"
    strength = "explicit" if completed else "strong" if inferred else "hypothesis"
    goal = "satisfied" if positive else "unknown"
    if "conflict" in by_kind or len(actors) > 1 or (negative and not later(positive, negative)):
        status, strength, goal, actor = "review", "conflict", "disputed", "unknown"
        if later(accepted, negative + positive) and "conflict" not in by_kind:
            status, strength, goal = "open", "hypothesis", "unknown"
    elif withdrawn and not later(accepted, withdrawn):
        status = "cancelled" if not accepted or later(withdrawn, accepted) else "review"
    elif positive and not later(accepted, positive):
        status = "done" if actor == "owner" else "satisfied"
    elif accepted:
        expired = by_kind.get("expires", [])
        status = "historical" if expired and all(d and d < today.isoformat() for _, d, _ in expired) else "open"
        goal, strength, actor = "unknown", "hypothesis", "unknown"
    elif "proposal" in by_kind or "correction" in by_kind:
        status = "withdrawn"
    else:
        status = "review"
    observations = [dict(kind=t, source=k, **({"effective": d} if d else {}),
                         **({"actor": a} if a != "unknown" else {})) for t,k,d,a in sorted(set(rows))]
    return dict(policy=POLICY, object=subject, observations=observations,
                status=status, goal=goal, strength=strength,
                actor=actor, assigned=bool(accepted), support=sorted({k for t,k,_,_ in rows
                if t not in {"cancelled", "conflict", "context"}}),
                contrary=sorted({k for t,k,_,_ in rows if t in {"cancelled", "conflict"}}))


def _tokens(text):
    from .dreamer_inputs import normalized_words
    # Keep neither message text nor labels in the checkpoint.
    return sorted({digest(w)[:16] for w in normalized_words(text[:1800]) if len(w) >= 4})[:48]


def _scope(source):
    return digest(source.get("context") or "extractor/" + source["author"])[:16]


def recall(raw, sha, files, state, entries, rows, pages, *, discover=False):
    """Index completed daily records only. Read selected blobs through the intake gate."""
    from .dreamer_inputs import collect_evidence, evidence_cursor
    cache = state.get("daily_lookup", {})
    done = state.get("processed", {})
    eligible = {p: files[p] for p in files if DAILY.fullmatch(p) and
                evidence_cursor(files, p, done)[-1] == -1}
    denied = {k for e in entries for k in e["evidence_ids"]}
    index = {p: rec for p, rec in cache.items() if eligible.get(p) == rec["blob"]
             and not denied.intersection(raw_path_aliases(p))}
    stats = dict(policy=POLICY, read=0, selected=0, excluded=len(cache)-len(index))
    fresh = {row["source"]["path"]:row for row in rows}

    def read(path):
        stats["read"] += 1
        subset = {path: files[path]}
        manifest = path.rsplit("/", 1)[0] + "/manifest.json"
        if manifest in files:
            subset[manifest] = files[manifest]
        found = collect_evidence(raw, sha, subset, {}, entries, 2, 2400)
        if len(found) == 1 and found[0]["source"].get("source_id"):
            return found[0]
        stats["excluded"] += 1
        return None

    # Limit the cost of upgrading an existing store. New observations go first.
    pending = sorted(eligible.keys() - index.keys() - fresh.keys(), reverse=True)
    for path in [*sorted(fresh.keys() & eligible.keys()), *pending[:BACKFILL]]:
        row = fresh.get(path) or read(path)
        rec = {"blob": files[path]}
        if row and row["source"].get("source_id"):
            src = row["source"]
            body = row["text"].split("---", 2)[-1].strip()
            label = re.match(r"«([^»]{1,160})»\s*·", body)
            rec.update(scope=_scope(src), origins=src["origin_ids"],
                       day=(datetime.fromisoformat(src["observed_at"]).date().isoformat()
                            if src.get("observed_at") else ""),
                       thread=digest(label[1].casefold()) if label else "",
                       terms=_tokens(body[label.end():] if label else body))
        index[path] = rec
    if index:
        state["daily_lookup"] = index
    else:
        state.pop("daily_lookup", None)
    stats["pending"] = max(0, len(pending)-BACKFILL)
    seeds = [index[p] for p in fresh if p in index]
    seed_paths = set(fresh)
    # The rotating half of the existing Wiki window supplies a periodic review.
    # No extra model call and no unbounded chase through related subjects.
    if not rows:
        for page in pages:
            if page.get("type") == "todo" and page.get("editable"):
                seed_paths = {s["path"] for s in page["sources"] if isinstance(s, dict)
                              and s.get("path") in index and index[s["path"]].get("terms")}
                seeds = [index[p] for p in sorted(seed_paths)[:4]]
                if seeds:
                    break
    anchor = None
    if discover and not rows:
        # Alternate a cited task with a rotating source, including previously
        # unreferenced evidence. The seed itself needs a real citation too.
        candidates = sorted(p for p, rec in index.items() if rec.get("terms"))
        if candidates and (not seeds or state.get("event_turn")):
            cursor = state.get("event_cursor", "")
            anchor = next((p for p in candidates if p > cursor), candidates[0])
            state["event_cursor"] = anchor
            seed_paths, seeds = {anchor}, [index[anchor]]
            state.pop("event_turn", None)
        elif seeds:
            anchor = min(seed_paths)
            state["event_turn"] = True
    freq = Counter(w for rec in index.values() for w in rec.get("terms", []))
    scores = {}
    groups = {}
    followups = set()
    for seed in seeds:
        if not seed.get("terms"):
            continue
        for path, rec in index.items():
            if path in seed_paths or rec.get("scope") != seed["scope"]:
                continue
            common = set(rec["terms"]).intersection(seed["terms"])
            exact = bool(set(rec["origins"]).intersection(seed["origins"]))
            same = bool(seed["thread"] and seed["thread"] == rec["thread"])
            if not (exact or common or same):
                continue
            delta = None
            if seed["day"] and rec["day"]:
                delta = (date.fromisoformat(rec["day"]) - date.fromisoformat(seed["day"])).days
            if not (exact or len(common) >= 2 or (same and delta is not None and abs(delta) <= 60)
                    or any(freq[w] <= 3 for w in common)):
                continue
            if same and common and delta is not None and 0 < delta <= 60:
                followups.add(path)
            score = sum(math.log1p(len(index)/freq[w]) for w in sorted(common))
            if delta is not None:
                score += 4/(1+abs(delta)/14) + (2 if delta > 0 else 0)
            score += 100*exact + 3*same
            if score > scores.get(path, -1):
                scores[path] = score
                groups[path] = "origin" if exact else "thread" if same else "related"
    ranked = sorted(scores, key=lambda p: (-scores[p], p))
    # Preserve both directions of the conversation and reserve space for
    # corroboration outside the channel. A shared label is only a ranking hint.
    selected = []
    for group, limit in (("origin", 2), ("thread", 3), ("related", 2)):
        candidates = [p for p in ranked if groups[p] == group]
        if group == "thread":
            # Keep one later topical turn even when closer repetitions score higher.
            # Date orders recall only. It never establishes the outcome.
            late = max((p for p in candidates if p in followups),
                       key=lambda p: index[p]["day"], default=None)
            if late and late not in candidates[:limit]:
                candidates.insert(limit - 1, late)
        selected.extend(candidates[:limit])
    prior = []
    candidates = ([anchor] if anchor and ranked else []) + selected + ranked
    for path in list(dict.fromkeys(candidates))[:HITS]:
        row = read(path)
        if row and _scope(row["source"]) == index[path]["scope"]:
            prior.append(row)
    stats.update(selected=len(prior), candidates=len(scores))
    return prior, stats


def review_target(pages, raw_files, state, today, limit):
    """One bounded maintenance slot. Invalidations precede normal rotation."""
    from .dreamer_publish import manual_body
    choices = []
    cursor = state.get("task_cursor", "")
    for path, (meta, body) in pages.items():
        if (meta.get("type") != "todo" or len(body) > limit or manual_body(meta, body)
                or not meta.get("sources") or meta.get("reflection_topic")):
            continue
        stale = stale_keys(meta, raw_files)
        assessment = meta.get("assessment")
        observations = assessment.get("observations") if isinstance(assessment, dict) else None
        expiry = any(o.get("kind") == "expires" and o.get("effective", "9999") < today.isoformat()
                     for o in (observations if isinstance(observations, list) else [])
                     if isinstance(o, dict) and isinstance(o.get("effective"), str))
        priority = (stale or expiry) and meta.get("status") == "open"
        choices.append((not priority, path <= cursor, path))
    if choices:
        path = min(choices)[2]
        state["task_cursor"] = path
        return path


def stale_keys(meta, files):
    return [s["id"] for s in meta.get("sources", []) if isinstance(s, dict) and s.get("id")
            and isinstance(s.get("path"), str) and DAILY.fullmatch(s["path"])
            and (s["path"] not in files or s.get("blob", files[s["path"]]) != files[s["path"]])]
