"""Exercise subscription failover and the real commit boundary without model access."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from secondbrain.dreamer import run_once
from secondbrain.dreamer_model import call_model
from secondbrain.dreamer_subscriptions import codex_exhausted
from test_dreamer import MemoryGit, capture, derivation


LIMIT = ("You’ve hit your usage limit. Visit https://chatgpt.com/settings/usage "
         "to purchase more credits or try again at Dec 6th, 2026 9:17 PM.")


def failed(message=LIMIT, **fields):
    return json.dumps({"type": "turn.failed", "error": {"message": message, **fields}})


def completed(stdout, returncode=0):
    return SimpleNamespace(stdout=stdout, stderr=LIMIT, returncode=returncode)


class SubscriptionRoutingTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"BRAIN_STATE_DIR": self.home.name, "BRAIN_DREAM_RUN_RECEIPTS": "1",
                                      "ANTHROPIC_API_KEY": "fixture", "OPENAI_API_KEY": "fixture"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.raw = MemoryGit(dict([capture("test", "one", "Replicated weekly")]), "raw")
        self.wiki = MemoryGit()
        self.attempts = []
        self.ready = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                      "subscriptionType": "max"}
        self.auth = self.ready
        self.codex_status = "Logged in using ChatGPT"
        self.codex = completed(failed(), 1)
        self.answer = None
        self.prompts = []

    def cli(self, args, **opts):
        self.assertTrue({"OPENAI_API_KEY", "ANTHROPIC_API_KEY"}.isdisjoint(opts["env"]))
        if args == ["codex", "login", "status"]:
            self.assertNotIn("input", opts)
            return SimpleNamespace(stderr=self.codex_status + "\n", returncode=0)
        if "auth" in args:
            self.attempts.append("check-login")
            self.assertNotIn("input", opts)
            return completed(json.dumps(self.auth))
        self.attempts.append(args[0])
        self.prompts.append(opts["input"])
        if args[0] == "codex":
            self.assertIn('forced_login_method="chatgpt"', args)
            if self.codex.returncode == 0:
                Path(args[args.index("--output-last-message") + 1]).write_text('{"actions":[]}')
            return self.codex
        self.assertEqual(args[args.index("--model") + 1], "sonnet")
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", args)
        if self.answer is not None:
            return self.answer
        payload = json.loads(opts["input"].partition("\n\nINPUT JSON\n")[2])
        return completed(json.dumps({"type": "result", "subtype": "success", "result": json.dumps(derivation(payload)),
                                     "modelUsage": {"claude-sonnet-4-6": {}}, "usage": {"output_tokens": 2}}))

    def test_quota_falls_back_once_and_next_request_starts_on_sol(self):
        with patch("secondbrain.dreamer_model.subprocess.run", side_effect=self.cli):
            run_once(self.raw, self.wiki)
            self.assertEqual(self.prompts[0], self.prompts[1])
            self.assertEqual(len(self.wiki.snapshots), 2)
            self.assertIn("wiki/concepts/backup.md", self.wiki.snapshot(self.wiki.head()))
            self.codex = completed("")
            self.assertEqual(call_model({}), {"actions": []})
        self.assertEqual(self.attempts, ["codex", "check-login", "claude", "codex"])
        receipt, = (Path(self.home.name) / "receipts").glob("*.json")
        spans = [s for s in json.loads(receipt.read_text())["spans"] if s["phase"] == "dreamer.provider"]
        self.assertEqual([s["outcome"] for s in spans], ["error", "ok"])
        self.assertEqual(spans[0]["attributes"]["brain.error.category"], "subscription_quota")
        self.assertEqual(spans[0]["attributes"]["gen_ai.request.model"], "gpt-6.2-sol")
        self.assertEqual(spans[1]["attributes"]["gen_ai.request.model"], "sonnet")
        self.assertEqual(spans[1]["attributes"]["gen_ai.response.model"], "claude-sonnet-4-6")
        self.assertEqual(spans[1]["attributes"]["gen_ai.usage.output_tokens"], 2)

    def test_unrelated_failures_do_not_cross_provider_boundary(self):
        for stdout in (failed("429 Too Many Requests"), failed("Your workspace is out of credits."),
                       failed("Quota exceeded. Check your plan and billing details."),
                       failed("You’ve hit your usage limit. You must authorize a new payment method or try again later."),
                       failed("Unauthorized"), failed("Model unavailable"), failed(LIMIT, codexErrorInfo="unauthorized"),
                       failed("", codexErrorInfo="usageLimitExceeded"), json.dumps({"type":"error","message":LIMIT}),
                       json.dumps({"type":"item.completed","item":{"text":failed()}}), failed() + "\n{}",
                       "bad stdout"):
            with self.subTest(stdout=stdout):
                self.attempts.clear()
                self.codex = completed(stdout, 1)
                with patch("secondbrain.dreamer_model.subprocess.run", side_effect=self.cli), self.assertRaises(RuntimeError):
                    call_model({})
                self.assertEqual(self.attempts, ["codex"])
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("codex", 10)):
            with patch("secondbrain.dreamer_model.subprocess.run", side_effect=error) as cli:
                with self.assertRaises(type(error)):
                    call_model({})
                cli.assert_called_once()

    def test_supported_quota_windows(self):
        for notice in [LIMIT, "You've hit your usage limit. Try again later.",
                       "You’ve hit your usage limit. Try again at 9:18 PM.",
                       "You’ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), "
                       "visit https://chatgpt.com/settings/usage to purchase more credits or try again later."]:
            self.assertTrue(codex_exhausted(failed(notice)))

    def test_existing_codex_api_profile_is_left_alone(self):
        for status in ("Logged in using an API key", "Logged in using a personal access token", ""):
            with self.subTest(status=status):
                self.codex_status = status
                with patch("secondbrain.dreamer_model.subprocess.run", side_effect=self.cli) as cli:
                    with self.assertRaisesRegex(RuntimeError, "ChatGPT subscription login"):
                        run_once(self.raw, self.wiki)
                    cli.assert_called_once()
                    self.assertEqual(cli.call_args.args[0], ["codex", "login", "status"])
                self.assertEqual(len(self.wiki.snapshots), 1)
        self.assertEqual(self.attempts, [])

    def test_ineligible_login_never_receives_evidence(self):
        for changed in ({"authMethod":"api_key"}, {"authMethod":"oauth_token"}, {"loggedIn":False},
                        {"apiProvider":"bedrock"}, {"subscriptionType":None}, {"apiKeySource":"ANTHROPIC_API_KEY"}):
            self.auth = {**self.ready, **changed}
            self.attempts.clear()
            with patch("secondbrain.dreamer_model.subprocess.run", side_effect=self.cli), self.assertRaises(RuntimeError):
                run_once(self.raw, self.wiki)
            self.assertEqual(self.attempts, ["codex", "check-login"])
            self.assertEqual(len(self.wiki.snapshots), 1)

    def test_failed_or_rejected_fallback_does_not_consume_raw(self):
        for answer, exception in [(completed("", 1), RuntimeError), (completed("not JSON"), ValueError),
                                  (completed(json.dumps({"type":"result","result":'{"actions":[{"op":"write","path":"../../private"}]}'})),
                                   ValueError)]:
            self.answer = answer
            self.attempts.clear()
            with patch("secondbrain.dreamer_model.subprocess.run", side_effect=self.cli), self.assertRaises(exception):
                run_once(self.raw, self.wiki)
            self.assertEqual(self.attempts, ["codex", "check-login", "claude"])
            self.assertEqual(len(self.wiki.snapshots), 1)
