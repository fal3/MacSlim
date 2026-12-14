"""Cross-process checks of the opt-in, in-flight build command."""
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest


CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / "macslim"), "share"]
JOB = """import pathlib, sys, time
p = pathlib.Path(sys.argv[1])
with p.with_suffix('.started').open('a') as f:
    f.write("one\\n")
deadline = time.monotonic() + 12
while not pathlib.Path('finish').exists():
    if time.monotonic() > deadline:
        sys.exit(97)
    time.sleep(.01)
if not int(sys.argv[2]):
    p.write_text('ready')
print('owner output')
sys.exit(int(sys.argv[2]))
"""


class ShareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.registry = self.home / "Library" / "Application Support" / "MacSlim" / "shares"
        self.env = dict(os.environ, HOME=temp.name, SECRET_TEST_INPUT="do-not-copy")
        self.addCleanup(self.finish)

    def finish(self):
        (self.home / 'finish').touch()

    def start(self, *, output='build', key='revision-a', code=0, wait='8',
              command=None, cwd=None, env=None):
        argv = CLI + ['--key', key, '--output', str(self.home / output),
                      '--wait', wait, '--']
        argv += command or [sys.executable, '-c', JOB, str(self.home / output), str(code)]
        p = subprocess.Popen(argv, cwd=cwd or self.home, env=env or self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def cleanup():
            self.finish()
            if p.poll() is None:
                p.terminate()
            try:
                p.communicate(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate(timeout=3)
        self.addCleanup(cleanup)
        return p

    def started(self, name='build'):
        until = time.monotonic() + 6
        marker = self.home / (name + '.started')
        while not marker.exists():
            self.assertLess(time.monotonic(), until, 'owner did not start')
            time.sleep(.01)

    def joined(self, p):
        self.assertTrue(select.select([p.stderr], [], [], 5)[0], 'join was not acknowledged')
        self.assertIn('joined active build', p.stderr.readline())

    def result(self, p, code):
        out, err = p.communicate(timeout=8)
        self.assertEqual(p.returncode, code, err)
        return out, err

    def test_simultaneous_requests_execute_once_then_later_request_runs_again(self):
        jobs = [self.start() for _ in range(8)]
        self.started()
        pending = [p.stderr for p in jobs]
        for _ in range(7):
            readable = select.select(pending, [], [], 6)[0]
            self.assertTrue(readable, 'followers should join before owner is released')
            self.assertIn('joined active build', readable[0].readline())
            pending.remove(readable[0])
        self.finish()
        results = [self.result(p, 0) for p in jobs]
        self.assertEqual(sum(out == 'owner output\n' for out, _ in results), 1)
        self.assertEqual((self.home / 'build').read_text(), 'ready')
        self.assertEqual((self.home / 'build.started').read_text(), 'one\n')
        self.result(self.start(), 0)
        self.assertEqual((self.home / 'build.started').read_text(), 'one\none\n')
        self.assertEqual([p.name for p in self.registry.iterdir()], ['index.lock'])

    def test_shared_failure_does_not_poison_retry(self):
        a = self.start(code=19)
        self.started()
        b = self.start(code=19)
        self.joined(b)
        self.finish()
        self.result(a, 19)
        self.result(b, 19)
        self.result(self.start(), 0)

    def test_conflicts_on_inputs_and_no_raw_secrets_in_registry(self):
        owner = self.start()
        self.started()
        elsewhere = self.home / 'other'
        elsewhere.mkdir()
        for changes in [dict(key='revision-b'), dict(code=9), dict(cwd=elsewhere),
                        dict(env=dict(self.env, SDKROOT='anotherSDK'))]:
            with self.subTest(changes=list(changes)):
                _, err = self.result(self.start(**changes), 75)
                self.assertIn('different inputs', err)
        for f in self.registry.iterdir():
            for value in (b'do-not-copy', b'revision-a', os.fsencode(str(self.home))):
                self.assertNotIn(value, f.read_bytes())
                self.assertNotIn(value, os.fsencode(f.name))
        self.finish()
        self.result(owner, 0)

    def test_different_outputs_overlap(self):
        a = self.start()
        self.started()
        b = self.start(output='second')
        self.started('second')
        self.assertIsNone(a.poll())
        self.assertIsNone(b.poll())
        self.finish()
        self.result(a, 0)
        self.result(b, 0)

    def test_missing_output_and_missing_program(self):
        self.result(self.start(command=['/usr/bin/true']), 74)
        self.result(self.start(command=['/nonexistent/program']), 127)

    def test_timeout_and_cancelled_follower_leave_owner_running(self):
        a = self.start()
        self.started()
        self.result(self.start(wait='0'), 75)
        b = self.start()
        self.joined(b)
        b.terminate()
        b.wait(timeout=3)
        self.assertIsNone(a.poll())
        self.finish()
        self.result(a, 0)
        self.assertEqual((self.home / 'build.started').read_text(), 'one\n')

    def test_killed_owner_never_reports_success_to_joiners(self):
        a = self.start()
        self.started()
        b = self.start()
        self.joined(b)
        a.kill()
        a.wait(timeout=3)
        self.result(self.start(wait='0'), 75)
        self.finish()
        self.result(b, 74)
        self.result(self.start(), 0)
        self.assertEqual((self.home / 'build.started').read_text(), 'one\none\n')

    def test_registry_symlink_and_blank_identity_fail_closed(self):
        self.result(self.start(key=' '), 2)
        self.registry.parent.mkdir(parents=True)
        self.registry.symlink_to(self.home)
        self.result(self.start(), 73)
        self.assertFalse((self.home / 'build.started').exists())

    def test_owner_termination_reaches_waiter_and_releases_claim(self):
        a = self.start()
        self.started()
        b = self.start()
        self.joined(b)
        a.terminate()
        self.result(a, 143)
        self.result(b, 143)
        self.finish()
        self.result(self.start(), 0)

    def test_earlier_waiter_cannot_read_result_from_another_generation(self):
        # Suspend the follower past the entire next run on the same output.
        # The first status must remain available on its own descriptor.
        import signal
        a = self.start(code=17)
        self.started()
        b = self.start(code=17)
        self.joined(b)
        b.send_signal(signal.SIGSTOP)
        try:
            self.finish()
            self.result(a, 17)
            self.result(self.start(), 0)
        finally:
            b.send_signal(signal.SIGCONT)
        self.result(b, 17)

    def test_missing_output_fails_all_callers(self):
        job = [sys.executable, '-c', JOB.replace("p.write_text('ready')", "pass"),
               str(self.home / 'build'), '0']
        a = self.start(command=job)
        self.started()
        b = self.start(command=job)
        self.joined(b)
        self.finish()
        self.result(a, 74)
        self.result(b, 74)

    def test_completed_status_is_not_cached_for_the_next_call(self):
        self.finish()
        for status in (0, 9, 0):
            self.result(self.start(code=status), status)
        self.assertEqual((self.home / 'build.started').read_text(), 'one\none\none\n')
