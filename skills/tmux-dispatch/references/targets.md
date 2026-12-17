# Reaching workers, and the traps

Tested on macOS (local), a Linux server over SSH, and a docker container on that server, with Claude Code 2.1.3xx.

## Same machine

```bash
cd ~/proj-b && printf '%s' "$PROMPT" | claude -p --output-format json --model sonnet --allowedTools "Read,Edit"
```

Runs as the account logged in on this machine. For a different account use another OS user, machine or container logged in as that account (one login per user per machine).

## SSH

- **PATH trap:** `ssh host 'claude …'` gives `command not found`: a non-interactive shell does not put `~/.local/bin` on PATH. Use the full path (`~/.local/bin/claude`) or `bash -lc "…"`. Find it with `ssh host 'bash -lc "command -v claude"'`.
- **SSH config is the dispatch machine's:** host aliases, keys and known_hosts come from `~/.ssh/` where the dispatch runs. Docker is the server's docker.
- `-o BatchMode=yes` fails at once instead of hanging on a password prompt. **Claude never takes or types passwords.** Suggest the user runs `ssh-copy-id host` once; after that, keys.
- **Connection reuse (ControlMaster) is the default to aim for.** In `~/.ssh/config` for the Host: `ControlMaster auto`, `ControlPath ~/.ssh/cm-%r@%h:%p`, `ControlPersist 4h`. Without it every `ssh` is a new login: login alerts pile up and busy servers drop you (`kex_exchange_identification: Connection reset`). A server without keys works too once the user logs in by hand: later calls share that connection. A config can say `ControlMaster no` explicitly; check the effective value with `ssh -G host`.
- Login check: `ssh host '~/.local/bin/claude -p "say OK" --model haiku'`. If it is not logged in, the user logs in on that machine with `claude` (never on their behalf). Do not read credential files.
- `--resume <id>` worked from another folder, but call it from the same working folder anyway: the worker should see the same files.

## Docker on an SSH server

```bash
printf '%s' "$PROMPT" | ssh -o BatchMode=yes gpu-box 'docker exec -i -w /workspace/proj box claude -p --output-format json --model sonnet --allowedTools "Read,Edit"'
```

- `-i` is needed for the prompt on stdin; `-w` sets the folder.
- Claude must be installed and logged in inside the container. Check: `docker exec box sh -lc "command -v claude"`, then "say OK" as above.
- **A login kept only inside the container (`/root/.claude`) is lost when the container is recreated.** For a long-lived container suggest mounting `~/.claude` as a volume (without reading what is in it).
- On a shared server never `exec` into other people's containers.

## Long jobs (survive a dropped SSH)

```bash
printf '%s' "$PROMPT" | ssh gpu-box 'cd ~/proj && nohup ~/.local/bin/claude -p --output-format json --model sonnet --allowedTools "…" > ~/proj/.dispatch-out.json 2>&1 &'
```

Collect later with `ssh gpu-box 'cat ~/proj/.dispatch-out.json'`; it is done when the file is complete JSON. Note the file in the ledger and add `.dispatch-out.json` to that repository's `.gitignore`.

## Open conversations (tmux) — the default

- `scripts/worker.py` runs on the worker's machine. From the pane's `#{pane_current_path}` it finds the transcript folder (`~/.claude/projects/<path with every non-alphanumeric character as ->`), follows only the transcript that contains the pasted `[dispatch · … · #id]` message, and reads the reply at the end of the turn (`turn_duration`). Several Claude panes in one folder do not mix.
- It never reads replies from the screen (`capture-pane`): the screen does not say when a reply ends and wraps lines. The screen is used for state, and to show why something timed out.
- A message pasted while the worker is busy goes into Claude's input queue and joins the running turn (one reply for both).
- State comes from the screen: a `❯ 1.` line with `esc to cancel` or `Do you want` = question; `esc to interrupt` or `… (12s` = working. If Claude Code's screen wording changes, fix `state()` in `worker.py`.
- **The Enter right after a paste can be lost:** on slow remote panes a long multi-line paste swallowed the Enter and left the text in the input box. `paste()` checks the input box (between the last two `───` rules) and presses Enter up to 3 more times; if text is still there, `ask` returns `"sent": false`.
- Number keys pick an option on a question screen; with no question up they would land in the input box as text, so `choose` sends a number only if that option is on screen.
- If the user is typing in that pane while the dispatch pastes, the two mix.
- Inside docker: start tmux inside the container (`docker exec -it box tmux new -s name`, then `claude`). Send with `ssh host "docker exec -i box python3 - ask pane --from '…' --b64 …" < worker.py`.

## Where the records are

- The worker's conversation: on the worker's machine, `~/.claude/projects/<folder>/<session id>.jsonl` (one JSON entry per line). Attaching to an open conversation continues that same file. Inside a container it is `/root/.claude/projects/…` and goes away with the container.
- The dispatch side: replies in the dispatch conversation, summaries and session ids in `dispatch/log.md`.

## What to look at in a `-p` JSON result

`result` · `session_id` · `is_error` · `permission_denials` · `num_turns` · `total_cost_usd` · `stop_reason`.
