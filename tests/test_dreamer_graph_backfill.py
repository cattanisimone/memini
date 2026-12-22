"""Fictional isolated pages, an existing edge, and an intentionally unrelated note."""
import json
import os

import pytest

from secondbrain import dreamer_graph_backfill as review, telemetry
from secondbrain.dreamer_backfill import PendingForget
from secondbrain.dreamer_policy import STATE, digest, markdown, packed, render
from secondbrain.gitstore import git_blob_id, Conflict
from test_dreamer import MemoryGit, capture


class Wiki(MemoryGit):
    def files(self, sha):
        return {p: git_blob_id(data) for p, data in self.snapshot(sha).items()}


def note(key, **extra):
    name = "src-" + digest(key)[:20]
    path = f"observations/{key}.md"
    source = {"id": name, "evidence_id": key, "path": path, "sha": "1" * 40,
              "resource": "https://github.com/example/raw/blob/" + "1" * 40 + "/" + path}
    line = f"The tidal buoy at Beacon point uses the {key} protocol. [^{name}]"
    meta = {"id": key, "title": "Station " + key, "type": "note", "context": "work",
            "dreamer_body_sha256": digest(line), "sources": [source], **extra}
    return render(meta, "<!-- dreamer:begin -->\n" + line + "\n<!-- dreamer:end -->")


A, B, C = "wiki/a.md", "wiki/b.md", "wiki/c.md"


def sample(**extra):
    return Wiki({A: note("alpha"), B: note("beta", semantic_links={"gamma": "part_of"}),
                 C: note("gamma"), STATE: packed({"version": 1, "cursor": "stable"}), **extra})


def ranked(*_):
    return {A: [B, C]}


def approve(data):
    assert "observations/" not in str(data) and "src-" not in str(data)
    if data["mode"] == "graph-select":
        return {"actions": [{"task": 0, "candidate": 0, "left": 0, "right": 0}]}
    assert data["mode"] == "graph-audit" and set(data) == {"mode", "pairs"}
    return {"actions": [{"pair": 0}]}


def run(wiki, model=approve, lookup=ranked, **kwargs):
    return review.backfill(MemoryGit(name="raw"), wiki, wiki.head(), lookup, model=model, **kwargs)


def test_preview_and_atomic_publication_keep_every_other_byte_and_are_idempotent():
    wiki = sample()
    base = wiki.head()
    preview = run(wiki)
    assert preview["links"] == 1 and preview["written"] == 0 and wiki.head() == base
    result = run(wiki, publish=True)
    assert result["isolated_before"] == 1 and result["result_isolated"] == 0
    assert result["edges_before"] == 1 and result["result_edges"] == 2
    assert result["written"] == 1 and result["head"] != base
    changes = {p for p, data in wiki.snapshot(base).items() if wiki.read(p, wiki.head()) != data}
    assert changes == {A}
    assert wiki.read(A, wiki.head()).replace(b'semantic_links: {"beta": "related_to"}\n', b"") == wiki.read(A, base)
    assert run(wiki, lambda _: pytest.fail(), publish=True)["written"] == 0
    assert len(wiki.snapshots) == 2


def test_headers_preserve_comments_bom_and_crlf():
    original = b"\xef\xbb\xbf" + note("alpha").replace(b"id: alpha", b"id: alpha  # keep").replace(b"\n", b"\r\n")
    meta, body = markdown(original)
    expected = {**meta, "semantic_links": {"beta": "related_to"}}
    result = review.link_bytes(original, expected)
    assert markdown(result) == (expected, body) and b"# keep\r\n" in result
    assert result.startswith(b"\xef\xbb\xbf")
    with pytest.raises(ValueError):
        review.link_bytes(original, {**expected, "title": "changed"})


@pytest.mark.parametrize("meta", [{"type": "index"}, {"type": "person"}, {"type": "profile"},
                                  {"type": "todo"}, {"status": "superseded"}, {"sources": []},
                                  {"dreamer_body_sha256": "stale"}, {"reflection_topic": "protected"},
                                  {"dreamer_preserve_fields": ["title"]}, {"semantic_links": {}}])
def test_exclude_protected_or_uncited_pages(meta):
    wiki = sample(**{A: note("alpha", **meta)})
    assert run(wiki, lambda _: pytest.fail())["eligible"] == 0


def test_outside_context_and_invalid_pins_never_reach_model():
    broken = note("wrong").replace(b"/blob/", b"/tree/")
    wiki = sample(**{C: note("gamma", context="personal"), "wiki/d.md": broken})
    assert run(wiki, lambda _: pytest.fail(), lambda *_: {A: [C, "wiki/d.md", A]})["reviewed"] == 0


@pytest.mark.parametrize("case", ["abstain", "unlisted", "invalid-proof", "bool", "duplicate", "write", "veto"])
def test_model_may_only_select_specific_evidence_and_pass_independent_review(case):
    def adversary(payload):
        if payload["mode"] == "graph-audit":
            assert case == "veto"
            return {"actions": []}
        action = approve(payload)["actions"][0]
        return {"actions": {"abstain": [], "unlisted": [dict(action, candidate=3)],
                            "invalid-proof": [dict(action, right=-1)], "bool": [dict(action, task=False)],
                            "duplicate": [action, action], "write": [dict(action, op="write")],
                            "veto": [action]}[case]}
    wiki = sample()
    assert run(wiki, adversary, publish=True)["written"] == 0
    assert len(wiki.snapshots) == 1


def test_two_isolates_one_edge_no_inverse_duplicate():
    wiki = Wiki({A: note("alpha"), B: note("beta")})

    def both(data):
        if data["mode"] == "graph-select":
            return {"actions": [dict(task=i, candidate=0, left=0, right=0) for i in [0, 1]]}
        return {"actions": [{"pair": 0}, {"pair": 1}]}

    result = run(wiki, both, lambda *_: {A: [B], B: [A]}, publish=True)
    assert result["confirmed"] == 2 and result["written"] == 1 and result["result_isolated"] == 0


def test_stale_snapshot_and_pending_withdrawal_block_review():
    wiki = sample()
    forget = dict([capture("owner", "erase", {"evidence_ids": ["origin"]}, "forget")])
    with pytest.raises(Conflict):
        review.backfill(MemoryGit(), wiki, "a" * 40, ranked)
    with pytest.raises(PendingForget):
        review.backfill(MemoryGit(forget), wiki, wiki.head(), ranked, writers=["owner"])
    raw = MemoryGit(name="raw")

    def change(payload):
        raw.snapshots.append(forget)
        return approve(payload)

    with pytest.raises(Conflict):
        review.backfill(raw, wiki, wiki.head(), ranked, model=change, publish=True, writers=["owner"])
    assert len(wiki.snapshots) == 1


def test_metrics_are_provider_counters_even_in_worker_threads(monkeypatch, tmp_path):
    monkeypatch.setenv("BRAIN_DREAM_RUN_RECEIPTS", "1")
    monkeypatch.setenv("BRAIN_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("BRAIN_OTEL_ENABLED", "0")

    def model(payload):
        with telemetry.span("dreamer.provider", provider="codex") as call:
            telemetry.provider_usage(call, input_tokens=25, output_tokens=3, cached_input_tokens=5)
        return approve(payload)

    with telemetry.run(dry_run=True, kind="graph-backfill") as trace:
        result = run(sample(), model=model, trace=trace)
    assert (result["input_tokens"], result["output_tokens"], result["provider_calls"]) == (50, 6, 2)
    assert "tidal" not in json.dumps(trace["receipt"])


@pytest.mark.skipif(not os.getenv("BRAIN_TEST_DATABASE_URL"), reason="requires disposable pgvector")
def test_real_pgvector_query_ranks_only_same_context_matching_blobs():
    import psycopg
    from secondbrain.indexer import install_schema, reconcile
    from secondbrain.wiki_index import EMPTY_HASH
    from test_indexer import FixtureEncoder, Wiki as IndexWiki

    data = {A: note("alpha"), B: note("beta"), C: note("gamma", context="personal"),
            "wiki/stale.md": note("stale")}
    git = IndexWiki({p: text.decode() for p, text in data.items()})
    pages = {p: markdown(text) for p, text in data.items()}
    files = git.files(git.head())
    files["wiki/stale.md"] = "9" * 40
    with psycopg.connect(os.environ["BRAIN_TEST_DATABASE_URL"]) as db:
        try:
            db.execute("SELECT 1")
            install_schema(db)
            assert not db.execute("SELECT 1 FROM brain_index.state").fetchone()
            reconcile(db, git, FixtureEncoder())
            db.execute("SET LOCAL search_path = pg_catalog, extensions, public")
            # Exercise the deployed column boundary when the disposable DB
            # allows test roles. The surrounding rollback also removes this role.
            if db.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
                db.execute("""
                    CREATE ROLE test_link_reader NOLOGIN;
                    GRANT USAGE ON SCHEMA brain_index, extensions TO test_link_reader;
                    GRANT SELECT (singleton,generation) ON brain_index.state TO test_link_reader;
                    GRANT SELECT (id,profile,forget_hash) ON brain_index.generations TO test_link_reader;
                    GRANT SELECT (path,blob_sha) ON brain_index.documents TO test_link_reader;
                    GRANT SELECT (generation,page_id,path,profile,content_hash)
                        ON brain_index.chunks TO test_link_reader;
                    GRANT SELECT (profile,content_hash,embedding) ON brain_index.vectors TO test_link_reader;
                    SET LOCAL ROLE test_link_reader
                """)
                assert not db.execute("""SELECT has_column_privilege(
                    'brain_index.chunks','context','SELECT') OR has_column_privilege(
                    'brain_index.generations','wiki_sha','SELECT')""").fetchone()[0]
            assert review.rank(db, git.head(), EMPTY_HASH, pages, files, pages, [A]) == {A: [B]}
            for rev, ledger in [(git.head(), "changed"), ("outdated", EMPTY_HASH)]:
                with pytest.raises(Conflict):
                    review.rank(db, rev, ledger, pages, files, pages, [A])
        finally:
            db.rollback()
