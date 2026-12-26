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

[한국어 README](README.ko.md) · [Full guide](docs/guide.md) · [Examples from real use](docs/examples.md) · [가이드 (한국어)](docs/guide.ko.md)

![A dispatch conversation sends two jobs, relays a worker's permission question, and reports back, with the live board on the right](docs/images/demo.gif)

*Recorded from a real run on a throwaway demo project (sped up). Email, host name and paths are replaced.*

## See it in use

Five things from a dispatch that runs every day, with what you actually see (names made up). More in [Examples from real use](docs/examples.md).

### 1. "You handle it": the dispatch decides inside the job, and shows it in blue

> **You:** Add rate limiting to /login and deploy it. You handle it.

"You handle it" (also "your call", "don't ask me") hands the approvals inside this job to the dispatch. Before sending, it writes down what it may decide and what still comes to you:

```
- 17:00 · dispatch · note: delegated: api · rate limiting on /login, through deploy — one-time approvals and step order
  on the way to deploy; "always allow" and the limits themselves go to the user
- 17:01 · api · asked: add rate limiting to /login, have Codex write it
```

From then on the board marks the worker **🔵 Delegated**, and the dispatch card counts **🔵 1 delegated**, so you see at a glance which jobs run without you:

<p align="center"><img src="docs/images/board-delegated.png" width="420" alt="The board: the dispatch card shows 1 delegated in blue, the api card shows Delegated in blue next to its name, with a Codex box running inside"></p>

When the worker asks for a permission inside that scope, the dispatch answers it and tells you right away what it picked and why:

```
[chose for you] api · run the new tests (npm test -- login) → 1 Yes, this time (allowed: one-time approvals on the way to deploy)
What you want: rate limiting on /login, deployed (your words when you handed it over)
Worker's recommendation: 1 → kept
Say so if you want it changed.
```

"Always allow", or anything outside the scope, still comes to you as a question. When the job is done, the ledger gets `delegation done:` and the blue mark goes.

### 2. Two servers that can't reach each other, one result

> **You:** Have trainer (gpu-a) and eval (gpu-b) each build the accuracy table on their own data, then have report merge both.

```
dispatch  Sent trainer and eval. I'll tell you as each one ends.
dispatch  trainer finished: table pushed (a1f3c09).
dispatch  eval needs trainer's code bundle and gpu-b can't reach gpu-a, so I'm carrying it:
          gpu-a → dispatch/transfer/2026-01-12_code-bundle/ → gpu-b (docker cp into eval-box), sha256 matches.
dispatch  eval finished: table pushed (7be2d41). Sent report both tables.
```

Your PC is the only machine that needs SSH to both servers. They never connect or share accounts.

### 3. A worker's question, answered with numbers

A worker puts up a choice question. The board turns its card into **Need!** with the whole question, and the dispatch shows you the options as they are:

```
report asks (4 questions):
1 Size bands: 1) small and large (recommended)  2) 4 bands  3) 8 bands
2 Datasets:   1) A and B, N/A rows for the others (recommended)  2) A and B only
3 Shape:      1) table and figure (recommended)  2) table only  3) figure only
4 Values:     1) accuracy only (recommended)  2) accuracy and latency
```

> **You:** 1, 1, 1, 2

The dispatch types exactly that, one number per tab. None of the options fit? Say it in your own words and it goes into the "type something else" field.

<p align="center"><img src="docs/images/board-need-shells.png" width="420" alt="The board with a Need! card showing the worker's question and its numbered options"></p>

### 4. "Where is everyone?"

> **You:** Where is everyone?

It looks at every worker now (not at its notes) and answers with one table, numbered like the board:

| # | worker | Claude | running outside |
|---|---|---|---|
| 1, 3 | web, blog | idle | - |
| 2 | report | working: version 13, the figure is left | - |
| 4 | trainer | question: which split to evaluate on | retraining · 04:30 |
| 5 | eval | idle | - |

Below it only what you must decide, here trainer's question with its options.

### 5. Open a window, close a window

> **You:** Open a window in ~/code/blog and have it write a post on binary search.

```
dispatch  Opening tmux window blog in ~/code/blog (claude-sonnet-5-5, effort medium). Look in with: tmux attach -t blog
dispatch  blog asks "Do you trust this folder?": 1) No, exit  2) Yes, I trust this folder
```

> **You:** We're done with blog. Close it.

```
dispatch  blog still has: old screenshots in README (put off), 1 open decision (image width). Stop it anyway?
```

A new window is opened after the dispatch asks which model to use (with a recommendation), and with the model and the effort named: `medium` unless the job needs more, and then the dispatch recommends a higher one and asks first. When closing, it asks once more because something is still open, then stops it and takes it off the board.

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
- **You stay in charge.** When a worker hits a permission or choice prompt, the dispatch shows you the question and options as they are and types only the number you pick. Give it a scope and it picks inside that scope only, and tells you what it picked and why.
- **Codex runs show up too.** When a worker's Claude hands a job to OpenAI Codex, its card gets a teal Codex box (Running → Done, with one line on what it did) and the board shows Codex's own limits; the dispatch hears when the run ends. The dispatch never drives Codex itself: it goes through that worker's Claude ([below](#codex-on-the-board)).
- **Reads replies from transcripts, not the screen.** `worker.py` follows the worker's `~/.claude/projects/*.jsonl` and returns at the exact end of the turn, so replies are complete and never cut by line wrapping.
- **Cheap on the dispatch.** Workers end with a 3-line `Summary:` and the dispatch reads only that; you read full replies on the board.
- **A live board** next to the conversation (a Claude Code mod) and in the browser: each worker's state (WORKING · Need! · BREAK, and Stopped when a usage limit or API error cut a turn), what it is doing now, its model, account and 5-hour/weekly limit use, background shells and jobs, Codex runs, plus the ledger timeline. This machine's workers are looked at every 10 s (the pane's `Local` button picks 5, 10, 20 or 60), SSH and docker workers every 15 s. It never calls a model.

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
- On each worker machine, run `install.sh` too (`--no-board` is enough): it adds the state hook that tells the dispatch whether that Claude is working, asking, resting, or was cut off by a usage limit. A pane without it shows as `unknown` (NO HOOK on the board); the dispatch does not guess from the screen.
- For remote workers: SSH keys from the dispatch machine, ideally with connection reuse (`ControlMaster`, see the guide).
- The board needs a Claude Code version with mods (`claude plugin test` works). Without it, everything else still works.

## Install

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch && ~/.claude-tmux-dispatch/install.sh
```

This links the skill into `~/.claude/skills/tmux-dispatch`, adds the state hook (`scripts/state_hook.py`) and a Stop hook (`scripts/watch_check.py`: a dispatch conversation may not end its turn while its watch is off) to the hooks in `~/.claude/settings.json`, and adds the board to `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json` (backed up first). `--no-board` leaves the board out (skill and hook only). To try the board without touching settings: `claude --plugin-dir ~/.claude-tmux-dispatch/skills/tmux-dispatch/board`.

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

It finds the pane, sends the job with a header (`[dispatch · laptop · dispatch-home · 2026-01-05 14:05 UTC+0900 · #701909d3]`), keeps one `watch` running that tells it when any worker finishes or asks something, relays prompts, and answers with one line when the work is done. For the board, ask it to set up `dispatch/board.json` (example in [`examples/dispatch/`](examples/dispatch/)) and restart with `claude --continue`.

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
  W1 & W2 & W3 -. "watch: turn ended · question · job or Codex run ended" .-> M
  M -- "ssh gpu-box python3 - #lt; worker.py" --> W2
  M -- "ssh … docker exec -i eval-box python3 -" --> W3
  M --> L
  L --> B
  B -- "worker.py status, every 10-15 s" --> W1 & W2 & W3
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/flow-dark.svg">
    <img src="docs/images/flow-light.svg" width="900" alt="Five steps: dispatch pastes the job, the worker works, a question appears and dispatch shows it to you, you pick and dispatch types it, dispatch reads the reply from the transcript">
  </picture>
</p>

Cross-server walkthrough: [Bridging two servers that can't reach each other](docs/guide.md#bridging-two-servers-that-cant-reach-each-other). Details — state detection, queued messages, background jobs, the board — in [docs/guide.md](docs/guide.md#how-it-works).

## Codex on the board

A worker's Claude can hand a review or a coding job to OpenAI Codex through the [Codex plugin for Claude Code](https://github.com/openai/codex-plugin-cc). The board picks that up from the plugin's own job records, with no model call:

- **A teal Codex box inside that worker's card**, one per run: a small Codex character (a prompt that keeps typing while it runs), `coding` or `review`, what it is on, and `Running · N min`; when it ends, a still `✓`, `Done · 19:40 · took 12 min` (or `Failed`, `Cancelled`, `Lost`) and one line on what it did. An ended box stays 30 minutes, or until you click `Close`; `Close all` clears that worker's ended boxes at once. The web board shows the same boxes.
- **Codex history:** open a card for its last five runs; click one for Codex's full result.
- **Codex limits** next to Claude's on the account line (`Codex 5h 23% (resets 18:50) · Week 9% (resets Fri 17:00)`, with the time each limit resets), read from the newest `~/.codex/sessions` log on that machine, with the same colour levels. Like Claude's, each card shows only its own machine's reading, with its Codex account and plan and when that run was (`last run 12/22 01:45`); each Codex box repeats what is used and left.
- **A notification when a Codex run ends:** `watch` returns `event: "codex"`, and the dispatch asks that worker's Claude to read the result (`/codex:result`), check the diff and tests, and carry on.

The box has **no number key and no card of its own**: the dispatch cannot tell Codex what to do. It always goes through the worker's Claude, which called Codex as a tool in the same folder and session, and which checks the result before anything is committed.

![The board with a Codex box typing while it runs](docs/images/board-codex.gif)

## Card pictures

Each card has a small picture that moves with the worker's state. Pick one with `icon` at the top level of `dispatch/board.json`:

| `"icon"` | what you see |
|---|---|
| `"claude"` (default) | the small mascot, walking while the worker works |
| `"motion"` | a CPU while working, a red question mark on a question, a coffee at rest |
| `"none"` | no picture, more room for text |

It applies to the board pane and the web board alike.

## Screenshots

### The board, with example data

Made-up workers, machines and accounts (`docs/demo/example_board.py` builds the folder; nothing real is shown).

| The board pane: WORKING, Need!, BREAK, ended Codex runs (Done, Failed) | Need! with a question, a worker with a background shell left |
|---|---|
| ![](docs/images/board-overview.png) | ![](docs/images/board-need-shells.png) |

| Web board (light) | Web board (dark) |
|---|---|
| ![](docs/images/web-board-light.png) | ![](docs/images/web-board-dark.png) |

### From the demo run

Recorded with two throwaway demo projects; the account and its limits are made up.

| The dispatch relays a worker's permission prompt | The worker's own pane |
|---|---|
| ![](docs/images/master-relays-question.png) | ![](docs/images/worker-question.png) |

| You answered; both workers working | Web board: full replies and the ledger |
|---|---|
| ![](docs/images/master-working.png) | ![](docs/images/web-board.png) |

## Repository layout

```
install.sh                         link the skill, add the state hook, load the board
skills/tmux-dispatch/
  SKILL.md                         what the dispatch Claude follows
  references/                      parts of the skill the dispatch opens when needed: targets.md (reaching local / SSH / docker workers, the traps, opening windows), worker.md (exit codes, how state is known), board.md (the board in detail), transfer.md (files between workers)
  scripts/worker.py                status · screen · ask · wait · choose · esc · codex · stop · watch
  scripts/state_hook.py            the worker's state hook; watch_check.py: the dispatch's Stop hook
  scripts/test_worker.py           self-checks on real screens and transcripts
  scripts/test_regressions.py      every fault seen so far, replayed on fake Claudes in tmux (fake_claude.py)
  scripts/test_tmux.py             the tests' own tmux server, so their windows stay out of your list
  board/                           Claude Code mod: board pane, web board, tests
examples/dispatch/                 board.json, workers.md, log.md
docs/guide.md, guide.ko.md         how it works, tutorial, recipes, FAQ
docs/examples.md, examples.ko.md   examples from real use: what you say, what the dispatch does
docs/demo/                         how the screenshots were made: example_board.py (example data), crop_ansi.py, render.py (tmux capture → PNG/GIF)
```

## Tests

```bash
python3 skills/tmux-dispatch/scripts/test_worker.py       # worker.py, no tmux needed
python3 -B skills/tmux-dispatch/scripts/test_regressions.py  # past faults on fake Claudes in tmux (8 at a time, about 1.5 minutes; add names to run some, e.g. r_codex)
python3 -B skills/tmux-dispatch/board/web/test_server.py  # web board
claude plugin test skills/tmux-dispatch/board              # board logic (53 tests)
```

## Safety

- `worker.py` refuses to paste into a pane that is not running Claude: in a shell the text would run as commands.
- `ask` refuses while a question is on screen, so the Enter after a paste can never approve something.
- The dispatch never picks an option on its own unless you set a scope ("allow test runs without asking").
- The board reads `claude auth status` and the non-secret fields of `~/.claude.json`; it never reads tokens. The web board listens on `127.0.0.1` only.

## License

[MIT](LICENSE). Keep the copyright notice, and please credit this repository with a link when you use or adapt it (see the note below).

> [!IMPORTANT]
> **Using, copying or adapting this project? Please credit it.** It is MIT-licensed, so you may use, change and redistribute it. MIT requires keeping the copyright notice in [LICENSE](LICENSE); beyond that, I ask that anything built from this repository names it with a link, for example:
> `Based on claude-tmux-dispatch (https://github.com/hyeok-jong/claude-tmux-dispatch)`
