"""Exercise the actual Dreamer and the OpenTelemetry HTTP wire format using synthetic data."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from secondbrain import telemetry
from secondbrain.dreamer import run_once, run_pending
from secondbrain.dreamer_policy import render
from secondbrain.gitstore import Conflict
from test_dreamer import MemoryGit, capture, derivation, write


class RunTelemetryTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.env = patch.dict(os.environ, {"BRAIN_STATE_DIR": self.home.name}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.raw = MemoryGit(dict([capture("test", "one", "PRIVATE SOURCE SENTINEL")]), "raw")
        self.wiki = MemoryGit()
        self.directory = Path(self.home.name) / "receipts"

    def test_default_is_off(self):
        with patch.object(telemetry, "_provider", side_effect=AssertionError):
            result = run_once(self.raw, self.wiki, model=derivation)
        self.assertNotIn("run_id", result)
        self.assertFalse(self.directory.exists())

    def test_two_attempts_one_redacted_receipt(self):
        def retry(_):
            with telemetry.span("dreamer.provider", provider="codex") as call:
                telemetry.provider_usage(call, input_tokens=100, output_tokens=8, estimated_usd=float("nan"))
                raise Conflict("PRIVATE PROVIDER ERROR")

        os.environ["BRAIN_DREAM_RUN_RECEIPTS"] = "1"
        with telemetry.run(dry_run=False):
            with self.assertRaises(Conflict):
                run_once(self.raw, self.wiki, model=retry)
            summary = run_once(self.raw, self.wiki, model=derivation)
        file, = self.directory.glob("*.json")
        self.assertEqual(file.stem, summary["run_id"])
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        content = file.read_text()
        self.assertNotIn("PRIVATE", content)
        self.assertNotIn("wiki/", content)
        rec = json.loads(content)
        self.assertNotIn("trace_id", rec)
        self.assertEqual((rec["outcome"], rec["attempts"], rec["last_completed_phase"]), ("ok", 2, "dreamer.publish"))
        self.assertEqual([(s["attempt"], s["outcome"]) for s in rec["spans"] if s["phase"] == "dreamer.attempt"],
                         [(1, "error"), (2, "ok")])
        self.assertTrue(all(0 <= s["offset_ms"] <= rec["duration_ms"] and
                            0 <= s["duration_ms"] <= rec["duration_ms"] for s in rec["spans"]))
        provider, = [s for s in rec["spans"] if s["phase"] == "dreamer.provider"]
        self.assertEqual(provider["attributes"]["gen_ai.usage.input_tokens"], 100)
        self.assertEqual(provider["attributes"]["brain.error.category"], "revision_conflict")
        self.assertNotIn("brain.cost.estimated_usd", provider["attributes"])

    def test_unresolved_dependency_retry_records_only_the_validation_rule(self):
        os.environ["BRAIN_DREAM_RUN_RECEIPTS"] = "1"
        calls = []
        bad_dependency = "private-unknown-dependency"
        history = {"id": "wiki-historical", "wiki_page_id": bad_dependency,
                   "path": "wiki/concepts/retired.md", "resource": "https://example.test/old-note"}
        self.wiki = MemoryGit({
            "wiki/concepts/notes.md": render({"id": "notes", "sources": [history]}, "# Notes")
        })

        def propose(payload):
            self.assertEqual(len(self.wiki.snapshots), 1)
            result = derivation(payload)
            if not calls:
                result = {"actions": [write(history["id"])]}
            else:
                feedback, = payload["validation_feedback"]
                self.assertEqual(feedback["rule"], "unresolved_wiki_dependency")
                self.assertEqual(feedback["dependency_ids"], [bad_dependency])
                self.assertEqual(feedback["path"], "wiki/concepts/backup.md")
            calls.append(payload["episodes"][0]["source"]["id"])
            return result

        result = run_pending(self.raw, self.wiki, model=propose)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(result["episodes_examined"], 1)
        self.assertEqual(result["wiki_sha"], self.wiki.head())
        self.assertEqual(len(self.wiki.snapshots), 2)
        file, = self.directory.glob("*.json")
        content = file.read_text()
        self.assertNotIn(bad_dependency, content)
        self.assertNotIn("wiki/concepts/backup.md", content)
        receipt = json.loads(content)
        self.assertEqual(receipt["outcome"], "ok")
        failure, = [s for s in receipt["spans"] if s["phase"] == "dreamer.validate"
                    and s["outcome"] == "error"]
        self.assertEqual(failure["attributes"]["brain.validation.rule"], "unresolved_wiki_dependency")

    def test_exporter_and_receipt_failures_do_not_prevent_publication(self):
        os.environ["BRAIN_OTEL_ENABLED"] = "1"
        with patch.object(telemetry, "_write_receipt", side_effect=OSError("PRIVATE ERROR")):
            summary = run_once(self.raw, self.wiki, model=derivation)
        self.assertEqual(summary["wiki_sha"], self.wiki.head())
        self.assertNotIn("trace_id", summary)

    def test_rejected_otlp_request_does_not_change_publication(self):
        try:
            import opentelemetry.exporter.otlp.proto.http.trace_exporter
        except ModuleNotFoundError:
            self.skipTest("Install the optional OTLP/HTTP tracing dependencies")
        received = []
        class Reject(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                received.append(self.path)
                self.send_response(400)
                self.end_headers()
            def log_message(self, fmt, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Reject) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            os.environ["BRAIN_OTEL_ENABLED"] = "1"
            os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = f"http://127.0.0.1:{server.server_port}"
            try:
                result = run_once(self.raw, self.wiki, model=derivation)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(received, ["/v1/traces"])
        self.assertEqual(result["wiki_sha"], self.wiki.head())
        self.assertEqual(json.loads(next(self.directory.glob("*.json")).read_text())["outcome"], "ok")

    def test_local_otlp_collector(self):
        try:
            from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
            import opentelemetry.exporter.otlp.proto.http.trace_exporter
        except ModuleNotFoundError:
            self.skipTest("Install the optional OTLP/HTTP tracing dependencies")
        requests = []
        class Sink(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-protobuf")
                self.end_headers()
            def log_message(self, fmt, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Sink) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            os.environ["BRAIN_OTEL_ENABLED"] = "1"
            os.environ["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"] = f"http://127.0.0.1:{server.server_port}/v1/traces"
            try:
                def failing(_):
                    with telemetry.span("dreamer.provider", provider="claude") as call:
                        telemetry.provider_usage(call, cached_input_tokens=29, estimated_usd=0.123)
                        raise TimeoutError("PRIVATE TIMEOUT")
                with self.assertRaises(TimeoutError):
                    run_once(self.raw, self.wiki, model=failing)
            finally:
                server.shutdown()
                thread.join()
        spans = []
        for path, body in requests:
            self.assertEqual(path, "/v1/traces")
            self.assertNotIn(b"PRIVATE", body)
            req = ExportTraceServiceRequest.FromString(body)
            for batch in req.resource_spans:
                attrs = {p.key: p.value.string_value for p in batch.resource.attributes}
                self.assertEqual(attrs["service.name"], "brain-dreamer")
                for group in batch.scope_spans:
                    spans.extend(group.spans)
        root, = [s for s in spans if s.name == "dreamer.run"]
        attempt, = [s for s in spans if s.name == "dreamer.attempt"]
        infer, = [s for s in spans if s.name == "dreamer.model"]
        call, = [s for s in spans if s.name == "dreamer.provider"]
        self.assertEqual([attempt.parent_span_id, infer.parent_span_id, call.parent_span_id],
                         [root.span_id, attempt.span_id, infer.span_id])
        self.assertEqual({s.trace_id for s in spans}, {root.trace_id})
        self.assertTrue(all(s.end_time_unix_nano >= s.start_time_unix_nano for s in spans))
        self.assertFalse(any(s.events for s in spans))
        self.assertEqual(call.status.code, 2)
        attrs = {p.key: p.value for p in call.attributes}
        self.assertEqual(attrs["brain.error.category"].string_value, "timeout")
        self.assertEqual(attrs["gen_ai.usage.cache_read.input_tokens"].int_value, 29)
        self.assertAlmostEqual(attrs["brain.cost.estimated_usd"].double_value, .123)
        file, = self.directory.glob("*.json")
        self.assertEqual(json.loads(file.read_text())["trace_id"], root.trace_id.hex())
