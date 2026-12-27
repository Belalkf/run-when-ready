# Run When Ready

Let Codex start the next step when the first one finishes.

A large download or a slow build can finish after you have moved on. Run When Ready waits for one clear result, then gives Codex the instructions you left for it. It works with downloads, exports, builds and other local jobs. You can start a new Codex session or point it to a saved session.

## Try it

You need Python 3.9 or newer on macOS or Linux. A real follow-up also needs a signed-in [Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode).

From a copy of this repository, try the example below. It runs the short Python command. The dry run ends before it starts a Codex session.

```sh
tool="$PWD/skills/run-when-ready/scripts/run_when_ready.py"
demo=$(mktemp -d "${TMPDIR:-/tmp}/run-when-ready.XXXXXX")
printf '%s\n' 'Read the job log and summarize the result.' > "$demo/next.txt"

python3 "$tool" run --cwd "$demo" --job-dir "$demo/job" \
  --prompt-file "$demo/next.txt" --dry-run -- python3 -c 'print("Export finished")'
```

The tool prints `dry-run` and saves the command output in `command.log`. For a real Codex follow-up, leave out `--dry-run` and put the full path to `command.log` in your prompt file. Codex saves its answer as `answer.txt` in the job folder.

## Use it in Codex

Run these commands to install the plugin from GitHub.

```sh
codex plugin marketplace add Belalkf/run-when-ready
codex plugin add run-when-ready@run-when-ready-tools
```

Open a new Codex chat and ask it to use **Run When Ready**. For example, “When `~/Downloads/report.zip` is ready, start a read-only follow-up that checks the archive and lists the files.” The plugin includes the Python program.

## Watch a download or export

Give the tool the final path and a short prompt in a text file. This example watches for an archive and keeps waiting after you close the terminal.

```sh
python3 "$tool" watch --file "$HOME/Downloads/report.zip" \
  --cwd "$HOME/Downloads" --job-dir "$HOME/verify-report-job" \
  --prompt-file "$HOME/verify-report.txt" --background
```

The file must be nonempty and stay unchanged for 10 seconds by default. A download can pause for longer than that. Choose a final name that only appears when the download finishes, or watch a completion file written by the producer. Add `--fresh` if an old file at the same path should be ignored. Tell Codex how to check the file before using it.

## Choose what happens next

- `run -- …` starts Codex when your command exits with code zero. Add `--when failure` to start only after a failure, or `--when exit` to run either way. Put the `run` options before `--`.
- `--resume SESSION_UUID` sends the follow-up to that saved Codex session. Leave it out to start a new session. The session must be on the same host. Let its current turn finish and use one job at a time for that session.
- Codex runs read-only by default. Use `--workspace-write` for a follow-up that needs to make local edits. The command you give `run` uses your normal local permissions.

Use a fresh job folder for each run. You can check or cancel a background job:

```sh
python3 "$tool" status "$HOME/verify-report-job"
python3 "$tool" cancel "$HOME/verify-report-job"
```

`status.json` records the result and the first command’s exit code. `command.log` and `codex.log` show what ran. Check the logs before sharing them, since they can include file paths and details from your work. The tool copies your prompt into the private job folder. The watched file stays separate, and Codex can read it if your prompt asks it to.

The file wait or first command gets four hours by default. The Codex turn gets 30 minutes. Use `--wait-timeout` and `--codex-timeout` to set the limits in seconds. The machine needs to be awake to run Codex. A sleeping machine can continue once it wakes if the time limit has not passed. Jobs do not restart after a reboot.

## Wait for Codex usage

After reaching a usage limit, the included helper can wait for the signed-in ChatGPT account to allow normal included usage. This example waits up to eight hours, checks every minute, and keeps more than 9% of the five-hour allowance and 20% of the weekly allowance. Choose reserves that fit your own task rules.

```sh
python3 "$tool" run --cwd "$HOME/my-project" --job-dir "$HOME/codex-ready-job" \
  --prompt-file "$HOME/next-step.txt" --background --wait-timeout 28800 -- \
  python3 "$(dirname "$tool")/wait_for_codex.py" --five-hour-reserve 9 --weekly-reserve 20
```

The helper uses the local Codex app-server and starts only after it confirms included usage. It does not buy credits or treat a reset time as proof. If the connection or usage check is temporarily unavailable, it closes the server and retries at the next interval until the job times out. It stops if the account changes, a required allowance window is missing, or the server cannot supply a supported status. Older Codex versions may not supply the needed fields. Without reserve options it checks permission only. API-key accounts are not supported.

Use `status` and `cancel` as shown above. A job that times out or fails needs a new job folder to retry. Usage can change between the check and the follow-up; if Codex then fails, inspect `codex.log`. The check cannot guarantee what the follow-up will be charged if account settings or usage change. Model-specific limits may also prevent the turn. This does not retry the follow-up or restart after a reboot.

Report a bug through [GitHub Issues](https://github.com/Belalkf/run-when-ready/issues). Use [private reporting](SECURITY.md) for a security problem.

## Checks

Run `python3 -m unittest discover -s tests`. The tests use a small stand-in for Codex to check the trigger, logs and cancellation without sending a model request.

## License

Licensed under [MIT NON-AI](LICENSE). Earlier releases keep their original MIT terms. The plugin manifest calls the current license `LicenseRef-MIT-NON-AI`. The [license template](LICENSE-TEMPLATE) keeps its author's notice.
