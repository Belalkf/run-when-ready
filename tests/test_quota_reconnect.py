"""Check that an unavailable account check never starts a follow-up."""

import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts'))
import wait_for_codex as wait


class FakeServer:
    responses = None
    instances = []

    def __init__(self, _binary):
        self.closed = False
        self.instances.append(self)

    def send(self, _message):
        pass

    def request(self, method, _params=None):
        if method == 'initialize':
            return {}
        if method == 'account/read':
            return {'account': {'type': 'chatgpt'}}
        result = next(self.responses)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True


def response(allowed, account='one'):
    return {'ordinaryUsageAllowed': allowed, 'accountId': account}


class ReconnectTests(unittest.TestCase):
    def run_checks(self, replies):
        FakeServer.responses = iter(replies)
        FakeServer.instances = []
        with patch.object(sys, 'argv', ['wait_for_codex']), \
             patch.object(wait, 'Server', FakeServer), \
             patch.object(wait.shutil, 'which', return_value='/fake/codex'), \
             patch.object(wait.time, 'sleep') as sleep, \
             contextlib.redirect_stdout(io.StringIO()) as output, \
             contextlib.redirect_stderr(io.StringIO()):
            result = wait.main()
        return result, sleep.call_count, output.getvalue()

    def test_disconnect_then_recovery_rechecks_same_account(self):
        result, sleeps, output = self.run_checks([
            response(False), wait.QuotaUnavailable('offline'), response(True),
        ])
        self.assertEqual(result, 0)
        self.assertEqual(sleeps, 2)
        self.assertIn('Retrying', output)
        self.assertEqual(len(FakeServer.instances), 2)
        self.assertTrue(all(server.closed for server in FakeServer.instances))

    def test_null_permission_is_not_treated_as_ready(self):
        result, sleeps, _ = self.run_checks([response(None), response(True)])
        self.assertEqual((result, sleeps), (0, 1))
        self.assertTrue(all(server.closed for server in FakeServer.instances))

    def test_account_change_after_disconnect_stops(self):
        result, _, output = self.run_checks([
            response(False), wait.QuotaUnavailable('offline'), response(True, 'other'),
        ])
        self.assertEqual(result, 1)
        self.assertNotIn('permits included usage', output)
        self.assertTrue(all(server.closed for server in FakeServer.instances))

    def test_unsupported_protocol_stops_without_retry(self):
        result, sleeps, _ = self.run_checks([wait.QuotaError('unsupported')])
        self.assertEqual((result, sleeps), (1, 0))
        self.assertEqual(len(FakeServer.instances), 1)
