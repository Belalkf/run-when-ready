"""Parse one job request."""
import argparse
import math
from pathlib import Path
from uuid import UUID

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
