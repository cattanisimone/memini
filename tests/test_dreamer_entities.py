"""Synthetic evidence and scripted proposals, with the production review and publication boundaries."""

import json

import pytest
from test_dreamer import MemoryGit, capture

from secondbrain.dreamer import run_once
from secondbrain.dreamer_backfill import PendingForget
from secondbrain.dreamer_entities import aliases, independent
from secondbrain.dreamer_entity_backfill import run
from secondbrain.dreamer_inputs import context_pages
from secondbrain.dreamer_policy import STATE, markdown, packed, render
from secondbrain.dreamer_publish import ProposalRejected, apply_actions

PERSON = "wiki/people/alix-neve.md"
HUB = "wiki/projects/aurora.md"
DETAIL = "wiki/projects/receiver.md"


def source(key):
    return {
        "id": key,
        "resource": "urn:source:" + key,
        "evidence_id": "event-" + key,
        "fingerprint": "fp-" + key,
        "origin_ids": ["thread-" + key],
    }


def page(pid, title, fact, key, kind="concept", ctx="work", **extra):
    fields = dict(
        id=pid,
        title=title,
        type=kind,
        context=ctx,
        sources=[source(key)],
        classification={"project": ["aurora"]},
        **extra,
    )
    return render(fields, f"# {title}\n\n{fact} [^{key}]")


def fixture():
    return MemoryGit(
        {
            HUB: page(
                "aurora",
                "Aurora",
                "Alix Neve leads receiver work on Aurora.",
                "a",
                "project",
            ),
            DETAIL: page(
                "receiver",
                "Receiver",
                "Alix Neve collaborates on the Aurora receiver as Lex.",
                "b",
                "project",
            ),
            "wiki/z.md": page(
                "z",
                "Unrelated",
                "Alix Neve leads a different project.",
                "z",
                ctx="personal",
            ),
            STATE: packed({"version": 1, "cursor": "wiki/c.md"}),
        }
    )


def person(a="a", b="b"):
    return {
        "op": "write",
        "id": "alix",
        "path": PERSON,
        "title": "Alix Neve",
        "type": "person",
        "context": "work",
        "source_keys": [a, b],
        "body": f"# Alix Neve\n- [role] Leads receiver work [^{a}]\n- [alias] Lex [^{b}]",
    }


def direct(action, sources=None):
    apply_actions(
        {"actions": [action]},
        {},
        set(),
        sources or {k: source(k) for k in ("a", "b")},
        [],
        {},
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"path": "wiki/elsewhere.md"},
        {"type": "concept"},
        {"path": "wiki/people/index.md"},
    ],
)
def test_location_contract(overrides):
    with pytest.raises(ProposalRejected) as rejected:
        direct({**person(), **overrides})
    assert rejected.value.rule == "invalid_person_path"


@pytest.mark.parametrize("same", ["fingerprint", "origin_ids", "evidence_id"])
def test_split_or_replayed_episode_is_one_origin(same):
    with pytest.raises(ProposalRejected, match="independent"):
        direct(
            person(), {"a": source("a"), "b": {**source("b"), same: source("a")[same]}}
        )
    assert not independent([source("a"), dict(source("b"), evidence_ids=["event-a"])])


def test_one_mention_or_uncited_prose_not_published():
    with pytest.raises(ProposalRejected, match="independent"):
        direct(person("a", "a"))
    with pytest.raises(ProposalRejected, match="Cite every"):
        direct({**person(), "body": person()["body"] + "\nUncited claim"})
    wiki = MemoryGit({"wiki/a.md": page("a", "Note", "Met Alix Neve once.", "a")})
    assert (
        run(MemoryGit(), wiki, model=lambda _: pytest.fail(), dry_run=False)["windows"]
        == 0
    )
    assert len(wiki.snapshots) == 1


def test_one_explicit_personal_relationship_requires_review():
    action = {
        **person("a", "a"),
        "body": "- [relationship] A close friend of the owner [^a]",
        "explicit_relationship": True,
    }
    with pytest.raises(ProposalRejected):
        direct(action)
    direct({**action, "context": "personal"})


def test_people_ingest_and_alias_retrieval():
    raw = MemoryGit(
        dict(
            [
                capture("test", "1", "Alix Neve leads receiver work."),
                capture("test", "2", "Alix Neve uses the name Lex."),
            ]
        ),
        "raw",
    )
    wiki = MemoryGit()

    def model(payload):
        if payload["mode"] == "entity-audit":
            assert len(payload["proposals"]) == 1
            return {"actions": [{"approve": 0}]}
        return {"actions": [person(*(r["source"]["id"] for r in payload["episodes"]))]}

    run_once(raw, wiki, model=model)
    current = markdown(wiki.read(PERSON, wiki.head()))
    assert aliases(*current) == ["Lex"]
    pages = {f"wiki/{i}.md": ({"id": str(i)}, "note") for i in range(10)}
    pages[PERSON] = current
    rows, _, _ = context_pages(
        pages,
        wiki.head(),
        wiki,
        {},
        [{"text": "Lex tested it", "source": source_row()}],
        2,
        16000,
    )
    assert rows[-1]["path"] == PERSON and rows[-1]["type"] == "person"
    with pytest.raises(ProposalRejected) as rejected:
        apply_actions(
            {
                "actions": [
                    {
                        **person(),
                        "id": "lex",
                        "path": "wiki/people/lex.md",
                        "title": "Lex",
                        "body": person()["body"].replace("Alix Neve", "Lex"),
                    }
                ]
            },
            pages,
            set(pages),
            {k: source(k) for k in ("a", "b")},
            [],
            {},
        )
    assert rejected.value.rule == "title_collision"


def source_row():
    return {"evidence_ids": ["example"]}


def test_periodic_rotation_can_create_one_profile_and_attach_same_scope():
    wiki = fixture()

    def model(payload):
        if payload["mode"] == "entity-audit":
            return {"actions": [{"approve": 0}]}
        assert payload["mode"] == "periodic-organization"
        return {
            "actions": [
                {
                    **person(),
                    "relations": {"aurora": "part_of", "receiver": "related_to"},
                }
            ]
        }

    run_once(MemoryGit(), wiki, model=model)
    meta, body = markdown(wiki.read(PERSON, wiki.head()))
    assert meta["semantic_links"] == {"aurora": "part_of", "receiver": "related_to"}
    assert "Leads receiver work [^a]" in body and "[alias] Lex [^b]" in body
    assert [p for p in wiki.files(wiki.head()) if p.startswith("wiki/people/")] == [
        PERSON
    ]


@pytest.mark.parametrize(
    "bad",
    ["Private diagnosis", "Offensive judgement", "Claim from an assistant summary"],
)
def test_rejected_second_pass_never_reaches_git(bad):
    wiki = fixture()
    initial = wiki.head()

    def model(payload):
        if payload["mode"] == "entity-audit":
            assert bad in payload["proposals"][0]["body"]
            return {"actions": []}
        return {
            "actions": [
                {**person(), "body": person()["body"] + f"\n- [role] {bad} [^a]"}
            ]
        }

    with pytest.raises(ProposalRejected) as rejected:
        run_once(MemoryGit(), wiki, model=model)
    assert rejected.value.rule == "unverified_profile" and wiki.head() == initial


def propose(payload):
    assert not payload["episodes"]
    if payload["mode"] == "entity-audit":
        return {"actions": [{"approve": 0}]}
    assert payload["mode"] == "entity-backfill"
    if payload["context"] != "work":
        return {"actions": []}
    rows = {r["path"]: r["key"] for r in payload["wiki_pages"]}
    assert "wiki/z.md" not in rows
    if payload["focus"] == "project":
        return {
            "actions": [
                {"op": "group", "overview": rows[HUB], "members": [rows[DETAIL]]}
            ]
        }
    return {
        "actions": [
            {
                "op": "extend",
                "type": "person",
                "path": PERSON,
                "title": "Alix Neve",
                "lines": ["- [role] Leads receiver work [^s0]", "- [alias] Lex [^s1]"],
                "links": {rows[HUB]: "related_to"},
            }
        ]
    }


def test_backfill_is_additive_resumable_and_scoped(tmp_path):
    wiki = fixture()
    raw = MemoryGit()
    start = wiki.head()
    progress = tmp_path / "done"
    assert run(raw, wiki, model=propose, progress=progress)["created"] == 1
    assert wiki.head() == start and not progress.exists()
    part = run(raw, wiki, model=propose, dry_run=False, progress=progress, limit=1)
    assert part["remaining"]
    run(raw, wiki, model=propose, dry_run=False, progress=progress)
    assert "Alix" not in progress.read_text()
    meta, body = markdown(wiki.read(PERSON, wiki.head()))
    assert meta["semantic_links"] == {"aurora": "related_to"} and aliases(
        meta, body
    ) == ["Lex"]
    assert {r["id"] for r in meta["sources"]} == {"a", "b"}
    assert markdown(wiki.read(DETAIL, wiki.head()))[0]["semantic_links"] == {
        "aurora": "part_of"
    }
    assert wiki.read(HUB, start) == wiki.read(HUB, wiki.head())
    assert wiki.read(STATE, start) == wiki.read(STATE, wiki.head())
    prior = wiki.head()
    run(raw, wiki, model=propose, dry_run=False, progress=progress)
    assert wiki.head() == prior and len(raw.snapshots) == 1


def test_opt_in_receipt_is_bounded_and_never_written_in_preview(monkeypatch, tmp_path):
    wiki, raw = fixture(), MemoryGit()
    path = ".brain/entity-backfill.json"
    initial = wiki.head()
    progress = tmp_path / "progress"
    monkeypatch.setenv("BRAIN_ENTITY_RECEIPTS", "1")
    run(raw, wiki, model=propose)
    assert wiki.head() == initial and not progress.exists()
    run(raw, wiki, model=propose, limit=1, dry_run=False, progress=progress)
    partial = json.loads(wiki.read(path, wiki.head()))
    assert partial["status"] == "in_progress" and partial["remaining"] > 0
    assert partial["reviewed_revision"] == initial
    result = run(raw, wiki, model=propose, dry_run=False, progress=progress)
    final = json.loads(wiki.read(path, wiki.head()))
    assert final.pop("status") == "completed" and final.pop("version") == 1
    assert final.pop("reviewed_revision") != wiki.head()
    assert final == result and all(type(value) is int for value in final.values())
    previous = wiki.head()
    run(raw, wiki, model=propose, dry_run=False, progress=progress)
    assert wiki.head() == previous


def test_backfill_blocks_unsafe_rewrites_and_pending_erasure():
    wiki = fixture()
    raw = MemoryGit()
    first = wiki.head()

    def unsafe(payload):
        if payload["mode"] == "entity-audit":
            return {"actions": []}
        return {
            "actions": [
                {"op": "retire", "path": HUB},
                {
                    "op": "extend",
                    "type": "person",
                    "path": PERSON,
                    "title": "Alix Neve",
                    "lines": ["- [role] Insult [^s0] [^s1]"],
                },
            ]
        }

    result = run(raw, wiki, model=unsafe, dry_run=False)
    assert result["rejected"] and wiki.head() == first
    raw.commit(
        raw.head(),
        dict([capture("owner", "withdraw", {"paths": [HUB]}, "forget")]),
        "forget",
    )
    with pytest.raises(PendingForget):
        run(raw, wiki, writers=["owner"], model=lambda _: pytest.fail(), dry_run=False)
    assert wiki.head() == first


def test_new_project_overview_keeps_milestones_and_cited_alias():
    wiki = MemoryGit(
        {
            "wiki/notes/a.md": page(
                "first",
                "First milestone",
                "Aurora (Polar Radio) is a receiver rollout.",
                "a",
            ),
            "wiki/notes/b.md": page(
                "second", "Second milestone", "Aurora receiver pilot is running.", "b"
            ),
        }
    )

    def model(payload):
        if payload["mode"] == "entity-audit":
            return {"actions": [{"approve": 0}]}
        if payload["focus"] != "project":
            return {"actions": []}
        return {
            "actions": [
                {
                    "op": "extend",
                    "type": "project",
                    "path": HUB,
                    "title": "Aurora",
                    "lines": [
                        "- [alias] Polar Radio [^s0]",
                        "- [goal] Roll out a receiver [^s0]",
                        "- [status] Pilot running [^s1]",
                    ],
                    "links": {"p0": "related_to", "p1": "related_to"},
                }
            ]
        }

    start = wiki.head()
    result = run(MemoryGit(), wiki, model=model, dry_run=False)
    assert result["projects"] == 1
    assert aliases(*markdown(wiki.read(HUB, wiki.head()))) == ["Polar Radio"]
    assert all(
        wiki.read(p, start) == wiki.read(p, wiki.head()) for p in wiki.files(start)
    )


def test_false_membership_and_indirect_authorship_do_not_create_a_link():
    wiki = fixture()
    path = "wiki/unrelated.md"
    wiki.commit(
        wiki.head(),
        {path: page("other", "Other", "Outside the radio project.", "c")},
        "other",
    )

    def model(payload):
        if payload["focus"] != "project":
            return {"actions": []}
        # A milestone is not an overview merely because it shares a tag.
        return {"actions": [{"op": "group", "overview": "p1", "members": ["p0", "p2"]}]}

    before = wiki.head()
    result = run(MemoryGit(), wiki, model=model, dry_run=False)
    assert result["grouped"] == 0 and wiki.head() == before


def test_cross_context_and_owner_protection(monkeypatch):
    wiki = fixture()
    pages = {
        p: markdown(wiki.read(p, wiki.head()))
        for p in wiki.files(wiki.head())
        if p.endswith(".md")
    }
    with pytest.raises(ProposalRejected) as rejected:
        apply_actions(
            {"actions": [{**person(), "relations": {"z": "related_to"}}]},
            pages,
            set(pages),
            {k: source(k) for k in ("a", "b")},
            [],
            {},
        )
    assert rejected.value.rule == "invalid_relation"
    monkeypatch.setenv("BRAIN_OWNER_PAGE_ID", "existing-owner")
    pages = {
        "wiki/people/pilot.md": (
            {"id": "existing-owner", "type": "person", "title": "Alix Neve"},
            "",
        )
    }
    for path in (PERSON, "wiki/people/owner-profile.md"):
        with pytest.raises(ProposalRejected):
            apply_actions(
                {"actions": [{**person(), "path": path}]},
                dict(pages),
                set(pages),
                {k: source(k) for k in ("a", "b")},
                [],
                {},
            )


def test_backfill_aborts_when_a_forget_arrives_during_inference():
    wiki = fixture()
    before = wiki.head()
    raw = MemoryGit()

    def model(payload):
        if len(raw.snapshots) == 1:
            raw.commit(
                raw.head(),
                dict([capture("owner", "withdraw", {"paths": [HUB]}, "forget")]),
                "forget",
            )
        return propose(payload)

    with pytest.raises(PendingForget):
        run(raw, wiki, model=model, writers={"owner"}, dry_run=False)
    assert wiki.head() == before


def test_backfill_retries_invalid_json_once_and_preserves_manual_spacing(monkeypatch):
    from secondbrain.dreamer_entity_backfill import ask, serialize_change

    monkeypatch.setattr(
        "secondbrain.dreamer_entity_backfill.time.sleep", lambda _: None
    )
    replies = iter([{"actions": None}, {"actions": []}])
    assert ask(lambda _: next(replies), {}) == {"actions": []}
    before = ({"id": "d"}, "\n\n Manual line  \n\n")
    new = ({"id": "d", "semantic_links": {"aurora": "part_of"}}, before[1])
    assert markdown(serialize_change(new, before)) == new


def test_two_origins_on_one_line_and_conflicting_source_ids():
    from secondbrain.dreamer_entity_backfill import context, plan

    line = "Alix Neve tests receivers [^a] [^b]"
    meta = {
        "id": "a",
        "type": "concept",
        "context": "work",
        "sources": [source("a"), source("b")],
    }
    pages = {"wiki/a.md": (meta, line)}
    (window,) = plan(pages)
    assert window[:2] == ("person", "work")
    pages["wiki/b.md"] = (
        {
            **meta,
            "id": "b",
            "sources": [{**source("a"), "resource": "urn:other"}, source("b")],
        },
        line,
    )
    assert context(pages, *plan(pages)[0])[2] == {}


def repeated_fixture():
    pages = {}
    action = person()
    action["body"] = (
        "# Alix Neve\n- [role] Leads receiver testing at Aurora in 2024 [^a] [^b]\n"
        "- [role] In 2024 leads receiver testing at Aurora [^a]\n"
        "- [role] In 2025 leads receiver testing at Aurora [^b]\n"
        "- [role] In 2024 does not lead receiver testing at Aurora [^a]"
    )
    apply_actions(
        {"actions": [action]}, pages, set(), {k: source(k) for k in ("a", "b")}, [], {}
    )
    return MemoryGit({PERSON: render(*pages[PERSON])})


def test_consolidation_keeps_distinct_dates_negations_and_source_pins():
    wiki = repeated_fixture()
    prior = wiki.head()

    def model(payload):
        assert payload["mode"] == "entity-consolidation"
        assert len(payload["pairs"]) == 1
        assert "[^" not in str(payload)
        return {"actions": [{"duplicate": 0}]}

    result = run(MemoryGit(), wiki, model=model, dry_run=False, deduplicate=True)
    assert result["people"] == 1 and result["created"] == 0
    before, _ = markdown(wiki.read(PERSON, prior))
    after, body = markdown(wiki.read(PERSON, wiki.head()))
    assert body.count("[role]") == 3 and "2025" in body and "does not" in body
    assert {**before, "dreamer_body_sha256": after["dreamer_body_sha256"]} == after
    assert (
        run(MemoryGit(), wiki, model=lambda _: pytest.fail(), deduplicate=True)[
            "windows"
        ]
        == 0
    )


def test_consolidation_rejects_rewrites_new_sources_and_manual_edits():
    from secondbrain.dreamer_entity_backfill import comparable

    first = "- [role] Leads receiver testing at Aurora in 2024 [^a]"
    assert not comparable(first, first.replace("[^a]", "[^b]"))
    wiki = repeated_fixture()
    before = wiki.read(PERSON, wiki.head())
    for actions in ([], [{"duplicate": 9}], [{"duplicate": 0, "body": "injected"}]):
        result = run(
            MemoryGit(),
            wiki,
            model=lambda _, actions=actions: {"actions": actions},
            dry_run=False,
            deduplicate=True,
        )
        assert not result["people"] and wiki.read(PERSON, wiki.head()) == before
    wiki.commit(wiki.head(), {PERSON: before + b"Manual note\n"}, "manual")
    assert (
        run(MemoryGit(), wiki, model=lambda _: pytest.fail(), deduplicate=True)[
            "windows"
        ]
        == 0
    )


def test_backfill_can_add_a_reviewed_link_without_repeating_the_role():
    wiki = fixture()
    existing = repeated_fixture()
    before = existing.read(PERSON, existing.head())
    wiki.commit(wiki.head(), {PERSON: before}, "profile")

    def model(payload):
        if payload["mode"] == "entity-audit":
            return {"actions": [{"approve": 0}]}
        if payload["focus"] != "person" or payload["context"] != "work":
            return {"actions": []}
        current = next(p for p in payload["directory"] if p["path"] == PERSON)
        assert len(current["existing_facts"]) == 4
        key = next(p["key"] for p in payload["wiki_pages"] if p["path"] == HUB)
        return {
            "actions": [
                {
                    "op": "extend",
                    "type": "person",
                    "path": PERSON,
                    "title": "Alix Neve",
                    "lines": [],
                    "links": {key: "related_to"},
                }
            ]
        }

    run(MemoryGit(), wiki, model=model, dry_run=False)
    after, body = markdown(wiki.read(PERSON, wiki.head()))
    assert (
        after["semantic_links"] == {"aurora": "related_to"}
        and body == markdown(before)[1]
    )


def test_followup_can_link_new_overview_without_touching_prose():
    wiki = fixture()
    old = wiki.read(DETAIL, wiki.head())
    action = {
        "op": "write",
        "path": HUB,
        "id": "aurora",
        "title": "Aurora",
        "type": "project",
        "context": "work",
        "source_keys": ["a"],
        "body": "# Aurora\n- [goal] Deliver receivers [^a]",
        "classification": {"project": ["aurora"]},
    }
    pages = {}
    apply_actions({"actions": [action]}, pages, set(), {"a": source("a")}, [], {})
    wiki.commit(wiki.head(), {HUB: render(*pages[HUB])}, "overview")

    def model(payload):
        assert payload["mode"] == "entity-membership"
        assert not payload["directory"]
        detail = next(r["key"] for r in payload["wiki_pages"] if r["path"] == DETAIL)
        return {
            "actions": [
                {"op": "extend", "type": "person", "path": PERSON},
                {"op": "group", "overview": payload["overview"], "members": [detail]},
            ]
        }

    result = run(
        MemoryGit(),
        wiki,
        model=model,
        dry_run=False,
        deduplicate=True,
        link_overviews=True,
    )
    assert result["grouped"] == 1 and result["rejected"] == 1 and result["created"] == 0
    after, body = markdown(wiki.read(DETAIL, wiki.head()))
    assert body == markdown(old)[1] and after["semantic_links"] == {"aurora": "part_of"}
    assert (
        run(
            MemoryGit(),
            wiki,
            model=lambda _: pytest.fail(),
            deduplicate=True,
            link_overviews=True,
        )["windows"]
        == 0
    )
