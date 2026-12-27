"""Execute a job and save its result."""
import fcntl
import json
import signal
import time

from ready_process import codex_command, run_process
from ready_state import Stopped, read_status, set_status, watch_file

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
