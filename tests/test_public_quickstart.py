"""Run the public example in a fresh folder."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PublicQuickstartTests(unittest.TestCase):
    def test_example_runs_one_command_without_starting_codex(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        example = readme.split('```sh\n', 1)[1].split('```', 1)[0]
        with TemporaryDirectory(prefix='ready-quickstart-') as folder:
            scratch = Path(folder)
            fake = scratch / 'codex'
            fake.write_text('#!/bin/sh\ntouch "$TMPDIR/codex-was-called"\n', encoding='utf-8')
            fake.chmod(0o700)
            env = {**os.environ, 'TMPDIR': folder, 'PATH': folder + os.pathsep + os.environ.get('PATH', '')}
            result = subprocess.run(
                ['bash', '-ec', example], cwd=ROOT, env=env, text=True,
                capture_output=True, timeout=8,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            job, = scratch.glob('*/job')
            status = json.loads((job / 'status.json').read_text(encoding='utf-8'))
            self.assertEqual(status['state'], 'dry-run')
            self.assertEqual((job / 'command.log').read_text(encoding='utf-8'), 'Export finished\n')
            self.assertFalse((job / 'answer.txt').exists())
            self.assertFalse((scratch / 'codex-was-called').exists())
