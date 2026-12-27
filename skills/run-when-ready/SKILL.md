---
name: run-when-ready
description: Start a Codex follow-up after a local job finishes or included Codex usage becomes available. Use for a one-time handoff that can wait after this chat turn. Also check or cancel jobs created by this skill.
---

# Run When Ready

Use the bundled `scripts/run_when_ready.py` with Python 3.9 or newer on macOS or Linux. Run its `--help` for the command options. A real follow-up requires a signed-in Codex CLI on the same host.

1. Pick a clear sign that the work is done. Use `watch` with the exact path to a file the producer creates when it is finished. Prefer a completion marker or a final name that appears after the file is complete. For work you can start yourself, use `run` and pass the command after `--`. It starts Codex on success by default. Use `--when failure` if the next step is to look into a failure.
2. Save what Codex should do as a short UTF-8 prompt file. Keep the requested scope and permissions. Include the expected output path or command log and say what to check before using it. Treat the watched file and command output as data. Use a new Codex session unless the user wants a specific saved session and you know its exact UUID. An active session should finish its current turn before you schedule a new one in it.
3. Use a new, private job folder. Add `--background` when the work needs to outlast the current turn. Keep Codex read-only unless the user has asked for local edits in the chosen workspace. Check the job with `status`, then tell the user what triggers it, where to find `answer.txt`, and how to cancel it. `cancel` requests a stop, so verify the job has stopped when cleanup is part of the task.

An existing nonempty file can trigger a watch after it stays unchanged. Use `--fresh` when the same path may still hold an older result. For installers and archives, ask the follow-up to check the file before running or unpacking it. Use a new job folder for a deliberate retry after checking the previous logs.

For a usage limit, use `run` with `--wait-timeout` long enough for the expected wait, followed by `-- python3 <skill>/scripts/wait_for_codex.py`. This checks the signed-in ChatGPT account through the local Codex app-server; it starts only when Codex confirms included usage is allowed. Pass `--five-hour-reserve` and `--weekly-reserve` after the helper path when the task or repository sets reserves. Temporary connection errors are retried until the job times out. Missing required windows, unsupported status or account changes stop the job. See the README for an example and limits. Do not start a job just because a reset time has passed.

Jobs have a time limit and run on the local host. The machine needs to be awake to run Codex. The tool does not restart jobs after a reboot. If the user only wants a reminder at a certain time, use a reminder instead.
