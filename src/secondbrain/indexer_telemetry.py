"""Content-free OTLP metrics and logs for the short-lived indexer job."""
from __future__ import annotations

import os
import sys
import time
from urllib.parse import urlsplit


SERVICE = "brain-indexer"
PREFIX = "OTEL_EXPORTER_OTLP"
SIGNALS = ("metrics", "logs")
TRANSPORT_SETTINGS = ("HEADERS", "CERTIFICATE", "CLIENT_CERTIFICATE", "CLIENT_KEY")


def inherited_settings(source: dict[str, str]) -> dict[str, str]:
    """Reuse the local worker's OTLP settings without copying unrelated credentials."""
    if source.get("BRAIN_OTEL_ENABLED") != "1":
        return {}
    settings = {"BRAIN_OTEL_ENABLED": "1"}
    for suffix in ("ENDPOINT", *TRANSPORT_SETTINGS):
        field = f"{PREFIX}_{suffix}"
        if source.get(field):
            settings[field] = source[field]
    traces = source.get(f"{PREFIX}_TRACES_ENDPOINT", "")
    shared = source.get(f"{PREFIX}_ENDPOINT", "")
    for signal in SIGNALS:
        prefix = f"{PREFIX}_{signal.upper()}"
        endpoint = source.get(f"{prefix}_ENDPOINT")
        if not endpoint and not shared and traces.endswith("/v1/traces"):
            endpoint = traces.removesuffix("/traces") + "/" + signal
        if endpoint:
            settings[f"{prefix}_ENDPOINT"] = endpoint

        # A trace-specific credential may be shared only on the configured collector.
        target = urlsplit(endpoint or shared)
        trace_target = urlsplit(traces or shared)
        same_collector = target.netloc and (target.scheme, target.netloc) == (trace_target.scheme, trace_target.netloc)
        for suffix in TRANSPORT_SETTINGS:
            field = f"{prefix}_{suffix}"
            value = source.get(field)
            if not value and same_collector and not source.get(f"{PREFIX}_{suffix}"):
                value = source.get(f"{PREFIX}_TRACES_{suffix}")
            if value:
                settings[field] = value
    return settings


def configured_signals(settings: dict[str, str]) -> list[str]:
    if settings.get("BRAIN_OTEL_ENABLED") != "1":
        return []
    return [signal for signal in SIGNALS if
            settings.get(f"{PREFIX}_{signal.upper()}_ENDPOINT") or settings.get(f"{PREFIX}_ENDPOINT")]


def _send_metrics(resource, attributes, finished):
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(timeout=4), export_interval_millis=float("inf"))
    provider = MeterProvider(resource=resource, metric_readers=[reader], shutdown_on_exit=False)
    try:
        meter = provider.get_meter(SERVICE)
        meter.create_gauge("brain.indexer.run.completed.timestamp", unit="s").set(finished)
        meter.create_gauge("brain.indexer.run.duration", unit="s").set(attributes["duration_seconds"])
        meter.create_gauge("brain.indexer.run.success").set(int(attributes["outcome"] in {"current", "published"}))
        for key in ("pages", "chunks", "new_vectors", "rebases"):
            if key in attributes:
                meter.create_gauge(f"brain.indexer.publish.{key}").set(attributes[key])
        provider.force_flush(timeout_millis=5000)
    finally:
        provider.shutdown(timeout_millis=5000)


def _send_log(resource, attributes, finished):
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.logs import SeverityNumber
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import SimpleLogRecordProcessor

    failed = attributes["outcome"] == "error"
    provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
    try:
        provider.add_log_record_processor(SimpleLogRecordProcessor(OTLPLogExporter(timeout=4)))
        provider.get_logger(SERVICE).emit(
            timestamp=int(finished * 1_000_000_000),
            severity_number=SeverityNumber.ERROR if failed else SeverityNumber.INFO,
            severity_text="ERROR" if failed else "INFO",
            body="Indexer run completed",
            attributes=attributes,
        )
    finally:
        provider.shutdown()


def report_run(started: float, result: dict, error: Exception | None = None) -> None:
    signals = configured_signals(os.environ)
    if not signals:
        return
    try:
        from opentelemetry.sdk.resources import Resource

        resource = Resource({"service.name": SERVICE})
    except ImportError:
        print("Indexer telemetry: install the telemetry extra", file=sys.stderr)
        return
    finished = time.time()
    attributes = {"outcome": "error" if error is not None else result["status"],
                  "duration_seconds": time.monotonic() - started}
    for key in ("pages", "chunks", "new_vectors", "rebases"):
        if key in result:
            attributes[key] = result[key]
    if error is not None:
        attributes["error_class"] = type(error).__name__
    for signal in signals:
        try:
            send = _send_metrics if signal == "metrics" else _send_log
            send(resource, attributes, finished)
        except Exception as exc:
            print(f"Indexer telemetry: {signal} export failed ({type(exc).__name__})", file=sys.stderr)
