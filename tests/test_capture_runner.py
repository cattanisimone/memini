import json
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

from secondbrain.capture_runner import TokenError, renew, render, request_token


class CredentialTests(unittest.TestCase):
    def test_expiring_writer_token_is_atomic_cached_and_rotates(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "writer"
            cfg = {"token_file": str(token), "oauth": {"client_id": "worker"}}
            tokens = iter([("first", 100), ("second", 100), ("third", 100)])
            def receive(_):
                return next(tokens)
            for t, expected in [(0, "first"), (70, "first"), (81, "second")]:
                renew(cfg, now=lambda: t, acquire=receive)
                self.assertEqual(token.read_text().strip(), expected)
            self.assertEqual(token.stat().st_mode & 0o777, 0o600)
            token.write_text("external-change\n")
            renew(cfg, now=lambda: 82, acquire=receive)
            self.assertEqual(token.read_text().strip(), "third")

    def test_external_credentials_mode_and_transport(self):
        renew({}, acquire=lambda _: self.fail("unexpected renewal"))
        with self.assertRaises(TokenError):
            request_token({"token_endpoint": "http://example.test/token"})
        entry = plistlib.loads(render(Path("/private/config with spaces.json"), 90))
        self.assertIn("/private/config with spaces.json", entry["ProgramArguments"])
        self.assertEqual(entry["StartInterval"], 90)
        self.assertNotIn("EnvironmentVariables", entry)

    def test_invalid_issuer_reply_leaves_previous_files_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ["secret", "token"]:
                (root / name).write_text("private-test-value")
                (root / name).chmod(0o600)
            cfg = {"token_file": str(root / "token"), "oauth": {
                "token_endpoint": "https://issuer.example.test/token", "client_id": "writer",
                "client_secret_file": str(root / "secret")}}
            with patch("secondbrain.capture_runner.request.build_opener") as client:
                response = client.return_value.open.return_value.__enter__.return_value
                response.read.return_value = json.dumps({
                    "token_type": "Bearer", "access_token": "fixture",
                    "expires_in": 900, "scope": "brain:read"}).encode()
                with self.assertRaises(TokenError):
                    renew(cfg)
                call = client.return_value.open.call_args.args[0]
                self.assertIn(b"scope=brain%3Acapture", call.data)
                self.assertEqual((root / "token").read_text(), "private-test-value")
