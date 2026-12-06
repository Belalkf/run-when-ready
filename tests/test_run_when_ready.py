import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts/run_when_ready.py'
CAPTURE_CODEX = '''
import json
import os
from pathlib import Path
import sys

answer = Path(sys.argv[sys.argv.index('--output-last-message') + 1])
answer.with_name('fake-call.json').write_text(json.dumps({
    'args': sys.argv[1:], 'cwd': os.getcwd(), 'prompt': sys.stdin.read(),
}))
if os.environ.get('READY_EMPTY_ANSWER'):
    answer.touch()
else:
    answer.write_text('The follow-up finished.')
'''


class RunWhenReadyTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix='run-when-ready-test-')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.job = self.root / 'job'
        self.prompt = self.root / 'next.txt'
        self.prompt.write_text('Read the result of the job.\n', encoding='utf-8')
        fake = self.root / 'codex'
        fake.write_text(f'#!{sys.executable}\n{CAPTURE_CODEX}', encoding='utf-8')
        fake.chmod(0o700)
        self.env = os.environ.copy()
        self.env['PATH'] = str(self.root) + os.pathsep + self.env.get('PATH', '')

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=12)

    def start(self, mode, *args):
        return self.cli(mode, '--cwd', self.root, '--job-dir', self.job, '--prompt-file', self.prompt,
                        '--wait-timeout', 5, '--codex-timeout', 5, *args)

    def state(self):
        return json.loads((self.job / 'status.json').read_text(encoding='utf-8'))['state']

    def wait_for(self, *states):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.state() in states:
                return self.state()
            time.sleep(0.05)
        self.fail(f'Expected {states}, found {self.state()}')

    def cancel_if_running(self):
        if self.job.exists() and self.state() in {'waiting', 'running-command', 'running-codex'}:
            self.cli('cancel', self.job)
            self.wait_for('cancelled', 'failed', 'done', 'timed-out')

    def test_background_file_arrives_after_the_launcher_exits(self):
        ready = self.root / 'Report für QA.zip'
        start = self.start('watch', '--file', ready, '--stable-seconds', 0.3, '--background')
        self.assertEqual(start.returncode, 0, start.stderr)
        self.addCleanup(self.cancel_if_running)
        self.assertEqual(self.state(), 'waiting')
        self.assertFalse((self.job / 'fake-call.json').exists())
        ready.write_text('This text must never be copied into the Codex prompt.', encoding='utf-8')
        self.wait_for('done')
        call = json.loads((self.job / 'fake-call.json').read_text(encoding='utf-8'))
        self.assertEqual(call['prompt'], self.prompt.read_text(encoding='utf-8'))
        self.assertEqual(call['cwd'], str(self.root))
        self.assertIn('read-only', call['args'])
        self.assertIn('done:', self.cli('status', self.job).stdout)

    def test_exact_session_and_edit_scope_go_to_codex(self):
        session = '68ad6898-a1a6-42ea-b91a-9c1258b69250'
        result = self.start('run', '--resume', session, '--workspace-write', '--', sys.executable, '-c', 'print("hello")')
        self.assertEqual(result.returncode, 0, result.stderr)
        call = json.loads((self.job / 'fake-call.json').read_text(encoding='utf-8'))
        self.assertIn('resume', call['args'])
        self.assertEqual(call['args'][-2:], [session, '-'])
        self.assertIn('workspace-write', call['args'])
        self.assertEqual((self.job / 'command.log').read_text(encoding='utf-8'), 'hello\n')

    def test_failed_command_does_not_dispatch_by_default(self):
        result = self.start('run', '--', sys.executable, '-c', 'raise SystemExit(4)')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state(), 'failed')
        self.assertIn('code 4', result.stdout)
        self.assertFalse((self.job / 'fake-call.json').exists())

    def test_failure_can_be_the_requested_trigger(self):
        result = self.start('run', '--when', 'failure', '--', sys.executable, '-c', 'raise SystemExit(4)')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state(), 'done')
        receipt = json.loads((self.job / 'status.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt['command_exit_code'], 4)

    def test_success_is_skipped_when_waiting_for_failure(self):
        result = self.start('run', '--when', 'failure', '--', sys.executable, '-c', 'print("hello")')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.state(), 'skipped')
        self.assertFalse((self.job / 'fake-call.json').exists())

    def test_fresh_wait_ignores_an_old_file_and_pins_the_prompt(self):
        ready = self.root / 'report.zip'
        ready.write_text('old report', encoding='utf-8')
        initial_prompt = self.prompt.read_text(encoding='utf-8')
        result = self.start('watch', '--file', ready, '--fresh', '--stable-seconds', 0.3, '--background')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(self.cancel_if_running)
        time.sleep(0.65)
        self.assertEqual(self.state(), 'waiting')
        self.prompt.write_text('changed while waiting', encoding='utf-8')
        ready.write_text('new report', encoding='utf-8')
        self.wait_for('done')
        call = json.loads((self.job / 'fake-call.json').read_text(encoding='utf-8'))
        self.assertEqual(call['prompt'], initial_prompt)

    def test_cancel_stops_the_running_command(self):
        marker = self.root / 'late-result'
        code = f'import time; from pathlib import Path; time.sleep(10); Path({str(marker)!r}).touch()'
        result = self.start('run', '--background', '--', sys.executable, '-c', code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(self.cancel_if_running)
        self.wait_for('running-command')
        self.assertEqual(self.cli('cancel', self.job).returncode, 0)
        self.wait_for('cancelled')
        self.assertFalse(marker.exists())
        self.assertFalse((self.job / 'fake-call.json').exists())

    def test_timeout_does_not_dispatch(self):
        result = self.start('watch', '--file', self.root / 'missing', '--wait-timeout', 0.3)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(self.state(), 'timed-out')
        self.assertFalse((self.job / 'fake-call.json').exists())

    def test_existing_job_folder_is_preserved(self):
        self.job.mkdir()
        private_file = self.job / 'keep.txt'
        private_file.write_text('keep this', encoding='utf-8')
        result = self.start('run', '--', sys.executable, '-c', 'print("hello")')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(list(self.job.iterdir()), [private_file])
        self.assertEqual(private_file.read_text(encoding='utf-8'), 'keep this')

    def test_pipe_is_refused_as_a_prompt(self):
        self.prompt.unlink()
        os.mkfifo(self.prompt)
        result = self.start('watch', '--file', self.root / 'report')
        self.assertEqual(result.returncode, 1)
        self.assertIn('regular file', result.stderr)
        self.assertFalse(self.job.exists())

    def test_symlink_is_refused_as_a_watched_file(self):
        link = self.root / 'linked report'
        link.symlink_to(self.prompt)
        result = self.start('watch', '--file', link)
        self.assertEqual(result.returncode, 1)
        self.assertIn('regular file', result.stderr)
        self.assertFalse(self.job.exists())

    def test_a_zero_exit_without_an_answer_is_not_success(self):
        self.env['READY_EMPTY_ANSWER'] = '1'
        result = self.start('run', '--', sys.executable, '-c', 'print("hello")')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state(), 'failed')


if __name__ == '__main__':
    unittest.main()
