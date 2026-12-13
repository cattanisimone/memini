"""Gateway display fixtures and a full bridge to shared worker/MCP capture smoke."""

from copy import deepcopy
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
import venv
import tempfile
import unittest

from secondbrain.agent_capture import enqueue
from secondbrain.agent_capture_worker import drain
from secondbrain.agent_capture_openclaw import visible_openclaw


INTEGRATION = Path(__file__).resolve().parents[1] / "integrations/openclaw"
SPEC = spec_from_file_location("openclaw_bridge", INTEGRATION / "bridge.py")
bridge = module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)
KEY = "agent:main:demo"


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "mirror"
        self.data = json.loads((INTEGRATION / "fixtures/gateway-history.json").read_text())
        self.wakes = []
        self.calls = []
        self.responses = {None: self.data["tail"], "back1": self.data["older"],
                          "d1": self.data["delta"], "d2": {"kind": "delta", "messages": [], "deltaCursor": "d2"}}

    def rpc(self, method, params):
        self.assertEqual(params["sessionKey"], KEY)
        self.calls.append((method, params))
        self.assertEqual(method, "chat.history")
        return deepcopy(self.responses[params.get("cursor")])

    def run_bridge(self, rpc=None, notify=None):
        bridge.run_once(KEY, self.state, rpc or self.rpc,
                        notify or (lambda key, path: self.wakes.append((key, path))))

    def test_gateway_pages_delta_reset_duplicate_and_hidden_content(self):
        self.run_bridge()
        self.run_bridge()
        self.run_bridge()
        self.responses["d2"] = {"kind": "reset"}
        self.run_bridge()
        self.assertEqual(len(self.wakes), 2)
        self.assertEqual(len(set(wake[0] for wake in self.wakes)), 1)
        raw = self.wakes[0][1].read_text()
        self.assertNotIn("private", raw)
        messages = [visible_openclaw(json.loads(line)) for line in raw.splitlines()]
        self.assertEqual([msg["role"] for msg in messages], ["user", "assistant", "user"])
        self.assertEqual([msg["text"] for msg in messages],
                         ["Can you save the checklist?", "Store the test checklist.", "Add a rollback test."])
        self.assertEqual(len({msg["source_id"] for msg in messages}), 3)
        self.assertEqual(messages[0]["timestamp"], "2026-02-02T02:40:00+00:00")
        self.assertEqual(self.wakes[0][1].stat().st_mode & 0o777, 0o600)
        self.assertIsNone(visible_openclaw({"role": "assistant", "text": "foreign", "source_id": "id"}))

    def test_enqueue_failure_replays_bytes_at_identical_offsets(self):
        def offline(key, path):
            self.wakes.append((key, path))
            raise RuntimeError("offline")
        with self.assertRaisesRegex(RuntimeError, "offline"):
            self.run_bridge(notify=offline)
        path = self.wakes[0][1]
        complete = path.read_bytes()
        path.write_bytes(complete[:-3])  # interrupted previous append
        self.responses["d1"] = {"kind": "delta", "messages": [], "deltaCursor": "d1"}
        self.run_bridge()
        self.assertEqual(path.read_bytes(), complete)
        self.assertEqual(self.wakes[0], self.wakes[1])

    def test_rollover_gets_a_new_physical_mirror_and_identity(self):
        self.run_bridge()
        self.responses["d1"] = {"kind": "reset"}
        self.responses[None] = {**self.data["tail"], "sessionId": "session-2", "olderCursor": None}
        self.run_bridge()
        self.assertEqual(len({key for key, path in self.wakes}), 2)
        self.assertEqual(len({path for key, path in self.wakes}), 2)

    def test_session_change_retains_cursor_and_incognito_is_rejected(self):
        self.run_bridge()
        self.responses["d1"]["messages"][0]["sessionKey"] = "agent:other:main"
        with self.assertRaisesRegex(bridge.BridgeError, "another session"):
            self.run_bridge()
        previous = len(self.calls)
        with self.assertRaisesRegex(bridge.BridgeError, "durable"):
            bridge.run_once("agent:main:incognito-example", self.state, self.rpc)
        self.assertEqual(len(self.calls), previous)
        self.responses["d1"]["messages"][0]["sessionKey"] = KEY
        self.run_bridge()
        self.assertEqual(self.calls[-1][1]["cursor"], "d1")
        self.assertEqual(len(self.wakes), 2)

    def test_oversized_visible_reference_and_stable_fragmentation(self):
        self.responses[None] = {"sessionId": "session-fixture", "deltaCursor": "d1",
                                "messages": [{"role": "assistant", "__openclaw": {"id": "large", "truncated": True}}]}
        text = "é🌍" * 280000
        def rpc(method, params):
            if method == "chat.message.get":
                self.assertEqual(params["messageId"], "large")
                return {"ok": True, "message": {"role": "assistant", "content": text}}
            return self.rpc(method, params)
        self.run_bridge(rpc=rpc)
        parts = [json.loads(row) for row in self.wakes[0][1].read_bytes().splitlines()]
        self.assertEqual(len(parts), 2)
        self.assertEqual("".join(p["text"] for p in parts), text)
        self.assertNotEqual(parts[0]["source_id"], parts[1]["source_id"])

    def test_roster_discovery_pages_scope_and_new_direct_conversation(self):
        agent = "main"
        first = {"key": "agent:main:signal:direct:first", "kind": "direct", "chatType": "direct"}
        second = {"key": "agent:main:explicit:new", "kind": "direct", "origin": {"chatType": "direct"}}
        def unsafe(key, **kwargs):
            return {**first, "key": key, **kwargs}
        groups = [unsafe("agent:main:signal:group:test", kind="group"),
                  unsafe("agent:main:slack:direct:mixed", origin={"chatType": "channel"}),
                  unsafe("agent:other:signal:direct:person"), unsafe("agent:main:main"),
                  unsafe("agent:main:incognito-abc:dm:person"), unsafe("agent:main:explicit:headless", chatType=None)]
        pages = [{"sessions": [first, *groups], "hasMore": True, "nextOffset": 7},
                 {"sessions": [second], "hasMore": False, "nextOffset": None},
                 {"sessions": [], "hasMore": False, "nextOffset": None}]
        offsets = []
        def list_rpc(method, params):
            self.assertEqual(method, "sessions.list")
            self.assertEqual(params["agentId"], agent)
            self.assertTrue(params["excludeSubagents"])
            self.assertFalse(params["includeLastMessage"])
            offsets.append(params["offset"])
            return pages.pop(0)
        self.assertEqual(bridge.discover(agent, self.state, list_rpc), [first["key"]])
        self.assertEqual(bridge.discover(agent, self.state, list_rpc), [second["key"]])
        self.assertEqual(bridge.discover(agent, self.state, list_rpc), [])
        self.assertEqual(offsets, [0, 7, 0])
        key = second["key"]
        def scoped(method, params):
            if method == "sessions.describe":
                return {"session": {**second, "sessionId": "session-fixture"}}
            page = deepcopy(self.data["tail"])
            page.pop("olderCursor")
            page["sessionInfo"] = {"key": key}
            return page
        bridge.run_once(key, self.state, scoped, lambda k, path: self.wakes.append(path), agent)
        self.assertEqual(len(self.wakes), 1)
        self.assertIn("Store the test checklist.", self.wakes[0].read_text())
        def changed(method, params):
            if method == "sessions.describe":
                return {"session": {**second, "kind": "group"}}
            return {"kind": "delta", "messages": [], "deltaCursor": "later"}
        with self.assertRaisesRegex(bridge.BridgeError, "direct conversation"):
            bridge.run_once(key, self.state, changed, lambda *_: self.fail("unexpected enqueue"), agent)

    def test_command_line_registers_session_through_isolated_shared_worker(self):
        # Exercise both real command-line entry points. Only the OpenClaw executable is a fixture.
        import secondbrain.agent_capture as core
        envdir = self.root / "env"
        venv.EnvBuilder(with_pip=False, symlinks=True).create(envdir)
        version = f"python{sys.version_info.major}.{sys.version_info.minor}"
        site = envdir / "lib" / version / "site-packages"
        (site / "secondbrain-src.pth").write_text(str(Path(core.__file__).resolve().parents[1]) + "\n")
        cli = envdir / "bin/openclaw"
        cli.write_text(f"#!{sys.executable}\n" + """import json, sys
from pathlib import Path
assert sys.argv[1:4] == ["gateway", "call", "chat.history"]
assert sys.argv[4] == "--params" and sys.argv[6:] == ["--json"]
params = json.loads(sys.argv[5])
assert params["sessionKey"] == "agent:main:demo"
data = json.loads(Path(__file__).with_name("gateway-history.json").read_text())
print(json.dumps(data["older" if params.get("cursor") == "back1" else "tail"]))
""")
        cli.chmod(0o700)
        cli.with_name("gateway-history.json").write_text(json.dumps(self.data))
        worker = self.root / "worker-cli"
        env = {**os.environ, "PATH": str(envdir / "bin") + os.pathsep + os.defpath,
               "BRAIN_CAPTURE_STATE_DIR": str(worker)}
        proc = subprocess.run([str(envdir / "bin/python"), "-I", str(INTEGRATION / "bridge.py"),
                              "--session", KEY, "--state-dir", str(self.state)],
                              env=env, capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with core.connect(worker) as db:
            registrations = db.execute("SELECT client, path FROM sessions").fetchall()
        self.assertEqual(len(registrations), 1)
        self.assertEqual(registrations[0]["client"], "openclaw")
        self.assertEqual(len(Path(registrations[0]["path"]).read_text().splitlines()), 2)

    def test_shared_queue_delivers_only_visible_text_and_no_duplicate(self):
        # Reuse the shared worker's MCP HTTP fixture, including bearer and receipt checks.
        package = __package__ + "." if __package__ else ""
        endpoint = import_module(package + "test_agent_capture_mcp").CaptureMcpTests()
        endpoint.setUp()
        self.addCleanup(endpoint.doCleanups)
        state = self.root / "worker"
        token = self.root / "token"
        token.write_text("fixture-token")
        token.chmod(0o600)
        config = self.root / "worker.json"
        config.write_text(json.dumps({"roots": {"openclaw": [str(self.state)]},
                                     "mcp_url": endpoint.url, "token_file": str(token)}))
        config.chmod(0o600)
        def register(key, path):
            ok = enqueue("openclaw", {"hook_event_name": "Stop", "session_id": key,
                         "transcript_path": str(path)}, state)
            self.assertTrue(ok)
        self.run_bridge(notify=register)
        self.run_bridge(notify=register)
        report = drain(config, state)
        self.assertEqual((report["messages"], report["delivered"]), (3, 1))
        self.assertEqual(len(endpoint.server.requests), 1)
        path, headers, request = endpoint.server.requests[0]
        self.assertEqual(headers["Authorization"], "Bearer fixture-token")
        self.assertEqual(request["params"]["name"], "capture")
        payload = json.dumps(request["params"]["arguments"]["payload"])
        self.assertIn("Add a rollback test.", payload)
        self.assertNotIn("private", payload)
        self.run_bridge(notify=register)
        self.assertEqual(drain(config, state)["delivered"], 0)


if __name__ == "__main__":
    unittest.main()
