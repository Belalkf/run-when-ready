"""Read account status from one private Codex app-server process."""

import json
import os
import select
import subprocess
import time


class QuotaError(Exception):
    pass


class QuotaUnavailable(QuotaError):
    pass


class Server:
    def __init__(self, binary):
        env = os.environ.copy()
        env.pop('CODEX_THREAD_ID', None)
        env.pop('CODEX_SESSION_ID', None)
        self.process = subprocess.Popen(
            [binary, 'app-server', '--listen', 'stdio://'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
        )
        self.buffer = b''
        self.number = 0

    def send(self, value):
        try:
            self.process.stdin.write((json.dumps(value) + '\n').encode())
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise QuotaUnavailable('Codex app-server connection ended.') from exc

    def request(self, method, params=None):
        self.number += 1
        number = self.number
        self.send({'id': number, 'method': method, 'params': params or {}})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if b'\n' not in self.buffer:
                try:
                    ready, _, _ = select.select([self.process.stdout], [], [], max(0, deadline - time.monotonic()))
                except OSError as exc:
                    raise QuotaUnavailable('Cannot read the Codex connection.') from exc
                if not ready:
                    break
                try:
                    chunk = os.read(self.process.stdout.fileno(), 65536)
                except OSError as exc:
                    raise QuotaUnavailable('Cannot read the Codex connection.') from exc
                if not chunk:
                    raise QuotaUnavailable('Codex app-server closed its connection.')
                self.buffer += chunk
                if len(self.buffer) > 1024 * 1024:
                    raise QuotaError('Codex app-server response was too large.')
                continue
            line, self.buffer = self.buffer.split(b'\n', 1)
            message = json.loads(line)
            if not isinstance(message, dict):
                raise QuotaError('Invalid app-server response.')
            if 'method' in message and 'id' in message:
                raise QuotaError('Codex needs interactive input.')
            if message.get('id') == number:
                if 'error' in message:
                    error = message['error']
                    if not isinstance(error, dict) or error.get('code') in (-32600, -32601, -32602):
                        raise QuotaError('Codex does not support this account check.')
                    raise QuotaUnavailable('Codex could not read account status.')
                if not isinstance(message.get('result'), dict):
                    raise QuotaError('Codex could not read account status.')
                return message['result']
        raise QuotaUnavailable('Codex did not answer in time.')

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdout.close()
