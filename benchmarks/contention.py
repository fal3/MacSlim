#!/usr/bin/env python3
"""Synthetic local coordination checks. Uses only disposable, sleeping child jobs."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
WORK = r"""
import json, os, sys, time
# Python 3.9 on macOS has process-relative monotonic_ns origins.
begin = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
time.sleep(float(sys.argv[1]))
print(json.dumps([begin, time.clock_gettime_ns(time.CLOCK_MONOTONIC)]))
"""
RACE = r"""
import os, runpy, time, sys
slot = runpy.run_path(sys.argv[1])["slot"]
print("ready", flush=True)
sys.stdin.readline()
exclusive = sys.argv[2] == "exclusive"
with slot("cold" if exclusive else "contend", 3 if exclusive else 2):
    if exclusive:
        with open("exclusive", "x"):
            time.sleep(0.03)
        os.unlink("exclusive")
    else:
        time.sleep(0.03)
"""


def pair(commands, barrier=False):
    with tempfile.TemporaryDirectory() as directory:
        env = {**os.environ, "HOME": directory}
        begin = time.monotonic_ns()
        procs = [subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=env, cwd=directory, text=True) for cmd in commands]
        try:
            if barrier:
                for proc in procs:
                    if proc.stdout.readline() != "ready\n":
                        raise SystemExit("fixture failed before contention")
                for proc in procs:
                    proc.stdin.write("run\n")
                    proc.stdin.flush()
            results = []
            for proc in procs:
                out, err = proc.communicate(timeout=12)
                results.append((proc.returncode, out, "FileNotFoundError" in err and ".lock" in err))
            return results, (time.monotonic_ns() - begin) / 1e6
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, default=ROOT / "macslim")
    p.add_argument("--races", type=int, default=25)
    p.add_argument("--pairs", type=int, default=3)
    p.add_argument("--exclusive", action="store_true", help="also check exclusive entry with a marker file")
    args = p.parse_args()
    if args.races < 0 or args.pairs < 0 or not args.cli.is_file():
        p.error("provide an existing CLI and nonnegative trial counts")
    cli = [sys.executable, str(args.cli.resolve())]
    trial = [sys.executable, "-c", RACE, cli[1], "exclusive" if args.exclusive else "sleep"]
    print(json.dumps(dict(macOS=platform.mac_ver()[0], arch=platform.machine(), python=platform.python_version())))
    errors = missing = successes = 0
    for _ in range(args.races):
        results, _ = pair([trial, trial], barrier=True)
        successes += int(all(rc == 0 for rc, _, _ in results))
        errors += sum(rc != 0 for rc, _, _ in results)
        missing += sum(enoent for _, _, enoent in results)
    print(json.dumps(dict(fresh_home_pairs=args.races, passed_pairs=successes,
                          failed_processes=errors, missing_lock=missing)), flush=True)
    work = [sys.executable, "-c", WORK, "0.30"]
    for mode, prefix in (("unwrapped", []), ("shared", cli + ["run", "--slot", "same", "--"])):
        for index in range(args.pairs):
            results, elapsed = pair([prefix + work, prefix + work])
            if any(rc != 0 for rc, _, _ in results):
                raise SystemExit("a child failed")
            (a, b), (c, d) = (json.loads(out) for _, out, _ in results)
            overlap = max(0, min(b, d) - max(a, c))
            print(json.dumps(dict(mode=mode, pair=index + 1, overlap_ms=round(overlap / 1e6, 3),
                                  wall_ms=round(elapsed, 3), peak=2 if overlap else 1)), flush=True)
            if mode == "shared" and overlap:
                raise SystemExit("overlapping jobs in one slot")
    return int(errors != 0)


if __name__ == "__main__":
    sys.exit(main())
