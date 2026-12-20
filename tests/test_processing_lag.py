import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx

from secondbrain.dreamer_policy import STATE
from secondbrain.gitstore import GitError, GitStore
from secondbrain.processing_lag import measure, publish, extractor_checkpoint, EXTRACTOR_STATE


class ProcessingLagTest(TestCase):
    def test_pinned_blobs_manifest_alias_partial_deletion_and_no_raw_reads(self):
        raw, wiki = Mock(), Mock()
        raw.head.return_value, wiki.head.return_value = "1" * 40, "2" * 40
        folder = "extractors/chatgpt/paired-export/"
        old = "extractors/memini-imports/chatgpt/"
        raw.files.return_value = {folder + "one.md": "a", folder + "two.md": "b",
                                  folder + "manifest.json": "m", "mcp/w/c/capture.json": "c",
                                  "extractors/archives/data.zip": "z"}
        wiki.files.return_value = {STATE: "s"}
        wiki.read.return_value = json.dumps({"version": 1, "last_raw_sha": "1" * 40, "processed": {
            old + "one.md": {"version": "a:m", "offset": -1},
            old + "two.md": {"version": "b:old-manifest", "offset": -1},
            "mcp/w/c/capture.json": {"version": "c:", "offset": 42},
            "extractors/removed.md": {"version": "d:", "offset": 100}}})
        report = measure(raw, wiki)
        self.assertEqual((3, 1, 2, 1, 1, 1), tuple(report[k] for k in (
            "eligible_files", "complete_files", "pending_files", "partial_files",
            "pending_mcp_files", "pending_extractor_files")))
        self.assertEqual(report["raw_sha"], report["checkpoint_raw_sha"])
        raw.read.assert_not_called()
        wiki.read.assert_called_once_with(STATE, "2" * 40)
        self.assertNotIn("extractors/", json.dumps(report))

    def test_extractor_observation_reads_only_pinned_checkpoint_metadata(self):
        raw = Mock()
        paths = {EXTRACTOR_STATE:"c", "extractors/chatgpt/daily/a/conversations.md":"a",
                 "extractors/chatgpt/daily/a/memories.md":"b", "extractors/chatgpt/daily/a/manifest.json":"m"}
        meta = {"version":1,"timezone":"Europe/Rome",
                "last_successful_extraction_at":"2026-12-11T03:00:09+01:00",
                "last_window_end_at":"2026-12-11T00:00:00+01:00",
                "last_export_paths":{k:"extractors/chatgpt/daily/a/"+v for k,v in
                    (("conversations","conversations.md"),("memories","memories.md"),("manifest","manifest.json"))},
                "private":"do not disclose"}
        raw.read.return_value = json.dumps(meta)
        self.assertEqual(extractor_checkpoint(raw,"1"*40,paths), {
            "last_success_at":"2026-12-11T03:00:09+01:00",
            "window_end_at":"2026-12-11T00:00:00+01:00"})
        raw.read.assert_called_once_with(EXTRACTOR_STATE,"1"*40)
        del paths["extractors/chatgpt/daily/a/manifest.json"]
        self.assertIsNone(extractor_checkpoint(raw,"1"*40,paths))

    def test_atomic_sample_preserves_previous_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "backlog.json"
            publish({"version": 1, "pending_files": 9, "measured_at": "t1"}, target)
            self.assertIsNone(json.loads(target.read_text())["previous_measured_at"])
            publish({"version": 1, "pending_files": 6, "measured_at": "t2"}, target)
            last = json.loads(target.read_text())
            self.assertEqual((9, "t1"), (last["previous_pending_files"], last["previous_measured_at"]))
            self.assertEqual(0o600, target.stat().st_mode & 0o777)

    def test_collector_tokens_are_scoped_to_one_repository_and_read_only(self):
        def issue(request):
            self.assertEqual(json.loads(request.content), {
                "repositories": ["raw"], "permissions": {"contents": "read"}})
            return httpx.Response(201, json={"token": "fixture", "expires_at": "2036-01-01T00:00:00Z"})
        with httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(issue)) as client:
            git = GitStore("fixture/raw", "main", "123", "456", "/unused", client=client, read_only=True)
            with patch.object(Path, "read_bytes", return_value=b"fixture"), patch("jwt.encode", return_value="fixture"):
                self.assertEqual("fixture", git._installation_token())
            with self.assertRaises(GitError):
                git.commit("1" * 40, {}, "refuse write")


class IndexProbeTest(TestCase):
    def test_hourly_cache_and_safe_failure(self):
        from secondbrain.processing_lag import index_sample
        from secondbrain.control_ui import index_health
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "jobs.json"
            target = Path(root) / "sample.json"
            reader = config.with_name("semantic-reader.json")
            jobs = {"BRAIN_WIKI_REPO": "test/wiki", "BRAIN_WIKI_BRANCH": "main"}
            self.assertIsNone(index_sample(config, jobs, target))
            reader.write_text(json.dumps(dict(jobs, BRAIN_DREAM_SEMANTIC_DSN="private")))
            reader.chmod(0o600)
            with patch("secondbrain.processing_lag.index_counts", return_value=(7, 7)) as probe:
                sample = index_sample(config, jobs, target)
                self.assertEqual(index_health(sample)[0], "Vectorized")
                target.write_text(json.dumps({"index_health": sample}))
                self.assertEqual(index_sample(config, jobs, target), sample)
                probe.assert_called_once()
                self.assertEqual(index_health(dict(sample, vectors=6))[0], "Incomplete")
                self.assertEqual(index_health(dict(sample, at="2020-01-01T00:00:00+00:00"))[0], "Stale")
                target.unlink()
                probe.side_effect = RuntimeError("private")
                failed = index_sample(config, jobs, target)
                self.assertEqual(set(failed), {"at"})
                self.assertEqual(index_health(failed)[0], "Unavailable")


class RunMonitorTest(TestCase):
    def test_numeric_fields_only(self):
        from secondbrain.run_monitor import event
        receipt = {"id":"a"*32, "outcome":"error", "started_at":"2026-12-10T00:00:00+00:00",
                   "ended_at":"2026-12-10T00:01:00+00:00",
                   "usage":{"input":22, "usd":0.0123, "output":"secret"}, "text":"private"}
        row = event(receipt, "chat")
        self.assertEqual(row["duration"], 60)
        self.assertEqual(row["usd"], 0.0123)
        self.assertNotIn("output", row)
        self.assertNotIn("text", row)
        row = event(dict(receipt, source="portfolio", outcome="published", usage={}), "local")
        self.assertNotIn("usd", row)
        self.assertEqual(row["state"], "ok")

    def test_grafana_dedup_and_indexer(self):
        from secondbrain.run_monitor import query
        row = {"id":"a"*32, "job":"Dreamer", "end":1234, "state":"ok", "usd":0.25}
        line = ["1234000000000",json.dumps(row)]
        streams = [{"stream":{"service_name":"brain-runs"}, "values":[line,line]},
                   {"stream":{"service_name":"brain-indexer","duration_seconds":"3","outcome":"current"},
                    "values":[["1234000000000","Indexer run completed"]]}]
        with patch("secondbrain.run_monitor.reader",return_value=("https://example.test",("u","t"))), patch("httpx.Client") as client:
            response = client.return_value.__enter__.return_value.get.return_value
            response.json.return_value = {"data":{"result":streams}}
            rows, limited = query(1250)
            self.assertEqual(len(rows),2)
            self.assertFalse(limited)
            self.assertEqual(rows["a"*32]["usd"],0.25)

    def test_sol_standard_estimates(self):
        from secondbrain.control_ui import sol_standard_usd
        usage = {"gen_ai.usage.cache_read.input_tokens":100, "gen_ai.usage.cache_creation.input_tokens":10}
        self.assertAlmostEqual(sol_standard_usd("gpt-6.2-sol",210,10,usage),0.000335)
        self.assertAlmostEqual(sol_standard_usd("gpt-6.2-sol",300110,10,usage),1.20022)
        self.assertIsNone(sol_standard_usd("gpt-6.2-sol",10,10,usage))
        self.assertIsNone(sol_standard_usd("unknown",210,10,usage))
        self.assertIsNone(sol_standard_usd("gpt-6.2-sol",210,10,{}))

    def test_monitoring_history_compacts_once_and_groups_by_rome_day(self):
        from secondbrain.run_monitor import retain, DAY
        from datetime import datetime
        ts = datetime.fromisoformat("2026-12-31T23:15:00+00:00").timestamp()
        row = dict(id="e"*32, job="Dreamer", state="error", usd=4, end=ts, origin="Grafana")
        first = retain({}, [row], ts)
        merged = retain(first, [dict(row, origin="Local")], ts+10*DAY)
        self.assertEqual(merged["runs"], [row])
        self.assertEqual(retain(merged, [], ts+65*DAY)["daily"][0]["date"], "2026-12-31")
        old = retain(merged, [], ts+65*DAY, "Europe/Rome")
        self.assertEqual(old["runs"], [])
        self.assertEqual(old["daily"][0]["date"], "2027-01-01")
        self.assertEqual(old["daily"][0]["failedUsd"], 4)
        self.assertEqual(retain(old, [], ts+66*DAY), old)
        self.assertEqual(retain(old, [], ts+405*DAY)["daily"], [])


class RawDashboardTest(TestCase):
    def test_daily_versions_and_unknown_size(self):
        from secondbrain.raw_monitor import daily
        before = {"a": ["Mail", 2, "v1", 1], "b": ["Mail", 1, "v2", -1]}
        after = {"a": ["Mail", 2, "v1", -1], "b": ["Mail", 3, "v3", -1],
                 "c": ["Mail", None, "v4", 0], "d": ["ChatGPT", 40, "v5", 0]}
        day = daily("2026-12-12", before, after)
        self.assertEqual(day["scans"], 2)
        self.assertEqual(day["pending"], 2)
        self.assertEqual(day["sources"], {"Mail": [1, None], "ChatGPT": [1, 40]})
        self.assertIsNone(daily("2026-12-12", None, after))

    def test_cache_redaction_and_queue_age(self):
        from secondbrain.raw_monitor import collect
        from secondbrain.processing_lag import atomic_json
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "backlog.json"
            raw, wiki = Mock(), Mock()
            raw.repo, wiki.repo = "owner/raw", "owner/wiki"
            raw.branch = wiki.branch = "main"
            raw.files.return_value = {"mcp/secret/private/capture.json":"v1"}
            raw.sizes.return_value = {"mcp/secret/private/capture.json":22}
            wiki.files.return_value = {}
            raw.revision_at.return_value = wiki.revision_at.return_value = "sha"
            report = {"pending_files":1, "raw_sha":"a", "wiki_sha":"b",
                      "measured_at":"2026-03-30T06:00:00+00:00"}
            data = collect(raw, wiki, report, target, atomic_json, "Europe/Rome")
            self.assertEqual(data["sources"][0]["aged"], 1)
            self.assertEqual(data["days"][0]["date"], "2026-03-23")
            self.assertEqual(data["days"][-1]["date"], "2026-03-29")
            self.assertEqual(raw.revision_at.call_args_list[0].args[1], "2026-03-29T21:59:59Z")
            self.assertEqual(raw.revision_at.call_args_list[1].args[1], "2026-03-28T22:59:59Z")
            self.assertNotIn("secret", json.dumps(data))
            cache = target.with_name("raw-history.json")
            self.assertNotIn("secret", cache.read_text())
            self.assertEqual(0o600, cache.stat().st_mode & 0o777)
            raw.files.return_value = {"mcp/secret/private/capture.json":"v2"}
            again = collect(raw, wiki, report, target, atomic_json, "Europe/Rome")
            self.assertEqual(again["sources"][0]["age"], 0)
            self.assertEqual(raw.revision_at.call_count, 8)
            raw.read.assert_not_called()
            cache.unlink()
            raw.revision_at.side_effect = ["sha"] * 7 + [None]
            boot = collect(raw, wiki, report, target, atomic_json, "Europe/Rome")
            self.assertTrue(boot["days"][0]["initial"])
            self.assertEqual(boot["days"][0]["sources"], {"MCP capture": [1, 22]})
            cache.unlink()
            raw.revision_at.side_effect = ["sha"] * 7 + [GitError("unavailable")]
            gap = collect(raw, wiki, report, target, atomic_json, "Europe/Rome")
            self.assertIsNone(gap["days"][0])
