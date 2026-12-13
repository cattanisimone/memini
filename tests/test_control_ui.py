import fcntl
import json
import subprocess
from datetime import datetime, timezone

from http.client import HTTPConnection
from threading import Thread

import pytest

from secondbrain.atlas_clusters import TOPIC_VERSION, current_topics, link_communities, semantic_topics
from secondbrain.control_graph import Checkout, WikiReader, build_graph, source_kind, page_excerpt
from secondbrain.control_ui import Server, backlog_change, backlog_observation, indexer_observation, run_model, worker_state


WIKI = "example/wiki"
RAW = "example/raw"
SHA = "1" * 40


def test_graph_resolves_typed_edges_and_filters_forgotten_sources():
    pin = f"https://github.com/{RAW}/blob/{SHA}/mcp/a/b/capture.json"
    documents = {
        "wiki/first.md": (
            "---\nid: first\ntitle: First\ndepends_on: [target]\n---\n"
            "[old](old.md) [removed](forgotten.md)\n```\n[quoted](literal.md)\n```\n"
        ).encode(),
        "wiki/target.md": (f"---\nid: target\ntitle: Target\nsources:\n  - id: src-capture\n"
                           f"    resource: {pin}\n---\nPrivate body\n").encode(),
        "wiki/literal.md": b"# Literal text",
        "wiki/forgotten.md": b"---\nid: forgotten\n---\n# Removed",
        ".brain/redirects.json": b'{"version":1,"paths":{"wiki/old.md":"wiki/target.md"}}',
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","page_ids":["forgotten"]}]}',
    }
    stamp = datetime(2026, 12, 1, tzinfo=timezone.utc)
    result = build_graph(WIKI, RAW, SHA, documents, documents.__getitem__, {"wiki/first.md": stamp})
    by_path = {node["path"]: node for node in result["nodes"]}
    assert "wiki/forgotten.md" not in by_path
    assert "Private body" not in str(result)
    assert by_path["wiki/first.md"]["when"] == "2026-12-01 00:00 UTC"
    assert by_path["wiki/target.md"]["age"] is None
    get_id = lambda path: by_path[path]["id"]
    first, target = get_id("wiki/first.md"), get_id("wiki/target.md")
    evidence = get_id("mcp/a/b/capture.json")
    assert set(result["edges"]) == {(first, target, "links"), (first, target, "depends_on"),
                                     (target, evidence, "cites")}

    documents[".brain/forget.json"] = b'{"version":1,"entries":[{"id":"f","evidence_ids":["src-capture"]}]}'
    result = build_graph(WIKI, RAW, SHA, documents, documents.__getitem__)
    assert {node["path"] for node in result["nodes"]} == {"wiki/literal.md", "wiki/forgotten.md"}


def test_graph_exposes_only_visible_classification_metadata():
    documents = {
        "wiki/visible.md": b"---\nid: visible\nclassification:\n  domain: [technology/data-engineering]\n  project: [one, two]\n---\n# Visible",
        "wiki/forgotten.md": b"---\nid: forgotten\nclassification:\n  domain: [private-category]\n---\n# Removed",
        "wiki/invalid.md": b"---\nid: invalid\nclassification:\n  domain: invalid\n---\n# Invalid",
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","page_ids":["forgotten"]}]}',
    }
    result = build_graph(WIKI, RAW, SHA, documents, documents.__getitem__)
    by_pid = {node["pid"]: node for node in result["nodes"]}
    assert by_pid["visible"]["classification"] == {
        "domain": ["technology/data-engineering"], "project": ["one", "two"]}
    assert by_pid["invalid"]["classification"] == {}
    assert "private-category" not in str(result)


def test_checkout_reads_multiple_blob_sizes_in_one_batch(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    checkout = Checkout(tmp_path, WIKI)
    originals = [b"", b"# Wiki\n\nPage content\n", b"\x00\xff\n"]
    blobs = {checkout.git("hash-object", "-w", "--stdin", input_data=data).decode().strip(): data
             for data in originals}
    assert checkout.read_blobs(blobs) == blobs
    with pytest.raises(ValueError, match="missing"):
        checkout.read_blobs(["1" * 40])


def test_wiki_reader_fails_closed_when_cached_checkout_is_behind():
    class Store:
        repo = WIKI
        sha = SHA

        def head(self):
            return self.sha

        def files(self, _):
            return {"wiki/index.md": "2" * 40}

        def last_changes(self, *_):
            return {}

        def read_blobs(self, ids):
            return {blob: b"# Test" for blob in ids}

    remote, checkout = Store(), Store()
    reader = WikiReader(checkout, RAW, remote.head)
    assert reader.graph()["nodes"][0]["title"] == "Test"
    remote.sha = "3" * 40
    with pytest.raises(ValueError, match="behind"):
        reader.graph()


def test_page_preview_only_reads_visible_curated_page():
    docs = {
        "wiki/visible.md": b"---\nid: visible\ntitle: Visible\n---\n# Heading\n\nA [curated note](https://example.test) about design.[^source]\n\n\x60\x60\x60\nsecret code\n\x60\x60\x60\n[^source]: Raw source\n",
        "wiki/forgotten.md": b"---\nid: forgotten\n---\nPrivate forgotten body",
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","page_ids":["forgotten"]}]}',
    }
    class Store:
        repo = WIKI
        sha = SHA
        reads = []
        def head(self): return self.sha
        def files(self, _): return {path: str(i+2)*40 for i,path in enumerate(docs)}
        def last_changes(self, *_): return {}
        def read_blobs(self, ids):
            return {blob: docs[path] for path,blob in self.files(SHA).items() if blob in ids}
        def read(self, path, revision):
            assert revision==SHA
            self.reads.append(path)
            return docs[path]
    remote, checkout = Store(), Store()
    reader=WikiReader(checkout,RAW,remote.head)
    node=next(n for n in reader.graph()["nodes"] if n["pid"]=="visible")
    assert "curated note" not in str(reader.graph())
    assert reader.page_preview(SHA,node["id"])["excerpt"]=="A curated note about design."
    with pytest.raises(ValueError,match="unavailable"):
        reader.page_preview(SHA,"0"*32)
    assert checkout.reads==["wiki/visible.md"]
    remote.sha="3"*40
    with pytest.raises(ValueError,match="behind"):
        reader.page_preview(SHA,node["id"])
    assert len(page_excerpt(b"Repeated words " * 200))<=720


def test_atlas_communities_ignore_navigation_and_repeat_with_reordered_inputs():
    def page(name):
        return {"id": name, "pid": name, "path": f"wiki/{name}.md", "title": name, "kind": "page"}

    names = ("alpha-a", "alpha-b", "alpha-c", "beta-a", "beta-b", "beta-c", "loose")
    nodes = [page(name) for name in names]
    edges = [("alpha-a", "alpha-b", "links"), ("alpha-b", "alpha-c", "depends_on"),
             ("alpha-c", "alpha-a", "cites"), ("beta-a", "beta-b", "links"),
             ("beta-b", "beta-c", "links"), ("beta-c", "beta-a", "cites"),
             ("alpha-a", "beta-a", "links"), ("loose", "alpha-a", "nav"),
             ("loose", "beta-a", "nav")]
    result = link_communities(nodes, edges)
    assert result == link_communities(reversed(nodes), reversed(edges))
    assert {tuple(group["members"]) for group in result["groups"]} == {
        tuple(f"wiki/{name}.md" for name in names[:3]), tuple(f"wiki/{name}.md" for name in names[3:6]),
    }
    assert result["eligible"] == 7


def test_atlas_topics_cluster_unlinked_pages_and_require_current_policy(tmp_path):
    rows = [(f"wiki/{name}{index}.md", f"{name}{index}", f"{name} {index}", f"{name}{index}", vector)
            for name, vector in (("Backups", "[1,0,0]"), ("Gardens", "[0,1,0]")) for index in range(3)]
    rows.append(("wiki/outlier.md", "outlier", "Outlier", "single", "[0,0,1]"))
    rows.append(("wiki/index.md", "index", "Index", "index", "[1,0,0]"))
    topics = semantic_topics(rows)
    assert topics == semantic_topics(reversed(rows))
    assert topics["eligible"] == 7
    assert {tuple(group["terms"]) for group in topics["groups"]} == {("backups",), ("gardens",)}
    assert all(len(group["members"]) == 3 for group in topics["groups"])
    assert all(group["representatives"] == group["members"] for group in topics["groups"])

    snapshot = {"version": TOPIC_VERSION, "revision": SHA, "policy": "pinned", "profile": "fixture", **topics}
    target = tmp_path / "topics.json"
    target.write_text(json.dumps(snapshot))
    graph = {"revision": SHA, "policy": "pinned", "nodes": [{"path": row[0], "kind": "page"} for row in rows]}
    assert current_topics(target, graph)["groups"] == topics["groups"]
    assert current_topics(target, {**graph, "policy": "changed"}) is None
    assert current_topics(target, {**graph, "revision": "new-commit"}) is None
    assert current_topics(target, {**graph, "nodes": graph["nodes"][1:]}) is None


def test_receipt_exposes_allowlisted_provider_metrics_and_unknown_billing():
    row = run_model({
        "version": 1, "run_id": "a" * 32, "trace_id": "c" * 32,
        "started_at": "2026-12-01T10:00:00+00:00", "duration_ms": 2400, "outcome": "ok",
        "spans": [{"phase": "dreamer.provider", "attempt": 1, "offset_ms": 200,
                   "duration_ms": 800, "outcome": "ok", "attributes": {
                       "brain.provider": "claude", "gen_ai.request.model": "sonnet",
                       "gen_ai.usage.input_tokens": 12, "gen_ai.usage.output_tokens": 4,
                       "brain.cost.estimated_usd": 0.1, "brain.cost.basis": "cli_api_equivalent",
                       "prompt": "private text"}}],
    })
    assert row["duration"] == 2.4
    assert row["charge"] == "Unknown"
    assert row["estimate"] == "$0.10000 · 1/1 calls"
    assert row["tokens"] == "12 / 4"
    assert "private text" not in str(row)


def test_receipt_distinguishes_rejected_attempt_from_recovered_run():
    attrs = {"brain.error.category": "validation", "brain.validation.rule": "page_not_editable"}
    attempt = {"phase": "dreamer.attempt", "attempt": 1, "offset_ms": 0, "duration_ms": 100,
               "outcome": "error", "attributes": attrs}
    retry = {**attempt, "attempt": 2, "outcome": "ok", "attributes": {}}
    receipt = {"version": 1, "run_id": "b" * 32, "started_at": "2026-12-01T10:00:00+00:00",
               "duration_ms": 300, "outcome": "ok", "spans": [attempt, retry]}
    recovered = run_model(receipt)
    assert recovered["state"] == "Completed" and recovered["failure"] is None
    assert "editable context" in recovered["attempts"][0]["note"]
    assert recovered["attempts"][1]["state"] == "Completed"
    failed = run_model({**receipt, "outcome": "error", "spans": [
        {**attempt, "phase": "dreamer.run", "attributes": {**attrs, "brain.validation.rule": "private text"}}]})
    assert failed["failure"] == "Validation failed"


def test_backlog_keeps_stale_aggregate_visible_to_status_only(tmp_path):
    import json

    path = tmp_path / "aggregate.json"
    payload = {"version": 1, "measured_at": "2026-01-01T10:00:00+00:00",
               "wiki_sha": SHA, "raw_sha": SHA, "checkpoint_raw_sha": None,
               "pending_files": 2, "complete_files": 6, "eligible_files": 8, "partial_files": 1,
               "pending_mcp_files": 2, "pending_extractor_files": 0}
    path.write_text(json.dumps(payload))
    assert backlog_observation(path) == (payload, False)

    payload["measured_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(payload))
    assert backlog_observation(path) == (payload, True)


def test_indexer_latest_success_ignores_noise_and_reports_only_revision(tmp_path):
    path = tmp_path / "indexer.log"
    path.write_text(
        f'{{"status":"published", "wiki_sha":"{SHA}", "generation":"secret"}}\n'
        'not a worker record\n{"status":"busy"}\n'
    )
    revision, modified = indexer_observation(path)
    assert revision == SHA
    assert datetime.fromisoformat(modified).tzinfo is not None


def test_backlog_change_requires_a_previous_sample_with_valid_interval():
    sample = {"pending_files": 11, "previous_pending_files": 14,
              "measured_at": "2026-12-01T10:05:00+00:00",
              "previous_measured_at": "2026-12-01T10:00:00+00:00"}
    assert backlog_change(sample) == "-3 over 5 min"
    assert backlog_change({**sample, "pending_files": 17}) == "+3 over 5 min"
    assert backlog_change({**sample, "previous_pending_files": None}) is None
    assert backlog_change({**sample, "previous_measured_at": sample["measured_at"]}) is None


@pytest.mark.parametrize(("path", "family"), [
    ("extractors/memini-imports/chatgpt/conversations.md", "chatgpt"),
    ("extractors/account-dumps/claude/export.md", "claude"),
    ("extractors/supermemory/import.md", "supermemory"),
    ("mcp/a/b/capture.json", "mcp"),
])
def test_evidence_family_accepts_current_and_historical_raw_paths(path, family):
    assert source_kind(path) == family


def test_observe_supervisor_tracks_current_worker_without_creating_a_lock(tmp_path):
    path = tmp_path / "supervisor-dreamer.lock"
    assert worker_state(path) == "Unobserved"
    assert not path.exists()
    with path.open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX)
        assert worker_state(path) == "Running"
    assert worker_state(path) == "Idle"


def test_health_accepts_only_expected_ip_and_configured_dns_name():
    name = "mac.example.ts.net"
    with Server("127.0.0.1", 0, None, dns_name=name) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            for host, status in [(name.upper(), 200), ("127.0.0.1", 200), ("other.example.ts.net", 403)]:
                client = HTTPConnection(*server.server_address, timeout=5)
                try:
                    client.request("GET", "/healthz", headers={"Host": f"{host}:{server.server_port}"})
                    assert client.getresponse().status == status
                finally:
                    client.close()
        finally:
            server.shutdown()
            thread.join()


def test_classification_coverage_distinguishes_agent_tags_empty_owner_and_pending():
    from secondbrain.dreamer_policy import classification_digest
    tagged = {"domain": ["technology/data-engineering"], "project": ["second-brain"]}
    records = {
        "wiki/agent.md": {"classification": tagged, "dreamer_classification_sha256": classification_digest(tagged)},
        "wiki/empty.md": {"classification": {}, "dreamer_classification_sha256": classification_digest({})},
        "wiki/manual.md": {"classification": {"domain": ["technology"]}},
        "wiki/changed.md": {"classification": {"domain": ["other"]}, "dreamer_classification_sha256": classification_digest(tagged)},
        "wiki/pending.md": {},
        "wiki/invalid.md": {"classification": "not-a-mapping"},
        "wiki/index.md": {"type": "index"},
    }
    documents = {path: ("---\n" + json.dumps({"id": path.removesuffix(".md").replace("/", "-"), **meta})
                        + "\n---\n# Example\n").encode() for path, meta in records.items()}
    graph = build_graph(WIKI, RAW, SHA, documents, documents.__getitem__)
    assert graph["classification_coverage"] == {
        "eligible": 6, "tagged": 3, "agent_reviewed": 2, "agent_tagged": 1,
        "agent_empty": 1, "owner_managed": 2, "pending": 1, "invalid": 1,
        "excluded_indexes": 1, "without_tags": 3,
        "dimensions": {"domain": 3, "project": 1},
    }


def test_health_uses_latest_finished_run_not_backlog_or_activity():
    from secondbrain.control_ui import job_health
    from datetime import timedelta
    now = datetime(2026, 12, 11, 6, 0, tzinfo=timezone.utc)
    fresh = {"finishedAt": (now - timedelta(hours=2)).isoformat(), "state":"Completed"}
    old = {**fresh, "finishedAt": (now - timedelta(hours=24, seconds=1)).isoformat()}
    assert job_health(fresh,"Idle",now=now)[:2] == ("Last run OK","ok")
    assert job_health(fresh,"Running",now=now)[:2] == ("Running","ok")
    assert job_health(old,"Idle",now=now)[:2] == ("Overdue","warn")
    assert job_health({**fresh,"state":"Failed"},"Running",now=now)[:2] == ("Last run failed","fail")
    assert job_health(None,"Running",now=now)[:2] == ("Unobserved","off")


def test_backfill_receipt_is_not_an_ordinary_dreamer_execution():
    receipt={"version":1,"run_id":"a"*32,"started_at":"2026-12-11T03:00:00+00:00",
             "ended_at":"2026-12-11T03:01:00+00:00","duration_ms":60000,"outcome":"ok","spans":[]}
    assert run_model(receipt)["label"]=="Dreamer execution"
    assert run_model({**receipt,"kind":"classification-backfill"})["label"]=="Classification backfill"
    assert run_model({**receipt,"dry_run":True})["label"]=="Dreamer dry run"
    assert run_model(receipt)["finishedAt"]==receipt["ended_at"]


def test_extractor_history_uses_raw_checkpoint_until_local_receipts_exist(tmp_path):
    from secondbrain.control_ui import extractor_history, job_health
    folder=tmp_path/"receipts"
    folder.mkdir()
    checkpoint={"last_success_at":"2026-12-11T03:00:09+01:00","window_end_at":"2026-12-11T00:00:00+01:00"}
    rows=extractor_history(folder,checkpoint)
    assert rows[0]["source"]=="Raw export checkpoint"
    assert rows[0]["duration"] is None
    assert job_health(rows[0],"Idle",now=datetime(2026,12,11,6,tzinfo=timezone.utc))[1]=="ok"
    identifier="a"*32
    (folder/(identifier+".json")).write_text(json.dumps({"version":1,"id":identifier,
        "started_at":"2026-12-11T04:00:00+01:00","ended_at":"2026-12-11T04:01:00+01:00","outcome":"error",
        "private":"must not disclose"}))
    rows=extractor_history(folder,checkpoint)
    assert [r["state"] for r in rows]==["Failed","Completed"]
    assert rows[0]["duration"]==60
    assert "private" not in str(rows)
