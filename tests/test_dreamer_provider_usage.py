"""Verify the subscription CLI boundary using synthetic envelopes and JSONL events."""
from contextlib import contextmanager, ExitStack
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from secondbrain import dreamer_model


class ProviderUsageTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.active = stack.enter_context(patch.object(dreamer_model.telemetry, "active", return_value=True))
        self.usage = stack.enter_context(patch.object(dreamer_model.telemetry, "provider_usage"))
        self.events = []
        self.handle = object()

        @contextmanager
        def span(name, **attributes):
            self.events.append((name, attributes))
            try:
                yield self.handle
            except Exception as exc:
                self.events.append(("error", type(exc).__name__))
                raise

        stack.enter_context(patch.object(dreamer_model.telemetry, "span", side_effect=span))

    def invoke(self, provider, stdout, result='{"actions":[]}', exit_code=0, timed_out=False):
        def run(args, **opts):
            if "login" in args:
                self.assertNotIn("input", opts)
                return SimpleNamespace(stderr="Logged in using ChatGPT\n", returncode=0)
            if "auth" in args:
                self.assertNotIn("input", opts)
                status = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                          "subscriptionType": "max"}
                return SimpleNamespace(stdout=json.dumps(status), returncode=0)
            self.args = args
            self.assertIn("PRIVATE PROMPT", opts["input"])
            if timed_out:
                raise subprocess.TimeoutExpired(args, 300, stderr="sensitive stderr")
            if provider == "codex" and exit_code == 0:
                target = Path(args[args.index("--output-last-message") + 1])
                target.write_text(result, encoding="utf-8")
            return SimpleNamespace(stdout=stdout, stderr="sensitive stderr", returncode=exit_code)

        with patch.object(dreamer_model.subprocess, "run", side_effect=run):
            payload = {"episodes": ["PRIVATE PROMPT"]}
            return dreamer_model.call_subscription(payload, provider=provider, model="fixture-model")

    def test_claude_counts_all_input_categories_and_extracts_only_envelope_estimate(self):
        result = {"actions": [], "total_cost_usd": 1234}
        message = {"type": "result", "subtype": "success", "is_error": False,
                   "result": json.dumps(result), "session_id": "private session", "total_cost_usd": 0.125,
                   "usage": {"input_tokens": 15, "output_tokens": 7, "cache_read_input_tokens": 4,
                             "cache_creation_input_tokens": 8, "private note": "private value"}}
        self.assertEqual(self.invoke("claude", json.dumps(message)), result)
        self.assertEqual(self.args[self.args.index("--output-format") + 1], "json")
        self.assertEqual(self.events, [("dreamer.provider", {"provider": "claude", "model": "fixture-model"})])
        self.usage.assert_called_once_with(self.handle, input_tokens=27, output_tokens=7,
                                          cached_input_tokens=4, cache_write_input_tokens=8, estimated_usd=0.125)

    def test_codex_uses_last_cumulative_usage_and_separate_final_message(self):
        result = {"actions": [], "total_cost_usd": 987}
        rows = [{"type": "turn.completed", "usage": {"input_tokens": 80, "output_tokens": 2}},
                {"type": "item.completed", "item": {"text": "PRIVATE RESPONSE", "total_cost_usd": 7}},
                {"type": "turn.completed", "usage": {"input_tokens": 93, "cached_input_tokens": 72,
                  "cache_write_input_tokens": 4, "output_tokens": 9, "reasoning_output_tokens": 6,
                  "estimated_usd": 123}}]
        self.assertEqual(self.invoke("codex", "\n".join(map(json.dumps, rows)), json.dumps(result)), result)
        self.assertIn("--json", self.args)
        self.assertEqual(self.events, [("dreamer.provider", {"provider": "codex", "model": "fixture-model"})])
        self.usage.assert_called_once_with(self.handle, input_tokens=93, cached_input_tokens=72,
                                          cache_write_input_tokens=4, output_tokens=9, reasoning_output_tokens=6)

    def test_unknown_invalid_usage_is_absent_and_does_not_change_results(self):
        partial = {"type": "result", "result": '{"actions":[]}', "usage": {"input_tokens": 8,
                   "cache_read_input_tokens": False, "cache_creation_input_tokens": -8,
                   "output_tokens": 0}, "total_cost_usd": float("inf")}
        self.assertEqual(self.invoke("claude", json.dumps(partial)), {"actions": []})
        self.usage.assert_called_once_with(self.handle, output_tokens=0)
        self.usage.reset_mock()
        for bad in ("{}", "not JSON", '[]', '{"type":"item.completed","usage":{"input_tokens":42}}',
                    '{"type":"turn.completed","usage":{"output_tokens":true,"input_tokens":"1"}}'):
            with self.subTest(bad=bad):
                self.assertEqual(self.invoke("codex", bad), {"actions": []})
        self.usage.assert_not_called()

    def test_usage_known_before_failed_run_or_invalid_result(self):
        message = {"type": "result", "subtype": "error_during_execution", "is_error": True,
                   "result": "PRIVATE RESPONSE", "total_cost_usd": 0}
        with self.assertRaises(RuntimeError):
            self.invoke("claude", json.dumps(message), exit_code=1)
        self.usage.assert_called_once_with(self.handle, estimated_usd=0.0)
        self.assertEqual(self.events[-1], ("error", "RuntimeError"))
        self.usage.reset_mock()
        with self.assertRaises(ValueError):
            self.invoke("codex", '{"type":"turn.completed","usage":{"output_tokens":8}}', result='{}')
        self.usage.assert_called_once_with(self.handle, output_tokens=8)
        self.assertEqual(self.events[-1], ("error", "ValueError"))

    def test_model_authored_or_missing_claude_envelope_and_timeout(self):
        for stdout in ('{"actions":[],"total_cost_usd":12}', '[]', "malformed"):
            with self.subTest(stdout=stdout), self.assertRaises(ValueError):
                self.invoke("claude", stdout)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.invoke("codex", "", timed_out=True)
        self.usage.assert_not_called()
        self.assertEqual(self.events[-1], ("error", "TimeoutExpired"))

    def test_disabled_still_requests_runtime_envelopes_for_quota_routing(self):
        self.active.return_value = False
        self.assertEqual(self.invoke("claude", json.dumps({"type": "result", "result": '{"actions":[]}'})), {"actions": []})
        self.assertEqual(self.args[self.args.index("--output-format") + 1], "json")
        self.assertEqual(self.invoke("codex", "ignored"), {"actions": []})
        self.assertIn("--json", self.args)
        self.assertIn("--output-last-message", self.args)
        self.usage.assert_not_called()
