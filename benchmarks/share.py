"""Reproduce sharing across four local clients using a disposable Python zipapp."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / "macslim")]
CLIENTS = 4
# Hold the first invocation until every client has had time to register.
# This delay creates overlap; the result of interest is the invocation count.
BUILD = """from pathlib import Path
import time, zipapp
with Path("count").open("a") as log:
    log.write("launch\\n")
if len(Path("count").read_text().splitlines()) == 1:
    time.sleep(1)
zipapp.create_archive("src", "demo.tmp")
Path("demo.tmp").replace("demo.pyz")
"""


def trial(mode):
    with tempfile.TemporaryDirectory() as path:
        home = Path(path)
        env = dict(os.environ, HOME=path)
        src = home / "src"
        src.mkdir()
        main = src / "__main__.py"
        main.write_text("print('ok')\n")
        key = hashlib.sha256(main.read_bytes()).hexdigest()
        args = ["run", "--slot", "example"] if mode == "queue" else [
            "share", "--key", key, "--output", "demo.pyz"
        ]
        command = CLI + args + ["--wait", "15", "--", sys.executable, "-c", BUILD]
        processes = []
        try:
            for _ in range(CLIENTS):
                processes.append(subprocess.Popen(command, cwd=home, env=env,
                                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE))
            results = [p.communicate(timeout=20) for p in processes]
            if any(p.returncode for p in processes):
                raise RuntimeError(results)
        finally:
            for p in processes:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=5)

        launches = len((home / "count").read_text().splitlines())
        joined = sum(b"joined active build" in err for _, err in results)
        output = subprocess.check_output([sys.executable, "demo.pyz"], cwd=home, env=env)
        if (launches, joined) != ((4, 0) if mode == "queue" else (1, 3)) or output != b"ok\n":
            raise RuntimeError(f"Unexpected results: {launches} launches, {joined} joins, {output!r}")
        print(f"{mode:5}  {CLIENTS} callers  {launches} builds  {joined} joins  verified output")


if __name__ == "__main__":
    for name in ("queue", "share"):
        trial(name)
