from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from threading import Thread
import time
import unittest
from unittest.mock import patch

from secondbrain.indexer_telemetry import configured_signals, inherited_settings, report_run


class IndexerTelemetryTests(unittest.TestCase):
    def test_inherits_only_credentials_for_the_matching_collector(self):
        source = {
            "BRAIN_OTEL_ENABLED": "1",
            "BRAIN_DATABASE_URL": "not exported",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "https://example.net/otlp/v1/traces",
            "OTEL_EXPORTER_OTLP_TRACES_HEADERS": "authorization=test-traces",
            "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT": "https://different.net/v1/logs",
        }
        settings = inherited_settings(source)
        self.assertEqual(configured_signals(settings), ["metrics", "logs"])
        self.assertEqual(settings["OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"], "https://example.net/otlp/v1/metrics")
        self.assertEqual(settings["OTEL_EXPORTER_OTLP_METRICS_HEADERS"], "authorization=test-traces")
        self.assertNotIn("OTEL_EXPORTER_OTLP_LOGS_HEADERS", settings)
        self.assertNotIn("BRAIN_DATABASE_URL", settings)

    def test_short_lived_run_exports_metrics_and_a_content_free_log(self):
        try:
            from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
            from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
        except ImportError:
            self.skipTest("Install the telemetry extra for the OTLP integration test")

        received = {}

        class Collector(BaseHTTPRequestHandler):
            def do_POST(self):
                received[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Collector) as server:
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            config = {"BRAIN_OTEL_ENABLED": "1", "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}"}
            try:
                with patch.dict(os.environ, config, clear=True):
                    report_run(time.monotonic(), {"status": "published", "pages": 27, "chunks": 135,
                                                  "wiki_sha": "private-revision", "new_vectors": 7})
            finally:
                server.shutdown()
                server_thread.join()

        metrics = ExportMetricsServiceRequest.FromString(received["/v1/metrics"])
        metric_batch = metrics.resource_metrics[0]
        self.assertEqual(metric_batch.resource.attributes[0].value.string_value, "brain-indexer")
        values = {metric.name: metric.gauge.data_points[0] for metric in metric_batch.scope_metrics[0].metrics}
        self.assertEqual(values["brain.indexer.run.success"].as_int, 1)
        self.assertEqual(values["brain.indexer.publish.new_vectors"].as_int, 7)
        self.assertGreater(values["brain.indexer.run.completed.timestamp"].as_double, 0)
        logs = ExportLogsServiceRequest.FromString(received["/v1/logs"])
        log = logs.resource_logs[0].scope_logs[0].log_records[0]
        self.assertEqual(log.body.string_value, "Indexer run completed")
        self.assertEqual({attribute.key: attribute.value for attribute in log.attributes}["outcome"].string_value,
                         "published")
        self.assertTrue(all(b"private-revision" not in payload for payload in received.values()))
