"""Run and stop the process groups owned by a job."""
import os
import signal
import subprocess
import time

POLL_INTERVAL = 0.25


def group_alive(group):
    try:
        os.killpg(group, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS can return EPERM when the group has only zombie processes.
        try:
            result = subprocess.run(['ps', '-axo', 'pgid=,stat='], capture_output=True,
                                    text=True, check=True, timeout=2)
            rows = [line.split() for line in result.stdout.splitlines()]
            if any(len(row) != 2 or not row[0].isdigit() for row in rows):
                raise ValueError('Invalid process list')
            return any(int(row[0]) == group and not row[1].startswith(('Z', 'X')) for row in rows)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise OSError('Cannot confirm that the job processes have stopped.') from exc


def stop_process(process):
    # Each child starts a new group so cancellation is limited to this job.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError:
        if group_alive(process.pid):
            raise
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        process.poll()
        if not group_alive(process.pid):
            break
        time.sleep(0.05)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            if group_alive(process.pid):
                raise
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        process.poll()
        if not group_alive(process.pid):
            process.wait()
            return
        time.sleep(0.05)
    raise OSError('A job process is still running after Stop.')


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
