"""Bounded reads, revision tracking and offline simulation for the extractor runner."""
from datetime import datetime, timedelta, timezone

from ...agent_capture_redaction import redact_text
from ...extractors.framework import Evidence, digest
from ..catalog import LIMITS, PROFILES, SCOPES, validate
from .contracts import Page, Record, Request, require
from .policy import preflight, selected, transform


def request(spec, container, start, end, cursor=None):
    opts = spec.options
    scope = opts["scope"]
    delay = timedelta(minutes=opts.get("settle_minutes", 30 if spec.adapter == "meetings" else 0)
                      + opts.get("quiet_minutes", 0))
    calendar = spec.adapter == "calendar"
    return Request(spec.adapter, container,
                   start - delay - timedelta(days=opts.get("past_days", 3 if calendar else 0)),
                   end - delay + timedelta(days=opts.get("future_days", 14 if calendar else 0)),
                   cursor, opts["access"].get("agent_profile"),
                   tuple(opts.get("sections", ["notes", "summary"])) if spec.adapter == "meetings" else (),
                   scope.get("direct_messages", False), scope.get("group_messages", False),
                   tuple(opts.get("fields", ["Status"])) if spec.adapter == "projects" else (),
                   opts.get("query", ""))


def validate_row(q, row):
    require(isinstance(row, Record) and isinstance(row.at, datetime) and row.at.utcoffset() is not None)
    require(all(isinstance(v, str) and v.strip() and v.isprintable() and len(v) <= 2000
                for v in (row.id, row.reference)))
    require(isinstance(row.text, str) and isinstance(row.revision, str) and isinstance(row.thread, str))
    require(row.reference == redact_text(row.reference))
    require(isinstance(row.sender, str) and len(row.sender) <= 512)
    require(isinstance(row.event, str) and (not row.event or
            (q.source == "meetings" and row.event.isprintable() and len(row.event) <= 2000)))
    require(all(type(v) is bool for v in (row.mentioned, row.followed, row.truncated)))
    require(row.visibility == "channel" or (q.source == "chat" and (
        (row.visibility == "direct" and q.direct_messages) or
        (row.visibility == "group" and q.group_messages))))
    if q.source == "ai":
        require(row.origin in ("user", "assistant", "summary", "candidate"))
    else:
        require(row.origin == "source")
    require(isinstance(row.sections, dict) and row.sections.keys() <= set(q.sections)
            and all(isinstance(v, str) for v in row.sections.values()))
    require(not row.text if q.source == "meetings" else bool(row.text.strip()))
    require(all("\0" not in t and len(t) <= LIMITS["max_chars"] for t in (row.text, *row.sections.values())))


def read_window(spec, binding, groups, start, end, limits):
    pages = count = chars = 0
    rows = {}
    for group in groups:
        cursor, seen = None, set()
        while True:
            pages += 1
            require(pages <= limits["max_pages"])
            q = request(spec, group, start, end, cursor)
            page = binding.read(q)
            require(isinstance(page, Page) and page.complete is True and isinstance(page.records, list))
            count += len(page.records)
            require(count <= limits["max_records"])
            for row in page.records:
                validate_row(q, row)
                chars += len(row.text) + sum(map(len, row.sections.values()))
                require(chars <= limits["max_chars"])
                key = group, row.id
                require(key not in rows or rows[key] == row)
                rows[key] = row
            cursor = page.cursor
            if cursor is None:
                break
            require(isinstance(cursor, str) and 0 < len(cursor) <= 4096 and cursor not in seen)
            seen.add(cursor)
    return rows


def source_collector(spec, *, bindings=None, models=None):
    """Build a collector. The runner applies the normal lock, receipts and Git transaction."""
    opts, source = spec.options, spec.adapter
    validate(source, opts)
    access = opts["access"]
    alias = access["binding"]
    profile = PROFILES[access["tool_profile"]]
    plural, singular, _ = SCOPES[source]
    rules = {r[singular]: r for r in opts.get("rules", [])}
    groups = sorted(opts["scope"][plural], key=lambda k: rules.get(k, {}).get("priority") != "high")
    limits = {**LIMITS, **opts.get("limits", {})}
    identity = digest([spec.id, source, profile.service, alias])
    instructions = opts.get("ai", {}).get("instructions", "")
    binding = (bindings or {}).get((spec.id, alias))
    if binding is None and profile.method == "gh":
        from ...extractors.source_github import github
        binding = github(alias, groups)
    allowed = preflight(spec, binding, models, groups, rules)

    def collect(start, end, old):
        require(not old or old.get("source_identity") == identity)
        # Finish and validate every page before calling any secondary model.
        rows = read_window(spec, binding, groups, start, end, limits)
        boards = []
        if source == "projects":
            boards = sorted({digest(group) for group, _ in rows})
            previous = set(old.get("populated_boards", []))
            # A formerly populated board may now be invisible or its filter may have changed.
            require(not (previous & {digest(group) for group in groups}) - set(boards))
        last = old.get("observed", {})
        require(isinstance(last, dict))
        observed, result = {}, []
        partial = profile.coverage == "partial" or not binding.full
        for (group, item), row in rows.items():
            rule = rules.get(group, {})
            output = rule.get("output", "excerpts")
            require(output != "original" or not row.truncated)
            key = digest([identity, group, item, row.origin])
            prior = last.get(key, {})
            sections = {k: digest(v) for k, v in row.sections.items()}
            if row.event:
                sections["event"] = digest(row.event)
            fingerprint = digest([row.revision, row.text, sections, row.thread, row.truncated])
            if prior.get("revision") == fingerprint:
                observed[key] = prior
                continue
            # Returning to a previous value after an intervening edit is another change.
            version = digest([fingerprint, prior.get("version")])
            observed[key] = {"revision": fingerprint, "version": version, "sections": sections}
            text = row.text
            if source == "meetings":
                pieces = []
                for section in opts.get("sections", ["notes", "summary"]):
                    if section not in sections or prior.get("sections", {}).get(section) == sections[section]:
                        continue
                    if row.sections[section].strip():
                        pieces.append(section + "\n" + row.sections[section])
                    elif section in prior.get("sections", {}):
                        pieces.append(section + " cleared")
                text = "\n\n".join(pieces)
                if row.event and (text or prior.get("sections", {}).get("event") != sections["event"]):
                    text = (text + "\n\nCalendar match · " + row.event).strip()
            if not text or not selected(text, row, rule):
                continue
            text = redact_text(text)
            if "classify" in allowed and not transform(allowed["classify"], "classify", text, instructions):
                continue
            if output == "summary":
                text = transform(allowed["summarize"], "summarize", text, instructions)
            coverage = "partial" if partial or row.truncated else "full"
            kind = ".".join([source, row.origin, output, coverage, rule.get("priority", "normal")])
            result.append(Evidence(key, version, row.at, row.reference, kind, text))
        # Preserve section digests over empty windows. Bound the checkpoint independently
        # of task frequency and never store a cursor, source body or generated summary.
        recent = list(dict.fromkeys([*observed, *old.get("recent", [])]))[:3000]
        state = {"source_identity": identity, "recent": recent,
                 "observed": {k: observed[k] if k in observed else last[k] for k in recent}}
        if source == "projects":
            state["populated_boards"] = boards
        return result, state

    return collect


def simulate(spec):
    """Exercise selection with one invented record per group, without consulting any binding."""
    opts = spec.options
    profile = PROFILES[opts["access"]["tool_profile"]]
    plural, singular, _ = SCOPES[spec.adapter]
    groups = opts["scope"][plural]
    rules = {r[singular]: r for r in opts.get("rules", [])}
    sample = Record("sample", datetime.fromtimestamp(0, tz=timezone.utc),
                    "example:orbit", "Orbit launch decision", mentioned=True, sender="pilot@example.org")
    kept = sum(selected(sample.text, sample, rules.get(group, {})) for group in groups)
    return {"simulation": True, "source": spec.id, "method": profile.method,
            "coverage": profile.coverage, "containers": len(groups),
            "included": kept, "filtered": len(groups) - kept, "models_called": 0}
