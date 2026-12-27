"""Check real pipe messages with a small fake Codex server."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/run-when-ready/scripts'))
from quota_protocol import QuotaError, QuotaUnavailable, Server


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='rwr-protocol-')
        self.addCleanup(self.tmp.cleanup)
        fake = Path(self.tmp.name) / 'codex'
        fake.write_text(f'''#!{sys.executable}
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    code = -32601 if request['method'] == 'unsupported' else -32000
    print(json.dumps({{'id': request['id'], 'error': {{'code': code}}}}), flush=True)
''')
        fake.chmod(0o700)
        self.server = Server(str(fake))
        self.addCleanup(self.server.close)

    def test_server_error_can_be_retried(self):
        with self.assertRaises(QuotaUnavailable):
            self.server.request('account/rateLimits/read')

    def test_unknown_method_stops(self):
        with self.assertRaises(QuotaError) as caught:
            self.server.request('unsupported')
        self.assertNotIsInstance(caught.exception, QuotaUnavailable)
