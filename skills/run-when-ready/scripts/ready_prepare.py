"""Create a private job folder and pin its inputs."""
import json
import os
from pathlib import Path
import shutil
import stat
import time

from ready_state import file_version, set_status

PROMPT_LIMIT = 64 * 1024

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
