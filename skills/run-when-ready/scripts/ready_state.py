"""Store and check private job state."""
import fcntl
import json
import stat
import time
from datetime import datetime, timezone
from pathlib import Path

POLL_INTERVAL = 0.25

def file_version(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'The watched path must be a regular file: {path}')
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def set_status(job, phase, message, **details):
    staged = job / 'status.tmp'
    payload = {'state': phase, 'message': message, 'updated': now(), **details}
    staged.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
    staged.replace(job / 'status.json')


def read_status(job):
    return json.loads((job / 'status.json').read_text(encoding='utf-8'))


def worker_active(job):
    with (job / 'worker.lock').open('rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


class Stopped(Exception):
    def __init__(self, state, message, code):
        super().__init__(message)
        self.state = state
        self.code = code


def watch_file(config, check):
    path = Path(config['file'])
    before = config['before']
    stable_for = config['stable_seconds']
    deadline = config['wait_deadline']
    previous = None
    since = time.monotonic()
    while True:
        check(deadline, 'The file did not become ready in time.')
        version = file_version(path)
        if version != previous:
            previous = version
            since = time.monotonic()
        if version is not None and version[2] > 0 and version != before and time.monotonic() - since >= stable_for:
            return
        time.sleep(POLL_INTERVAL)
