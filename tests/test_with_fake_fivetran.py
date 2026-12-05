"""Runs both scripts against a fake local server that imitates the Fivetran calls.

This checks OUR logic only. It does not prove the real Fivetran API accepts these requests.
Run from the repo root:  python -m unittest discover -s tests -v
"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import reconcile_sync  # noqa: E402
import resync  # noqa: E402

SCHEMAS = {"code": "Success", "data": {"schemas": {"public": {"enabled": True, "tables": {
    "Orders": {"enabled": True},
    "customers": {"enabled": False},
    "pg_stat": {"enabled": False, "enabled_patch_settings": {"allowed": False, "reason_code": "SYSTEM_TABLE"}},
}}}}}

REQUESTS = []          # (method, path, body) seen by the fake server
RESYNC_STATUS = [200]  # lets a test make the resync return 409


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else None

    def do_GET(self):
        REQUESTS.append(("GET", self.path, None))
        self._send(200, SCHEMAS)

    def do_PATCH(self):
        REQUESTS.append(("PATCH", self.path, self._body()))
        self._send(200, {"code": "Success"})

    def do_POST(self):
        REQUESTS.append(("POST", self.path, self._body()))
        if RESYNC_STATUS[0] == 409:
            self._send(409, {"code": "Conflict", "message": "sync running"})
        else:
            self._send(200, {"code": "Success"})


def write_yaml(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False)
    f.write(text)
    f.close()
    return f.name


def run(fn, argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


class FakeFivetranTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        os.environ["FIVETRAN_BASE_URL"] = f"http://127.0.0.1:{cls.server.server_port}/v1"
        os.environ["FIVETRAN_API_KEY"] = "k"
        os.environ["FIVETRAN_API_SECRET"] = "s"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        REQUESTS.clear()
        RESYNC_STATUS[0] = 200

    def patches(self):
        return [r for r in REQUESTS if r[0] == "PATCH"]

    def test_plan_changes_nothing(self):
        cfg = write_yaml("connections:\n- id: abc\n  schemas:\n    public:\n      Orders: false\n      customers: true\n")
        code, out = run(reconcile_sync.main, ["--config", cfg])
        self.assertEqual(code, 0)
        self.assertEqual(self.patches(), [])
        self.assertIn("PLAN", out)

    def test_apply_changes_only_what_differs(self):
        cfg = write_yaml("connections:\n- id: abc\n  schemas:\n    public:\n      Orders: true\n      customers: true\n")
        code, _ = run(reconcile_sync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 0)
        self.assertEqual(self.patches(), [("PATCH", "/v1/connections/abc/schemas/public/tables/customers", {"enabled": True})])

    def test_unknown_table_fails_with_case_hint(self):
        cfg = write_yaml("connections:\n- id: abc\n  schemas:\n    public:\n      orders: true\n")
        code, out = run(reconcile_sync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 1)
        self.assertIn("Did you mean public.Orders", out)
        self.assertEqual(self.patches(), [])

    def test_locked_table_fails(self):
        cfg = write_yaml("connections:\n- id: abc\n  schemas:\n    public:\n      pg_stat: true\n")
        code, out = run(reconcile_sync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 1)
        self.assertIn("SYSTEM_TABLE", out)
        self.assertEqual(self.patches(), [])

    def test_resync_dry_run_sends_nothing(self):
        cfg = write_yaml("connection_id: abc\nscope:\n  public:\n    - Orders\n")
        code, out = run(resync.main, ["--config", cfg])
        self.assertEqual(code, 0)
        self.assertIn("Dry run", out)
        self.assertFalse([r for r in REQUESTS if r[0] == "POST"])

    def test_resync_apply_sends_scope(self):
        cfg = write_yaml("connection_id: abc\nscope:\n  public:\n    - Orders\n")
        code, _ = run(resync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 0)
        self.assertIn(("POST", "/v1/connections/abc/resync", {"scope": {"public": ["Orders"]}}), REQUESTS)

    def test_resync_conflict_returns_error(self):
        RESYNC_STATUS[0] = 409
        cfg = write_yaml("connection_id: abc\nscope:\n  public:\n    - Orders\n")
        code, out = run(resync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 1)
        self.assertIn("409", out)

    def test_resync_unknown_table_blocks_before_sending(self):
        cfg = write_yaml("connection_id: abc\nscope:\n  public:\n    - Nope\n")
        code, _ = run(resync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 1)
        self.assertFalse([r for r in REQUESTS if r[0] == "POST"])

    def test_resync_empty_scope_rejected(self):
        cfg = write_yaml("connection_id: abc\nscope: {}\n")
        code, _ = run(resync.main, ["--config", cfg, "--apply"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
