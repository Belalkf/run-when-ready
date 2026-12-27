"""Exercise the normal job and cancellation paths with a fake app server."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/run-when-ready/scripts'
FAKE = '''#!/usr/bin/env python3
import json, os, sys
for line in sys.stdin:
    request = json.loads(line)
    if 'id' not in request:
        continue
    method = request['method']
    result = {}
    if method == 'account/rateLimits/read' and os.environ['FAKE_READY'] == 'offline':
        print(json.dumps({'id': request['id'], 'error': {'code': -32000}}), flush=True)
        continue
    if method == 'account/read':
        result = {'account': {'type': 'chatgpt'}}
    if method == 'account/rateLimits/read':
        result = {'ordinaryUsageAllowed': os.environ['FAKE_READY'] == 'yes', 'accountId': 'test'}
    print(json.dumps({'id': request['id'], 'result': result}), flush=True)
'''


class QuotaJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='rwr-test-')
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        fake = self.folder / 'codex'
        fake.write_text(FAKE)
        fake.chmod(0o700)
        self.prompt = self.folder / 'prompt'
        self.prompt.write_text('Check the result.')
        self.job = self.folder / 'job'
        self.env = {**os.environ, 'PATH': str(self.folder) + os.pathsep + os.environ['PATH']}

    def invoke(self, *args, timeout=10):
        return subprocess.run(['python3', str(SCRIPTS / 'run_when_ready.py'), *map(str, args)],
                              env=self.env, capture_output=True, text=True, timeout=timeout)

    def start(self, ready, background=False):
        self.env['FAKE_READY'] = ready
        options = ['run', '--cwd', self.folder, '--job-dir', self.job, '--prompt-file', self.prompt,
                   '--wait-timeout', '15', '--dry-run']
        if background:
            options.append('--background')
        return self.invoke(*options, '--', 'python3', SCRIPTS / 'wait_for_codex.py')

    def details(self):
        log = self.job / 'command.log'
        return (self.job / 'status.json').read_text() + (log.read_text() if log.exists() else '')

    def test_ready_starts_only_after_permission(self):
        result = self.start('yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['state'], 'dry-run')
        self.assertIn('permits included usage', (self.job / 'command.log').read_text())
        self.assertFalse((self.job / 'answer.txt').exists())

    def test_missing_required_reserve_fails_without_dispatch(self):
        self.env['FAKE_READY'] = 'yes'
        result = self.invoke('run', '--cwd', self.folder, '--job-dir', self.job,
                             '--prompt-file', self.prompt, '--wait-timeout', '5', '--dry-run',
                             '--', 'python3', SCRIPTS / 'wait_for_codex.py', '--weekly-reserve', '20')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['state'], 'failed')
        self.assertFalse((self.job / 'answer.txt').exists())

    def test_wait_timeout_does_not_dispatch(self):
        self.env['FAKE_READY'] = 'no'
        result = self.invoke('run', '--cwd', self.folder, '--job-dir', self.job,
                             '--prompt-file', self.prompt, '--wait-timeout', '2', '--dry-run',
                             '--', 'python3', SCRIPTS / 'wait_for_codex.py')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['state'], 'timed-out', self.details())
        self.assertFalse((self.job / 'answer.txt').exists())

    def test_unavailable_connection_waits_until_job_timeout(self):
        self.env['FAKE_READY'] = 'offline'
        result = self.invoke('run', '--cwd', self.folder, '--job-dir', self.job,
                             '--prompt-file', self.prompt, '--wait-timeout', '2', '--dry-run',
                             '--', 'python3', SCRIPTS / 'wait_for_codex.py')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((self.job / 'status.json').read_text())['state'], 'timed-out', self.details())
        self.assertIn('Retrying', (self.job / 'command.log').read_text())
        self.assertFalse((self.job / 'answer.txt').exists())

    def test_cancel_stops_waiting_job(self):
        result = self.start('offline', background=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        try:
            end = time.monotonic() + 5
            while time.monotonic() < end and 'Retrying' not in self.details():
                time.sleep(.1)
            self.assertIn('Retrying', self.details())
            result = self.invoke('cancel', self.job)
            self.assertEqual(result.returncode, 0, result.stderr)
            end = time.monotonic() + 8
            while time.monotonic() < end:
                status = json.loads((self.job / 'status.json').read_text())
                if status['state'] == 'cancelled':
                    break
                time.sleep(.1)
            self.assertEqual(status['state'], 'cancelled', self.details())
            self.assertFalse((self.job / 'answer.txt').exists())
            self.assertNotIn('interrupted', self.invoke('status', self.job).stdout)
        finally:
            self.invoke('cancel', self.job)
