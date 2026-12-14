"""Fixtures contain names and identifiers that must never get printed."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch

tool = runpy.run_path(str(Path(__file__).resolve().parents[1] / "macslim"))


class StatusTests(unittest.TestCase):
    def snapshot(self, replies, args=("--json",)):
        out, err = StringIO(), StringIO()
        with patch("subprocess.run", side_effect=replies) as run, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(tool["main"](["status", *args]), 0)
        for invoke in run.call_args_list:
            self.assertIs(invoke.kwargs["check"], True)
            self.assertLessEqual(invoke.kwargs["timeout"], 5)
            self.assertEqual(invoke.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(err.getvalue(), "")
        return out.getvalue(), [args[0][0] for args in run.call_args_list]

    @staticmethod
    def reply(data):
        return subprocess.CompletedProcess([], 0, stdout=data.encode())

    def test_only_counts_and_pressure_leave_the_probes(self):
        sims = {"devices": {
            "some-private-runtime": [{"state": "Shutdown"}, {"state": "Booted", "name": "do-not-print"}],
            "another-runtime": [{"state": "Booted", "udid": "do-not-print"}],
        }}
        output, argv = self.snapshot([
            self.reply("  xcodebuild  \nprivate-agent\nxcodebuild-helper\nxcodebuild\n"),
            self.reply(json.dumps(sims)), self.reply("2\n")
        ])
        self.assertEqual(json.loads(output), {
            "booted_simulators": 2, "xcodebuild_processes": 2, "memory_pressure": "warning"
        })
        self.assertEqual(argv, [
            ["/bin/ps", "-axo", "ucomm="],
            ["/usr/bin/xcrun", "simctl", "list", "devices", "booted", "--json"],
            ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
        ])
        self.assertNotIn("private", output)
        self.assertNotIn("do-not-print", output)

    def test_unavailable_is_not_zero_and_errors_are_redacted(self):
        output, _ = self.snapshot([
            FileNotFoundError("do-not-print"), subprocess.TimeoutExpired(["secret"], 5),
            subprocess.CalledProcessError(1, ["secret"], stderr=b"private"),
        ])
        self.assertEqual(json.loads(output), {
            "booted_simulators": None, "xcodebuild_processes": None, "memory_pressure": None
        })
        output, _ = self.snapshot([self.reply("\n"), self.reply("no device list"), self.reply("8")], ())
        self.assertEqual(output.count("unknown"), 3)

    def test_valid_empty_status(self):
        output, _ = self.snapshot([self.reply("launchd\n"), self.reply('{"devices":{}}'), self.reply("1")], ())
        self.assertEqual(output, "xcodebuild processes: 0\nBooted simulators: 0\nMemory pressure: normal\n")

    def test_partial_status_when_a_simulator_has_invalid_shape(self):
        for devices in (None, ["A"], {"os": "name"}, {"os": [{}]}, {"os": [{"state": False}]}):
            with self.subTest(devices=devices):
                output, _ = self.snapshot([
                    self.reply("xcodebuild\n"), self.reply(json.dumps({"devices": devices})), self.reply("4")
                ])
                self.assertEqual(json.loads(output), {
                    "booted_simulators": None, "xcodebuild_processes": 1, "memory_pressure": "critical"
                })
