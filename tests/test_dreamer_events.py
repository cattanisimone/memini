"""Fictional scheduled runs. The model sees only the ordinary worker prompt."""
import json

import pytest

from secondbrain import dreamer
from secondbrain.dreamer_policy import NAV, TODO_INDEX, markdown, render
from secondbrain.dreamer_publish import ProposalRejected
from test_dreamer import MemoryGit
from test_current_state import daily

PATH = "wiki/events/lantern-fair.md"
TASK = "wiki/todos/lantern-fair.md"


def notes():
    return [daily(1, "«Artists» · The Larch Lantern Fair 2025 opens on May 18."),
            daily(2, "«Artists» · Larch Lantern Fair 2025 has a print exhibition at the depot.")]


def none(_):
    return {"actions": []}


def write_event(payload, path=PATH):
    hint, = payload["event_reviews"]
    keys = hint["sources"]
    assert len(keys) >= 2
    action = dict(op="write", path=path, id="larch-fair" if path == PATH else "another",
                  type="event", title="Larch Lantern Fair 2025" if path == PATH else "Fair at Larch",
                  context="personal", body="# Fair\n\nExhibition " + " ".join(f"[^{k}]" for k in keys),
                  source_keys=keys)
    if hint["tasks"]:
        action["relations"] = {hint["tasks"][0]: "related_to"}
    return action


def initial():
    raw = MemoryGit(dict(notes()), "raw")
    wiki = MemoryGit()
    def model(payload):
        return {"actions": [write_event(payload)]} if payload.get("event_reviews") else none(payload)
    dreamer.run_pending(raw, wiki, model=model, batch_size=1)
    return raw, wiki


def test_scheduled_create_then_update_in_a_busy_wiki():
    raw, wiki = MemoryGit(dict(notes()[:1]), "raw"), MemoryGit()
    dreamer.run_pending(raw, wiki, model=none)
    raw.commit(raw.head(), dict(notes()[1:]), "follow-up")
    def create(payload):
        hint, = payload["event_reviews"]
        assert hint["events"] == [] and "lantern" in hint["terms"]
        return {"actions": [write_event(payload)]}
    result = dreamer.run_pending(raw, wiki, model=create)
    assert result["reconciliation"]["events_published"] == 1
    assert b"events/lantern-fair.md" in wiki.read(NAV, wiki.head())
    old, _ = markdown(wiki.read(PATH, wiki.head()))
    unrelated = {f"wiki/a-{i}.md": render(dict(type="concept", context="personal", id=f"a{i}",
                 title=f"Depot exhibits {i}"), "Larch Lantern Fair") for i in range(20)}
    wiki.commit(wiki.head(), unrelated, "")
    raw.commit(raw.head(), dict([daily(3, "«Artists» · Larch Lantern Fair 2025 moves to the mill.")]), "")
    def update(payload):
        hint, = payload["event_reviews"]
        assert hint["events"] == ["larch-fair"]
        assert len(payload["wiki_pages"]) <= 6
        page, = [p for p in payload["wiki_pages"] if p["id"] == "larch-fair"]
        assert page["editable"] and page["path"] == PATH
        a = write_event(payload)
        a["body"] = a["body"].replace("Exhibition", "Moved to mill")
        return {"actions": [a]}
    before = wiki.head()
    dreamer.run_pending(raw, wiki, model=update, dry_run=True)
    assert before == wiki.head()
    dreamer.run_pending(raw, wiki, model=update)
    now, body = markdown(wiki.read(PATH, wiki.head()))
    assert now["id"] == old["id"] and "Moved to mill" in body
    assert {s["path"] for s in old["sources"]} <= {s["path"] for s in now["sources"]}
    assert len(now["sources"]) == 3
    assert len([p for p in wiki.files(wiki.head()) if p.startswith("wiki/events/")]) == 1


def test_idle_discovery_including_an_archive_without_tasks():
    raw, wiki = MemoryGit(dict(notes()), "raw"), MemoryGit()
    dreamer.run_once(raw, wiki, model=none)
    def revisit(payload):
        assert not payload["episodes"] and len(payload["prior_evidence"]) == 2
        return {"actions": [write_event(payload)]}
    dreamer.run_pending(raw, wiki, model=revisit)
    assert PATH in wiki.files(wiki.head())


def test_topic_tasks_can_stay_open_and_linked():
    raw = MemoryGit(dict(notes()), "raw")
    task = dict(id="framing", type="todo", title="Frame prints for Larch Lantern Fair 2025",
                status="open", context="personal", sources=[])
    wiki = MemoryGit({TASK: render(task, "# Frame the prints")})
    before = wiki.read(TASK, wiki.head())
    def propose(payload):
        assert payload["event_reviews"][0]["tasks"] == ["framing"]
        return {"actions": [write_event(payload)]}
    dreamer.run_pending(raw, wiki, model=propose)
    assert wiki.read(TASK, wiki.head()) == before and b"lantern-fair.md" in wiki.read(TODO_INDEX, wiki.head())
    assert markdown(wiki.read(PATH, wiki.head()))[0]["semantic_links"] == {"framing":"related_to"}


@pytest.mark.parametrize("other", [
    daily(3, "«Artists» · Larch Lantern Fair 2026 opens on May 18."),
    daily(3, "«Artists» · Dinner with old friends tomorrow."),
    daily(3, "«Artists» · Larch Lantern Fair 2025 has moved.", "work"),
    daily(3, "«Artists» · Larch Lantern Fair 2025 has moved.")[0:1] +
    (notes()[0][1].replace(b"May 18", b"May 20"),),
])
def test_no_pair_from_another_edition_small_talk_different_scope_or_repeat(other):
    raw, wiki = MemoryGit(dict([notes()[0], other]), "raw"), MemoryGit()
    def decide(payload):
        assert not payload.get("event_reviews")
        return none(payload)
    dreamer.run_once(raw, wiki, model=decide)


def test_duplicate_renamed_event_rejected_before_publication():
    raw, wiki = initial()
    raw.commit(raw.head(), dict([daily(3, "«Artists» · Larch Lantern Fair 2025 opens early.")]), "")
    before = wiki.head()
    with pytest.raises(ProposalRejected) as refused:
        dreamer.run_once(raw, wiki, model=lambda p: {"actions":[write_event(p, "wiki/events/other.md")]})
    assert refused.value.rule == "event_collision" and before == wiki.head()


def test_single_origin_cannot_create_a_synthesis():
    raw, wiki = MemoryGit(dict(notes()[:1]), "raw"), MemoryGit()
    def propose(p):
        key = p["episodes"][0]["source"]["id"]
        return {"actions":[dict(op="write", id="fair", type="event", context="personal",
                    path=PATH, title="Fair", body=f"Fair [^{key}]", source_keys=[key])]}
    with pytest.raises(ProposalRejected) as refused:
        dreamer.run_once(raw, wiki, model=propose)
    assert refused.value.rule == "event_evidence" and len(wiki.snapshots) == 1


def test_event_in_graph_manual_edit_and_withdrawal():
    from secondbrain.control_graph import build_graph
    from test_dreamer import capture
    raw, wiki = initial()
    head = wiki.head()
    graph = build_graph(wiki.repo, raw.repo, head, wiki.files(head), lambda p: wiki.read(p, head))
    page, = [n for n in graph["nodes"] if n.get("path") == PATH]
    assert page["type"] == "event" and "check_type" not in page.get("review", [])
    wiki.commit(head, {PATH: wiki.read(PATH, head) + b"\nMy own seating plan.\n"}, "owner")
    raw.commit(raw.head(), dict([daily(3, "Larch Lantern Fair 2025 opens earlier.")]), "")
    dreamer.run_pending(raw, wiki, model=lambda p: {"actions": [write_event(p)]})
    assert b"My own seating plan." in wiki.read(PATH, wiki.head())
    raw.commit(raw.head(), dict([capture("owner", "withdraw", {"paths": [PATH]}, kind="forget")]), "")
    dreamer.run_once(raw, wiki, writers={"owner"}, model=lambda _: pytest.fail("unexpected call"))
    assert PATH not in wiki.files(wiki.head())
    state = json.loads(wiki.read(dreamer.STATE, wiki.head()))
    assert not {"event_cursor", "event_turn", "daily_lookup"} & state.keys()


def test_event_history_and_expired_support():
    raw, wiki = initial()
    head = wiki.head()
    raw.commit(raw.head(), dict([daily(3, "Larch Lantern Fair 2025 opens earlier.")]), "")
    def omit(payload):
        hint, = payload["event_reviews"]
        hint["sources"] = hint["sources"][:2]
        return {"actions": [write_event(payload)]}
    with pytest.raises(ProposalRejected) as refused:
        dreamer.run_once(raw, wiki, model=omit)
    assert refused.value.rule == "event_history" and wiki.head() == head
    raw.commit(raw.head(), {notes()[0][0]: None}, "missing")
    def stale(payload):
        page, = [p for p in payload["wiki_pages"] if p["path"] == PATH]
        assert page["unavailable_sources"]
        payload["event_reviews"][0]["sources"].extend(page["unavailable_sources"])
        return {"actions": [write_event(payload)]}
    with pytest.raises(ProposalRejected) as refused:
        dreamer.run_once(raw, wiki, model=stale)
    assert refused.value.rule == "event_evidence" and wiki.head() == head


def test_small_window_marks_unavailable_match():
    raw, wiki = initial()
    raw.commit(raw.head(), dict([daily(3, "Larch Lantern Fair 2025 opens earlier.")]), "")
    def check(payload):
        hint, = payload["event_reviews"]
        assert hint["incomplete_events"] and not hint["events"]
        return none(payload)
    dreamer.run_once(raw, wiki, model=check, body_limit=256)


def test_other_conversations_do_not_displace_or_extend_a_named_group():
    other = daily(3, "«Weavers» · Larch Lantern Fair 2025 opens in April.")
    raw, wiki = MemoryGit(dict([*notes(), other]), "raw"), MemoryGit()
    def check(payload):
        hint, = payload["event_reviews"]
        assert set(hint["sources"]) == {e["source"]["id"] for e in payload["episodes"][:2]}
        return none(payload)
    dreamer.run_once(raw, wiki, model=check)


def test_generic_event_matches_leave_room_for_three_related_tasks():
    raw = MemoryGit(dict(notes()), "raw")
    pages = {f"wiki/events/z{i}.md": render(dict(type="event", id=f"z{i}",
             context="personal", title=f"Fair {i}"), "Fair by the lake") for i in range(3)}
    for i, subject in enumerate(["prints", "frame", "poster"]):
        pages[f"wiki/todos/z{i}.md"] = render(dict(type="todo", id=f"t{i}", status="open",
            context="personal", title=f"Lantern {subject}"), "Deliver to Larch.")
    pages.update({f"wiki/a{i}.md": render(dict(id=f"a{i}", type="note", title="Art"), "Art")
                  for i in range(3)})
    def check(payload):
        hint, = payload["event_reviews"]
        assert not hint["events"] and not hint.get("incomplete_events")
        assert set(hint["tasks"]) == {"t0", "t1", "t2"}
        return none(payload)
    dreamer.run_once(raw, MemoryGit(pages), model=check)
