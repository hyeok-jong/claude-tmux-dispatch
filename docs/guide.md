# tmux-dispatch guide

[한국어](guide.ko.md) · [README](../README.md)

1. [How it works](#how-it-works)
2. [Tutorial: from install to the first job](#tutorial-from-install-to-the-first-job)
3. [Recipes](#recipes) — including [bridging two servers that can't reach each other](#bridging-two-servers-that-cant-reach-each-other)
4. [Board reference](#board-reference)
5. [Troubleshooting and FAQ](#troubleshooting-and-faq)

Words used here: the **dispatch** is the Claude Code conversation you talk to. A **worker** is any other Claude Code conversation running in a tmux pane, addressed as `session:window.pane` (for example `web:0.0`). A **job** is one request to one worker.

---

## How it works

### One job, step by step

The same five steps as the picture in the README, with the commands each piece runs:

```mermaid
sequenceDiagram
  actor U as You
  participant M as dispatch
  participant P as worker.py
  participant T as tmux pane
  participant C as worker Claude
  participant J as transcript (.jsonl)
  U->>M: "fix the failing tests in web"
  M->>P: ask web:0.0 --from … --b64 …
  P->>T: capture-pane: running Claude? a question up?
  P->>T: paste header #id + message, Enter
  P->>T: input box empty? (else Enter, up to 3×)
  T->>C: a new user message
  P-->>M: {"id","sent":true} (ask returns at once)
  C->>J: user entry with #id, then the reply
  Note over C: its hooks write busy / question / idle and turn numbers to dispatch-state
  loop watch, every 10-15 s
    M->>P: status for every worker in board.json
  end
  opt a permission or choice prompt
    P-->>M: watch: {"event":"menu","questions":[…]}
    M-->>U: the question and options, as they are
    U->>M: "1"
    M->>P: choose web:0.0 1
  end
  C->>J: the turn is over (Stop hook: done = turn)
  P-->>M: watch: {"event":"end","by":"dispatch","id","summary"}
  M->>M: ledger line in dispatch/log.md
  M-->>U: "web: done, commit 06fc150, 4 tests pass"
```

### The pieces

| piece | where it runs | what it does |
|---|---|---|
| `SKILL.md` | in the dispatch conversation | the rules the dispatch Claude follows: find workers, send, watch, relay questions, keep the ledger |
| `scripts/state_hook.py` | hooks of every Claude on a worker machine | writes the worker's state, turn and question numbers, and who asked to `~/.claude/dispatch-state/<pane>.json` |
| `scripts/watch_check.py` | Stop hook of the dispatch conversation | refuses to let a dispatch end its turn while no `watch` runs for its folder |
| `scripts/worker.py` | on the **worker's** machine (piped over `ssh`, and `docker exec`, on stdin) | reads the pane and the transcript, pastes messages, presses keys |
| `board/` (a Claude Code mod) | in every Claude Code session that loads it | the board pane in the dispatch; in every session, writes the account's rate-limit use to `dispatch-usage` in its config folder (`~/.claude`, or the folder in `CLAUDE_CONFIG_DIR`) |
| `board/web/server.py` | on the dispatch machine, `127.0.0.1:8787` | the board in a browser |
| `dispatch/` (or `docs/dispatch/`) | in the dispatch's folder | `board.json` (workers), `workers.md` (notes), `log.md` (ledger), `board-state.json` (board runtime), `watch.json` (what `watch` already reported), `watch.pid` (the one running watch) |

Worker machines need `tmux`, Python 3.8+, a logged-in Claude Code, and `install.sh` run once (`--no-board` is enough). It adds `scripts/state_hook.py` to the hooks in `~/.claude/settings.json`: the worker's own Claude writes working, question (with the question itself) or idle to `~/.claude/dispatch-state/<pane>.json`, and `worker.py` reads that instead of guessing from the screen. It also counts turns and questions (`turn`, `done`, `ask`) and records who asked (`by`, `id`: `ask` leaves a `<pane>.sent` file with its id, which the hook takes when that prompt goes in). A turn cut by a usage limit or API error runs no `Stop` hook; the `StopFailure` hook records it, and `status` then says `idle` with `failed` (the error's words). In docker, run it inside the container. A pane without the hook is `unknown` (NO HOOK on the board).

### Sending a message (`ask`)

1. **Is it Claude?** `worker.py` asks tmux for the pane's command (`#{pane_current_command}`) and, if that is not `claude` (native installs show a version number), checks the process tree. A shell pane is refused: pasted text would run as commands.
2. **Is a question up?** It captures the screen (`tmux capture-pane`) and looks for a question (below). If one is up, `ask` refuses: the Enter that follows a paste would press the highlighted option.
3. **Paste with a header.** The message goes through a named tmux buffer (`load-buffer` + `paste-buffer`, one buffer per call so parallel sends don't collide), then Enter. The first lines are:

   ```
   [dispatch · laptop · dispatch-home · 2026-12-18 02:53 UTC+0900 · #701909d3]
   (Sent by a dispatch Claude on the user's behalf, not typed by the user. Stop and ask before anything that needs
   approval; dispatch relays the question to the user. End your reply with a 'Summary:' of at most 3 lines: ...)
   ```

   The worker treats whatever arrives in its input box as the user's words, so the header says who is really asking. `#701909d3` is a random id used to find this exact message in the transcript.
4. **Did Enter land?** On slow remote panes a long paste can swallow the Enter. `worker.py` looks at the input box (between the last two `───` rules) and presses Enter again, up to three times. A message queued behind a running turn leaves only `Press up to edit queued messages` there, which counts as sent; first, though, `worker.py` checks whether the worker's hook took the `.sent` file, which means the prompt went in. If text is still in the box, `ask` returns `"sent": false`. Otherwise it returns `{"id","sent":true}` at once: it does not wait for the reply.

![The worker's pane: the header, the job, and a permission prompt](images/worker-question.png)

### Hearing back (`watch`)

`ask` and `choose` only put text in. Everything that comes back reaches the dispatch through **one** `watch` per dispatch folder, whoever asked the worker (the dispatch, you typing into its window, or the worker waking up on its own):

```bash
python3 worker.py watch ~/dispatch-home --timeout 86400     # run in the background by the dispatch
```

On the machine clock's marks (every 15 s for ssh and docker workers; this machine's workers every 10 s by default, or the step chosen with the board's `Local` button) it looks at each worker in `dispatch/board.json`: a cheap `peek` of the hook state for this machine's panes, a full `status` when something changed or on the 15 s marks (over ssh and docker too) and returns the first news as one JSON value: `event: "end"` (a turn ended; `by` = `dispatch` with the `id` from `ask`, `user` or `self`, plus the `summary`), `event: "menu"` (a question; `questions`), `event: "job"` (a Still running job it was told of has stopped) or `event: "codex"` (Codex runs the worker started have ended, each told once, even one that started and ended between two checks) or `event: "lost"` (a worker could not be read three looks in a row: window closed, SSH down). An `end` with `failed` is a turn cut by a usage limit or API error: not a finished answer. An `end` with `late: true` is the earlier of several turns that ended between two looks (read its answer with `wait --id`), and one with `again: true` is the same request ending a second time after a Stop hook blocked the first end. It decides by the hook's turn and question numbers, not by comparing reply text, so each end and each question is told exactly once; `dispatch/watch.json` keeps what was told. A turn is told as soon as it ends even if Claude's own background shells are still running (it then carries `bg` and `shells`). Only one watch runs per folder (`dispatch/watch.pid`; a second returns `{"already": pid}`), and the Stop hook `watch_check.py` makes the dispatch start it again if it is off. The dispatch restarts it after handling each notice.

### Reading the reply (`wait`, by hand)

`wait` is for a person at the keyboard; the dispatch itself uses `watch`. Claude Code writes every conversation to `~/.claude/projects/<folder>/<session-id>.jsonl`, where `<folder>` is the working directory with every non-alphanumeric character replaced by `-`. `worker.py` takes the pane's directory (`#{pane_current_path}`), finds the transcript that contains `#701909d3`, and reads it from that line on, every 2 seconds:

- The message counts as **read** once a `user` entry (or an `attachment` entry, when it was merged into a running turn) contains the id. A turn that was already running when the message was queued is not its reply.
- `assistant` entries are collected per message id; the last one with text is the reply.
- A `system` entry with `subtype: turn_duration` marks the end of the turn. `wait` returns:

  ```json
  {"id": "701909d3", "session_id": "0f1e2d3c-4b5a-4c6d-8e7f-a1b2c3d4e5f6",
   "summary": "Summary:\n- test_app.py passes (4 tests) after the app.py fix ...", "chars": 1184}
  ```

  `summary` is the reply from its last `Summary:` on (or its last 600 characters). `--full` returns the whole reply as `result`.
- Between reads it checks the state. A question → it returns at once with exit code 3:

  ```json
  {"id": "701909d3", "state": "menu", "screen": ["…", "Do you want to proceed?", "❯ 1. Yes", "  2. Yes, and don't ask again for: python3 test_app.py", "  3. Yes, and switch to auto mode", "  4. No"]}
  ```

- Nothing by `--timeout` (default 1800 s) → `{"timeout": true, "state": …, "screen": …}` with exit code 1.

Why not read the screen? It doesn't say when a reply ends, wraps long lines, and scrolls. The screen is used only for state.

`wait` without `--id` waits for the next turn that ends from now on: a worker that sent a long command to the background and later wakes up on its own to report.

### Reading the screen (`status`)

| state | where it comes from |
|---|---|
| `busy` · `menu` · `idle` | the worker's state hook (`~/.claude/dispatch-state/<pane>.json`); Esc runs no hook, so an interrupt line in the transcript after the hook's time means idle |
| `menu` (before the session) | the folder-trust and account screens, read from the screen: a `❯` line just above `enter to confirm` with its sibling options indented alike |
| `unknown` | no state file for that pane: run `install.sh` on that machine |

`status` also returns what the worker is on, read from the transcript tail (no model call): `task` (first line of the last request typed in, header removed), `step` (the last tool call, e.g. `Bash: run the tests`), `reply` (the last reply), `bg` and `shells` (Claude's own background shells still running under the pane, from the process tree: `[{min, cpu}]` each), `stalled` (background shells over 30 minutes with their whole process tree under 1% CPU — often a wait loop that will never end), `usage`, `job` (below), and `codex` / `codex_log` / `codex_usage` (Codex runs this conversation started, going and ended, from the Codex plugin's job records, and Codex's own limits from `~/.codex/sessions`; see the README).

### Answering a question (`choose`)

Numbered menus: `choose web:0.0 2` presses `2` only if option 2 is on screen. With `--b64 TEXT`, the text goes into the "type something else" field after the number. Unnumbered lists: `choose` reads where the cursor `❯` is (some dialogs open with the cursor on line 2), moves it with Up/Down and presses Enter. Either way the dispatch only sends what you picked.

### The ledger and the board

Each send and each result is one line in `dispatch/log.md`:

```
- 2026-12-18 02:53 · web · asked: fix app.py so test_app.py passes, commit
- 2026-12-18 02:58 · trainer · done: train.py finished, final val_acc 0.869 (3 epochs)
- 2026-12-18 03:00 · web · done(commit 06fc150): redirect_target fixed, test_app.py passes
```

The board (a Claude Code mod in the dispatch session) looks at every worker in `dispatch/board.json` on the same marks as `watch` (15 s for ssh and docker workers; this machine's workers every 10 s, or the step chosen with the `Local` button, saved as `localEvery` in `board.json`), `board/assets/info.py` every 5 minutes (host, project, model, `claude auth status` email and plan), and re-reads the ledger every 5 s. It writes what it shows to `dispatch/board-state.json`, which the web board serves. It never calls a model.

Account limits: every session that loads the board plugin listens to Claude Code's own rate-limit readings (`session.measure`) and writes `dispatch-usage` in its config folder (`<5h %> <reset> <week %> <reset> <written>`). `worker.py status` reads the file of the worker's own config folder on the worker's machine. Limits are per login, and a login lives in a config folder: `~/.claude`, or the folder a session was started with in `CLAUDE_CONFIG_DIR`.

---

## Tutorial: from install to the first job

This follows the demo run the screenshots come from: two throwaway projects on one machine. Remote workers work the same way with `ssh` in front (see [Recipes](#recipes)).
Outputs below are shortened; ids, times and paths will differ on your machine.

### 1. Install

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch
~/.claude-tmux-dispatch/install.sh
```

```
skill:  /home/you/.claude/skills/tmux-dispatch -> /home/you/.claude-tmux-dispatch/skills/tmux-dispatch
hook:   8 hook entries added to /home/you/.claude/settings.json (backup next to it)
board:  added to CLAUDE_CODE_PLUGIN_DIRS in /home/you/.claude/settings.json (backup next to it)
done. Open a new Claude Code session inside tmux and say: "dispatch this to the worker in pane web:0.0"
```

Check it:

```bash
python3 ~/.claude/skills/tmux-dispatch/scripts/test_worker.py
```

```
ok
wait ok
ok usage
ok pending
```

### 2. Make two demo projects

```bash
mkdir -p ~/code/web-app ~/code/trainer
cd ~/code/web-app
cat > app.py <<'EOF'
def redirect_target(next_url, default="/home"):
    """Where to send the user after login: next_url if it is a local path, else default."""
    if next_url.startswith("/"):
        return next_url
    return default
EOF
cat > test_app.py <<'EOF'
from app import redirect_target
assert redirect_target("/settings") == "/settings"
assert redirect_target("https://evil.example") == "/home"
assert redirect_target("//evil.example") == "/home", "protocol-relative URL must not redirect off-site"
print("tests pass")
EOF
git init -q && git add -A && git commit -qm init

cd ~/code/trainer
cat > train.py <<'EOF'
import json, time
acc = 0.62
for epoch in range(1, 4):
    time.sleep(15); acc = round(acc + 0.083, 3)
    print(f"epoch {epoch}/3  val_acc {acc}", flush=True)
json.dump({"val_acc": acc}, open("metrics.json", "w"))
EOF
git init -q && git add -A && git commit -qm init
```

### 3. Start the workers inside tmux

```bash
tmux new-session -d -s web   -c ~/code/web-app 'claude'
tmux new-session -d -s train -c ~/code/trainer 'claude'
```

A new folder first asks "Do you trust this folder?". Attach and answer (`tmux attach -t web`, leave with `Ctrl-b d`), or let `worker.py` do it:

```bash
W=~/.claude/skills/tmux-dispatch/scripts/worker.py
python3 $W status web:0.0 | head -c 300
```

```
{"state": "menu", "screen": [" Accessing workspace:", " ~/code/web-app", …, " ❯ No, exit", "   Yes, I trust this folder", " enter to confirm · esc to cancel"], …
```

```bash
python3 $W choose web:0.0 2
python3 $W choose train:0.0 2
```

```
{"chose": 2, "option": "Yes, I trust this folder", "state": "idle", "screen": []}
```

### 4. Try `worker.py` by hand (optional)

```bash
FROM="$(hostname -s | tr -d "'") · $(basename "$PWD")"
python3 $W ask web:0.0 --from "$FROM" --b64 "$(printf 'What does app.py do? One sentence.' | base64)"
```

```json
{"id": "3c9e01aa", "sent": true}
```

```bash
python3 $W wait web:0.0 --id 3c9e01aa
```

```json
{"id": "3c9e01aa", "session_id": "…", "summary": "Summary: app.py has one helper, redirect_target, that …", "chars": 412}
```

That is the whole protocol. The dispatch Claude does the same, with `watch` in place of `wait`, plus the bookkeeping.

### 5. Start the dispatch

```bash
mkdir -p ~/dispatch-home/dispatch && cd ~/dispatch-home && git init -q
printf 'dispatch/watch.*\ndispatch/board-state.json\ndispatch/transfer/\n' > .gitignore
cat > dispatch/board.json <<EOF
{
  "worker": "$HOME/.claude/skills/tmux-dispatch/scripts/worker.py",
  "dispatch": { "pane": "dispatch:0.0" },
  "workers": [
    { "name": "web", "role": "web app", "host": "local", "pane": "web:0.0" },
    { "name": "trainer", "role": "training", "host": "local", "pane": "train:0.0" }
  ]
}
EOF
tmux new -s dispatch 'claude'
```

Because `dispatch/board.json` exists, the board pane opens on the right. It reads both workers within about 15 seconds.

### 6. Give it the first jobs

Type into the dispatch conversation:

> Use the tmux-dispatch skill. Workers: web (pane web:0.0) and trainer (pane train:0.0). Send both jobs in parallel and keep the ledger in dispatch/log.md:
> 1) web: test_app.py fails. Fix app.py so all tests pass, run python3 test_app.py, and commit.
> 2) trainer: run python3 train.py in the background (about 45 s), wait for it to finish, and report the final val_acc.
> If a worker asks a question, show it to me and wait for my pick.

What happens, as in the demo:

1. The dispatch checks both panes with `status`, says in one line what it sends where, runs two `ask` commands (each returns at once) and keeps one `watch` running.
2. The web worker wants to run the tests and its permission prompt comes up (it runs in the default permission mode). `watch` returns `event: menu`; the dispatch shows you the question:

![The dispatch relays the worker's question and the board shows web on Need!](images/master-relays-question.png)

3. You answer `1`. The dispatch runs `choose web:0.0 1` and starts `watch` again. Each further prompt (the edit, the commit) comes back the same way.

![You answered 1; both cards are on WORKING](images/master-working.png)

4. The trainer started `train.py` in the background and said it would check back. That turn is over (`watch` tells it). When the run ends, the trainer wakes up and writes a new turn, which `watch` tells as `by: self`:

![The trainer's pane: background run finished, val_acc reported with a Summary block](images/worker-trainer.png)

5. Both done. The dispatch answers in a few lines, and the ledger has every step:

![Both jobs done](images/master-done.png)

### 7. Read full replies on the board

Open a card (its number key, or click) to read its **Last reply** and ledger. Press **Web ○** (`w`) for the browser view:

![Web board](images/web-board.png)

### 8. Finish

Workers keep running until you say so. To stop one: "stop web". The dispatch checks the work is committed, sends `/exit` (`worker.py stop`, which reports whether the window really closed: a worker whose background shells are still running asks first, and that question is yours to answer), and removes it from `board.json`.

---

## Recipes

### Workers on several servers at once

One line per worker in `dispatch/board.json`, each with its `host` (an SSH alias from `~/.ssh/config` on the dispatch machine):

```json
"workers": [
  { "name": "web", "host": "local",   "pane": "web:0.0" },
  { "name": "a",   "host": "gpu-a",   "pane": "train:0.0" },
  { "name": "b",   "host": "gpu-b",   "pane": "train:0.0" }
]
```

Ask for parallel work in one message ("send these three in parallel"). The dispatch runs one background `ask` per worker and reports as each finishes. One job per worker at a time: a second message to a busy worker joins the same turn.

### An SSH worker

On the server, once:

```bash
ssh gpu-box
tmux new -s train -c ~/code/trainer 'claude'     # log in to Claude Code there if asked, then Ctrl-b d
```

On the dispatch machine, turn on connection reuse so frequent short `ssh` calls share one login:

```
# ~/.ssh/config
Host gpu-box
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h:%p
  ControlPersist 4h
```

```bash
ssh -O check gpu-box        # → Master running (after the first connection)
ssh -o BatchMode=yes gpu-box "python3 - status train:0.0" < ~/.claude/skills/tmux-dispatch/scripts/worker.py
```

`worker.py` travels on stdin each time; nothing is copied to the server. `BatchMode=yes` fails instead of prompting for a password; set up keys with `ssh-copy-id gpu-box`.

### Bridging two servers that can't reach each other

Server A and server B sit on different networks (two institutions, two firewalls). Neither can SSH to the other and they share no accounts. Your PC can SSH to both, so it is the hub:

```mermaid
flowchart LR
  subgraph A["Server A · network 1"]
    WA["worker A<br/>Claude Code in tmux"]
  end
  subgraph H["Your PC · the dispatch (hub)"]
    M["dispatch"]
  end
  subgraph B["Server B · network 2"]
    WB["worker B<br/>Claude Code in tmux"]
  end
  M <-- "SSH: jobs and replies<br/>scp: results" --> WA
  M <-- "SSH: jobs and replies<br/>scp: results" --> WB
  WA x-. "no direct connection<br/>no shared account" .-x WB
```

A made-up example: server A has computed a results table that server B's worker should compare with its own.

1. Two workers in `dispatch/board.json`:

   ```json
   { "name": "site-a", "host": "server-a", "pane": "eval:0.0" },
   { "name": "site-b", "host": "server-b", "pane": "eval:0.0" }
   ```

2. Tell the dispatch:

   > site-a: write your validation table to results/table_a.csv and tell me its path. Then get it to site-b and ask site-b to compare it with its own results/table_b.csv: which metrics differ by more than 0.02?

3. What the dispatch does:

   ```bash
   # job to A, reply read from A's transcript
   ssh server-a "python3 - ask eval:0.0 --from '…' --b64 …" < worker.py      # → summary: "wrote results/table_a.csv"
   # carry the file through your PC; A and B never connect
   scp server-a:~/proj/results/table_a.csv dispatch/transfer/2026-01-05_table-a/
   scp dispatch/transfer/2026-01-05_table-a/table_a.csv server-b:~/proj/incoming/table_a.csv
   # job to B, naming where the file landed
   ssh server-b "python3 - ask eval:0.0 --from '…' --b64 …" < worker.py      # → summary: "2 metrics differ: …"
   ```

4. The ledger shows the handoff, and the board draws it as an arrow `site-a → site-b`:

   ```
   - 2026-01-05 10:02 · site-a · done: results/table_a.csv written
   - 2026-01-05 10:03 · site-b · asked(← site-a): compare incoming/table_a.csv with results/table_b.csv
   ```

Only the files you hand over cross; each worker keeps its own login, data and environment. Data that must not leave a site should not be moved this way: ask its worker for a summary instead and pass that on.

### A worker inside docker

tmux must run inside the container:

```bash
ssh gpu-box
docker exec -it eval-box tmux new -s eval -c /workspace/eval-suite 'claude'
```

```json
{ "name": "eval", "host": "gpu-box", "docker": "eval-box", "pane": "eval:0.0", "project": "eval-suite" }
```

The board and the dispatch call `ssh gpu-box "docker exec -i eval-box python3 - status eval:0.0" < worker.py`. A login kept only in the container's `/root/.claude` disappears when the container is recreated: mount it as a volume for long-lived containers.

### Long jobs (training, deploys, big builds)

One Claude Code command stops after about 10 minutes. Ask the worker to run long commands in the background and check when they finish ("run it in the background and tell me the result when it ends"). When its answer is "started in the background, I'll check when it finishes", the turn is over; the turn the worker writes when it wakes up comes through `watch` as `by: self`. While Claude's own background shell is alive the board shows the worker as WORKING with a line `└ Shells 1 · 12 min · CPU 85%`.

### Moving results between workers

- Through git (default): A commits and pushes; the dispatch tells B to pull.
- Through the dispatch machine: `scp a:path dispatch/transfer/<date>_<what>/`, then `scp` from there to `b:path` (`docker cp` for containers). Keep `dispatch/transfer/` out of git. A and B never need to reach each other.
- Small things (a number, a path, a short answer) go from A's summary into B's next message. Ledger lines can show the handoff: `asked(← gpu): …`, drawn as an arrow on the board.

### When no tmux window can be opened

Fall back to a headless run:

```bash
printf '%s' "$PROMPT" | ssh -o BatchMode=yes gpu-box \
  'cd ~/proj && ~/.local/bin/claude -p --output-format json --model sonnet --allowedTools "Read,Edit,Bash(git *)"'
```

Continue it with `--resume <session_id>`, but only sessions you created with `-p`. Never `-p --resume` a conversation that is open in a pane (two writers, one transcript); use `--fork-session` to branch from it instead.

### Grouping cards

"Group gpu and eval as model, gpu leads" → the dispatch adds to `board.json`:

```json
"groups": [{ "name": "model", "lead": "gpu", "workers": ["gpu", "eval"] }]
```

Grouped cards sit together under the group name; the lead gets a ★. Hotkey numbers keep the `workers` order.

---

## Board reference

### `dispatch/board.json`

| field | meaning |
|---|---|
| `worker` | path to `worker.py` on the dispatch machine |
| `dispatch.pane` | the dispatch's own pane (for its own model/account line) |
| `workers[].name` | short name, used in the ledger and as the card title |
| `workers[].role` | a few words shown next to the name |
| `workers[].host` | `local`, or an SSH host |
| `workers[].docker` | container name on that host (optional) |
| `workers[].pane` | tmux target `session:window.pane` |
| `workers[].project` | label to show instead of the folder name (optional) |
| `groups[]` | `name`, `lead`, `workers` (optional) |
| `icon` | card picture: `claude` (default), `motion` (CPU, question mark, coffee) or `none` (optional) |

### Card states

The badge shows Claude's own state, as the worker's state hook reports it:

| badge | meaning |
|---|---|
| **WORKING** (spinner) | busy, or idle with background shells still running |
| **Need!** `?` | a question is up (the user has something to answer), or `stuck?` background shells |
| **BREAK** ✓ | Claude is resting |
| **OFFLINE** | `worker.py` could not reach the pane (SSH down, pane gone, not Claude) |

The label before the Now line adds the job: Working, Running (a `Still running` job), Done, or **Stopped** (the turn did not finish: a usage limit or API error cut it, Esc stopped it, or a hook refused the request; Now shows why).

### Keys (when the pane has focus)

`0`–`9` open a card's reply and ledger · `a` all history · `x` close · `w` web board on/off · `-` / `=` density · `d` reopen the pane from the line above the prompt · `/workers` reopens it too.

### Files it writes

`dispatch/board-state.json` (what the web board shows) and `dispatch/watch.json` (what `worker.py watch` already reported) in the dispatch folder; `dispatch-usage` in every config folder where the plugin runs (`~/.claude` unless `CLAUDE_CONFIG_DIR` names another); `~/.claude/dispatch-state/<pane>.json` (the state hook) on every worker machine. Codex results you opened on the board are in `dispatch/codex/` (it ignores itself in git), files on their way between workers in `dispatch/transfer/`. Keep the first two and `dispatch/transfer/` out of git.

---

## Troubleshooting and FAQ

**`pane web:0.0 runs 'zsh', not claude`**
The pane is a shell. Start `claude` in it, or point to the right pane: `tmux list-panes -a -F "#{session_name}:#{window_index}.#{pane_index} #{pane_current_command} #{pane_current_path}"`.

**`ssh: … command not found: claude`, or `python3: not found`**
Non-interactive SSH shells don't load your profile. `worker.py` only needs `python3` and `tmux` on PATH; for `claude -p` use the full path (`~/.local/bin/claude`). Find it with `ssh host 'bash -lc "command -v claude"'`.

**`kex_exchange_identification: Connection reset` or a flood of login alerts**
Every `ssh` is a fresh login. Turn on `ControlMaster` (see [An SSH worker](#an-ssh-worker)) and check `ssh -G host | grep -i controlmaster` says `auto`.

**`ask` returned `"sent": false`**
The text stayed in the worker's input box (the Enter was swallowed, or a dialog popped up over it). Look with `worker.py screen <pane>`. Clear it by attaching and pressing Enter or `Ctrl-u`, then send again.

**The dispatch was not told that a worker finished**
Check that a watch runs for the dispatch folder (`dispatch/watch.pid`) and that the worker's machine has the state hook (`status` says `unknown` otherwise; run `install.sh` there). Work that finished while no watch ran is told once when the next watch starts. If the message itself never arrived, `status` shows it still in the input box: press Enter there or send again.

**Grey text in a worker's input box**
That is Claude Code's prompt suggestion, not a message. `worker.py` ignores dim text when it checks whether a paste went through.

**`{"error": "a question is waiting on screen; answer it with choose first"}`**
By design. Answer with `choose` (the dispatch asks you first); the end comes through `watch`.

**A worker shows Need! with `stuck? · 1 background shell(s) 369m with no CPU`**
A background command has done nothing for over 30 minutes; often a polling loop whose condition never comes true (for example `pgrep -f` matching itself). Ask the worker what it is waiting for, or stop it with `esc`.

**The board does not appear**
It opens only in a folder with `dispatch/board.json`, and only in sessions started after `install.sh`. Check `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json`, or start with `claude --plugin-dir <repo>/skills/tmux-dispatch/board`. If you changed the board's code and the pane still shows the old one, restart with `claude --continue`.

**No `5h · Week` numbers on a card**
That worker's machine must load the board plugin too (it writes `dispatch-usage` in that session's config folder), and the account must be on a subscription plan; API-key sessions report no limits.

**Two workers in the same folder — do replies mix?**
No. Each pane has its own state file and transcript, and `watch` tells each worker's ends separately.

**Can I type into a worker myself?**
Yes; it is your conversation. Just not while the dispatch is pasting into it: the texts would interleave.

**Does the dispatch ever approve things on its own?**
No, unless you give it a scope ("approve test runs without asking"); it notes every such pick in the ledger. Options like "always allow" or "switch to auto mode" are sent only when you pick them.

**Which account pays?**
Each worker runs on whatever account is logged in on its machine (or container). The dispatch's own cost stays small because it reads only the 3-line summaries.

**Codex, Gemini or other agents as workers?**
Not as workers: `worker.py` reads Claude Code's screen and transcript format. A worker's Claude can use Codex through the Codex plugin for Claude Code; the board then shows each Codex run in that worker's card and `watch` tells when it ends, but the dispatch still talks only to the worker's Claude.

**Where are the full conversations?**
On each worker's machine in `~/.claude/projects/…/<session id>.jsonl`, as for any Claude Code session. The ledger keeps summaries and session ids.
