"""Use inert synthetic credentials for the passive capture filter."""

import unittest

from secondbrain.agent_capture_redaction import REDACTED, redact_text


class CaptureRedactionTests(unittest.TestCase):
    def test_tokens_and_surrounding_text(self):
        for token in (
            "ghp_" + "X" * 36,
            "github_pat_" + "X" * 60,
            "ghs_123_eyJ" + "X" * 20 + ".payload.signature",
            "sk-proj-" + "X" * 48,
            "sk-ant-api03-" + "X" * 48,
            "sb_secret_" + "X" * 24,
            "sbp_" + "a" * 40,
            "xoxb-fake-012345678901-098765432109",
            "eyJ" + "X" * 16 + ".payload.signature",
        ):
            with self.subTest(prefix=token[:7]):
                self.assertEqual(redact_text(f"Caffè: {token}. Poi 🧠."), f"Caffè: {REDACTED}. Poi 🧠.")

    def test_key_blocks_headers_assignments_and_urls(self):
        cases = (
            ("First\n-----BEGIN OPENSSH PRIVATE KEY-----\nfake-body\n"
             "-----END OPENSSH PRIVATE KEY-----\nLast", f"First\n{REDACTED}\nLast"),
            ("First\n-----BEGIN RSA PRIVATE KEY-----\nfake-cut-off", f"First\n{REDACTED}"),
            ("Authorization: Basic ZmFrZTpwYXNz", f"Authorization: Basic {REDACTED}"),
            ("Authorization: Bearer synthetic-value", f"Authorization: Bearer {REDACTED}"),
            ('{"client_secret": "fake\\"value", "name": "kept"}',
             f'{{"client_secret": "{REDACTED}", "name": "kept"}}'),
            ("export AWS_SECRET_ACCESS_KEY='fake with spaces'", f"export AWS_SECRET_ACCESS_KEY='{REDACTED}'"),
            ("postgresql://test:fake%40pass@example.test/wiki", f"postgresql://{REDACTED}@example.test/wiki"),
        )
        for before, after in cases:
            with self.subTest(expected=after):
                self.assertEqual(redact_text(before), after)
                self.assertEqual(redact_text(after), after)

    def test_ordinary_content_and_public_keys_are_preserved(self):
        text = "Rivedere la scadenza del token.\nhttps://example.test/a?x=3\n" + (
            "sb_publishable_" + "X" * 24 + "\n-----BEGIN PUBLIC KEY-----\nfake\n-----END PUBLIC KEY-----"
        )
        self.assertEqual(redact_text(text), text)
