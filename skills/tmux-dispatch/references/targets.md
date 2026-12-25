# Reaching workers, and the traps

Tested on macOS (local), a Linux server over SSH, and a docker container on that server, with Claude Code 2.1.3xx. Attaching to an open conversation (`scripts/worker.py`) was tested on this machine and on the SSH server (permission questions, choice questions, typed answers, sending while busy, interrupting and stopping on this machine) and on tmux inside docker (status and ask in the container's open window).

## Same machine

```bash
cd ~/proj-b && printf '%s' "$PROMPT" | claude -p --output-format json --model claude-sonnet-5-5 --effort medium --allowedTools "Read,Edit"
```

Do not trust the exit code alone: if a hook refuses the request, `claude -p` still ends with 0. If the output says `blocked by hook` it never reached the model: count it as a failure.

Runs as the account logged in on this machine. The login is one per config folder: with several accounts on one machine (each started with its own `CLAUDE_CONFIG_DIR=<folder> claude`) the window's own folder is read for its records and login. For an account that is not set up here use another OS user, machine or container logged in as that account.

## SSH

- **PATH trap:** `ssh host 'claude …'` gives `command not found`: a non-interactive shell does not put `~/.local/bin` on PATH. Use the full path (`~/.local/bin/claude`) or `bash -lc "…"`. Find it with `ssh host 'bash -lc "command -v claude"'`.
- **SSH config is the dispatch machine's:** host aliases, keys and known_hosts come from `~/.ssh/` where the dispatch runs. Docker is the server's docker.
- `-o BatchMode=yes` fails at once instead of hanging on a password prompt. **Claude never takes or types passwords.** Suggest the user runs `ssh-copy-id host` once; after that, keys.
- **Connection reuse (ControlMaster) is the default to aim for.** In `~/.ssh/config` for the Host: `ControlMaster auto`, `ControlPath ~/.ssh/cm-%r@%h:%p`, `ControlPersist 4h`. Without it every `ssh` is a new login: login alerts pile up and busy servers drop you (`kex_exchange_identification: Connection reset`). A server without keys works too once the user logs in by hand: later calls share that connection. A config can say `ControlMaster no` explicitly; check the effective value with `ssh -G host`.
- Login check: `ssh host '~/.local/bin/claude -p "say OK" --model claude-haiku-5-5'`. If it is not logged in, the user logs in on that machine with `claude` (never on their behalf). Do not read credential files.
- `--resume <id>` worked from another folder, but call it from the same working folder anyway: the worker should see the same files.

## SSH connection reuse

**For an SSH server, check connection reuse first.** The dispatch calls `ssh` often and briefly (to send, to wait, to look at the state). Without connection reuse every call is a new login: servers send login alerts and rate-limit you (`kex_exchange_identification: Connection reset`). If `ssh -G host | grep -i controlmaster` is not `auto`, offer to add `ControlMaster auto`, `ControlPath ~/.ssh/cm-%r@%h:%p`, `ControlPersist 4h` to that Host in `~/.ssh/config` (back the file up first, change it only after the user agrees). Check with `ssh -O check host` → `Master running`.

## Docker on an SSH server

```bash
printf '%s' "$PROMPT" | ssh -o BatchMode=yes gpu-box 'docker exec -i -w /workspace/proj box claude -p --output-format json --model claude-sonnet-5-5 --effort medium --allowedTools "Read,Edit"'
```

- `-i` is needed for the prompt on stdin; `-w` sets the folder.
- Claude must be installed and logged in inside the container. Check: `docker exec box sh -lc "command -v claude"`, then "say OK" as above.
- **A login kept only inside the container (`/root/.claude`) is lost when the container is recreated.** For a long-lived container suggest mounting `~/.claude` as a volume (without reading what is in it).
- On a shared server never `exec` into other people's containers.

## Long jobs (survive a dropped SSH)

```bash
printf '%s' "$PROMPT" | ssh gpu-box 'cd ~/proj && nohup ~/.local/bin/claude -p --output-format json --model claude-sonnet-5-5 --effort medium --allowedTools "…" > ~/proj/.dispatch-out.json 2>&1 &'
```

Collect later with `ssh gpu-box 'cat ~/proj/.dispatch-out.json'`; it is done when the file is complete JSON. Note the file in the ledger and add `.dispatch-out.json` to that repository's `.gitignore`.

## Open conversations (tmux) — the default

- `scripts/worker.py` runs on the worker's machine (Python 3.8+, nothing to install). From the pane's `#{pane_current_path}` it finds the transcript folder (`<the pane's config folder>/projects/<path with every non-alphanumeric character as ->`; the config folder is the `config` its state hook wrote, else `~/.claude`), follows only the transcript that contains the pasted `[dispatch · … · #id]` message, and reads the reply at the end of the turn (`turn_duration`). Several Claude panes in one folder do not mix.
- It never reads replies from the screen (`capture-pane`): the screen does not say when a reply ends and wraps lines. The screen is used only to show why something timed out.
- A message pasted while the worker is busy goes into Claude's input queue and is read as the next turn (`SKILL.md`, "A message sent while the worker is busy").
- State comes from the pane's own state hook (`state_hook.py`), not from screen text. A pane without the hook is `unknown`: run `install.sh` on that machine. `ask` does not send into an `unknown` pane (a question could be up and the paste would land on it): look at the screen and add `--no-hook` only when it is at its prompt. The end of a request sent that way cannot be told by `watch` (`unknown` is not `idle`): read the answer with `wait <pane> --id <id>`. The screen is read only before the conversation exists (folder trust, account choice).
- **The Enter right after a paste can be lost:** on slow remote panes and old Claude Code (2.1.300) a long multi-line paste swallowed the Enter and left the text in the input box. `paste()` checks the input box (between the last two `───` rules) and presses Enter up to 3 more times; if text is still there, `ask` takes it out of the input box again and returns `"sent": false` (left there, the next `ask` would carry it along).
- Number keys pick an option on a question screen; with no question up they would land in the input box as text, so `choose` sends a number only if that option is on screen.
- If there is text in the pane's input box before sending (the user typing), `ask` does not send and returns exit code 2. Text typed at the very moment of the paste still mixes. The input box is emptied with `Ctrl-U`, which takes one line per press (Claude Code 2.1.352), so it is pressed until the box is empty.
- Inside docker: start tmux inside the container (`docker exec -it box tmux new -s name`, then `claude`). Send with `ssh host "docker exec -i box python3 - ask pane --from '…' --b64 …" < worker.py`.

## Where the records are

- The worker's conversation: on the worker's machine, `~/.claude/projects/<folder>/<session id>.jsonl` (one JSON entry per line; a window started with its own config folder keeps it there instead of `~/.claude`). Attaching to an open conversation continues that same file. Inside a container it is `/root/.claude/projects/…` and goes away with the container.
- The dispatch side: replies in the dispatch conversation, summaries and session ids in `dispatch/log.md`.

## What to look at in a `-p` JSON result

`result` · `session_id` · `is_error` · `permission_denials` · `num_turns` · `total_cost_usd` · `stop_reason`.

## Opening a new window

- **Which folder:** the project's own folder when there is one for the job. **If a Claude Code window is already open in that folder (a worker or one the user started), do not open a second one there**: two windows in one folder overwrite each other's files and mix commits (and a hook of the user's own can refuse the later window's requests). Hand the job on to that worker, or check the repository out into another folder with `git worktree add ../<repo>-<job> -b <branch>` and open the window there (after the job: commit, push, and remove the worktree without `--force`). With no fitting project, make a new folder. `worker.py` finds each pane's own conversation by the session id its state hook wrote, so the card's reply and the end notice do not mix; a pane without the hook still gets the folder's newest record.
- **Opening (default):** `tmux new-session -d -s <name> -x 200 -y 50 -c <folder> 'claude --model <model> --effort medium'`. **Before opening, ask the user once which model to use, with a recommendation and a one-line reason** (one choice question). Choose the recommendation the way you would for a subagent: the model that fits the job, and when the job turns out different after the window is open and another model looks right, recommend again then. Ask on this machine and on another one alike. Do not ask when the user already named the model in that request. **A job whose decisions the user handed over does not hand over this question by itself**: the dispatch picks the model on its own only when the user handed that over in words too ("pick the model yourself"); it then notes the pick in the ledger and tells the user like any other pick made for them. When the user keeps several logins on this machine, ask which one to open it under in the same question as the model. Name the model and the effort in the one-line notice. **The effort is `medium` by default; when the job looks like it needs more, recommend a higher one to the user and raise it only for a job they approve** (reading and judging reviews, hard debugging, trying again a job that went wrong). **Use the full model name (`claude-opus-5-5`, `claude-sonnet-5-5`), not an alias (`opus`, `sonnet`)**: if an older Claude Code starts, an alias silently picks an older model, while a full name fails loudly. Over SSH wrap it in `ssh host '…'` and use claude's full path. To open it under another login on the same machine, start it as `'CLAUDE_CONFIG_DIR=<folder> claude --model <model> --effort medium'`; the window's state hook then writes that folder (`config`), and `worker.py` and the card read its records and login there. On **this machine**, say in one line where and what you open, then open it. On **another machine (SSH)** ask first: it spends that machine's account. Add the window to `dispatch/workers.md` (with the login it uses, when it is not the default) and `dispatch/board.json`, then hand out the job; check it after ~10 s with `status`.
- A new folder shows "Do you trust this folder?". That is a question too (`status` says `menu`): show the user the screen and send only their pick. The list has no numbers, so `choose N` counts lines from the top (line 1 is "No, exit"); on a screen without numbers `choose` reads which line the cursor `❯` is on and moves it up or down (the account-copy confirmation opens with the cursor on line 2, "Go Back"). Test: `scripts/test_worker.py`.
- Then tell the user the window name and how to look in: `tmux attach -t <name>`, leave with `Ctrl-b d`.

## Changing a worker's model or effort

**Do not type `/model <name>` or `/effort <value>` into an open worker window.** Besides that window, they change the default of that window's config folder (`model` and the effort in its `settings.json`), so every window started later from that folder without naming one, the user's own included, starts with it. To change the model or effort, ask the user (with a recommendation and a reason, as in "Opening a new window"; a delegation does not cover it unless the user handed the model over in words), have the worker note what it was doing and commit and push, close the window with `stop`, and open it again in the same folder with `--model <full name>` and `--effort <value>` (a model given with `--model` applies to that window only). The conversation carries on: note the pane's `sid` from `status` before closing and start `claude --resume <sid> --model <full name> --effort <value>` (`claude --continue --model … --effort …` does the same when that was the folder's last conversation). The login stays the same, so do not ask again which one. After opening, check that `status` shows the same `sid`; if it is a new conversation, send "read the notes file and carry on" and what was left.

## When no window can be opened: `claude -p` (fallback)

The `claude -p` examples in this file are all fallbacks. When you run one, ask which model to use first, as for a new window (the model names in the examples are placeholders).

```bash
printf '%s' "$PROMPT" | ssh -o BatchMode=yes gpu-box 'cd ~/proj && ~/.local/bin/claude -p --output-format json --model claude-sonnet-5-5 --effort medium --allowedTools "Read,Edit,Bash(git *)"'
```

Continue with `--resume <session_id>`. **Resume only sessions you made with `-p`.** Using `-p --resume` on a conversation that is open in a pane makes two writers on one transcript; the open window never sees the new turns. To branch from it, use `--resume <id> --fork-session`. Check `permission_denials` in the JSON result.
