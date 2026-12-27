"""Check recovery and identity changes with fake account replies."""

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts'))
import wait_for_codex


class FakeServer:
    def __init__(self, _binary):
        self.snapshots = iter(self.responses)
        self.closed = False

    def send(self, _message):
        pass

    def request(self, method, _params=None):
        if method == 'initialize':
            return {}
        if method == 'account/read':
            return {'account': {'type': 'chatgpt'}}
        return next(self.snapshots)

    def close(self):
        self.closed = True


class PollTests(unittest.TestCase):
    def check(self, responses):
        FakeServer.responses = responses
        with patch.object(sys, 'argv', ['wait_for_codex']), \
             patch.object(wait_for_codex, 'Server', FakeServer), \
             patch.object(wait_for_codex.shutil, 'which', return_value='/fake/codex'), \
             patch.object(wait_for_codex.time, 'sleep'), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return wait_for_codex.main()

    def test_limit_then_recovery(self):
        self.assertEqual(self.check([
            {'ordinaryUsageAllowed': False, 'accountId': 'one'},
            {'ordinaryUsageAllowed': True, 'accountId': 'one'},
        ]), 0)

    def test_changed_or_unknown_account_stops(self):
        self.assertEqual(self.check([
            {'ordinaryUsageAllowed': False, 'accountId': 'one'},
            {'ordinaryUsageAllowed': True, 'accountId': 'other'},
        ]), 1)
        self.assertEqual(self.check([{'ordinaryUsageAllowed': True}]), 1)
