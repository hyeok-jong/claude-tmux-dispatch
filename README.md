# claude-tmux-dispatch

**One Main for all your Claude Code conversations.** You keep dozens of Claude Code conversations open at once — different projects, different machines, GPU servers, containers. tmux-dispatch turns one of them into your **Main**, a command center: from one screen you watch every conversation, hand out work, and answer their permission and choice questions.

```mermaid
flowchart LR
  you([You]) <--> Main
  Main{{"Main · the dispatch<br/>one Claude Code conversation<br/>+ live board"}}
  subgraph laptop["Your PC"]
    c1["web app"]
    c2["docs site"]
    c3["mobile app"]
  end
  subgraph s1["GPU server A"]
    c4["training run"]
    c5["data pipeline"]
  end
  subgraph s2["GPU server B · docker"]
    c6["evaluation"]
    c7["paper figures"]
  end
  Main <--> c1 & c2 & c3
  Main <-- SSH --> c4 & c5
  Main <-- "SSH + docker exec" --> c6 & c7
```

Under the hood it is **multi-agent orchestration for Claude Code over tmux**: the Main pastes jobs into sessions already open in tmux (local, over SSH, inside docker), reads their replies from their own transcripts, relays every prompt to you, and shows them all on a live board.

One example of what that makes possible — **cross-server work through your PC as the hub:** two SSH servers that cannot reach each other (different institutions, separate firewalls, no shared network or accounts) can still work on one goal. The Main takes server A's result and hands it to the worker on server B.

[한국어 README](README.ko.md) · [Full guide](docs/guide.md) · [가이드 (한국어)](docs/guide.ko.md)


> [!IMPORTANT]
> **Using, copying or adapting this project? Please credit it.** It is MIT-licensed, so you may use, change and redistribute it. MIT requires keeping the copyright notice in [LICENSE](LICENSE); beyond that, I ask that anything built from this repository names it with a link, for example:
> `Based on claude-tmux-dispatch (https://github.com/hyeok-jong/claude-tmux-dispatch)`

![A dispatch conversation sends two jobs, relays a worker's permission question, and reports back, with the live board on the right](docs/images/demo.gif)

*Recorded from a real run on a throwaway demo project (sped up). Email, host name and paths are replaced.*

## Why

You already keep many Claude Code sessions open: one per project, one on each GPU server, one in a container. tmux-dispatch makes one of them the Main that runs the rest:

- **Attaches to conversations you already have open.** Work happens in the worker's normal session, with its history, its project and its login. `tmux attach` any time to watch or take over.
- **A bridge between servers that can't see each other.** Your PC is the only machine that needs SSH access to each server. Server A computes, the dispatch copies the result over (`scp` A → your PC → B) and tells server B's worker to compare, continue or merge. The servers never connect, share credentials or even know about each other.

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

- **Local, SSH and docker workers alike.** One small Python script (`worker.py`, stdlib only) is piped over `ssh` to whatever machine runs the pane. Nothing to install on the workers.
- **You stay in charge.** When a worker hits a permission or choice prompt, the dispatch shows you the question and options as they are and types only the number you pick.
- **Reads replies from transcripts, not the screen.** `worker.py` follows the worker's `~/.claude/projects/*.jsonl` and returns at the exact end of the turn, so replies are complete and never cut by line wrapping.
- **Cheap on the master.** Workers end with a 3-line `Summary:` and the dispatch reads only that; you read full replies on the board.
- **A live board** next to the conversation (a Claude Code mod) and in the browser: each worker's state, what it is doing now, its model, account and 5-hour/weekly limit use, plus the ledger timeline. It never calls a model.

| | tmux-dispatch | [bassimeledath/dispatch](https://github.com/bassimeledath/dispatch) | [claude-squad](https://github.com/smtg-ai/claude-squad) |
|---|---|---|---|
| Who orchestrates | a Claude conversation | a Claude conversation | you, in a TUI |
| Workers | your **open** interactive sessions in tmux | new headless runs / subagents | new sessions per task |
| Workers on SSH servers | yes (and docker there) | no | no |
| **Servers that can't reach each other work together** (your PC as the hub) | **yes** | no | no |
| Worker questions | relayed to you, you pick | sent back through files | you, in each session |
| Replies read from | the worker's transcript | IPC files | — |
| Live board | terminal pane + web | — | TUI |

[Tmux-Orchestrator](https://github.com/Jedward23/Tmux-Orchestrator) also has Claude sessions drive each other in tmux.
Pick tmux-dispatch when your work is spread over machines and you want the sessions to stay yours. Pick bassimeledath/dispatch for short-lived background workers from several model vendors, claude-squad to juggle sessions by hand.

## Requirements

- [Claude Code](https://code.claude.com) on the dispatch machine and on each worker machine, logged in there.
- `tmux` and Python 3.8+ wherever a worker runs (macOS or Linux). Workers must be started **inside tmux**.
- For remote workers: SSH keys from the dispatch machine, ideally with connection reuse (`ControlMaster`, see the guide).
- The board needs a Claude Code version with mods (`claude plugin test` works). Without it, everything else still works.

## Install

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch && ~/.claude-tmux-dispatch/install.sh
```

This links the skill into `~/.claude/skills/tmux-dispatch` and adds the board to `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json` (backed up first). `--no-board` installs the skill only. To try the board without touching settings: `claude --plugin-dir ~/.claude-tmux-dispatch/skills/tmux-dispatch/board`.

## Quick start

```bash
# 1. a worker: any project, inside tmux
tmux new -s web -c ~/code/web-app 'claude'

# 2. the dispatch: its own folder, also inside tmux
mkdir -p ~/dispatch-home && cd ~/dispatch-home && git init
tmux new -s dispatch 'claude'
```

Then tell the dispatch conversation:

> Use tmux-dispatch. The worker "web" is the Claude in tmux pane web:0.0. Ask it to make the failing tests pass and commit. Show me any question it asks.

It finds the pane, sends the job with a header (`[dispatch · laptop · dispatch-home · 2026-01-05 14:05 UTC+0900 · #701909d3]`), waits, relays prompts, and answers with one line when the work is done. For the board, ask it to set up `dispatch/board.json` (example in [`examples/dispatch/`](examples/dispatch/)) and restart with `claude --continue`.

The [guide](docs/guide.md) walks through this with every command and its output.

## How it works

```mermaid
flowchart LR
  you([You]) <--> M
  subgraph local["Your machine"]
    M["dispatch<br/>Claude Code + tmux-dispatch skill"]
    B["board pane · web board<br/>(Claude Code mod)"]
    L[("dispatch/log.md<br/>ledger")]
    W1["worker: web<br/>Claude Code in tmux"]
  end
  subgraph gpu["gpu-box (SSH)"]
    W2["worker: trainer<br/>Claude Code in tmux"]
    subgraph box["docker: eval-box"]
      W3["worker: eval<br/>Claude Code in tmux"]
    end
  end
  M -- "python3 worker.py ask / choose" --> W1
  M -- "ssh gpu-box python3 - #lt; worker.py" --> W2
  M -- "ssh … docker exec -i eval-box python3 -" --> W3
  M --> L
  L --> B
  B -- "worker.py status, every 20 s" --> W1 & W2 & W3
```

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
  C->>J: user entry with #id, then the reply
  loop every 2 s
    P->>J: read new lines after #id
    P->>T: capture-pane: question on screen?
  end
  opt a permission or choice prompt
    P-->>M: {"state":"menu","screen":[…]}
    M-->>U: the question and options, as they are
    U->>M: "1"
    M->>P: choose web:0.0 1, then wait --id
  end
  C->>J: turn_duration (the turn is over)
  P-->>M: {"id","session_id","summary"}
  M->>M: ledger line in dispatch/log.md
  M-->>U: "web: done, commit 06fc150, 4 tests pass"
```

Cross-server walkthrough: [Bridging two servers that can't reach each other](docs/guide.md#bridging-two-servers-that-cant-reach-each-other). Details — state detection, queued messages, background jobs, the board — in [docs/guide.md](docs/guide.md#how-it-works).

## Screenshots

All from the same demo run.

| The dispatch relays a worker's permission prompt | The worker's own pane |
|---|---|
| ![](docs/images/master-relays-question.png) | ![](docs/images/worker-question.png) |

| Board: both workers waiting on you | Web board: full replies and the ledger |
|---|---|
| ![](docs/images/master-working.png) | ![](docs/images/web-board.png) |

## Repository layout

```
install.sh                         link the skill, load the board
skills/tmux-dispatch/
  SKILL.md                         what the dispatch Claude follows
  references/targets.md            reaching local / SSH / docker workers, and the traps
  scripts/worker.py                status · screen · ask · wait · choose · esc · stop
  scripts/test_worker.py           self-checks on real screens and transcripts
  board/                           Claude Code mod: board pane, web board, tests
examples/dispatch/                 board.json, workers.md, log.md
docs/guide.md, guide.ko.md         how it works, tutorial, recipes, FAQ
docs/demo/render.py                how the screenshots were made (tmux capture → PNG/GIF, with redaction)
```

## Tests

```bash
python3 skills/tmux-dispatch/scripts/test_worker.py       # worker.py, no tmux needed
claude plugin test skills/tmux-dispatch/board              # board logic (16 tests)
```

## Safety

- `worker.py` refuses to paste into a pane that is not running Claude: in a shell the text would run as commands.
- `ask` refuses while a question is on screen, so the Enter after a paste can never approve something.
- The dispatch never picks an option on its own unless you set a scope ("allow test runs without asking").
- The board reads `claude auth status` and the non-secret fields of `~/.claude.json`; it never reads tokens. The web board listens on `127.0.0.1` only.

## License

[MIT](LICENSE). Keep the copyright notice, and please credit this repository with a link when you use or adapt it (see the note at the top).
