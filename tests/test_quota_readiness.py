"""Check readiness without using a Codex account or a model."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts'))
from quota_protocol import QuotaError
from wait_for_codex import ready


def response(allowed=True, short=20, week=30):
    return {'ordinaryUsageAllowed': allowed, 'rateLimits': {'limitId': 'codex',
        'primary': {'windowDurationMins': 300, 'usedPercent': short},
        'secondary': {'windowDurationMins': 10080, 'usedPercent': week}}}


class ReadinessTests(unittest.TestCase):
    def test_only_explicit_permission_starts(self):
        self.assertTrue(ready(response(), {}))
        self.assertFalse(ready(response(False), {}))
        for value in (None, 1, 'true'):
            with self.subTest(value=value), self.assertRaises(QuotaError):
                ready(response(value), {})

    def test_each_requested_reserve_must_be_exceeded(self):
        floors = {300: 9, 10080: 20}
        self.assertTrue(ready(response(), floors))
        self.assertFalse(ready(response(short=91), floors))
        self.assertFalse(ready(response(week=80), floors))
        self.assertFalse(ready(response(False, short=0, week=0), floors))

    def test_missing_invalid_or_duplicate_windows_stop(self):
        floors = {300: 9, 10080: 20}
        for bad in (None, True, float('nan'), 101, -1):
            with self.subTest(bad=bad), self.assertRaises(QuotaError):
                ready(response(short=bad), floors)
        missing = response()
        missing['rateLimits']['secondary'] = None
        with self.assertRaises(QuotaError):
            ready(missing, floors)
        duplicate = response()
        duplicate['rateLimits']['secondary']['windowDurationMins'] = 300
        with self.assertRaises(QuotaError):
            ready(duplicate, floors)

    def test_codex_bucket_and_spend_control(self):
        data = response()
        data['rateLimitsByLimitId'] = {'codex': response(week=95)['rateLimits']}
        self.assertFalse(ready(data, {10080: 20}))
        data['rateLimitsByLimitId']['codex']['spendControlReached'] = True
        self.assertFalse(ready(data, {10080: 0}))
