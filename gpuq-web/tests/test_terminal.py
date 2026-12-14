"""Exercise the CLI as a separate process with a local, deterministic API."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import threading
import unittest


CLI = Path(__file__).resolve().parents[1] / "scripts/gpuq-web"


class Terminal(unittest.TestCase):
    def run_cli(self, reply, *args):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                code, tag, record = reply(self.path, self.headers.get("If-None-Match"))
                self.send_response(code)
                self.send_header("ETag", tag)
                self.end_headers()
                if code != 304:
                    self.wfile.write(json.dumps(record).encode())

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                return subprocess.check_output(
                    [sys.executable, CLI, "--api-url", url, *args], text=True,
                    env=dict(os.environ, no_proxy="127.0.0.1"), timeout=10)
            finally:
                server.shutdown()
                thread.join()

    def test_watch_skips_unchanged_and_exits_when_complete(self):
        calls = []

        def reply(path, previous):
            calls.append((path, previous))
            if len(calls) == 2:
                return 304, '"one"', None
            n = 1 if len(calls) == 1 else 2
            return 200, ('"one"' if n == 1 else '"two"'), {
                "id": 7, "revision": str(n), "experiment": "demo",
                "applicable": 2, "completed": n, "states": {"completed": n}}

        output = self.run_cli(reply, "progress", "7", "--watch", "--interval", "1", "--json")
        self.assertEqual([json.loads(line)["completed"] for line in output.splitlines()], [1, 2])
        self.assertEqual(calls, [("/api/v2/runs/7/progress", v) for v in (None, '"one"', '"one"')])

    def test_ledger_separates_axes_and_skips_old_snapshots(self):
        paths = []

        def reply(path, previous):
            paths.append(path)
            return 200, '"index"', [
                dict(id=i, family=f, current=i != 1, experiment="sweep", axes=[f])
                for i, f in ((4, "seed"), (3, "method"), (2, "method"), (1, "seed"))]

        output = self.run_cli(reply, "ledger", "--project", "Lab A", "--current")
        self.assertIn("activity=1", paths[0])
        self.assertEqual([(e["latest_run"], e["current_runs"]) for e in json.loads(output)],
                         [(4, 1), (3, 2)])

    def test_watch_shows_measured_zero_and_step(self):
        def reply(path, previous):
            done = int(previous is not None)
            return 200, f'"{done}"', {
                "id": 7, "revision": str(done), "experiment": "ablation",
                "applicable": 1, "completed": done, "states": {"completed": done},
                "active": [] if done else [dict(stage="train", job=8, current=0, total=10, unit="step")]}
        output = self.run_cli(reply, "progress", "7", "--watch", "--interval", "1")
        self.assertIn("train#8 0/10 step", output)
