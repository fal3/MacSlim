"""Recompute the Mac mini medians from the local data files, without launching a build."""
import csv
from decimal import Decimal
import hashlib
from itertools import permutations
import json
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parent / "data"
MODES = ("parallel", "macslim", "serial")


def read(name):
    with (DATA / name).open(newline="") as table:
        return list(csv.DictReader(table))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def report_ios():
    trials = read("ios-builds.csv")
    require(len(trials) == 10, "expected eight warm groups and two rebuild groups")
    for mode, launches in (("queue", 4), ("share", 1)):
        for condition, count in (("warm", 4), ("rebuild", 1)):
            rows = [r for r in trials if r["mode"] == mode and r["condition"] == condition]
            require(sorted(int(r["trial"]) for r in rows) == list(range(1, count + 1)),
                    "missing or repeated iOS group")
            for row in rows:
                require(int(row["requests"]) == int(row["successful"]) == 4
                        and int(row["xcode_launches"]) == launches
                        and int(row["joined"]) == 4 - launches
                        and int(row["swift_files"]) == (0 if condition == "warm" else 1644)
                        and Decimal(row["seconds"]) > 0, "invalid iOS group")
            seconds = median(Decimal(r["seconds"]) for r in rows)
            timing = f"median {seconds:.2f} s" if count > 1 else f"single observation {seconds:.3f} s"
            print(f"iOS {condition} {mode}: {launches} Xcode launches per group, {timing}")


def main():
    inputs = json.loads((DATA / "inputs.json").read_text())
    digest = hashlib.sha256((DATA.parents[1] / "macslim").read_bytes()).hexdigest()
    for label, key in (("iOS sharing", "sharing_cli"), ("Historical slots", "macslim")):
        match = "matches" if digest == inputs[key] else "differs from"
        print(f"{label}: current CLI {match} measured SHA-256")
    report_ios()
    swift = read("swift.csv")
    order = [(str(i), mode) for i, block in enumerate(permutations(MODES), 1) for mode in block]
    require([(row["block"], row["mode"]) for row in swift] == order, "incomplete Swift trial order")
    for row in swift:
        require(int(row["samples"]) > 0 and Decimal(row["peak_MiB"]) > 0 and Decimal(row["seconds"]) > 0,
                "invalid Swift measurement")
    for mode in MODES:
        rows = [row for row in swift if row["mode"] == mode]
        seconds = median(Decimal(row["seconds"]) for row in rows)
        mib = median(Decimal(row["peak_MiB"]) for row in rows)
        counts = sorted({int(row["simultaneous_frontends"]) for row in rows})
        print(f"Swift {mode}: {len(rows)} pairs, {mib} MiB, {seconds:.3f} s, max frontends per pair {counts}")
    xcode = read("xcode.csv")
    expected = ["parallel", "macslim", "macslim", "parallel", "parallel", "macslim"]
    require([row["mode"] for row in xcode] == expected, "incomplete Xcode trial order")
    for mode in MODES[:2]:
        rows = [row for row in xcode if row["mode"] == mode]
        seconds = median(Decimal(row["seconds"]) for row in rows)
        passed = sum(int(row["builds_succeeded"]) for row in rows)
        locked = sum(int(row["database_locked"]) for row in rows)
        print(f"Xcode {mode}: {passed}/{len(rows) * 2} builds, {seconds:.3f} s, {locked} database errors")


if __name__ == "__main__":
    main()
