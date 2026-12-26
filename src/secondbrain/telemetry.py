"""Optional Dreamer run receipts and content-free OpenTelemetry traces."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from .dreamer_publish import ProposalRejected
from .dreamer_sources import load_sources
from .dreamer_subscriptions import SubscriptionQuotaExhausted
from .gitstore import Conflict

_RUN = ContextVar("brain_dream_run", default=None)
_PHASES = frozenset({
    "dreamer.run", "dreamer.attempt", "dreamer.snapshot", "dreamer.evidence",
    "dreamer.model", "dreamer.provider", "dreamer.validate", "dreamer.publish",
})


def document_sources():
    scope = _RUN.get()
    return scope.get("sources") if scope else None


def provider_tokens():
    """Only trust completed CLI usage counters from the current call."""
    scope = _RUN.get()
    if scope:
        for record in reversed(scope["receipt"]["spans"]):
            if record["phase"] == "dreamer.provider":
                attrs = record["attributes"]
                values = [attrs.get("gen_ai.usage." + k) for k in ("input_tokens", "output_tokens")]
                return sum(values) if all(type(v) is int for v in values) else None
    return None


def active():
    return _RUN.get() is not None


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _warn(message):
    print("Dreamer telemetry: " + message, file=sys.stderr)


def _provider(service="brain-dreamer"):
    """Use a private SDK provider. Explicit OTLP opt-in never changes the global tracer."""
    if os.getenv("BRAIN_OTEL_ENABLED") != "1":
        return None
    if not (os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")):
        _warn("missing exporter endpoint; retaining local receipt")
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource({"service.name": service, "brain.telemetry.schema_version": 1})
        provider = TracerProvider(resource=resource, shutdown_on_exit=False)
        exporter = OTLPSpanExporter(timeout=2)
        provider.add_span_processor(BatchSpanProcessor(exporter, max_queue_size=256,
                                                      max_export_batch_size=64))
        return provider
    except Exception:
        _warn("exporter unavailable; retaining local receipt")
        return None


def _write_receipt(receipt):
    default = Path.home() / ".local" / "state" / "memini"
    folder = Path(os.getenv("BRAIN_STATE_DIR", str(default))) / "receipts"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False, encoding="utf-8") as handle:
            stage = Path(handle.name)
            json.dump(receipt, handle, separators=(",", ":"), allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(stage, folder / (receipt["run_id"] + ".json"))
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


class _Span:
    def __init__(self, record, sdk):
        self.record = record
        self.sdk = sdk

    def _set(self, key, value):
        self.record["attributes"][key] = value
        if self.sdk is not None:
            try:
                self.sdk.set_attribute(key, value)
            except Exception:
                pass


@contextmanager
def run(*, dry_run, kind="scheduled"):
    """Reuse the CLI's root across retries, or start one for a library invocation."""
    if kind not in {"skills", "ideator", "scheduled", "entity-backfill", "graph-backfill", "classification-backfill", "external-profile"}:
        raise ValueError("Invalid Dreamer run kind")
    previous = _RUN.get()
    if previous is not None or not any(os.getenv(v) == "1" for v in ("BRAIN_DREAM_RUN_RECEIPTS", "BRAIN_OTEL_ENABLED")):
        yield previous
        return
    receipt = {"version": 1, "run_id": uuid.uuid4().hex, "started_at": _utc(),
               "dry_run": bool(dry_run), "kind": kind, "outcome": "error", "attempts": 0, "spans": []}
    provider = _provider("memini-skills") if kind=="skills" else _provider("brain-ideator") if kind=="ideator" else _provider()
    tracer = None if provider is None else provider.get_tracer("secondbrain.dreamer", "1")
    started = time.monotonic_ns()
    run_state = {"receipt": receipt, "tracer": tracer, "started": started}
    if kind == "scheduled":
        # One snapshot across retries. Only counters belong in the persisted receipt.
        run_state["sources"] = load_sources()
        receipt["document_checks"] = run_state["sources"][1]
    token = _RUN.set(run_state)
    try:
        with span("dreamer.run"):
            yield run_state
            receipt["outcome"] = "ok"
    finally:
        _RUN.reset(token)
        receipt["ended_at"] = _utc()
        receipt["duration_ms"] = (time.monotonic_ns() - started) / 1e6
        try:
            _write_receipt(receipt)
        except (OSError, ValueError):
            _warn("could not write local receipt")
        if provider is not None:
            try:
                provider.shutdown()
            except Exception:
                _warn("could not complete exporter shutdown")


@contextmanager
def span(name, *, provider=None, model=None):
    """Only fixed phase names and enumerated provider names can leave the process."""
    scope = _RUN.get()
    if not scope:
        yield None
        return
    if name not in _PHASES:
        raise ValueError("unknown telemetry phase")
    receipt = scope["receipt"]
    if name == "dreamer.attempt":
        receipt["attempts"] += 1
    rec = {"phase": name, "attempt": receipt["attempts"], "started_at": _utc(), "attributes": {}}
    receipt["spans"].append(rec)
    started = time.monotonic_ns()
    rec["offset_ms"] = (started - scope["started"]) / 1e6
    handle = sdk = None
    if scope["tracer"] is not None:
        try:
            from opentelemetry.context import Context

            candidate = scope["tracer"].start_as_current_span(
                name, context=Context() if name == "dreamer.run" else None,
                record_exception=False, set_status_on_exception=False)
            sdk = candidate.__enter__()
            handle = candidate
        except Exception:
            pass
    observed = _Span(rec, sdk)
    observed._set("brain.run.id", receipt["run_id"])
    if rec["attempt"]:
        observed._set("brain.attempt.number", rec["attempt"])
    if name == "dreamer.run":
        observed._set("brain.dry_run", receipt["dry_run"])
        observed._set("brain.run.kind", receipt["kind"])
        if sdk is not None and sdk.is_recording():
            receipt["trace_id"] = format(sdk.get_span_context().trace_id, "032x")
    if provider in ("claude", "codex"):
        observed._set("brain.provider", provider)
        if model in ("gpt-6.2-sol", "sonnet"):
            observed._set("gen_ai.request.model", model)
        observed._set("brain.cost.billing_status", "unknown")
    rec["outcome"] = "error"
    try:
        yield observed
        rec["outcome"] = "ok"
        if name not in ("dreamer.run", "dreamer.attempt"):
            receipt["last_completed_phase"] = name
    except BaseException as exc:
        # Keep the error category useful without recording the exception itself.
        if isinstance(exc, Conflict):
            category = "revision_conflict"
        elif isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
            category = "timeout"
        elif isinstance(exc, SubscriptionQuotaExhausted):
            category = "subscription_quota"
        elif isinstance(exc, ProposalRejected):
            category = "validation"
            observed._set("brain.validation.rule", exc.rule)
        elif isinstance(exc, ValueError):
            category = "validation"
        else:
            category = "other"
        observed._set("brain.error.category", category)
        raise
    finally:
        rec["duration_ms"] = (time.monotonic_ns() - started) / 1e6
        observed._set("brain.duration_ms", rec["duration_ms"])
        observed._set("brain.outcome", rec["outcome"])
        if handle is not None:
            try:
                from opentelemetry.trace import StatusCode

                sdk.set_status(StatusCode.OK if rec["outcome"] == "ok" else StatusCode.ERROR)
            except Exception:
                pass
            finally:
                # The SDK must never see exception messages, tracebacks, or local file paths.
                try:
                    handle.__exit__(None, None, None)
                except Exception:
                    pass


def claude_response_model(call, model_usage):
    """A single runtime-reported model identifies the response unambiguously."""
    if call is not None and isinstance(model_usage, dict) and len(model_usage) == 1:
        model_id = next(iter(model_usage))
        if isinstance(model_id, str) and re.fullmatch(r"claude-(?:sonnet|haiku|opus)-[0-9][0-9.-]{0,40}", model_id):
            call._set("gen_ai.response.model", model_id)


def provider_usage(call, *, input_tokens=None, output_tokens=None, cached_input_tokens=None,
                   cache_write_input_tokens=None, reasoning_output_tokens=None, estimated_usd=None):
    """Read only runtime/provider counters. Subtotals are already part of the totals."""
    if call is None:
        return
    counters = {
        "gen_ai.usage.input_tokens": input_tokens, "gen_ai.usage.output_tokens": output_tokens,
        "gen_ai.usage.cache_read.input_tokens": cached_input_tokens,
        "gen_ai.usage.cache_creation.input_tokens": cache_write_input_tokens,
        "gen_ai.usage.reasoning.output_tokens": reasoning_output_tokens,
    }
    for key, value in counters.items():
        if type(value) is int and 0 <= value < 2**63:
            call._set(key, value)
    if type(estimated_usd) in (float, int) and 0 <= estimated_usd < 2**63 and math.isfinite(estimated_usd):
        call._set("brain.cost.estimated_usd", float(estimated_usd))
        call._set("brain.cost.basis", "cli_api_equivalent")


def annotate_summary(summary, scope):
    if scope is not None:
        receipt = scope["receipt"]
        summary["run_id"] = receipt["run_id"]
        if "trace_id" in receipt:
            summary["trace_id"] = receipt["trace_id"]
