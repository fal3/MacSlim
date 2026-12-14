import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / "macslim"
tool = runpy.run_path(str(CLI))


class SlotTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, HOME=home.name)
        env.start()
        self.addCleanup(env.stop)

    def inject(self, exception, failures):
        real_open = os.open
        attempts = []

        def race(name, flags, mode=0o777, **kw):
            if name == "contend.lock":
                attempts.append((flags, mode, kw["dir_fd"]))
                if len(attempts) <= failures:
                    raise exception
            return real_open(name, flags, mode, **kw)

        with patch("os.open", side_effect=race):
            if exception is FileNotFoundError and failures < 4:
                with tool["slot"]("contend", 1):
                    self.assertTrue((tool["lock_root"]() / "contend.lock").is_file())
            else:
                with self.assertRaises(exception), tool["slot"]("contend", 1):
                    self.fail("acquired an unsafe or missing file")
        self.assertEqual(len(set(attempts)), 1)
        self.assertTrue(attempts[0][0] & os.O_NOFOLLOW)
        self.assertEqual(attempts[0][1], 0o600)
        return len(attempts)

    def test_transient_first_create(self):
        self.assertEqual(self.inject(FileNotFoundError, 2), 3)

    def test_permanent_missing_is_bounded(self):
        self.assertEqual(self.inject(FileNotFoundError, 5), 4)

    def test_access_errors_are_not_retried(self):
        self.assertEqual(self.inject(PermissionError, 1), 1)

    def test_two_fresh_processes_create_one_lock(self):
        script = """
import runpy, sys, time, os
slot = runpy.run_path(sys.argv[1])['slot']
print('ready', flush=True)
sys.stdin.readline()
with slot("contend", 2):
    with open(os.path.join(os.environ["HOME"], "active"), "x"):
        time.sleep(0.03)
    os.unlink(os.path.join(os.environ["HOME"], "active"))
"""
        jobs = [subprocess.Popen([sys.executable, "-c", script, str(CLI)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True) for _ in range(2)]
        try:
            for process in jobs:
                self.assertEqual(process.stdout.readline(), "ready\n")
            for process in jobs:
                process.stdin.write("start\n")
                process.stdin.flush()
            for process in jobs:
                _, err = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, err)
        finally:
            for process in jobs:
                if process.poll() is None:
                    process.kill()
                    process.wait()
