"""Integration tests for the passive hook, registered transcript tail and persistent outbox."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from secondbrain.agent_capture import connect, enqueue, main
from secondbrain.agent_capture_worker import REDACTED_OUTBOX, drain


def entry(identifier, text, role="user"):
    return {"type": role, "uuid": identifier, "message": {"role": role, "content": text}}


def line(item):
    return json.dumps(item, ensure_ascii=False).encode() + b"\n"


class PassiveCaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.path = self.logs / "session.jsonl"
        self.folder = self.root / "state"
        self.token = self.root / "token"
        self.token.write_text("test-only-token")
        self.token.chmod(0o600)
        self.config = self.root / "capture.json"
        self.setup_config([str(self.logs)])
        self.envelope = {"hook_event_name": "Stop", "session_id": "session-1",
                         "transcript_path": str(self.path)}
        self.sends = []

    def setup_config(self, roots):
        self.config.write_text(json.dumps({"roots": {"claude-code": roots}, "mcp_url": "https://example.test/mcp",
                                           "token_file": str(self.token)}))
        self.config.chmod(0o600)

    def register(self):
        self.assertTrue(enqueue("claude-code", self.envelope, self.folder))

    def drain(self, **kw):
        def receive(url, token, key, payload):
            self.sends.append((key, payload))
        return drain(self.config, self.folder, send=kw.pop("send", receive), **kw)

    def make_due(self):
        with closing(connect(self.folder)) as db, db:
            db.execute("UPDATE sessions SET due=0")
            db.execute("UPDATE outbox SET retry=0")

    def test_project_and_transcript_exclusions_hold_pending_retries_locally(self):
        project = self.root / "private"
        project.mkdir()
        (project / "nested").mkdir()
        self.envelope["cwd"] = str(project / "nested")
        self.path.write_bytes(line(entry("a", "Synthetic")))
        cfg = json.loads(self.config.read_text())
        self.register()
        for rule in ({"excluded_projects": [str(project)]}, {"excluded_roots": [str(self.logs)]}):
            self.config.write_text(json.dumps({**cfg, **rule}))
            self.make_due()
            self.assertEqual(0, self.drain()["scanned"])
        self.config.write_text(json.dumps({**cfg, "excluded_projects": [str(self.logs)]}))
        self.make_due()
        with patch("secondbrain.agent_capture_worker.send_capture"):
            def unavailable(*_):
                raise OSError("offline")
            self.assertEqual(1, self.drain(send=unavailable)["pending_batches"])
        self.envelope["cwd"] = str(self.root)
        self.register()
        for rule in ({"excluded_projects": [str(project)]}, {"excluded_roots": [str(self.logs)]}):
            self.config.write_text(json.dumps({**cfg, **rule}))
            self.make_due()
            self.assertEqual(1, self.drain()["pending_batches"])
        self.assertFalse(self.sends)
        self.assertNotIn(str(project).encode(), (self.folder / "queue.sqlite3").read_bytes())
        self.config.write_text(json.dumps(cfg))
        self.make_due()
        self.assertEqual(1, self.drain()["delivered"])
        self.assertNotIn(str(project), str(self.sends))

    def test_unknown_project_is_held_only_when_project_rules_are_configured(self):
        self.path.write_bytes(line(entry("a", "Synthetic")))
        self.register()
        cfg = json.loads(self.config.read_text())
        for value in (True, ["relative"], ["/"], [str(self.root / "../other")]):
            self.config.write_text(json.dumps({**cfg, "excluded_projects": value}))
            with self.assertRaises(ValueError):
                self.drain()
        self.config.write_text(json.dumps({**cfg, "excluded_projects": [str(self.root)]}))
        self.assertEqual(0, self.drain()["scanned"])
        self.assertFalse(self.sends)

    def test_registration_is_bounded_and_independent_of_network_and_transcript(self):
        self.envelope["last_assistant_message"] = "do not persist this hook field"
        with patch("socket.socket.connect", side_effect=AssertionError("network in hook")):
            self.register()  # No transcript exists yet.
            self.register()
            for field, value in [("hook_event_name", "PreToolUse"), ("transcript_path", None),
                                 ("transcript_path", "/tmp/../../bad.jsonl")]:
                self.assertFalse(enqueue("claude-code", {**self.envelope, field: value}, self.folder))
        with closing(connect(self.folder)) as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])
            self.assertEqual(0, db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])
        self.assertNotIn(b"do not persist", (self.folder / "queue.sqlite3").read_bytes())
        self.assertEqual(0o600, (self.folder / "queue.sqlite3").stat().st_mode & 0o777)
        self.assertEqual(0o700, self.folder.stat().st_mode & 0o777)

    def test_claude_print_hook_exits_before_reading_input_or_opening_the_queue(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli",
                                     "BRAIN_CAPTURE_STATE_DIR": str(self.folder)}), patch("sys.stdin") as stream:
            self.assertEqual(main(["enqueue", "--client", "claude-code"]), 0)
            stream.buffer.read.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_claude_print_rows_in_a_registered_session_are_skipped(self):
        self.path.write_bytes(line(dict(entry("a", "Interactive"), entrypoint="cli")))
        self.register()
        self.assertEqual(1, self.drain()["messages"])

        with self.path.open("ab") as stream:
            stream.write(line(dict(entry("b", "Headless prompt"), entrypoint="sdk-cli")))
            stream.write(line(dict(entry("c", "Headless reply", "assistant"), entrypoint="sdk-cli")))
            stream.write(line(dict(entry("d", "Interactive again"), entrypoint="cli")))
        self.make_due()
        self.assertEqual(1, self.drain()["messages"])
        self.assertEqual(["Interactive", "Interactive again"],
                         [payload["messages"][0]["text"] for _, payload in self.sends])

    def test_partial_tail_replay_rotation_and_rewrite(self):
        a, b = entry("a", "Caffè"), entry("b", "🧠", "assistant")
        self.path.write_bytes(line(a) + line(b)[:-2])
        self.register()
        self.assertEqual(1, self.drain()["messages"])
        with self.path.open("ab") as stream:
            stream.write(line(b)[-2:])
        self.register()
        self.assertEqual(1, self.drain()["messages"])
        self.assertEqual(["Caffè", "🧠"], [p["messages"][0]["text"] for _, p in self.sends])
        self.path.rename(self.logs / "rotated")
        self.path.write_bytes(line(a) + line(b) + line(entry("c", "one more")))
        self.register()
        self.assertEqual(1, self.drain()["messages"])
        self.path.write_bytes(line(entry("d", "edited")) + line(b))  # same inode, different prefix
        self.register()
        self.assertEqual(1, self.drain()["messages"])
        self.register()
        self.assertEqual(0, self.drain()["messages"])

    def test_offline_outbox_retries_with_same_key_after_auth_rotation(self):
        self.path.write_bytes(line(entry("a", "Hello")) + line(entry("b", "Hi", "assistant")))
        self.register()
        calls = []
        def disconnected(url, token, key, payload):
            calls.append((key, payload))
            raise RuntimeError("offline")
        report = self.drain(send=disconnected)
        self.assertEqual((1, 1, 2), (report["failed"], report["pending_batches"], report["messages"]))
        self.path.unlink()  # Outbox survives the native client cleaning up.
        self.make_due()
        self.token.write_text("rotated")
        def recovered(url, token, key, payload):
            self.assertEqual(token, "rotated")
            calls.append((key, payload))
        self.assertEqual(1, self.drain(send=recovered)["delivered"])
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(["Hello", "Hi"], [m["text"] for m in calls[1][1]["messages"]])
        self.assertEqual(0, self.drain()["pending_batches"])

    def test_denies_outside_root_symlink_and_withdrawn_client(self):
        secret = self.root / "outside.jsonl"
        secret.write_bytes(line(entry("x", "private fake")))
        self.path.symlink_to(secret)
        self.register()
        self.assertEqual(1, self.drain()["failed"])
        self.assertFalse(self.sends)
        self.path.unlink()
        self.path.write_bytes(line(entry("a", "Allowed")))
        self.register()
        self.drain(send=lambda *_: (_ for _ in ()).throw(RuntimeError("offline")))
        self.make_due()
        self.setup_config([])
        self.assertEqual(1, self.drain()["pending_batches"])
        self.assertFalse(self.sends)
        self.setup_config([str(self.logs)])
        self.make_due()
        self.assertEqual(1, self.drain()["delivered"])
        enqueue("claude-code", {**self.envelope, "transcript_path": str(secret)}, self.folder)
        self.assertEqual(0, self.drain()["messages"])

    def test_large_turn_is_fragmented_and_bad_rows_accounted(self):
        text = "🧠" * 28000
        self.path.write_bytes(b"not-json\n" + line(entry("huge", text)))
        self.register()
        report = self.drain()
        self.assertEqual((1, 1), (report["messages"], report["skipped_lines"]))
        all_parts = [m for _, batch in self.sends for m in batch["messages"]]
        self.assertEqual(text, "".join(m["text"] for m in all_parts))
        self.assertEqual([1, 2, 3, 4], [m["part"] for m in all_parts])
        self.assertEqual(1, len({m["id"] for m in all_parts}))
        self.assertTrue(all(len(json.dumps(batch).encode()) < 128 * 1024 for _, batch in self.sends))

    def test_filters_before_fragmentation_and_before_storing_in_outbox(self):
        token = "ghp_" + "X" * 36
        prefix = "A" * 7995 + " "
        self.path.write_bytes(line(entry("secret", prefix + token + " this is kept")))
        self.register()
        self.drain(send=lambda *_: (_ for _ in ()).throw(RuntimeError("offline")))

        with closing(connect(self.folder)) as db:
            stored = db.execute("SELECT payload FROM outbox").fetchone()[0]
        self.assertNotIn(token, stored)
        self.make_due()
        self.assertEqual(1, self.drain()["delivered"])
        payload = self.sends[0][1]
        self.assertNotIn(REDACTED_OUTBOX, payload)
        self.assertEqual("".join(p["text"] for p in payload["messages"]),
                         prefix + "[REDACTED] this is kept")

    def test_migrates_pending_batches_and_filters_incomplete_turns(self):
        self.register()
        token = "ghp_" + "X" * 36
        first = {"id": "split", "role": "user", "part": 1, "parts": 2, "text": "Before " + token[:8]}
        second = {**first, "part": 2, "text": token[8:] + " after"}
        incomplete = {"id": "partial", "role": "user", "part": 2, "parts": 2, "text": "unknown suffix"}
        clean = {"id": "clean", "role": "user", "part": 1, "parts": 1, "text": "Caffè"}
        with closing(connect(self.folder)) as db, db:
            session_key = db.execute("SELECT id FROM sessions").fetchone()[0]
            for key, messages in (("current-a", [first]), ("current-b", [second, incomplete]), ("stable", [clean])):
                data = {"version": 1, "client": "claude-code", "session_id": "session-1", "messages": messages}
                db.execute("INSERT INTO outbox(session_key,delivery_key,payload) VALUES(?,?,?)",
                           (session_key, key, json.dumps(data)))
        self.assertEqual(3, self.drain()["delivered"])
        self.assertEqual(["current-a-redacted", "current-b-redacted", "stable"],
                         [key for key, _ in self.sends])
        recorded = [message for _, payload in self.sends for message in payload["messages"]]
        self.assertEqual(recorded[0]["text"] + recorded[1]["text"], "Before [REDACTED] after")
        self.assertEqual(recorded[2]["text"], "[REDACTED]")
        self.assertEqual(recorded[3]["text"], "Caffè")

    def test_oversized_record_does_not_consume_following_lines(self):
        with patch("secondbrain.agent_capture_worker.MAX_LINE_BYTES", 512):
            self.path.write_bytes(b"[" + b" " * 2048 + b"]\n" + line(entry("next", "after")))
            self.register()
            report = self.drain()
        self.assertEqual((1, 1), (report["messages"], report["skipped_lines"]))
        self.assertEqual("after", self.sends[0][1]["messages"][0]["text"])

    def test_rejects_non_private_worker_credentials_and_settings(self):
        self.path.write_bytes(line(entry("msg", "text")))
        self.register()
        self.config.chmod(0o644)
        with self.assertRaises(ValueError):
            self.drain()
        self.config.chmod(0o600)
        self.token.chmod(0o644)
        self.assertEqual(1, self.drain()["pending_batches"])
        self.assertFalse(self.sends)

    def test_codex_hook_through_real_sender_stores_once_after_lost_ack(self):
        import hashlib
        from http.server import ThreadingHTTPServer
        import threading
        from test_agent_capture_mcp import Endpoint

        server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        server.requests = []
        committed = {}
        def store(request):
            args = request["params"]["arguments"]
            key, payload = args["key"], args["payload"]
            previous = committed.setdefault(key, payload)
            self.assertEqual(previous, payload)
            evidence = "mcp/" + "a" * 64 + "/" + hashlib.sha256(key.encode()).hexdigest()
            receipt = {"evidence_id": evidence, "path": evidence + "/capture.json",
                       "sha": "c" * 40, "created": False}
            if len(server.requests) == 1:
                return 503, {}, {}  # Server saved the first batch and lost its response.
            return 200, {"jsonrpc": "2.0", "id": request["id"], "result": {
                "resultType": "complete", "content": [{"type": "text", "text": json.dumps(receipt)}]}}, {}
        server.reply = store
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        opts = json.loads(self.config.read_text())
        opts["roots"] = {"codex": [str(self.logs)]}
        opts["mcp_url"] = f"http://127.0.0.1:{server.server_port}/mcp"
        self.config.write_text(json.dumps(opts))
        events = [
            {"type": "event_msg", "payload": {"type": "user_message",
                                               "message": "A visible prompt " + "ghp_" + "X" * 36}},
            {"type": "response_item", "payload": {"type": "reasoning", "text": "excluded"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "A visible reply"}},
        ]
        self.path.write_bytes(b"".join(line(event) for event in events))
        self.assertTrue(enqueue("codex", self.envelope, self.folder))
        self.assertEqual(1, drain(self.config, self.folder)["pending_batches"])
        self.make_due()
        self.assertEqual(0, drain(self.config, self.folder)["pending_batches"])
        self.assertEqual(1, len(committed))
        rows = next(iter(committed.values()))["messages"]
        self.assertEqual(["A visible prompt [REDACTED]", "A visible reply"], [row["text"] for row in rows])
