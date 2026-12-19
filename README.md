# claude-tmux-dispatch

**One dispatch for all your Claude Code conversations.** You keep dozens of Claude Code conversations open at once — different projects, different machines, GPU servers, containers. tmux-dispatch turns one of them into your **dispatch**, a command center: from one screen you watch every conversation, hand out work, and answer their permission and choice questions.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/main-dark.svg">
    <img src="docs/images/main-light.svg" width="900" alt="One dispatch conversation in the middle controls many Claude Code conversations on your PC, a GPU server over SSH and a docker container on another server">
  </picture>
</p>

Under the hood it is **multi-agent orchestration for Claude Code over tmux**: the dispatch pastes jobs into sessions already open in tmux (local, over SSH, inside docker), reads their replies from their own transcripts, relays every prompt to you, and shows them all on a live board.

One example of what that makes possible — **cross-server work through your PC as the hub:** two SSH servers that cannot reach each other (different institutions, separate firewalls, no shared network or accounts) can still work on one goal. The dispatch takes server A's result and hands it to the worker on server B.

[한국어 README](README.ko.md) · [Full guide](docs/guide.md) · [가이드 (한국어)](docs/guide.ko.md)


> [!IMPORTANT]
> **Using, copying or adapting this project? Please credit it.** It is MIT-licensed, so you may use, change and redistribute it. MIT requires keeping the copyright notice in [LICENSE](LICENSE); beyond that, I ask that anything built from this repository names it with a link, for example:
> `Based on claude-tmux-dispatch (https://github.com/hyeok-jong/claude-tmux-dispatch)`

![A dispatch conversation sends two jobs, relays a worker's permission question, and reports back, with the live board on the right](docs/images/demo.gif)

*Recorded from a real run on a throwaway demo project (sped up). Email, host name and paths are replaced.*

## Why

You already keep many Claude Code sessions open: one per project, one on each GPU server, one in a container. tmux-dispatch makes one of them the dispatch that runs the rest:

- **Attaches to conversations you already have open.** Work happens in the worker's normal session, with its history, its project and its login. `tmux attach` any time to watch or take over.
- **A bridge between servers that can't see each other.** Your PC is the only machine that needs SSH access to each server. Server A computes, the dispatch copies the result over (`scp` A → your PC → B) and tells server B's worker to compare, continue or merge. The servers never connect, share credentials or even know about each other.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hub-dark.svg">
    <img src="docs/images/hub-light.svg" width="900" alt="Your PC in the middle talks to server A and server B over SSH; the two servers have no connection to each other">
  </picture>
</p>

- **Local, SSH and docker workers alike.** One small Python script (`worker.py`, stdlib only) is piped over `ssh` to whatever machine runs the pane. Nothing to install on the workers.
- **Workers can be on different Claude accounts.** Each worker is an ordinary Claude Code session that runs under whatever account is signed in on its machine, and its usage counts against that account. So one dispatch can direct your laptop on one subscription, a lab server on another, and — with their permission and SSH access to that tmux session — a colleague's session on their own account.
- **Work you give a worker yourself reaches the dispatch too.** Type straight into any worker's window and the dispatch still gets a notification when it finishes or asks a question, marked as yours (`by: user`) rather than the dispatch's.
- **You stay in charge.** When a worker hits a permission or choice prompt, the dispatch shows you the question and options as they are and types only the number you pick.
- **Reads replies from transcripts, not the screen.** `worker.py` follows the worker's `~/.claude/projects/*.jsonl` and returns at the exact end of the turn, so replies are complete and never cut by line wrapping.
- **Cheap on the dispatch.** Workers end with a 3-line `Summary:` and the dispatch reads only that; you read full replies on the board.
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
| **Workers signed in to different Claude accounts** | **yes** (each uses its own login and limits) | not checked | not checked |

[Tmux-Orchestrator](https://github.com/Jedward23/Tmux-Orchestrator) also has Claude sessions drive each other in tmux.
**Compared with Claude Code's built-in multi-agent features** (as their docs describe them): [subagents](https://code.claude.com/docs/en/sub-agents) "work within a single session" and "count toward the same usage limits as your main conversation"; [agent teams](https://code.claude.com/docs/en/agent-teams) are experimental, spawned by a lead, with "one team per session"; [cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging) connects *your own* sessions — on other machines only through Remote Control with a claude.ai sign-in, and not between a container and its host. tmux-dispatch needs only tmux and SSH, so it also reaches sessions those features don't: in docker, on servers without Remote Control, or signed in to other accounts.

Pick tmux-dispatch when your work is spread over machines and you want the sessions to stay yours. Pick bassimeledath/dispatch for short-lived background workers from several model vendors, claude-squad to juggle sessions by hand.

## Requirements

- [Claude Code](https://code.claude.com) on the dispatch machine and on each worker machine, logged in there.
- `tmux` and Python 3.8+ wherever a worker runs (macOS or Linux). Workers must be started **inside tmux**.
- On each worker machine, run `install.sh` too (`--no-board` is enough): it adds the state hook that tells the dispatch whether that Claude is working, asking or resting. Without it the dispatch falls back to guessing from the screen.
- For remote workers: SSH keys from the dispatch machine, ideally with connection reuse (`ControlMaster`, see the guide).
- The board needs a Claude Code version with mods (`claude plugin test` works). Without it, everything else still works.

## Install

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch && ~/.claude-tmux-dispatch/install.sh
```

This links the skill into `~/.claude/skills/tmux-dispatch`, adds the state hook (`scripts/state_hook.py`) to the hooks in `~/.claude/settings.json`, and adds the board to `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json` (backed up first). `--no-board` leaves the board out (skill and hook only). To try the board without touching settings: `claude --plugin-dir ~/.claude-tmux-dispatch/skills/tmux-dispatch/board`.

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

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/flow-dark.svg">
    <img src="docs/images/flow-light.svg" width="900" alt="Five steps: dispatch pastes the job, the worker works, a question appears and dispatch shows it to you, you pick and dispatch types it, dispatch reads the reply from the transcript">
  </picture>
</p>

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
install.sh                         link the skill, add the state hook, load the board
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
