"""Run two offline fixtures which require the same IPv4 loopback port."""
from collections import Counter
import errno
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading

PYTHON = sys.executable
HERE = Path(__file__).resolve()
CLI = HERE.parents[1] / "macslim"
BARRIER = """import os,sys
print('ready', flush=True)
sys.stdin.readline()
os.execv(sys.argv[1], sys.argv[1:])
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"fixture-ok")


def fixture(port):
    try:
        app = HTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            return 48
        raise
    with app:
        thread = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            for _ in range(25):
                conn = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    conn.request("GET", "/health")
                    response = conn.getresponse()
                    if response.status != 200 or response.read() != b"fixture-ok":
                        raise RuntimeError("unexpected loopback response")
                finally:
                    conn.close()
        finally:
            app.shutdown()
            thread.join(timeout=2)
    return 0


def pair(wrapped):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = str(free.getsockname()[1])
    command = [PYTHON, str(HERE), "--fixture", port]
    if wrapped:
        command = [PYTHON, str(CLI), "run", "--slot", "demo-http", "--wait", "5", "--"] + command
    with tempfile.TemporaryDirectory() as home:
        env = {**os.environ, "HOME": home}
        jobs = [subprocess.Popen([PYTHON, "-c", BARRIER, *command], env=env, cwd=home, text=True,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE) for _ in range(2)]
        try:
            for job in jobs:
                if job.stdout.readline() != "ready\n":
                    raise RuntimeError("fixture could not prepare")
            for job in jobs:
                job.stdin.write("go\n")
                job.stdin.flush()
            for job in jobs:
                job.communicate(timeout=12)
            return [job.returncode for job in jobs]
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.kill()
                    job.wait()


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        return fixture(int(sys.argv[2]))
    if len(sys.argv) != 1:
        raise SystemExit("usage: python3 benchmarks/port.py")
    results = {"unwrapped": Counter(), "shared": Counter()}
    for i in range(10):
        for mode in (["unwrapped", "shared"] if i % 2 == 0 else ["shared", "unwrapped"]):
            results[mode].update(pair(mode == "shared"))
    for mode, totals in results.items():
        print(json.dumps(dict(mode=mode, passed=totals[0], collisions=totals[48],
                              other=20 - totals[0] - totals[48])))
    return int(results["shared"][0] != 20 or not set(results["unwrapped"]).issubset({0, 48}))


if __name__ == "__main__":
    sys.exit(main())
