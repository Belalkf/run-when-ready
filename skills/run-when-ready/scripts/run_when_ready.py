#!/usr/bin/env python3
"""Start one local Codex turn when a file or command is ready."""

import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from uuid import UUID


POLL_INTERVAL = 0.25
PROMPT_LIMIT = 64 * 1024
ACTIVE = {'starting', 'waiting', 'running-command', 'running-codex'}


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError('Use a positive number of seconds.')
    return seconds


def session_id(value):
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError('Use the exact Codex session UUID.') from exc


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for mode, help_text in [('watch', 'Wait for one file.'), ('run', 'Run one command first.')]:
        setup = modes.add_parser(mode, help=help_text)
        setup.add_argument('--job-dir', type=Path, required=True, help='New folder for status and logs.')
        setup.add_argument('--cwd', type=Path, default=Path.cwd(), help='Working folder for the command and Codex.')
        setup.add_argument('--prompt-file', type=Path, required=True, help='UTF-8 instructions for Codex.')
        setup.add_argument('--resume', type=session_id, help='Resume this exact saved Codex session.')
        setup.add_argument('--wait-timeout', type=positive_seconds, default=14400, help='Seconds to wait for the file or command (default: 14400).')
        setup.add_argument('--codex-timeout', type=positive_seconds, default=1800, help='Maximum seconds for Codex (default: 1800).')
        setup.add_argument('--background', action='store_true', help='Keep this job running after the terminal closes.')
        setup.add_argument('--workspace-write', action='store_true', help='Let Codex edit the workspace. Default is read-only.')
        setup.add_argument('--dry-run', action='store_true', help='Run the trigger check and stop before starting Codex.')
        if mode == 'watch':
            setup.add_argument('--file', type=Path, required=True, help='Exact path to the finished file or completion marker.')
            setup.add_argument('--stable-seconds', type=positive_seconds, default=10, help='Time the file must stay unchanged (default: 10).')
            setup.add_argument('--fresh', action='store_true', help='Require a new or changed file after the job starts.')
        else:
            setup.add_argument('--when', choices=('success', 'failure', 'exit'), default='success',
                               help='Which result starts Codex (default: success).')
            setup.add_argument('command', nargs=argparse.REMAINDER, help='Add -- and the command with its arguments.')
    for mode, help_text in [('status', 'Show a job’s current state.'), ('cancel', 'Ask a running job to stop.')]:
        action = modes.add_parser(mode, help=help_text)
        action.add_argument('job_dir', type=Path)
    return parser.parse_args()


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


def stop_process(process):
    # Each child starts a new group so cancellation is limited to this job.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def run_process(command, cwd, log, check, deadline, timeout_message, stdin=None):
    check(deadline, timeout_message)
    with log.open('xb') as output:
        process = subprocess.Popen(command, cwd=cwd, stdin=stdin if stdin is not None else subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                check(deadline, timeout_message)
                time.sleep(POLL_INTERVAL)
        except BaseException:
            stop_process(process)
            raise
    check(deadline, timeout_message)
    return process.returncode


def codex_command(config, job):
    sandbox = 'workspace-write' if config['workspace_write'] else 'read-only'
    command = [config['codex'], '-c', 'approval_policy="never"', 'exec', '--sandbox', sandbox,
               '--cd', config['cwd']]
    if config['resume']:
        command.append('resume')
    command += ['--skip-git-repo-check', '--output-last-message', str(job / 'answer.txt')]
    if config['resume']:
        command.append(config['resume'])
    return command + ['-']


def run_job(job):
    stopped = False

    def request_stop(_signal, _frame):
        nonlocal stopped
        stopped = True

    def check(deadline, timeout_message):
        if stopped or (job / 'cancel').exists():
            raise Stopped('cancelled', 'Job cancelled.', 130)
        if time.time() >= deadline:
            raise Stopped('timed-out', timeout_message, 124)

    with (job / 'worker.lock').open('rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('This job already has a worker.') from None
        if read_status(job)['state'] != 'starting':
            raise ValueError('This job has already been started. Use a new job folder.')
        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        result = {}
        try:
            config = json.loads((job / 'job.json').read_text(encoding='utf-8'))
            deadline = config['wait_deadline']
            check(deadline, 'The job expired before it started.')
            if config['mode'] == 'watch':
                set_status(job, 'waiting', 'Waiting for the file.', file=config['file'])
                watch_file(config, check)
            else:
                set_status(job, 'running-command', 'Running the first command.')
                code = run_process(config['command'], config['cwd'], job / 'command.log', check,
                                   deadline, 'The first command took too long.')
                result['command_exit_code'] = code
                if code and config['when'] == 'success':
                    raise Stopped('failed', f'The first command exited with code {code}. See command.log.', 1)
                if not code and config['when'] == 'failure':
                    set_status(job, 'skipped', 'The command succeeded. This job only starts Codex on failure.', **result)
                    return 0
            check(float('inf'), '')
            if config['dry_run']:
                set_status(job, 'dry-run', 'The trigger worked. The dry run ended before starting Codex.', **result)
                return 0
            command = codex_command(config, job)
            set_status(job, 'running-codex', 'Starting Codex.', **result)
            with (job / 'prompt.txt').open('rb') as prompt:
                code = run_process(command, config['cwd'], job / 'codex.log', check,
                                   time.time() + config['codex_timeout'], 'Codex took too long.', stdin=prompt)
            if code:
                raise Stopped('failed', f'Codex exited with code {code}. See codex.log.', 1)
            answer = job / 'answer.txt'
            if not answer.is_file() or answer.stat().st_size == 0:
                raise Stopped('failed', 'Codex returned without a saved answer. See codex.log.', 1)
            set_status(job, 'done', 'Codex finished. Read answer.txt.', **result)
            return 0
        except Stopped as exc:
            set_status(job, exc.state, str(exc), **result)
            return exc.code
        except (OSError, ValueError, KeyError) as exc:
            set_status(job, 'failed', str(exc), **result)
            return 1


def prepare_job(args):
    cwd = args.cwd.resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError('The working folder must be a directory.')
    descriptor = os.open(args.prompt_file, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError('The prompt must be a regular file.')
        prompt = source.read(PROMPT_LIMIT + 1)
    if len(prompt) > PROMPT_LIMIT or not prompt.decode('utf-8').strip():
        raise ValueError('Use a nonempty UTF-8 prompt file no larger than 64 KiB.')
    codex = None if args.dry_run else shutil.which('codex')
    if not args.dry_run and not codex:
        raise ValueError('Install Codex CLI and make the codex command available.')
    config = {'mode': args.mode, 'cwd': str(cwd), 'codex': str(Path(codex).resolve()) if codex else None,
              'resume': args.resume, 'workspace_write': args.workspace_write,
              'dry_run': args.dry_run, 'wait_deadline': time.time() + args.wait_timeout,
              'codex_timeout': args.codex_timeout}
    if args.mode == 'watch':
        path = args.file.absolute()
        before = file_version(path)
        config.update(file=str(path), before=before if args.fresh else None, stable_seconds=args.stable_seconds)
    else:
        command = args.command[1:] if args.command[:1] == ['--'] else args.command
        if not command:
            raise ValueError('Add -- followed by the command to run.')
        config.update(command=command, when=args.when)
    job = args.job_dir.absolute()
    job.mkdir(mode=0o700)
    (job / 'prompt.txt').write_bytes(prompt)
    (job / 'job.json').write_text(json.dumps(config) + '\n', encoding='utf-8')
    (job / 'worker.lock').touch()
    set_status(job, 'starting', 'Starting the job.')
    return job


def start_background(job):
    try:
        with (job / 'worker.log').open('xb') as output:
            worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '_worker', str(job)],
                                      stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                      start_new_session=True)
    except OSError as exc:
        set_status(job, 'failed', str(exc))
        return 1
    deadline = time.monotonic() + 8
    while read_status(job)['state'] == 'starting' and worker.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if read_status(job)['state'] == 'starting':
        if worker.poll() is None:
            stop_process(worker)
        set_status(job, 'failed', 'The worker did not start. See worker.log.')
        return 1
    return 0


def manage_job(args):
    job = args.job_dir.absolute()
    result = read_status(job)
    state = result['state']
    active = state in ACTIVE and worker_active(job)
    if args.mode == 'cancel':
        if not active:
            raise ValueError('This job has no running worker.')
        (job / 'cancel').touch(exist_ok=True)
        print(f'Cancellation requested. Check status in {job}.')
    elif state in ACTIVE and not active:
        print(f'interrupted: No worker is running. Last state was {state}. See {job}.')
    else:
        print(f'{state}: {result["message"]} See {job}.')
    return 0


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '_worker':
            return run_job(Path(sys.argv[2]))
        args = arguments()
        if args.mode in {'status', 'cancel'}:
            return manage_job(args)
        job = prepare_job(args)
        if args.background:
            code = start_background(job)
        else:
            code = run_job(job)
        result = read_status(job)
        print(f'{result["state"]}: {result["message"]} See {job}.')
        return code
    except (OSError, ValueError) as exc:
        print(f'Run When Ready: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
