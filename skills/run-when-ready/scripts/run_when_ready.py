#!/usr/bin/env python3
"""Start one local Codex turn when a file or command is ready."""
import subprocess
import sys
import time
from pathlib import Path

from ready_args import arguments
from ready_prepare import prepare_job
from ready_process import stop_process
from ready_state import read_status, set_status, worker_active
from ready_worker import run_job

ACTIVE = {'starting', 'waiting', 'running-command', 'running-codex'}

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
