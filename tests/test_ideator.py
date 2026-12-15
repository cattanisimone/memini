from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from secondbrain.ideator import generate, GATES


def test_grounding_history_and_independent_review():
    pair = ["wiki/a.md","wiki/b.md"]
    pages = {p:({},p) for p in pair}
    proposal = dict(title="Bridge", proposal="A and B", first_step="try", value="time",
                    category="synergy", sources=pair)
    calls = []
    def model(payload):
        calls.append(payload["stage"])
        if payload["stage"]=="generation":
            return {"actions":[proposal,dict(proposal,title="Existing"),
                               dict(proposal,title="Incorrect",sources=["wiki/missing.md",pair[1]])]}
        assert len(payload["candidates"])==1
        return {"actions":[{"index":0,"checks":{k:{"pass":True,"reason":"ok"} for k in GATES}}]}
    ideas=list(generate([tuple(pair)],pages,[{"title":"Existing"}],model))
    assert len(ideas)==1 and ideas[0]["title"]=="Bridge"
    assert calls==["generation","review"]


def test_no_forced_ideas():
    assert not list(generate([],{},[]))


# Exercise the exact page text passed to both model calls at a fixed UTC boundary.
class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 2, 1, tzinfo=timezone.utc).astimezone(tz)


CURRENT = "- [decision] @valid[2026-02-01,) @supersedes[#legacy] Use the ferry. [^b]"
REASON = "The road is closed because the bridge is being inspected."
EXCEPTION = "Exception: only the rescue crew may cross on foot. [^support]"
EARLY = "The ice chart must accompany each crate. [^chart]"
OBJECTION = "Cryostat shipments cannot use the ferry without a safety certificate. [^safety]"
OLD = "- [decision] @valid[2025-01-01,) Use the bridge. [^a]"
FUTURE = "- [decision] @valid[2026-02-02,) Reopen the road. [^later]"
EXPIRED = "- [preference] @valid[2025-09-10,2026-02-01) Travel at dawn. [^time]"
GAP = "\n\n".join(f"Observation {i}. Tide and temperature are stable." for i in range(90))
DEFS = "\n".join(f"[^{key}]: <https://example.test/{key}>" for key in
                 ("chart", "a", "b", "later", "support", "time", "safety", "demo"))
LONG_PAGE = "\n\n".join((
    "# Field notes", EARLY, "## Legacy", OLD, EXPIRED, FUTURE, GAP,
    "## Route", CURRENT, REASON, EXCEPTION, GAP, "## Cargo", OBJECTION, DEFS,
))


def prompts(page, proposal="Book a ferry for the cryostat", *, meta=None):
    pair = ("wiki/route.md", "wiki/science.md")
    peer = "## Station\nThe laboratory has a weekly delivery."
    pages = {pair[0]: ({"title": "Field notes", **(meta or {})}, page), pair[1]: ({"title": "Laboratory"}, peer)}
    calls = []

    def answer(payload):
        calls.append(payload)
        if payload["stage"] == "generation":
            return {"actions": [dict(title="Cargo", proposal=proposal, category="synergy",
                                     first_step="Review cargo", value="Save time", sources=list(pair))]}
        return {"actions": []}

    with patch("secondbrain.ideator.datetime", Clock):
        list(generate([pair], pages, [], invoke=answer))
    assert [c["stage"] for c in calls] == ["generation", "review"]
    for call, limit in zip(calls, (1400, 3500), strict=True):
        assert set(call["pages"]) == set(pair)
        assert call["pages"][pair[1]] == peer
        assert 0 < len(call["pages"][pair[0]]) <= limit
    return tuple(call["pages"][pair[0]] for call in calls)


@pytest.mark.parametrize("stage", [0, 1], ids=["generation", "review"])
@pytest.mark.parametrize("target", [CURRENT, REASON, EXCEPTION, EARLY],
                         ids=["current", "reason", "exception", "earlier-evidence"])
def test_decision_packet(stage, target):
    assert target in prompts(LONG_PAGE)[stage].splitlines()


@pytest.mark.parametrize("target", [OLD, EXPIRED, FUTURE], ids=["replaced", "end-exclusive", "future"])
def test_outdated_rules_do_not_displace_current_evidence(target):
    assert all(target not in excerpt for excerpt in prompts(LONG_PAGE))


def test_review_can_recover_counterevidence_for_the_proposal():
    generation, review = prompts(LONG_PAGE)
    assert OBJECTION in review
    assert "Book a ferry" not in generation + review


@pytest.mark.parametrize("body", [
    "Short note with a dated rule.\n" + OLD + "\n" + DEFS,
    GAP,
    GAP + "\n\n" + FUTURE + "\n" + DEFS,
    GAP + "\n\n~~~md\n" + OLD + "\n~~~\n" + DEFS,
    GAP + "\n\n" + OLD,
    GAP + "\n\n" + CURRENT + "\n" + DEFS,  # absent predecessor anchor
], ids=["short", "plain", "future-only", "fenced", "undefined-footnote", "unknown-predecessor"])
def test_legacy_prefix_when_no_selection_is_needed(body):
    assert prompts(body) == (body[:1400], body[:3500])


def test_fenced_example_and_missing_source_never_become_decisions():
    demo = "- [decision] @valid[2026-02-01,) Unsafe example. [^demo]"
    broken = "- [decision] @valid[2026-02-01,) Unsupported. [^missing]"
    page = LONG_PAGE + "\n\n~~~\n" + demo + "\n~~~\n" + broken
    for excerpt in prompts(page):
        assert demo not in excerpt and broken not in excerpt
        assert "https://example.test/" not in excerpt


def test_newest_dated_evidence_survives_pressure_without_cutting_lines():
    rules = [f"- [preference] @valid[2026-01-{i:02d},) Keep sample {i} on deck. [^b]"
             for i in range(1, 31)]
    body = GAP + "\n\n" + "\n".join(rules) + "\n" + DEFS
    for excerpt in prompts(body):
        assert rules[-1] in excerpt
        assert all(line in body.splitlines() for line in excerpt.splitlines() if line.strip())


def test_independent_proposals_select_their_own_constraints():
    # The first window is saturated with distinct, short, cited observations.
    lines = [f"Rack {i} was inspected. [^r{i}]" for i in range(170)]
    constraints = ["Zirconium cannot travel unsealed. [^b]", "Xenon requires an escort. [^a]"]
    footnotes = [f"[^r{i}]: <https://example.test/r{i}>" for i in range(170)]
    body = "\n\n".join(lines + ["## Legacy", OLD, "## Today", CURRENT] + lines
                         + constraints + footnotes + [DEFS])
    outputs = [prompts(body, "Move " + key) for key in ("zirconium", "xenon")]
    assert outputs[0][0] == outputs[1][0]
    for (_, review), constraint in zip(outputs, constraints, strict=True):
        assert constraint in review


def test_followup_to_a_replaced_fact_is_not_reused_as_current_advice():
    historical = "Always take the bridge, even after a storm. [^a]"
    for excerpt in prompts(LONG_PAGE.replace(OLD, OLD + "\n\n" + historical)):
        assert historical not in excerpt
        assert CURRENT in excerpt


def test_a_future_replacement_does_not_retire_a_live_preference():
    future = "- [preference] @valid[2026-03-01,) @supersedes[#legacy] Use the tunnel. [^b]"
    body = "\n\n".join([GAP, "## Legacy", OLD, "## Next", future, DEFS])
    for excerpt in prompts(body):
        assert OLD in excerpt and future not in excerpt


def test_dated_examples_in_comments_are_not_promoted():
    page = GAP + "\n\n<!--\n" + OLD + "\n-->\n" + DEFS
    assert prompts(page) == (page[:1400], page[:3500])


def test_generation_uses_the_partner_page_without_copying_its_title():
    early = [f"Bay {i} was inspected. [^b]" for i in range(100)]
    match = "Laboratory transport requires gloves. [^b]"
    body = "\n\n".join(early + ["## Legacy", OLD, "## Today", CURRENT, REASON, EXCEPTION,
                                 "## Other notes", GAP, match, DEFS])
    assert match in prompts(body)[0]


def test_repeated_topic_words_cannot_erase_a_page_of_distinct_evidence():
    # A title word occurs in many late notes, all repeating the same reference.
    notes = [f"Bay {i} has a different thermostat. [^r{i}]" for i in range(12)]
    footnotes = [f"[^r{i}]: <https://example.test/r{i}>" for i in range(12)]
    late = [f"Laboratory supply check {i} passed without incident. [^b]" for i in range(100)]
    body = "\n\n".join(notes + [GAP, "## Legacy", OLD, "## Route", CURRENT,
                                 "## Inventory"] + late + footnotes + [DEFS])
    for excerpt in prompts(body):
        assert all(line in excerpt for line in notes)
        assert CURRENT in excerpt


def test_a_repeated_citation_does_not_hide_the_condition_for_reconsideration():
    background = "Laboratory background and general information. " * 9 + "[^b]"
    condition = "Use the ferry only with a bridge inspection certificate. " * 8 + "[^b]"
    evidence = "Access was checked at the gate. " * 12 + "[^a] [^b]"
    body = "\n\n".join([evidence, background, condition, "## Legacy", OLD, "## Today",
                         CURRENT, REASON, DEFS])
    excerpt, _ = prompts(body)
    assert condition in excerpt and evidence in excerpt and CURRENT in excerpt


def generated_page(prose="The harbor remains open. [^s]", *, extra="", tail=""):
    from secondbrain.dreamer_policy import digest
    from secondbrain.dreamer_publish import MANAGED_END, MANAGED_START

    pin = "https://github.com/owner/raw/blob/" + "a"*40 + "/mcp/sample/capture.json#L2"
    footer = f"[^s]: <{pin}>"
    block = prose + "\n\n" + footer + extra
    text = "\n".join([MANAGED_START, block, MANAGED_END]) + tail
    return text, {"sources": [{"id": "s", "resource": pin}], "dreamer_body_sha256": digest(block)}, footer


@pytest.mark.parametrize("stage", [0, 1], ids=["generation", "review"])
@pytest.mark.parametrize("prefix", [
    "The harbor remains open. [^s]",
    "- [decision] @valid[2026-01-01,) Use the pier. [^s]",
    "Check https://example.test/notice before sailing. [^s]",
])
def test_prompt_sources_keep_the_prose_and_key_without_the_generated_url(stage, prefix):
    text, meta, footer = generated_page(prefix, tail="\nA hand-written note. [^m]\n[^m]: User annotation.")
    selected = prompts(text, meta=meta)[stage]
    assert selected == text.replace(footer + "\n", "")
    assert "[^s]" in selected and "[^m]: User annotation." in selected
    assert meta["sources"][0]["resource"] in footer


@pytest.mark.parametrize("stage,limit", [(0, 1400), (1, 3500)])
def test_prompt_sources_never_leave_a_truncated_locator_or_refill_the_window(stage, limit):
    text, meta, footer = generated_page("Route [^s]. " + "x"*(limit-92), tail="\nOutside the original window.")
    assert text.index(footer) < limit < text.index(footer) + len(footer)
    assert prompts(text, meta=meta)[stage] == text[:text.index(footer)]


@pytest.mark.parametrize("change", ["fingerprint", "manual", "ambiguous", "unmatched", "annotation",
                                    "markers", "mutable", "unmanaged"])
def test_prompt_sources_preserve_uncertain_or_manual_definitions(change):
    text, meta, _ = generated_page(extra=" annotation" if change == "annotation" else "")
    if change == "fingerprint":
        meta.pop("dreamer_body_sha256")
    elif change == "manual":
        text = text.replace("harbor", "pier")
    elif change == "ambiguous":
        meta["sources"] *= 2
    elif change == "unmatched":
        meta["sources"][0]["resource"] += "0"
    elif change == "markers":
        text += "\n<!-- dreamer:begin -->"
    elif change == "mutable":
        from secondbrain.dreamer_policy import digest
        text = text.replace("a"*40, "main")
        meta["sources"][0]["resource"] = meta["sources"][0]["resource"].replace("a"*40, "main")
        meta["dreamer_body_sha256"] = digest("\n".join(text.splitlines()[1:-1]))
    elif change == "unmanaged":
        text = text.split("\n", 1)[1]
    assert prompts(text, meta=meta) == (text, text)


def timeline(line, start, prior="", end="", kind="decision"):
    link = f" @supersedes[#{prior}]" if prior else ""
    return f"- [{kind}] @valid[{start},{end}){link} {line}. [^b]"


@pytest.mark.parametrize("stage", [0, 1], ids=["generation", "review"])
@pytest.mark.parametrize("case", [
    "unique", "ambiguous", "other-kind", "same-day", "reversed", "reciprocal",
    "expired-alternative", "future-update", "two-revisions", "parallel-detail",
    "late-detail", "ambiguous-at-change",
])
def test_specific_update_retains_unrelated_rules(stage, case):
    start = "2026-01-02"
    if case == "same-day":
        start = "2026-01-01"
    if case == "reversed":
        start = "2025-12-30"
    if case == "future-update":
        start = "2026-02-02"
    previous = timeline("Use pier one", "2026-01-01", "new" if case == "reciprocal" else "")
    change = timeline("Use pier two", start, "" if case == "parallel-detail" else "old")
    expires = {"expired-alternative": start, "ambiguous-at-change": "2026-01-07"}
    rule = timeline("Always carry a radio", "2026-01-05" if case == "late-detail" else "2025-12-01",
                    kind="preference" if case == "other-kind" else "decision", end=expires.get(case, ""))
    final = timeline("Use pier three", "2026-01-03", "new")
    lines = ["## Old", previous]
    if case in {"ambiguous", "other-kind", "expired-alternative", "late-detail", "ambiguous-at-change"}:
        lines.append(rule)
    lines += ["## New", change]
    if case == "two-revisions":
        lines += ["## Final", final]
    selected = prompts("\n\n".join([GAP, *lines, DEFS]))[stage]
    assert (previous in selected) == (case not in {"unique", "expired-alternative", "two-revisions", "late-detail"})
    assert (rule in selected) == (case in {"ambiguous", "other-kind", "late-detail"})
    assert (change in selected) == (case not in {"future-update", "two-revisions"})
    assert (final in selected) == (case == "two-revisions")
