import fcntl
import json
import subprocess
from datetime import datetime, timezone

from http.client import HTTPConnection
from threading import Thread

import pytest

from secondbrain.atlas_clusters import TOPIC_VERSION, current_affinity, current_topics, link_communities, semantic_topics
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
    assert "mcp/a/b/capture.json" not in str(result)
    assert set(result["edges"]) == {(first, target, "links"), (first, target, "depends_on")}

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


def test_mutual_neighbors_are_bounded_private_and_policy_checked(tmp_path):
    rows = [(f"wiki/{i}.md", str(i), str(i), str(i), json.dumps(vector))
            for i, vector in enumerate([[1, 0, 0]] * 5 + [[0, 1, 0], [0, 0, 1]])]
    data = semantic_topics(rows)
    assert data == semantic_topics(reversed(rows))
    # Only the first four tied pages pick one another. Neither outlier
    # qualifies, even though its nearest available match is in the corpus.
    assert len(data["neighbors"]) == 6
    assert all(a < b < "wiki/4.md" and w == 1 for a, b, w in data["neighbors"])
    snapshot = {"version": TOPIC_VERSION, "revision": SHA, "policy": "p", "profile": "test", **data}
    target = tmp_path / "atlas.json"
    graph = {"revision": SHA, "policy": "p", "nodes": [{"kind": "page", "path": row[0]} for row in rows]}
    target.write_text(json.dumps(snapshot))
    public = current_affinity(target, graph)
    private = current_affinity(target, graph, for_layout=True)
    assert "neighbors" not in public and private["neighbors"] == data["neighbors"]
    assert public["layout_id"] == private["layout_id"]
    assert current_affinity(target, dict(graph, policy="changed"), for_layout=True) is None
    for pair in [["wiki/0.md", "wiki/forgotten.md", 1], ["wiki/0.md", "wiki/1.md", 0.1],
                 ["wiki/0.md", "wiki/1.md", True], ["wiki/0.md", "wiki/0.md", 1]]:
        target.write_text(json.dumps(dict(snapshot, neighbors=[pair])))
        assert current_affinity(target, graph, for_layout=True) is None
    del snapshot["neighbors"]
    target.write_text(json.dumps(snapshot))
    assert current_affinity(target, graph, for_layout=True)["neighbors"] == []


def test_similar_pair_survives_without_a_three_page_cluster():
    rows = [(f"wiki/{i}.md", str(i), str(i), str(i), json.dumps(v))
            for i, v in enumerate([[1, 0, 0], [1, .05, 0], [0, 1, 0], [0, 0, 1]])]
    data = semantic_topics(rows)
    assert len(data["neighbors"]) == 1
    assert data["neighbors"][0][:2] == ["wiki/0.md", "wiki/1.md"]
    assert .99 < data["neighbors"][0][2] < 1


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


@pytest.mark.parametrize("costs,cloud", [(False, False), (True, False), (False, True), (True, True)])
def test_monitoring_follows_settings_across_snapshot_failures(tmp_path, monkeypatch, costs, cloud):
    from secondbrain.control_ui import Reader

    settings = {"BRAIN_UI_BACKLOG_FILE": str(tmp_path / "backlog.json"),
                "BRAIN_STATE_DIR": str(tmp_path), "BRAIN_OTEL_ENABLED": "1",
                "BRAIN_UI_GRAFANA_URL": "https://grafana.example.test/d/overview",
                "BRAIN_UI_RUN_MONITOR_ENABLED": str(int(costs)),
                "BRAIN_UI_SUPABASE_USAGE_ENABLED": str(int(cloud))}
    reader = Reader(settings)
    monkeypatch.setattr(reader, "probe", lambda name: None)
    expected = {"costs": costs, "cloud": cloud}
    monitor = tmp_path / "monitoring.json"
    usage = tmp_path / "supabase-usage.json"
    for content in [None, "{", "{}", json.dumps({"at": 1, "read": "Timeout", "runs": []})]:
        if content is not None:
            monitor.write_text(content)
            usage.write_text("{")
        runs, status = reader.runs(), reader.status()
        assert runs["monitoring"] == status["monitoring"] == expected
        assert ("monitor" in runs) == (costs and content is not None and "Timeout" in content)
        assert any(s["key"].startswith("quota-") for s in status["signals"]) == (cloud and content is not None)
        assert runs["grafanaUrl"] == status["grafanaUrl"] == settings["BRAIN_UI_GRAFANA_URL"]
    monitor.unlink()
    assert Reader(settings).runs()["monitoring"] == expected


def test_standard_run_monitor_configuration_is_scoped_to_its_instance(tmp_path, monkeypatch):
    from secondbrain import control_ui

    monkeypatch.setattr(control_ui, "DEFAULT_STATE", tmp_path)
    monkeypatch.setattr(control_ui, "DEFAULT_CONFIG", tmp_path / "control-ui.json")
    config = tmp_path / "grafana-read.env"
    config.touch()
    settings = {"BRAIN_UI_BACKLOG_FILE": str(tmp_path / "control-ui" / "backlog.json")}
    reader = control_ui.Reader(settings)
    assert reader.monitoring["costs"]
    assert not control_ui.Reader({"BRAIN_UI_BACKLOG_FILE": str(tmp_path / "other.json")}).monitoring["costs"]
    assert not control_ui.Reader({**settings, "BRAIN_UI_RUN_MONITOR_ENABLED": "0"}).monitoring["costs"]
    config.unlink()
    assert reader.runs()["monitoring"]["costs"]


def test_monitoring_defaults_do_not_infer_history_from_export_or_dashboard(tmp_path):
    from secondbrain.control_ui import Reader

    settings = {"BRAIN_UI_BACKLOG_FILE": str(tmp_path / "backlog.json"), "BRAIN_OTEL_ENABLED": "1",
                "BRAIN_UI_GRAFANA_URL": "https://grafana.example.test/d/overview?private=yes"}
    (tmp_path / "monitoring.json").write_text('{"at": 1, "runs": []}')
    result = Reader(settings).runs()
    assert result["monitoring"] == {"costs": False, "cloud": False}
    assert result["grafanaUrl"] is None and "monitor" not in result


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
    from secondbrain.control_ui import extractor_history, job_health, latest_extractor_run
    folder=tmp_path/"receipts"
    folder.mkdir()
    checkpoint={"last_success_at":"2026-12-11T03:00:09+01:00","window_end_at":"2026-12-11T00:00:00+01:00"}
    rows=extractor_history(folder,checkpoint)
    assert latest_extractor_run([]) is None
    assert latest_extractor_run(rows)["source"]=="Raw export checkpoint"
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
    # A manual publication advances data freshness without repairing the scheduled job.
    checkpoint["last_success_at"]="2026-12-11T05:00:00+01:00"
    rows=extractor_history(folder,checkpoint)
    assert rows[0]["source"]=="Raw export checkpoint"
    assert latest_extractor_run(rows)["state"]=="Failed"
    recovered="b"*32
    (folder/(recovered+".json")).write_text(json.dumps({"version":1,"id":recovered,
        "started_at":"2026-12-11T05:30:00+01:00","ended_at":"2026-12-11T05:31:00+01:00","outcome":"ok"}))
    assert latest_extractor_run(extractor_history(folder,checkpoint))["state"]=="Completed"


@pytest.mark.parametrize(("code", "outcome", "label"), [
    ("credits_required", "error", "credits exhausted"),
    ("rate_limit", "error", "usage limit reached"),
    ("authentication_failed", "error", "authentication failed"),
    ("billing_error", "error", "billing issue"),
    ("credits_required", "ok", None),
    ("PRIVATE", "error", None),
    ({"private": True}, "error", None),
])
def test_extractor_failure_labels_are_bounded(tmp_path, code, outcome, label):
    from secondbrain.control_ui import extractor_receipts
    identifier = "c"*32
    (tmp_path/(identifier+".json")).write_text(json.dumps({
        "version":1, "id":identifier, "started_at":"2026-03-16T04:00:00Z",
        "ended_at":"2026-03-16T04:01:00Z", "outcome":outcome,
        "failure_code":code, "result":"PRIVATE", "usage":{"input":0, "output":0},
    }))
    row, = extractor_receipts(tmp_path)
    assert "PRIVATE" not in str(row)
    if label:
        assert label in row["failure"]
    else:
        assert "failure" not in row


def test_review_signals_use_visible_pages_and_do_not_disclose_missing_targets():
    files = {
        "wiki/a.md": b"---\nid: a\ntype: decision\n---\n# First\n[link](missing.md)",
        "wiki/b.md": b"---\nid: b\ntype: project\n---\n# first",
        "wiki/c.md": b"---\nid: c\ntype: concept\n---\n# Other",
        "wiki/d.md": b"---\nid: d\ntype: decision\n---\n# Other",
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","page_ids":["d"]}]}',
    }
    result = build_graph(WIKI, RAW, SHA, files, files.__getitem__)
    by_id = {node["pid"]: node.get("review", []) for node in result["nodes"]}
    assert by_id == {"a": ["check_citation", "same_title", "unresolved_link"], "b": ["same_title"], "c": []}
    assert "missing.md" not in json.dumps(result)


def test_capacity_deduplicates_hours_and_distinguishes_projections(tmp_path):
    from secondbrain.control_usage import collect, report, FILENAME, HOUR, MONTH
    now = HOUR * 500000 + 900
    hour = now - 900 - HOUR
    folder = tmp_path / "ui"
    folder.mkdir()
    target = folder / FILENAME
    (tmp_path / "indexer.log").write_text(
        json.dumps({"read_at": hour, "read_bytes": 1000, "private": "never return"}) + "\ninvalid\n")

    def get(path, body=None):
        if body:
            assert path == "/database/query/read-only"
            return [{"database_bytes": "350000000", "model_bytes": 101359616}]
        assert "logs?" in path and "iso_timestamp_start" in path and "iso_timestamp_end" in path
        return {"result": [{"hour_start": hour, "invocations": 625, "e5": "2",
                            "http_bytes": 10, "unknown_size": 3, "private": "never return"}]}
    data, errors = collect(folder, now, get)
    assert not errors
    data["hours"][str(hour - MONTH * HOUR)] = [5] * 5
    target.write_text(json.dumps(data))
    data, errors = collect(folder, now, get)
    assert not errors and len(data["hours"]) == 1
    assert "private" not in repr(data)
    target.write_text(json.dumps(data))
    metrics, signals = report(target, now)
    assert metrics["hours"] == 1 and metrics["e5"] == 2
    assert metrics["metrics"][1]["value"] == 450000
    assert metrics["metrics"][2]["value"] == 1010 * MONTH
    assert [s["tone"] for s in signals] == ["warn", "fail", "ok"]
    assert all(m["stale"] for m in report(target, now + 13 * HOUR)[0]["metrics"])
    assert report(target, now + 13 * HOUR)[1][2]["tone"] == "warn"


def test_capacity_history_is_bound_to_one_project(tmp_path):
    import pytest
    from secondbrain.control_usage import collect, FILENAME

    def missing(*args):
        raise RuntimeError("no measurements")

    data, _ = collect(tmp_path, 2000000, missing, project="a" * 20)
    assert "a" * 20 not in repr(data)
    target = tmp_path / FILENAME
    target.write_text(json.dumps(data))
    assert collect(tmp_path, 2000001, missing, project="a" * 20)[0] == data
    with pytest.raises(ValueError, match="separate control directory"):
        collect(tmp_path, 2000002, missing, project="b" * 20)
    assert json.loads(target.read_text()) == data


def test_capacity_ignores_corruption_and_degrades_independently(tmp_path):
    from secondbrain.control_usage import collect, report, FILENAME
    target = tmp_path / FILENAME
    target.write_text("invalid")
    assert report(target)[1][0]["state"] == "Incomplete"

    def get(path, body=None):
        if body:
            return [{"database_bytes": 450000000, "model_bytes": 100}]
        raise RuntimeError("redacted")
    data, errors = collect(tmp_path, 2000000, get)
    assert "redacted" not in str(errors)
    target.write_text(json.dumps(data))
    info, signals = report(target, 2000000)
    assert len(info["metrics"]) == 1
    assert [s["tone"] for s in signals] == ["fail", "warn"]
    target.write_text(json.dumps(dict(data, database=-1)))
    assert report(target, 2000000)[0]["metrics"] == []


def test_cloud_attributes_only_metered_hours_and_upgrades_previous_sample(tmp_path):
    from secondbrain.control_usage import collect, report, FILENAME, HOUR
    end = HOUR * 500000
    source = tmp_path / FILENAME
    old = end - 24 * HOUR
    hour = end - HOUR
    source.write_text(json.dumps({"version": 1, "db_at": old + 4, "database": 160000000,
                                  "hours": {str(old): [24, 21, 100, 4, 0]}}))
    row = dict(hour_start=hour, invocations=50, e5=8, mcp=42, mcp_errors=1, embeds=5,
               embed_timed=4, embed_ms=1960, http_bytes=900, mcp_bytes=510, e5_bytes=52,
               unknown_size=10, path="do not store")

    def get(path, body=None):
        if body:
            return [dict(database_bytes=177000000, model_bytes=101000000, search_bytes=49000000)]
        return {"result": [row]}

    for offset in (900, 920):
        snapshot, errors = collect(tmp_path, end + offset, get)
        assert not errors and "do not store" not in repr(snapshot)
        assert all(len(v) == 5 for v in snapshot["hours"].values())
        source.write_text(json.dumps(snapshot))
    usage, _ = report(source, end + 1000)
    assert usage["invocations"] == 74 and usage["e5"] == 29 and usage["hours"] == 2
    assert usage["edge"] == dict(hours=1, e5=8, mcp=42, mcp_errors=1, embeds=5, embed_timed=4,
                                  embed_ms=1960, mcp_bytes=510, e5_bytes=52)
    assert usage["series"] == [[old, 24, 100], [hour, 50, 900]]
    assert usage["storage"] == [(old, 160000000), (end, 177000000)]
    assert usage["searchBytes"] == 49000000 and usage["trend"] is None
    row["embed_timed"] = 6
    next_sample, errors = collect(tmp_path, end + 1100, get)
    assert errors == [("analytics", "ValueError", None)]
    assert next_sample["components"] == snapshot["components"]


def test_cloud_growth_requires_fresh_observations_and_resists_an_outlier():
    from secondbrain.control_usage import summarize, HOUR
    day = 24 * HOUR
    start = day * 20000
    now = start + 7 * day
    sizes = {str(start + i * day): 400000000 + i * 1000000 for i in range(7)}
    sizes[str(start + 3 * day)] = 480000000
    data = dict(db_at=now, database=407000000, storage=sizes)
    assert summarize(data, now)["trend"] == {"bytesDay": 1000000, "daysLeft": 93}
    assert summarize(data, now + 13 * HOUR)["trend"] is None
    data["storage"] = dict.fromkeys(sizes, 407000000)
    assert summarize(data, now)["trend"] == {"bytesDay": 0, "daysLeft": None}
    del data["storage"][str(start)]
    assert summarize(data, now)["trend"] is None


def test_retrieval_reports_are_sanitized_and_reconciled(tmp_path):
    from secondbrain.control_ui import retrieval_reports

    path = tmp_path / "retrieval-quality.json"
    assert retrieval_reports(path) == []
    sample = dict(sha="c"*40, suite="e"*12, at=1, pages=50, dated=1, facts=2, missing=0,
                  improved=3, regressed=1, temporal=[8, 8], negative=[4, 4], query="private",
                  groups={m: {lang: dict(first=n, five=n, n=n, mrr=1, excerpt="private")
                              for lang, n in (("all", 4), ("it", 1), ("en", 1), ("es", 1), ("pt", 1))}
                          for m in ("lexical", "baseline", "hybrid")})
    path.write_text(json.dumps([sample]))
    clean = retrieval_reports(path)
    assert clean[0]["facts"] == 2 and "private" not in json.dumps(clean)
    sample["passages"] = dict(n=6, marked=5, simple=2, missing=1, suite="b"*12, query="private",
                              short=dict(page=[4,5], markers=[3,4], cited=[2,3], strict=[1,2], text="private"),
                              page=[3, 5], markers=[2, 4], cited=[1, 3], strict=[0, 1])
    path.write_text(json.dumps([sample]))
    clean = retrieval_reports(path)
    assert clean[0]["passages"]["strict"] == [0, 1] and "private" not in json.dumps(clean)
    sample["passages"]["strict"] = [2, 2]
    path.write_text(json.dumps([sample]))
    assert retrieval_reports(path) == []
    del sample["passages"]
    sample.update(ranker="f"*12, elapsed=125)
    path.write_text(json.dumps([sample]))
    assert retrieval_reports(path)[0]["elapsed"] == 125
    sample["groups"]["hybrid"]["all"]["five"] = 5
    path.write_text(json.dumps([sample]))
    assert retrieval_reports(path) == []
    path.write_text("invalid")
    assert retrieval_reports(path) == []


def atlas_reader(sources, ledger=None, body="# A\n\nExample.[^a]"):
    from secondbrain.dreamer_policy import render
    docs = {"wiki/a.md": render({"id": "a", "sources": sources}, body),
            "wiki/b.md": render({"id": "b"}, "# B")}
    if ledger:
        docs[".brain/forget.json"] = json.dumps({"version": 1, "entries": [{"id": "f", **ledger}]}).encode()

    class Store:
        repo = WIKI
        sha = SHA

        def head(self): return self.sha
        def files(self, _): return {path: str(i + 2) * 40 for i, path in enumerate(docs)}
        def last_changes(self, *_): return {}
        def read_blobs(self, ids):
            return {blob: docs[path] for path, blob in self.files(SHA).items() if blob in ids}
        def read(self, path, revision):
            assert path == "wiki/a.md" and revision == SHA
            return docs[path]

    store = Store()
    return WikiReader(store, RAW, store.head)


PIN = f"https://github.com/{RAW}/blob/{'2' * 40}/mcp/a/b/capture.json#L2-L4"
EXTERNAL = [{"id": "a", "resource": PIN},
            {"id": "project-doc", "resource": PIN.replace(RAW, "sample/project")}]


def test_atlas_external_citations_do_not_change_any_graph_field():
    wiki = [{"id": "b", "resource": f"https://github.com/{WIKI}/blob/{SHA}/wiki/b.md"}]
    plain = atlas_reader(wiki).graph()
    assert [kind for _, _, kind in plain["edges"]] == ["cites"]
    assert plain == atlas_reader(wiki + EXTERNAL).graph()


def test_atlas_inspector_pins_only_valid_external_revisions():
    invalid = [PIN.replace("2" * 40, "main"), PIN.replace("github.com", "example.org"),
               PIN.replace(RAW, "elsewhere/unknown"), PIN.replace("capture.json", "%2E%2E/file"),
               PIN + "-oops", PIN.replace("json#", "json?download#")]
    reader = atlas_reader(EXTERNAL + EXTERNAL + [{"id": "bad", "resource": p} for p in invalid])
    page = next(n for n in reader.graph()["nodes"] if n["pid"] == "a")
    assert "sources" not in reader.page_preview(SHA, page["id"])
    body = reader.page_preview(SHA, page["id"], full=True)
    assert [s["url"] for s in body["sources"]] == [s["resource"] for s in EXTERNAL]
    assert [s["id"] for s in body["sources"]] == ["a", "project-doc"]
    with pytest.raises(ValueError):
        reader.page_preview("3" * 40, page["id"], full=True)
    reader.checkout.sha = "3" * 40
    with pytest.raises(ValueError):
        reader.page_preview(SHA, page["id"], full=True)


@pytest.mark.parametrize("target", ["a", "mcp/a/b/capture.json", PIN])
def test_atlas_inspector_rejects_withdrawn_evidence(target):
    page = next(n for n in atlas_reader(EXTERNAL).graph()["nodes"] if n["pid"] == "a")
    reader = atlas_reader(EXTERNAL, {"evidence_ids": [target]})
    with pytest.raises(ValueError, match="unavailable"):
        reader.page_preview(SHA, page["id"], full=True)


def test_private_layout_cache_uses_only_complete_visible_pages_and_never_leaves_server(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from secondbrain import control_ui
    from secondbrain.atlas_clusters import TOPIC_FILE, _write_private
    documents = {
        "wiki/visible.md": b"# Radio\n\nSignal log.\n\n## Details\n\nChannel one.",
        "wiki/index.md": b"# Index\n\nNavigation.",
        "wiki/hidden.md": b"---\nid: hidden\n---\n# Hidden\n\nSecret.",
        ".brain/forget.json": b'{"version":1,"entries":[{"id":"f","page_ids":["hidden"]}]}'
    }
    hashes = {}
    raw = build_graph(WIKI, RAW, SHA, documents, documents.__getitem__, layout_hashes=hashes)
    assert set(hashes) == {"wiki/visible.md"}
    raw.update(communities={"groups":[]}, _layout_hashes=hashes)
    reader = control_ui.Reader({})
    reader._wiki = SimpleNamespace(graph=lambda:raw)
    monkeypatch.setattr(control_ui, "DEFAULT_STATE", tmp_path)
    target = tmp_path / TOPIC_FILE
    profile = "fixture"
    snapshot = {"version":TOPIC_VERSION, "revision":SHA, "policy":raw["policy"],
                "profile":profile, "eligible":1, "groups":[], "distance_cut":None, "neighbors":[]}
    _write_private(target, snapshot)
    identity = reader.graph()["topics"]["layout_id"]
    vector_path = target.with_suffix(".vectors.json")
    keys = sorted(hashes["wiki/visible.md"])
    assert len(keys) >= 2
    payload = {"policy":raw["policy"], "profile":profile,
               "vectors":{k:json.dumps([1]+[0]*383) for k in keys}}
    _write_private(vector_path, payload)
    public = reader.graph()
    assert public["topics"]["layout_id"] != identity
    assert "_load_vectors" not in public and all(k not in json.dumps(public) for k in keys)
    private = reader.graph(for_layout=True)
    assert set(private["_load_vectors"]()) == {"wiki/visible.md"}
    vector_path.chmod(0o644)
    assert not reader.graph(for_layout=True)["_load_vectors"]()
    for change in ({"policy":"wrong"}, {"profile":"other"}, {"vectors":{keys[0]:payload["vectors"][keys[0]]}}):
        _write_private(vector_path, dict(payload, **change))
        assert not reader.graph(for_layout=True)["_load_vectors"]()
    _write_private(target, dict(snapshot, revision="stale"))
    assert "_load_vectors" not in reader.graph(for_layout=True)
