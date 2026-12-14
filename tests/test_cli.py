"""Run only our disposable foreground processes, with no real developer tools."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / "macslim"), "run"]


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = {**os.environ, "HOME": str(self.home)}
        self.locks = self.home / "Library" / "Application Support" / "MacSlim" / "slots"

    def invoke(self, *args, stdin=None):
        return subprocess.run(CLI + list(args), capture_output=True, input=stdin,
                              env=self.env, cwd=self.home, text=True, timeout=6)

    def start(self, *args):
        process = subprocess.Popen(CLI + list(args), env=self.env, cwd=self.home,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def cleanup():
            if process.poll() is None:
                process.terminate()
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=3)
        self.addCleanup(cleanup)
        return process

    def wait_for_file(self, name):
        until = time.monotonic() + 5
        while not (self.home / name).exists():
            self.assertLess(time.monotonic(), until, "test child failed to start")
            time.sleep(0.01)

    def owner(self):
        script = """import time, pathlib
pathlib.Path("ready").touch()
end = time.monotonic() + 8
while not pathlib.Path("finish").exists() and time.monotonic() < end:
    time.sleep(.01)
"""
        p = self.start("--", sys.executable, "-c", script)
        self.wait_for_file("ready")
        return p

    def test_passes_arguments_and_streams_literally(self):
        script = "import sys; print(sys.argv[1:]); print(input(), file=sys.stderr)"
        tricky = ["argument with spaces", "$(touch oops)", "", "--slot", "personal"]
        result = self.invoke("--slot", "test", "--", sys.executable, "-c", script, *tricky, stdin="stdin works\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, repr(tricky) + "\n")
        self.assertEqual(result.stderr, "stdin works\n")
        self.assertFalse((self.home / "oops").exists())
        file = self.locks / "test.lock"
        self.assertEqual(file.stat().st_size, 0)
        self.assertEqual(file.stat().st_mode & 0o077, 0)
        self.assertEqual(self.locks.stat().st_mode & 0o077, 0)

    def test_failure_and_immediate_reuse(self):
        result = self.invoke("--", sys.executable, "-c", "raise SystemExit(17)")
        self.assertEqual(result.returncode, 17)
        self.assertEqual(self.invoke("--wait", "0", "--", "/usr/bin/true").returncode, 0)

    def test_command_lookup_failure_does_not_print_paths_or_arguments(self):
        result = self.invoke("--", "./missing-private", "secret")
        self.assertEqual(result.returncode, 127)
        self.assertEqual(result.stderr, "macslim: executable not found\n")
        script = self.home / "private"
        script.write_text("#!/bin/sh\n")
        result = self.invoke("--", str(script))
        self.assertEqual(result.returncode, 126)
        self.assertNotIn("private", result.stderr)

    def test_timeout_for_default_slot_leaves_owner_running(self):
        owner = self.owner()
        for timeout in ("0", "0.06"):
            result = self.invoke("--slot", "simulator", "--wait", timeout, "--", "/usr/bin/touch", "forbidden")
            self.assertEqual(result.returncode, 75)
        self.assertFalse((self.home / "forbidden").exists())
        self.assertIsNone(owner.poll())
        different = self.invoke("--slot", "build", "--wait", "0", "--", "/usr/bin/true")
        self.assertEqual(different.returncode, 0)
        (self.home / "finish").touch()
        self.assertEqual(owner.wait(timeout=5), 0)

    def test_waiter_runs_after_the_owner_releases(self):
        owner = self.owner()
        queued = self.start("--slot", "simulator", "--wait", "4", "--", "/usr/bin/touch", "ran")
        time.sleep(0.15)
        self.assertIsNone(queued.poll())
        self.assertFalse((self.home / "ran").exists())
        (self.home / "finish").touch()
        self.assertEqual(owner.wait(timeout=5), 0)
        self.assertEqual(queued.wait(timeout=5), 0)
        self.assertTrue((self.home / "ran").is_file())

    def test_termination_reaches_own_child_and_frees_slot(self):
        p = self.owner()
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=3), 143)
        self.assertEqual(self.invoke("--wait", "0", "--", "/usr/bin/true").returncode, 0)

    def test_validation_rejects_invalid_names_and_missing_separator(self):
        for bad in ("", "../outside", ".lock", "CI", "one/two", "a" * 64, "a\nb"):
            self.assertEqual(self.invoke("--slot", bad, "--", "/usr/bin/true").returncode, 2)
        for bad in ("nan", "-1", "inf"):
            self.assertEqual(self.invoke("--wait", bad, "--", "/usr/bin/true").returncode, 2)
        for bad in ([], ["--"], ["/usr/bin/true"]):
            self.assertEqual(self.invoke(*bad).returncode, 2)
        self.assertFalse(self.locks.exists())

    def test_unsafe_paths_never_launch_a_command(self):
        self.locks.mkdir(mode=0o700, parents=True)
        original = self.home / "original"
        original.write_text("unchanged")
        original.chmod(0o600)
        lock = self.locks / "simulator.lock"
        for variant in ("symlink", "hardlink", "fifo", "permissive"):
            if variant == "symlink":
                lock.symlink_to(original)
            elif variant == "hardlink":
                os.link(original, lock)
            elif variant == "fifo":
                os.mkfifo(lock, mode=0o600)
            else:
                lock.touch()
                lock.chmod(0o644)
            result = self.invoke("--", "/usr/bin/touch", "launched")
            self.assertEqual(result.returncode, 73, variant)
            self.assertFalse((self.home / "launched").exists())
            self.assertEqual(original.read_text(), "unchanged")
            lock.unlink()
        self.locks.chmod(0o755)
        self.assertEqual(self.invoke("--", "/usr/bin/true").returncode, 73)
        self.locks.rmdir()
        self.locks.symlink_to(self.home)
        self.assertEqual(self.invoke("--", "/usr/bin/true").returncode, 73)
        self.assertFalse((self.home / "simulator.lock").exists())
