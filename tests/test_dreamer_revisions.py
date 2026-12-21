"""Upgrade replay with synthetic inputs and real publication/checkpoint code."""
from copy import deepcopy
import json

import pytest

from secondbrain import dreamer_policy as policy, dreamer_reflection as reflection
from secondbrain.dreamer import run_once, run_pending
from secondbrain.dreamer_policy import STATE, markdown, render
from secondbrain.dreamer_publish import ProposalRejected
from secondbrain.gitstore import Conflict
from test_dreamer import MemoryGit, capture, derivation
from test_dreamer_reflection import attempt, records, response, stored


def unchanged(payload):
    return {"actions": [], "review": "unchanged"}


def test_only_substantive_writes_record_generation_and_software_patches_do_not_expire_it(monkeypatch):
    wiki = MemoryGit()
    raw = MemoryGit(dict([capture("test", "one", "Replicated weekly")]), "raw")
    run_once(raw, wiki, model=derivation)
    path = "wiki/concepts/backup.md"
    original = wiki.snapshots[-1][path]
    meta, _ = markdown(original)
    assert meta["dreamer_version"] == policy.DREAMER_VERSION and meta["dreamer_revision"] == 1
    monkeypatch.setattr(policy, "DREAMER_VERSION", "1.0.1")
    calls = []

    def spy(payload):
        calls.append(payload)
        return unchanged(payload)

    run_once(raw, wiki, model=spy)
    assert len(calls) == 1 and "page_review" not in calls[0]
    assert wiki.snapshots[-1][path] == original
    assert "page_reviews" not in json.loads(wiki.snapshots[-1][STATE])
    monkeypatch.setattr(policy, "PAGE_REVISIONS", (*policy.PAGE_REVISIONS,
                        (2, {"project"}, "Verify scope."), (3, {"concept"}, "Check exceptions.")))
    run_once(raw, wiki, model=spy)
    assert calls[-1]["page_review"] == {"page": 0, "from": 1, "to": 3, "focus": "Check exceptions."}
    assert wiki.snapshots[-1][path] == original
    receipt, = json.loads(wiki.snapshots[-1][STATE])["page_reviews"].values()
    assert receipt == policy.generation(3)
    run_once(raw, wiki, model=spy)
    assert "page_review" not in calls[-1]


def test_upgrade_shares_intake_and_preserves_every_original_on_confirmed_noop():
    wiki = stored(records(6))
    original = wiki.snapshots[0]
    raw = MemoryGit(dict(capture("owner", str(i), "New note " + str(i)) for i in range(4)), "raw")
    calls = []

    def spy(payload):
        calls.append(payload)
        return unchanged(payload)

    summary = run_pending(raw, wiki, model=spy, batch_size=2)
    assert summary["episodes_examined"] == 4 and len(calls) == 2
    for _ in range(5):
        run_once(raw, wiki, model=spy)
    assert len(calls) == 7 and "page_review" not in calls[-1]
    paths = []
    for payload in calls[:-1]:
        assert len(payload["wiki_pages"]) == 6 and payload["page_review"]["from"] == 0
        paths.append(payload["wiki_pages"][payload["page_review"]["page"]]["path"])
    assert sorted(paths) == sorted(original)
    assert all(wiki.snapshots[-1][p] == value for p, value in original.items())
    receipts = json.loads(wiki.snapshots[-1][STATE])["page_reviews"]
    assert set(receipts) == set(wiki.files(wiki.head())[p] for p in original)
    assert "mirror" not in str(receipts)
    # A content change invalidates just this decision. Unconfirmed stays eligible.
    path = paths[0]
    meta, body = markdown(original[path])
    wiki.commit(wiki.head(), {path: render({**meta, "scope": "local"}, body)}, "owner")
    for _ in range(2):
        run_once(raw, wiki, model=lambda p: calls.append(p) or {"actions": []})
        assert calls[-1]["wiki_pages"][calls[-1]["page_review"]["page"]]["path"] == path
        assert len(json.loads(wiki.snapshots[-1][STATE])["page_reviews"]) == 5


def test_rewrite_uses_existing_citations_and_records_the_current_producer():
    wiki, raw = stored(records(1)), MemoryGit()
    path, = wiki.snapshots[0]

    def improve(payload):
        row = payload["wiki_pages"][payload["page_review"]["page"]]
        key = row["sources"][0]["id"]
        return {"actions": [{"op": "write", "path": path, "id": row["id"], "type": "note",
                             "title": row["title"], "source_keys": [key],
                             "body": "In July a matching checksum alone was insufficient. "
                                     f"The file also had to be readable. [^{key}]"}]}

    run_once(raw, wiki, model=improve)
    meta, text = markdown(wiki.snapshots[-1][path])
    assert meta["dreamer_revision"] == 1 and meta["dreamer_version"] == policy.DREAMER_VERSION
    assert meta["sources"] == markdown(wiki.snapshots[0][path])[0]["sources"]
    assert "insufficient" in text
    assert "page_reviews" not in json.loads(wiki.snapshots[-1][STATE])


@pytest.mark.parametrize("reason", ["manual", "partial", "disabled", "owner", "newer", "retry", "no-idle"])
def test_do_not_target_ineligible_pages(reason, monkeypatch):
    pages = records(1)
    path, = pages
    meta, body = pages[path]
    options = {}
    if reason == "manual":
        pages[path] = meta, body.replace("readable", "corrected")
    if reason == "partial":
        options["body_limit"] = 256
        pages[path] = meta, body + "x" * 1000
    if reason == "disabled":
        monkeypatch.setenv("BRAIN_DREAM_UPGRADES", "0")
    if reason == "owner":
        monkeypatch.setenv("BRAIN_OWNER_PAGE_ID", meta["id"])
    if reason == "newer":
        meta.update(policy.generation(50))
    if reason == "retry":
        options["validation_feedback"] = [{"rule": "invalid_citations"}]
    if reason == "no-idle":
        options["review_when_idle"] = False
    wiki, calls = stored(pages), []
    run_once(MemoryGit(), wiki, model=lambda p: calls.append(p) or unchanged(p), **options)
    assert len(calls) == int(reason != "no-idle") and all("page_review" not in p for p in calls)
    assert "page_reviews" not in json.loads(wiki.snapshots[-1][STATE])


def test_receipt_requires_valid_atomic_publication_and_is_pruned_on_forget():
    wiki, raw = stored(records(1)), MemoryGit()
    path, = wiki.snapshots[0]
    run_once(raw, wiki, model=unchanged, dry_run=True)
    with pytest.raises(ProposalRejected):
        run_once(raw, wiki, model=lambda p: {"actions": [{"op": "invalid", "path": path}], "review": "unchanged"})
    wiki.conflict = True
    with pytest.raises(Conflict):
        run_once(raw, wiki, model=unchanged)
    assert len(wiki.snapshots) == 1
    wiki.conflict = False
    run_once(raw, wiki, model=unchanged)
    assert len(json.loads(wiki.snapshots[-1][STATE])["page_reviews"]) == 1
    raw.commit(raw.head(), dict([capture("owner", "forget", {"paths": [path]}, kind="forget")]), "forget")
    run_once(raw, wiki, writers=("owner",), model=lambda _: pytest.fail("forget calls no model"))
    assert path not in wiki.snapshots[-1] and not json.loads(wiki.snapshots[-1][STATE]).get("page_reviews")


@pytest.mark.parametrize("outcome", ["abstained", "rejected"])
def test_negative_decisions_reopen_once_on_an_applicable_upgrade(outcome, monkeypatch):
    pages, state = records(), {}
    reply = {"actions": [] if outcome == "abstained" else [{}]}
    assert attempt(pages, state, lambda p: reply) == {"outcome": outcome}
    decision, = state["reflection"]["decisions"].values()
    assert decision == {**policy.generation(1), "outcome": outcome}
    state["reflection"].pop("decisions")  # Pre-upgrade checkpoint.
    assert not attempt(pages, state, day=2)
    monkeypatch.setattr(reflection, "REVISION", 2)
    monkeypatch.setenv("BRAIN_DREAM_UPGRADES", "0")
    assert not attempt(pages, state, day=3)
    monkeypatch.delenv("BRAIN_DREAM_UPGRADES")
    assert attempt(pages, state, day=4) == {"outcome": "published"}
    assert not state["reflection"]["seen"] and not state["reflection"]["decisions"]
    assert not attempt(pages, state, day=5)


@pytest.mark.parametrize("case", ["abstain", "reject", "timeout", "identical", "approved", "owner"])
def test_upgrading_a_synthesis_keeps_the_old_answer_until_a_better_one_passes(case, monkeypatch):
    pages, state = records(), {}
    assert attempt(pages, state) == {"outcome": "published"}
    path, = [p for p in pages if p.startswith(reflection.PREFIX)]
    meta, body = pages[path]
    assert meta["dreamer_revision"] == 1
    for p, (m, _) in pages.items():
        if p != path:
            m.update(policy.generation(1))  # Labels alone cannot change a premise.
    meta.pop("dreamer_revision")
    meta.pop("dreamer_version")
    meta["reflection_stamp"] = reflection._signature(meta, body)
    assert not attempt(pages, {}, day=2)  # Legacy answer is already at the baseline.
    if case == "owner":
        meta["annotation"] = "keep"
    original = deepcopy(pages)
    monkeypatch.setattr(reflection, "REVISION", 2)
    calls = []

    def model(payload):
        calls.append(payload)
        if payload["mode"] == "reflection-audit":
            if case == "timeout":
                raise TimeoutError()
            if case == "reject":
                return {"actions": []}
            return response(payload)
        if case == "abstain":
            return {"actions": []}
        reply = response(payload)
        if case != "identical":
            reply["actions"][0]["question"] = "What did both restore drills require?"
        return reply

    assert not attempt(pages, state, model, day=1)
    result = attempt(pages, state, model, day=3)
    if case == "owner":
        assert not result and not calls and pages == original
        return
    assert len(calls) == (1 if case in {"abstain", "identical"} else 2)
    if len(calls) == 2:
        assert "previous" not in calls[0] and calls[1]["previous"]["question"] == meta["title"]
    if case == "approved":
        after, text = pages[path]
        assert result["outcome"] == "published" and after["dreamer_revision"] == 2
        assert after["reflection_stamp"] == reflection._signature(after, text)
        assert after["id"] == meta["id"] and after["reflection_version"] == meta["reflection_version"]
    else:
        assert pages == original
    if case == "timeout":
        assert result["outcome"] == "unavailable" and attempt(pages, state, day=4)
    else:
        assert not attempt(pages, state, lambda p: pytest.fail("already reviewed"), day=4)


def test_changed_evidence_precedes_an_upgrade_within_the_same_daily_limit(monkeypatch):
    pages, state = records(), {}
    assert attempt(pages, state, model=lambda _: {"actions": []}) == {"outcome": "abstained"}
    pages.update(records(prefix="beacon"))
    monkeypatch.setattr(reflection, "REVISION", 2)
    calls = []

    def spy(payload):
        calls.append(payload["pages"][0]["title"])
        return {"actions": []}

    for day in (2, 2, 3, 4):
        attempt(pages, state, spy, day=day)
    assert calls == ["beacon-0", "mirror-0"]
    assert {v["dreamer_revision"] for v in state["reflection"]["decisions"].values()} == {2}


def test_only_full_eligible_pages_with_valid_managed_text_get_a_check():
    pages = records()
    p, q = sorted(pages)
    meta, text = pages[p]
    pages[p] = meta, text.replace("readable", "hand edited")
    wiki, raw, calls = stored(pages), MemoryGit(), []
    run_once(raw, wiki, model=lambda payload: calls.append(payload) or unchanged(payload))
    assert calls[0]["wiki_pages"][calls[0]["page_review"]["page"]]["path"] == q
    assert set(json.loads(wiki.snapshots[-1][STATE])["page_reviews"]) == {wiki.files(wiki.head())[q]}
