"""Optional, local reproduction of the compiler fixtures on Apple silicon."""
import argparse
import ctypes
import hashlib
import itertools
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
META = json.loads((ROOT / "benchmarks/data/inputs.json").read_text())
POLICY = ["/usr/sbin/taskpolicy", "-c", "utility", "/usr/bin/nice", "-n", "10"]
MODES = ["parallel", "macslim", "serial"]
MANIFEST = """// swift-tools-version: 6.0
import PackageDescription
let package = Package(name: "ProbeKit", platforms: [.macOS("26.0")],
    products: [.library(name: "ProbeKit", targets: ["ProbeKit"])],
    targets: [.target(name: "ProbeKit", path: "Sources/SwabbleCore")])
"""


def capture(*args):
    return subprocess.check_output(args, text=True).strip()


def check_sources(source, work):
    """Copy only the eight checked files. Never evaluate the source checkout's manifest."""
    for name, expected in META["files"].items():
        data = (source / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit("Input differs from the recorded revision: " + name)
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_bytes(data)


def sample(lib, jobs):
    """Sum a single sample of live process-tree footprint, including wrappers."""
    pending = [job.pid for job in jobs if job.poll() is None]
    seen = set()
    total = frontends = 0
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        children = (ctypes.c_int * 128)()
        count = lib.proc_listchildpids(pid, ctypes.byref(children), ctypes.sizeof(children))
        if count > 0:
            pending.extend(children[:count])
        # rusage_info_v2 is a 16-byte UUID and 18 uint64_t fields on arm64.
        usage = (ctypes.c_uint64 * 20)()
        if lib.proc_pid_rusage(pid, 2, ctypes.byref(usage)) == 0:
            total += usage[9]  # ri_phys_footprint at byte 72
            name = ctypes.create_string_buffer(256)
            if lib.proc_name(pid, name, 256) > 0 and name.value == b"swift-frontend":
                frontends += 1
    return total, frontends


def run_pair(mode, commands, work, env, lib=None):
    if capture("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level") != "1":
        raise SystemExit("Stopped before the next pair because memory pressure is elevated")
    prefix = POLICY
    if mode == "macslim":
        prefix = POLICY + ["/usr/bin/python3", str(ROOT / "macslim"), "run", "--slot",
                           "compile-test", "--wait", "30" if lib else "45", "--"]
    jobs = []
    logs = []
    peak = frontends = samples = 0
    start = time.monotonic()

    def launch(index):
        log = (work / f"job-{index}.log").open("wb")
        logs.append(log)
        jobs.append(subprocess.Popen(prefix + commands[index], env=env, cwd=work,
                                     stdout=log, stderr=subprocess.STDOUT))

    try:
        launch(0)
        if mode != "serial":
            launch(1)
        if lib:
            while True:
                size, count = sample(lib, jobs)
                peak, frontends = max(peak, size), max(frontends, count)
                samples += 1
                if all(job.poll() is not None for job in jobs):
                    if len(jobs) == 2:
                        break
                    launch(1)
                time.sleep(0.02)
        else:
            for job in jobs:
                job.wait()
    finally:
        for job in jobs:
            job.wait()
        for log in logs:
            log.close()
    result = dict(mode=mode, seconds=round(time.monotonic() - start, 4 if lib else 3),
                  exits=[job.returncode for job in jobs])
    if any(result["exits"]):
        raise SystemExit(f"Build failure, exit codes {result['exits']}")
    if lib:
        if not peak:
            raise SystemExit("Sampling unavailable")
        result.update(peak_MiB=round(peak / 1048576, 2), simultaneous_frontends=frontends, samples=samples)
    else:
        output = [(work / f"job-{i}.log").read_bytes() for i in range(2)]
        result.update(builds_succeeded=sum(b"** BUILD SUCCEEDED **" in log for log in output),
                      database_locked=sum(b"database is locked" in log for log in output))
    return result


def swift(work, env):
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    cmd = [capture("xcrun", "--find", "swiftc"), "-swift-version", "6", "-target", "arm64-apple-macosx26.0",
           "-sdk", capture("xcrun", "--sdk", "macosx", "--show-sdk-path"), "-O", "-whole-module-optimization",
           "-parse-as-library", "-module-name", "Swabble", "-module-cache-path", str(work / "cache"),
           "-emit-object", *sorted(META["files"])]
    outputs = ["build-0.o", "build-1.o"]
    commands = [cmd + ["-o", name] for name in outputs]
    baseline = None
    for block, order in enumerate([("serial", "macslim"), *itertools.permutations(MODES)]):
        for mode in order:
            for name in outputs:
                (work / name).unlink(missing_ok=True)
            result = run_pair(mode, commands, work, env, lib)
            hashes = [hashlib.sha256((work / name).read_bytes()).hexdigest() for name in outputs]
            if baseline is not None and hashes != baseline:
                raise SystemExit("Object hash changed for the same output filename")
            baseline = hashes
            if block:
                print(json.dumps(dict(block=block, **result, objects=hashes)), flush=True)


def xcode(work, env):
    (work / "Package.swift").write_text(MANIFEST)
    cmd = ["/usr/bin/xcodebuild", "-scheme", "ProbeKit", "-destination", "platform=macOS,arch=arm64",
           "-jobs", "1", "-derivedDataPath", "./DerivedData", "-disableAutomaticPackageResolution",
           "-skipPackageUpdates", "COMPILER_INDEX_STORE_ENABLE=NO", "COMPILATION_CACHE_ENABLE_CACHING=NO",
           "CODE_SIGNING_ALLOWED=NO", "build"]
    stamp = work / "Sources/SwabbleCore/Stamp.swift"
    for i in range(2):
        if i:
            stamp.write_text("public let probeVersion = 1\n")
        subprocess.run(([] if i else POLICY) + cmd, check=True, env=env, cwd=work,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i, mode in enumerate(["parallel", "macslim", "macslim", "parallel", "parallel", "macslim"], 1):
        stamp.write_text(f"public let probeVersion = {i + 1}\n")
        print(json.dumps(dict(pair=i, **run_pair(mode, [cmd, cmd], work, env))), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", choices=["check", "swift", "xcode"])
    parser.add_argument("swabble", type=Path, help="directory containing the pinned Sources/SwabbleCore")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="macslim-build-") as directory:
        work = Path(directory)
        check_sources(args.swabble, work)
        if args.fixture == "check":
            print("All eight source files match. No build requested.")
            return
        home = work / "home"
        home.mkdir(mode=0o700)
        env = {**os.environ, "HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        (swift if args.fixture == "swift" else xcode)(work, env)


if __name__ == "__main__":
    main()
