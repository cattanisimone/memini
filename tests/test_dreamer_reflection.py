"""Independent, bounded thematic review in the normal Dreamer publication path."""
from copy import deepcopy
import json

import pytest

from secondbrain import dreamer_reflection as review
from secondbrain.dreamer import run_once, run_pending
from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import STATE, digest, markdown, render
from secondbrain.dreamer_publish import FOOTNOTE, apply_actions
from secondbrain.wiki_index import parse_page
from test_dreamer import MemoryGit, capture


def records(count=2, domain="technology/replication", prefix="mirror"):
    pages = {}
    for i in range(count):
        name = f"{prefix}-{i}"
        src = "src-" + digest(name)[:20]
        record = {"id": src, "evidence_id": name, "fingerprint": digest(name),
                  "origin_ids": [], "resource": "https://example.org/" + name}
        detail = ("July drill needed a readable file even with a matching checksum."
                  if i == 0 else "August drill failed on checksum despite readable files.")
        action = {"op": "write", "type": "note", "title": name, "path": f"wiki/notes/{name}.md",
                  "context": "personal", "id": name, "source_keys": [src],
                  "classification": {"domain": [domain], "project": [prefix]},
                  "body": detail + f" [^{src}]"}
        apply_actions({"actions": [action]}, pages, set(), {src: record}, [], {})
    return pages


def response(payload):
    if payload["mode"] == "reflection-audit":
        return {"actions": [{"approve": True}]}
    if payload["mode"] != "reflection":
        return {"actions": []}
    return {"actions": [{"question": "When does the restore pass?",
                         "answer": "The two drills required both a readable file and a matching checksum.",
                         "scope": "Only the July and August drills are documented.",
                         "supports": [{"page": row["page"], "key": FOOTNOTE.findall(row["text"])[0]}
                                      for row in payload["pages"][:2]]}]}


def attempt(pages, state, model=response, day=1, **options):
    return review.review(model, pages, state, [], {}, today=f"2026-01-{day:02}",
                         **{"enabled": True, "page_limit": 6, "body_limit": 16000, **options})


def stored(pages):
    return MemoryGit({p: render(*row) for p, row in pages.items()})


def test_busy_queue_gets_one_checked_answer_and_preserves_every_original():
    wiki = stored(records())
    raw = MemoryGit(dict(capture("owner", str(i), "Unrelated " + str(i)) for i in range(4)), "raw")
    seen = []

    def spy(payload):
        seen.append(payload["mode"])
        if payload["mode"] == "reflection":
            assert set(payload) == {"mode", "pages"}
            assert all("https://" not in r["text"] for r in payload["pages"])
        return response(payload)

    result = run_pending(raw, wiki, model=spy, batch_size=2, topic_review=True)
    assert result["episodes_examined"] == 4 and result["reflection"] == {"outcome": "published"}
    assert seen.count("reflection") == seen.count("reflection-audit") == 1
    snapshot = wiki.snapshots[-1]
    path, = [p for p in snapshot if p.startswith(review.PREFIX)]
    meta, text = markdown(snapshot[path])
    parsed = parse_page(path, snapshot[path])
    assert parsed["relations"] == meta["semantic_links"]
    assert parsed["depends_on"] == meta["depends_on"]
    assert seen[-2:] == ["reflection", "reflection-audit"]
    assert meta["title"].endswith("?") and "matching checksum" in text
    assert set(meta["depends_on"]) == set(meta["semantic_links"]) == {"mirror-0", "mirror-1"}
    assert {s["id"] for s in meta["sources"]} == set(FOOTNOTE.findall(text))
    assert meta["classification"]["project"] == ["mirror"]
    assert meta["reflection_stamp"] == review._signature(meta, text)
    assert all(snapshot[p] == value for p, value in wiki.snapshots[0].items())
    assert "checksum" not in str(json.loads(snapshot[STATE])["reflection"])
    pages = {p: markdown(data) for p, data in snapshot.items() if p.endswith(".md")}
    rows, editable, sources = context_pages(pages, wiki.head(), wiki, {}, [], 6, 16000)
    assert path not in editable and all(row["path"] != path for row in rows)
    # No self-confirmation or another inference on a repeated revision.
    assert not attempt(pages, {}, lambda _: pytest.fail("unchanged revision"))


def test_previews_and_forget_take_precedence():
    wiki, raw = stored(records()), MemoryGit()
    preview = run_once(raw, wiki, model=response, topic_review=True, dry_run=True)
    assert preview["reflection"]["outcome"] == "published" and len(wiki.snapshots) == 1
    run_once(raw, wiki, model=response, topic_review=True)
    raw.commit(raw.head(), dict([capture("owner", "withdraw", {"evidence_ids": ["mirror-0"]},
                                        kind="forget")]), "withdraw")
    result = run_once(raw, wiki, writers=("owner",), model=lambda _: pytest.fail("forget"), topic_review=True)
    assert result["mode"] == "forget"
    assert not any(p.startswith(review.PREFIX) for p in wiki.snapshots[-1])
    assert "wiki/notes/mirror-1.md" in wiki.snapshots[-1]


@pytest.mark.parametrize("reason", ["context", "project", "domain", "person", "todo", "uncited",
                                   "origin", "fingerprint", "oversize", "many", "wiki-only"])
def test_unsafe_or_incomplete_contexts_never_reach_a_model(reason):
    pages = records(7 if reason == "many" else 2)
    a, b = list(pages)[:2]
    first = pages[a][0]["sources"][0]
    meta, body = pages[b]
    second = meta["sources"][0]
    if reason == "context":
        meta["context"] = "work"
    elif reason == "project":
        meta["classification"]["project"] = ["other"]
    elif reason == "domain":
        meta["classification"]["domain"] = ["technology"]
    elif reason in ("person", "todo"):
        meta["type"] = reason
    elif reason == "uncited":
        pages[b] = meta, "No attribution."
    elif reason == "origin":
        first["origin_ids"] = second["origin_ids"] = ["one-discussion"]
    elif reason == "fingerprint":
        second["fingerprint"] = first["fingerprint"]
    elif reason == "oversize":
        pages[b] = meta, body + "a" * 17000
    elif reason == "wiki-only":
        second["wiki_page_id"] = "other-page"
    assert attempt(pages, {}, lambda _: pytest.fail("unexpected inference")) == {}


@pytest.mark.parametrize("kind", ["crossed", "unknown", "bad-audit", "invented-link",
                                  "uncertain", "duplicate", "extra-action", "failure"])
def test_a_proposal_never_gets_general_write_access(kind):
    pages = records()
    original = deepcopy(pages)

    def model(payload):
        reply = response(payload)
        if payload["mode"] == "reflection-audit":
            if kind == "bad-audit":
                return {"actions": [{"approve": 1}]}
            if kind == "uncertain":
                return {"actions": []}
            return reply
        action = reply["actions"][0]
        if kind == "crossed":
            action["supports"][0]["page"] = 1
        if kind == "unknown":
            action["supports"][0]["key"] = "src-unknown"
        if kind == "invented-link":
            action["answer"] += " [^forged]"
        if kind == "duplicate":
            action["supports"][0] = action["supports"][1]
        if kind == "extra-action":
            reply["actions"].append({"op": "retire", "path": list(pages)[0]})
        if kind == "failure":
            raise TimeoutError("private diagnostic")
        return reply

    state = {}
    expected = "unavailable" if kind == "failure" else "rejected"
    assert attempt(pages, state, model) == {"outcome": expected}
    assert pages == original and "diagnostic" not in str(state)
    assert not attempt(pages, state, lambda _: pytest.fail("daily budget"))
    if kind == "failure":
        assert attempt(pages, state, day=2)["outcome"] == "published"
    else:
        assert not attempt(pages, state, lambda _: pytest.fail("already rejected"), day=2)


@pytest.mark.parametrize("stage", ["reflection", "reflection-audit"])
def test_adapter_errors_do_not_mark_a_revision_as_decided(stage):
    pages, state = records(), {}
    original = deepcopy(pages)

    def interrupted(payload):
        if payload["mode"] == stage:
            return json.loads("private diagnostic")
        return response(payload)

    assert attempt(pages, state, interrupted) == {"outcome": "unavailable"}
    assert pages == original and "diagnostic" not in str(state)
    assert not attempt(pages, state, lambda _: pytest.fail("daily budget"))
    assert attempt(pages, state, day=2) == {"outcome": "published"}


def test_revisions_expire_the_answer_but_preserve_a_hand_edit():
    pages, state = records(), {}
    assert attempt(pages, state)["outcome"] == "published"
    path, = [p for p in pages if p.startswith(review.PREFIX)]
    pages = {p: markdown(render(*row)) for p, row in pages.items()}
    assert not attempt(pages, state)
    manual = deepcopy(pages)
    meta, body = manual[path]
    manual[path] = meta, "Owner annotation\n" + body
    for copy in (manual, pages):
        meta, original = copy["wiki/notes/mirror-1.md"]
        copy["wiki/notes/mirror-1.md"] = meta, original + "\nCorrection of the previous rule."
    assert not attempt(manual, state, enabled=False)
    assert manual[path][1].startswith("Owner annotation")
    assert attempt(pages, state, enabled=False) == {"withdrawn": 1} and path not in pages
    assert attempt(pages, state, lambda _: {"actions": []}, day=2) == {"outcome": "abstained"}
    assert not attempt(pages, state, lambda _: pytest.fail("seen revision"), day=3)


def test_abstention_rotates_without_touching_intake_checkpoint():
    pages, state = {**records(), **records(prefix="replica")}, {"cursor": "owner"}
    offered = []

    def model(payload):
        offered.append(payload["pages"][0]["title"])
        return {"actions": []}

    for day in (1, 1, 2, 3):
        attempt(pages, state, model, day=day)
    assert len(set(offered)) == len(offered) == 2 and state["cursor"] == "owner"


def test_shared_language_prioritizes_topics_but_previously_waiting_work_wins_eventually():
    pages = {**records(), **records(prefix="orbit")}
    for path in pages:
        if "orbit-" in path:
            meta, body = pages[path]
            pages[path] = meta, body.replace("readable", "cylinder vibration bearing").replace(
                "checksum", "calibration pressure")
    seen, state = [], {}

    def model(payload):
        seen.append(payload["pages"][0]["title"].split("-")[0])
        return {"actions": []}

    assert attempt(pages, state, model)["outcome"] == "abstained"
    assert list(state["reflection"]["waiting"].values()) == [1]
    weaker, = state["reflection"]["waiting"]
    groups = review.topics(pages)
    ages = {key: (7 if key == weaker else 0) for key in groups}
    assert review._order(groups, pages, ages)[0] == weaker
    assert attempt(pages, state, model, day=2)["outcome"] == "abstained"
    assert state["reflection"]["waiting"] == {}
    assert seen == ["orbit", "mirror"]


def test_a_validated_intake_survives_a_review_timeout():
    wiki = stored(records())
    raw = MemoryGit(dict([capture("test", "one", "Keep a monthly receipt.")]), "raw")

    def model(payload):
        if payload["mode"] == "reflection":
            raise TimeoutError("do not log")
        from test_dreamer import write
        return {"actions": [write(payload["episodes"][0]["source"]["id"])]}

    result = run_pending(raw, wiki, model=model, topic_review=True)
    assert result["reflection"]["outcome"] == "unavailable"
    assert "wiki/concepts/backup.md" in wiki.snapshots[-1]
    assert "do not log" not in str(result)


def test_extra_member_invalidates_an_answer_before_any_new_model_call():
    pages, state = records(), {}
    assert attempt(pages, state)["outcome"] == "published"
    pages.update(records(count=3))
    assert attempt(pages, state, lambda _: pytest.fail("quota")) == {"withdrawn": 1}
    assert len(pages) == 3


def test_dont_use_an_uncited_entry_or_two_citations_from_one_page():
    pages = records()
    p, q = sorted(pages)
    n, body = pages[p]
    other = deepcopy(pages[q][0]["sources"][0])
    n["sources"].append(other)
    pages[q] = pages[q][0], "Statement without inline support."
    pages[p] = n, body + f"\nAnother observation [^{other['id']}]"
    assert not attempt(pages, {}, lambda _: pytest.fail("only one cited page"))
