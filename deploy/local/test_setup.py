import argparse
import base64
import hashlib
import hmac
import json
import plistlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check

import manage


class LocalSetupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.runtime = base / ".runtime"
        key = base / "test.pem"
        key.write_text("test-only, not a credential")
        key.chmod(0o600)
        self.args = argparse.Namespace(
            raw_repo="fixture/raw", wiki_repo="fixture/wiki", app_id=1, installation_id=2,
            private_key_file=str(key), redirect_uri=["https://client.example/callback"],
            mcp_url="https://brain.example/mcp", auth_origin="https://auth.example",
            allow_capture=False,
        )

    def test_scopes_and_environment(self):
        manage.initialize(self.args, self.runtime)
        config, jobs, values = manage.load_config(self.runtime)
        self.assertEqual(jobs["BRAIN_DREAM_PROVIDER"], "codex")
        self.assertEqual(jobs["BRAIN_DREAM_MODEL"], "gpt-6.2-sol")
        self.assertEqual(self.runtime.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.runtime / "jobs.json").stat().st_mode & 0o777, 0o600)
        realm = json.loads((self.runtime / "brain-realm.json").read_text())
        for client in realm["clients"]:
            self.assertEqual(client["defaultClientScopes"], ["brain:read"])
            self.assertEqual(next(m for m in client["protocolMappers"] if m["protocolMapper"] == "oidc-audience-mapper")["config"]["included.custom.audience"], self.args.mcp_url)
        browser = realm["clients"][0]
        self.assertEqual(browser["attributes"]["pkce.code.challenge.method"], "S256")
        self.assertEqual(browser["redirectUris"], self.args.redirect_uri)
        env = manage.mcp_env(config, jobs, values)
        self.assertNotIn("BRAIN_DATABASE_URL", env)
        header, payload, sig = env["BRAIN_POSTGREST_TOKEN"].split(".")
        expected = hmac.new(values["REST_JWT_SECRET"].encode(), (header + "." + payload).encode(), hashlib.sha256).digest()
        self.assertEqual(base64.urlsafe_b64decode(sig + "=="), expected)
        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
        self.assertEqual(claims["role"], "brain_reader")
        self.assertEqual(claims["aud"], "brain-local-postgrest")
        agents = self.runtime / "agents"
        manage.launch_agents(agents, self.runtime)
        manage.launch_agents(agents, self.runtime)
        self.assertEqual(len(list(agents.glob("*.plist"))), 2)
        service = plistlib.loads((agents / "dev.memini.local.mcp.plist").read_bytes())
        self.assertEqual(service["ProgramArguments"][-2:], ["run", "mcp"])
        with self.assertRaises(ValueError):
            manage.initialize(self.args, self.runtime)

    def test_optional_capture_writer_and_project_reader(self):
        self.args.capture_worker = True
        manage.initialize(self.args, self.runtime)
        config, jobs, values = manage.load_config(self.runtime)
        realm = json.loads((self.runtime / "brain-realm.json").read_text())
        writer = next(c for c in realm["clients"] if c["clientId"] == "brain-capture-worker")
        self.assertTrue(writer["serviceAccountsEnabled"])
        self.assertFalse(writer["standardFlowEnabled"])
        self.assertEqual(writer["defaultClientScopes"], ["brain:capture"])
        capture = json.loads((self.runtime / "capture.json").read_text())
        self.assertEqual(capture["oauth"]["client_id"], writer["clientId"])
        self.assertEqual(Path(capture["oauth"]["client_secret_file"]).read_text().strip(), writer["secret"])
        self.assertEqual(capture["roots"], {})
        self.assertNotIn("BRAIN_PROJECT_GITHUB_PRIVATE_KEY", manage.mcp_env(config, jobs, values))
        key = self.runtime / "reader.pem"
        key.write_text("separate fixture key")
        key.chmod(0o600)
        jobs.update(BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE=str(key), BRAIN_PROJECT_GITHUB_APP_ID="999")
        env = manage.mcp_env(config, jobs, values)
        self.assertEqual(env["BRAIN_PROJECT_GITHUB_PRIVATE_KEY"], "separate fixture key")
        self.assertNotEqual(env["BRAIN_PROJECT_GITHUB_PRIVATE_KEY"], env["BRAIN_GITHUB_PRIVATE_KEY"])
        key.chmod(0o644)
        with self.assertRaises(ValueError):
            manage.mcp_env(config, jobs, values)

    def test_synthetic_smoke_and_limited_encoder_environment(self):
        manage.initialize(self.args, self.runtime)
        config, jobs, _ = manage.load_config(self.runtime)
        issuer = config["auth_origin"] + "/realms/brain"
        expected = ["initialize", "notifications/initialized", "tools/list", "tools/call"]
        def fixture(url, body=None, headers=None, status=200):
            if "oauth-protected-resource" in url:
                return json.dumps({"resource": config["mcp_url"], "authorization_servers": [issuer]}).encode()
            if "openid-configuration" in url:
                return json.dumps({"issuer": issuer, "token_endpoint": issuer + "/token"}).encode()
            if url.endswith("/token"):
                return b'{"access_token":"synthetic"}'
            if url.endswith("/embed"):
                self.assertEqual(headers["Authorization"], "Bearer " + jobs["BRAIN_EMBEDDING_TOKEN"])
                return json.dumps({"embedding": [0.0] * 384, "profile": "fixture"}).encode()
            if status == 401:
                self.assertNotIn("Authorization", headers)
                return b""
            method = json.loads(body)["method"]
            self.assertEqual(expected.pop(0), method)
            if method == "notifications/initialized":
                self.assertEqual(status, 202)
                return b""
            replies = {"initialize": {"protocolVersion": "2025-11-25"}, "tools/list": {
                "tools": [{"name": tool} for tool in ("search", "fetch", "context", "changes", "explain")]}, "tools/call": {"isError": False}}
            return json.dumps({"result": replies[method]}).encode()
        with patch.object(check, "RUNTIME", self.runtime), patch.object(check, "load_config",
                return_value=manage.load_config(self.runtime)), patch.object(check, "request", fixture):
            check.main()
        self.assertEqual(expected, [])
        with patch.dict(manage.os.environ, {"BRAIN_DATABASE_URL": "never-pass", "GH_TOKEN": "fixture"}), \
                patch.object(manage.os, "execvpe") as execute:
            manage.run("encoder", [], self.runtime)
        bound_env = execute.call_args.args[2]
        self.assertNotIn("GH_TOKEN", bound_env)
        self.assertNotIn("BRAIN_DATABASE_URL", bound_env)
        self.assertEqual(bound_env["BRAIN_EMBEDDING_TOKEN"], jobs["BRAIN_EMBEDDING_TOKEN"])

    def test_opt_in_and_validation(self):
        self.args.allow_capture = True
        self.args.redirect_uri = ["https://client.example/*"]
        with self.assertRaises(ValueError):
            manage.initialize(self.args, self.runtime)
        self.assertFalse(self.runtime.exists())
        self.args.redirect_uri = ["http://localhost:5566/callback"]
        manage.initialize(self.args, self.runtime)
        realm = json.loads((self.runtime / "brain-realm.json").read_text())
        self.assertIn("brain:capture", realm["clients"][0]["defaultClientScopes"])
        cfg, jobs, admin = manage.load_config(self.runtime)
        owner = realm["users"][0]["id"]
        digest = hashlib.sha256((cfg["auth_origin"] + "/realms/brain\n" + owner).encode()).hexdigest()
        self.assertEqual(manage.mcp_env(cfg, jobs, admin)["BRAIN_FORGET_WRITERS"], digest)
        self.assertNotIn("brain:capture", realm["clients"][1]["defaultClientScopes"])
        (self.runtime / "jobs.json").chmod(0o644)
        with self.assertRaises(ValueError):
            manage.load_config(self.runtime)


if __name__ == "__main__":
    unittest.main()
