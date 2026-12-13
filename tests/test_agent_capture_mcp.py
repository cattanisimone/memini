"""Run capture requests through a synthetic HTTP endpoint. No service credentials."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest

from secondbrain.agent_capture_mcp import META, VERSION, send_capture


class Endpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers, request))
        status, body, extra = self.server.reply(request)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(json.dumps(body).encode("utf-8"))

    def log_message(self, fmt, *args):
        pass


class CaptureMcpTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        self.server.requests = []
        self.server.reply = self.success
        self.url = f"http://127.0.0.1:{self.server.server_port}/private/mcp"
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)

    def success(self, req):
        key = req["params"]["arguments"]["key"]
        evidence = "mcp/" + "a" * 64 + "/" + hashlib.sha256(key.encode()).hexdigest()
        record = {"evidence_id": evidence, "path": evidence + "/capture.json",
                  "created": len(self.server.requests) == 1, "sha": "c" * 40}
        return 200, {"jsonrpc": "2.0", "id": req["id"], "result": {
            "resultType": "complete", "content": [{"type": "text", "text": json.dumps(record)}]}}, {}

    def send(self):
        send_capture(self.url, "fixture-token", "stable-key", {"text": "Résumé"})

    def test_create_and_replay_bind_wire_headers_and_payload(self):
        self.send()
        self.send()
        self.assertEqual(len(self.server.requests), 2)
        path, headers, request = self.server.requests[0]
        self.assertEqual(path, "/private/mcp")
        self.assertEqual(headers["Authorization"], "Bearer fixture-token")
        self.assertEqual(headers["Mcp-Method"], request["method"])
        self.assertEqual(headers["Mcp-Name"], "capture")
        self.assertEqual(headers["MCP-Protocol-Version"], VERSION)
        self.assertEqual(request["params"]["_meta"],
                         {META + "protocolVersion": VERSION, META + "clientCapabilities": {}})
        self.assertEqual(request["params"]["arguments"], {
            "kind": "conversation", "key": "stable-key", "payload": {"text": "Résumé"}})
        self.assertEqual(self.server.requests[1][2], request)

    def test_redirect_never_receives_token_or_body(self):
        self.server.reply = lambda req: (307, None, {"Location": self.url + "-elsewhere"})
        with self.assertRaisesRegex(RuntimeError, r"HTTP 307"):
            self.send()
        self.assertEqual([x[0] for x in self.server.requests], ["/private/mcp"])

    def test_no_acknowledgment_on_errors_or_wrong_receipts(self):
        def changed(req, case):
            code, reply, headers = self.success(req)
            if case == "rpc":
                reply["error"] = {"code": 12, "message": "secret from server"}
            elif case == "tool":
                reply["result"]["isError"] = True
            elif case == "id":
                reply["id"] = req["id"] + "-wrong"
            elif case == "status":
                code = 401
            else:
                item = reply["result"]["content"][0]
                record = json.loads(item["text"])
                record[case] = "secret from server"
                item["text"] = json.dumps(record)
            return code, reply, headers

        for case in ("rpc", "tool", "id", "status", "sha", "created", "path", "evidence_id"):
            with self.subTest(case=case):
                self.server.reply = lambda req: changed(req, case)
                with self.assertRaises(RuntimeError) as caught:
                    self.send()
                self.assertNotIn("secret", str(caught.exception))
                self.assertNotIn("fixture-token", str(caught.exception))
                self.assertNotIn("Résumé", str(caught.exception))

    def test_validation_precedes_network(self):
        for url in ("http://example.test/mcp", self.url + "?token=private",
                    "https://name:password@example.test/mcp"):
            with self.assertRaisesRegex(RuntimeError, "Invalid MCP URL"):
                send_capture(url, "t", "k", {})
        with self.assertRaisesRegex(RuntimeError, "256 KiB"):
            send_capture(self.url, "t", "k", {"text": "x" * (256 * 1024)})
        with self.assertRaisesRegex(RuntimeError, "invalid MCP capture token"):
            send_capture(self.url, "t\r\nX-Test: bad", "k", {})
        self.assertEqual(self.server.requests, [])
