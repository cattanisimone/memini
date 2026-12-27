"""Fictional, offline state transitions and pinned historical recall."""
from datetime import date
from itertools import permutations
import pytest
from secondbrain import dreamer
from secondbrain.dreamer_inputs import evidence_units
from secondbrain.dreamer_policy import markdown, TODO_INDEX
from secondbrain.dreamer_publish import ProposalRejected
from test_dreamer import MemoryGit, write

TODAY = date(2025, 5, 20)
PATH = "wiki/todos/print-posters.md"


def daily(n, text, context="personal", version="a"):
    return (f"extractors/desk/daily/2025/05/0{n}/fact.md", f"""---
source: desk
source_id: press-{n}
version: {version}
reference: fixture-{n}
context: {context}
observed_at: '2025-05-0{n}T20:20:00-03:00'
kind: communication
---

{text}
""".encode())


def test_offset_identity_and_safe_legacy():
    path, blob = daily(1, "Let's print the blue posters.")
    raw = MemoryGit({path: blob})
    def source():
        return evidence_units(raw, raw.head(), raw.files(raw.head()), path)[1][0][2]
    s = source()
    assert s["observed_at"] == "2025-05-01T20:20:00-03:00"
    assert s["source_id"] == "press-1" and s["version"] == "a"
    assert s["origin_ids"] and "effective_at" not in s
    raw.commit(raw.head(), {path: b"---\nobserved_at: !!python/object:foo {}\n---\nlegacy"}, "")
    assert source()["observed_at"] is None


def test_recall_from_earlier_empty_pass_is_pinned_bounded_and_scoped():
    old, other = daily(1, "Blue poster workshop ran out of ink"), daily(2, "Blue poster workshop", "work")
    raw, wiki = MemoryGit(dict([old, other]), "raw"), MemoryGit()
    def no_edit(payload):
        return {"actions": []}
    dreamer.run_once(raw, wiki, model=no_edit)
    raw.commit(raw.head(), dict([daily(3, "Blue poster workshop has ink again")]), "")
    attempts = []
    def check(payload):
        attempts.append(payload)
        assert len(payload["episodes"]) == 1
        assert [x["source"]["path"] for x in payload["prior_evidence"]] == [old[0]]
        return no_edit(payload)
    dreamer.run_once(raw, wiki, dry_run=True, model=check)
    dreamer.run_once(raw, wiki, model=check)
    assert attempts[0]["prior_evidence"] == attempts[1]["prior_evidence"]
    raw.commit(raw.head(), {old[0]: None, **dict([daily(4, "Blue poster workshop returns")])}, "")
    dreamer.run_once(raw, wiki, model=lambda p: attempts.append(p) or no_edit(p))
    assert old[0] not in {x["source"]["path"] for x in attempts[-1].get("prior_evidence", [])}


def obs(i, kind, day=None, **kw):
    return {"source": str(i), "kind": kind, "object": "poster", **({"effective": day} if day else {}), **kw}


def decide(*events, **kw):
    from secondbrain.dreamer_state import reconcile
    return reconcile(events, "poster", today=TODAY, **kw)


def test_order_exhaustive():
    items = [obs(1, "proposal"), obs(2, "assignment"), obs(3, "context"),
             obs(4, "arranged"), obs(5, "use"), obs(6, "context", object="brochure"), obs(7, "context")]
    for expected, strength in [("satisfied", "strong"), ("satisfied", "explicit")]:
        result = decide(*items)
        assert (result["status"], result["strength"]) == (expected, strength)
        for perm in permutations(items):
            assert decide(*perm) == result
        items.append(obs(8, "fulfilled", actor="other"))


def test_separate_actor_expiry_and_counterevidence():
    assignment, resolved = obs(1, "assignment"), obs(2, "fulfilled", "2025-05-10", actor="other")
    assert decide(obs(1, "proposal"))["status"] == "withdrawn"
    assert decide(assignment, obs(2, "context"))["status"] == "open"
    assert decide(assignment, resolved)["actor"] == "other"
    assert decide(assignment, resolved, obs(3, "cancelled", "2025-05-12"))["status"] == "review"
    assert decide(assignment, resolved, obs(3, "cancelled", object="brochure"))["status"] == "satisfied"
    assert decide(assignment, obs(3, "expires", "2025-05-16"))["status"] == "historical"
    assert decide(assignment, obs(3, "due", "2025-05-16"))["status"] == "open"
    assert decide(assignment, obs(2, "arranged"), obs(2, "use"))["status"] == "open"
    assert decide(obs(1, "assignment", "2025-05-13"), resolved)["status"] == "open"
    assert decide(obs(1, "assignment", "2025-05-05"), resolved)["status"] == "satisfied"


def test_rejected_new_assignment_and_reversible_withdrawal():
    raw, wiki = MemoryGit(dict([daily(1, "Should we print posters?")]), "raw"), MemoryGit()
    def propose(payload):
        key = payload["episodes"][0]["source"]["id"]
        action = write(key, PATH, "poster") | {"type": "todo", "title": "Posters", "context": "personal",
            "observations": [obs(key, "proposal")], "object": "poster", "status": "open"}
        return {"actions": [action]}
    with pytest.raises(ProposalRejected):
        dreamer.run_once(raw, wiki, model=propose)
    assert PATH not in wiki.files(wiki.head())
    def assign(payload):
        result = propose(payload)
        result["actions"][0]["observations"][0]["kind"] = "assignment"
        return result
    raw.commit(raw.head(), dict([daily(1, "I'll print the posters.", version="b")]), "")
    dreamer.run_once(raw, wiki, model=assign)
    raw.commit(raw.head(), dict([daily(2, "Correction, this was only a proposal.")]), "")
    def withdraw(payload):
        action = propose(payload)["actions"][0]
        action["status"] = "withdrawn"
        action["observations"][0]["kind"] = "correction"
        return {"actions": [action]}
    dreamer.run_once(raw, wiki, model=withdraw)
    assert markdown(wiki.read(PATH, wiki.head()))[0]["status"] == "withdrawn"
    assert "Posters" not in wiki.read(TODO_INDEX,wiki.head()).decode().split("## Completati")[0]


def test_schedules_and_other_speakers_cannot_accept_or_execute():
    from secondbrain.dreamer_state import reconcile
    for kind, source in [("assignment", {"reference":"chat:primary:other:abc"}),
                         ("fulfilled", {"kind":"appointment"})]:
        with pytest.raises(ValueError):
            reconcile([obs(1, kind)], "poster", today=TODAY, sources={"1":source})
    with pytest.raises(ValueError):
        decide(obs(1, "proposal", actor="owner"))


def test_suppressed_origin_and_no_full_rescan():
    from secondbrain.dreamer_state import recall
    raw = MemoryGit(dict(daily(i, "Festival poster design") for i in range(1, 8)), "raw")
    sha = raw.head()
    files = raw.files(sha)
    state = {"processed": {path: {"version": blob+":", "offset": -1} for path,blob in files.items()}}
    path = sorted(files)[0]
    _, units = evidence_units(raw, sha, files, path)
    blocked = [{"evidence_ids": units[0][2]["origin_ids"]}]
    _, initial = recall(raw, sha, files, state, blocked, [], [])
    assert initial["excluded"] == 1
    assert "terms" not in state["daily_lookup"][path]
    _, repeat = recall(raw, sha, files, state, blocked, [], [])
    assert repeat["read"] == 0


def test_legacy_observation_and_acquisition_are_distinct():
    from test_dreamer import capture
    import json
    p, d = capture("user", "proposal", {"text":"Ink", "observed_at":"2020-05-01T10:00:00+02:00"})
    raw = MemoryGit({p:json.dumps(json.loads(d) | {"created_at":"2025-01-02T00:00:00Z"}).encode()})
    s = evidence_units(raw, raw.head(), raw.files(raw.head()), p)[1][0][2]
    assert s["observed_at"].startswith("2020") and s["acquired_at"].startswith("2025")


def test_late_thread_turn_survives_dense_repetition():
    from secondbrain.dreamer_state import recall
    # The short later turn must compete with many near-identical earlier notes.
    records = [daily(i, "«Studio» · Delta posters printer ink sample") for i in range(1, 8)]
    late = daily(8, "«Studio» · Delta is ready for collection.")
    noise = daily(9, "«Studio» · Unrelated lunch tomorrow.")
    raw = MemoryGit(dict(records + [late, noise]), "raw")
    sha = raw.head()
    files = raw.files(sha)
    state = {"processed": {p: {"version": b + ":", "offset": -1} for p,b in files.items()}}
    page = {"type":"todo", "editable":True, "sources":[{"path":records[0][0]}]}
    prior, counts = recall(raw, sha, files, state, [], [], [page])
    assert counts["selected"] <= 6
    assert late[0] in {row["source"]["path"] for row in prior}
    assert noise[0] not in {row["source"]["path"] for row in prior}
