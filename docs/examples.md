# Examples from real use

These come from the ledger of one dispatch that has run every day for weeks over a desktop, two GPU servers and containers on them. Project, machine and file names, numbers and contents are replaced with made-up ones; what was said and what the dispatch did are kept. Everything here is in [`SKILL.md`](../skills/tmux-dispatch/SKILL.md).

Each example: **what you say** → what the dispatch does → the lines it leaves in `dispatch/log.md` (the ledger the board draws from).

The workers used below:

| # | worker | where | project |
|---|---|---|---|
| 1 | `web` | this machine | `~/code/shop-web` |
| 2 | `report` | this machine | `~/code/report` |
| 3 | `blog` | this machine | `~/code/blog` |
| 4 | `trainer` | `gpu-a` (SSH) | `~/proj/model` |
| 5 | `eval` | `gpu-b` (SSH) → docker `eval-box` | `/work/eval` |

`gpu-a` and `gpu-b` cannot reach each other; the dispatch machine reaches both.

[한국어](examples.ko.md) · [Guide](guide.md)

---

## Windows

### Open a worker where there is none

> Open a window in ~/code/blog and have it write a post on binary search.

- No pane is open in that folder, so the dispatch first asks which model to use, with a recommendation (your request named none), then says in one line what it opens — `Opening tmux window blog in ~/code/blog (claude-sonnet-5-5, effort medium)` — and opens it. On another machine it asks first about that too, since it spends that machine's account.
- A new folder shows "Do you trust this folder?". That is a question too: the dispatch shows it to you and types only your pick.
- It adds `blog` to `workers.md` and `board.json`, checks `status` after ~10 s, sends the job and tells you how to look in: `tmux attach -t blog`.

```
- 2026-01-12 06:31 · blog · asked: (opened a new window) post on binary search, test the code samples, deploy, push
```

### A second job for a folder that already has a worker

> Also have shop-web redo the README screenshots.

- `web` is already open in `~/code/shop-web`, so no second window goes there: the job goes to `web` (queued if it is busy). If both jobs must run side by side, the dispatch checks the repository out with `git worktree add ../shop-web-shots -b shots` and opens a window there. Two windows in one folder overwrite each other's files and mix commits.

### Hook up a conversation you already have open

> The Claude in tmux pane `bench:0.0` inside the container eval-box on gpu-b is a worker too. Call it eval.

- `ssh gpu-b "docker exec eval-box tmux list-panes -a …"`, checks the pane runs `claude`, `status` → idle, adds `eval` to `board.json` with its host and container. From then on the one `watch` covers it like the rest.

### After a server reboot

> gpu-b was rebooted.

- `status` shows no Claude in the pane any more. Opening a Claude on another machine spends that machine's account, so the dispatch asks first; on yes it opens the window again with `claude --continue` in the same folder and checks `status`.

```
- 2026-01-12 03:11 · eval · note: container restarted, Claude reopened, it picked up where it left off
```

### Closing a worker

> We're done with blog. Close it.

- Before stopping, the dispatch lists what that worker still has open and asks once more, even though you said to stop:

  ```
  blog still has: old screenshots in README (put off), 1 open decision (image width on mobile). Stop it anyway?
  ```

- On yes: `stop` (a window opened as `claude` closes with it), removes it from `workers.md` and `board.json`. Later status tables leave it out; it comes back from the ledger only if you bring it up.

```
- 2026-01-12 02:43 · dispatch · note: blog stopped (you said yes), removed from the list. Left: old README screenshots, image-width decision
```

---

## Several workers

### Split one goal over two servers, then bring it together

> Have trainer and eval each make the accuracy table by input size on their own data, then have report put both into the next version.

- `report` writes the request once and commits it, so both servers get the same one. The dispatch sends the two `ask`s at once (each returns at once), and `watch` tells each end as it comes. When both are in, it sends `report` the next step, naming where each table came from.

```
- 2026-01-12 02:59 · trainer · asked(← report): accuracy table by input size, dataset A — as in the request (report 3f1c2aa), commit and push
- 2026-01-12 02:59 · eval · asked(← report): the same for dataset B
- 2026-01-12 03:01 · trainer · done(a1f3c09): table pushed, the overall row matches the report's current table
- 2026-01-12 03:02 · eval · done(7be2d41): table pushed
- 2026-01-12 03:02 · report · asked(← trainer, eval): add both tables and one figure as the next version
```

### Move files between servers that cannot reach each other

> Copy the code bundle from trainer to eval.

- `trainer` tries `scp` to `gpu-b` and finds no route. As the message header asks, it stops there and hands over the file list, the source path and the target path, instead of hunting for a way round.
- The dispatch carries it through its own machine: `scp gpu-a:… dispatch/transfer/2026-01-12_code-bundle/`, then `scp … gpu-b:…` and `docker cp` into `eval-box`. It compares checksums at both ends and tells `eval` where the files are. The copy in between stays in `dispatch/transfer/` (kept out of git), never in a home or temp folder.
- Personal or confidential data does not move at any step until you say so.

```
- 2026-01-12 17:13 · dispatch · job: code bundle gpu-a → gpu-b · 17:20
- 2026-01-12 17:15 · dispatch · job done: code bundle gpu-a → gpu-b
- 2026-01-12 17:15 · eval · note: 12 files from trainer are in /work/eval/retrain/code/, sha256 the same on both ends
```

Short things (a number, an answer, a few lines) go from one worker's summary straight into the other's next message, with no file.

---

## Questions and decisions

### A form of four questions, answered with numbers

`report` puts up a choice question with four tabs. The dispatch shows the questions and options as they are, numbered the way `choose` counts:

```
report asks (4 questions):
1 Size bands: 1) small and large (recommended)  2) 4 bands  3) 8 bands
2 Datasets:   1) A and B, N/A rows for the others (recommended)  2) A and B only
3 Shape:      1) table and figure (recommended)  2) table only  3) figure only
4 Values:     1) accuracy only (recommended)  2) accuracy and latency
```

> 1, 1, 1, 2

- `choose report --each 1,1,1,2`. "Recommended for all" works too. In a multi-select question you give several numbers joined by `+` (`--each 1+3,2`), or `0` for none.

### None of the options: say it in your own words

> None of these. In figure 2, besides the default setting, plot only each dataset's own best setting, so they can be compared.

- The dispatch types your words into the question's "type something else" field (`choose report N --b64 …`). The worker turned that rule into a new question, which came back the same way.

```
- 2026-01-12 02:07 · dispatch · decided: figure 2 points → typed: default setting plus each dataset's own best setting only
```

### Decide later

> Let me think about the wording.

- The dispatch writes a `pending:` line. Until you pick, the dispatch card on the board shows Need! with that question, so it does not get lost among the workers.

```
- 2026-01-12 00:41 · dispatch · pending: wording of the new rule (1 this text, recommended / 2 one line only / 3 leave it out)
- 2026-01-12 00:44 · dispatch · decided: wording of the new rule (1 this text, recommended / 2 one line only / 3 leave it out) → 1
```

### A worker that asks in its reply

A reply ends with "Should the result be HTML and PDF, or Word and PDF?" instead of a choice screen. The dispatch treats it the same: it shows you the question, and your answer goes in with the next `ask`.

---

## Handing decisions over

### One job, start to finish

> Add the talks list to the About page and deploy it. You handle it.

- "You handle it" (likewise "your call", "don't ask me") hands over the approvals inside this job. Before sending, the dispatch writes the scope down, including what still comes to you:

  ```
  - 2026-01-12 02:54 · dispatch · note: delegated: blog · About page talks list and deploy — one-time approvals and step order on the way to deploy are the dispatch's; "always allow", numbers and page content go to you
  ```

- The board shows `🔵 Delegated` on `blog`'s card.
- A permission prompt comes up: run a temporary screenshot script, then delete it. That is inside the scope, so the dispatch picks it and tells you so:

  ```
  [chose for you] run scripts/tmp-screenshot.js and delete it → 1 Yes, this time (allowed: one-time approvals on the way to deploy)
  What you want: the page deployed and checked on screen (your words when you handed it over)
  Worker's recommendation: 1 → kept
  Say so if you want it changed.
  ```

- When the end is reported: `note: delegation done: blog · About page talks list and deploy`, and the blue mark goes.

### A group of workers

> I'm leaving the size-benchmark work to you.

- With `groups` in `board.json` (say `size-bench`: `report`, `trainer`, `eval`), one line covers all three, and each of their cards shows `🔵 Delegated`. The scope says what still comes to you, for example moving raw data, deleting anything, publishing, and any number that disagrees with the last version.

### Standing delegations

> From now on, clearing worker conversations is your call.

The dispatch adds a line to its project's `CLAUDE.md`:

```
- Standing delegation: clearing a worker's conversation (/clear): when it is over about 200k tokens, idle, and has written its state to its notes and pushed
```

From then on it does it without asking and notes each one:

```
- 2026-01-12 06:41 · blog · note: conversation cleared by the dispatch (/clear) — over 230k tokens, idle, three posts committed and pushed (standing)
```

Another one people keep:

```
- Standing delegation: when a Codex review finds errors, carry it through: Codex's finding → that worker's Claude checks it → anything that changes a number is recomputed from scratch and checked once more → only confirmed fixes go into the next version; ask me when they disagree
```

The board reads these lines itself: the dispatch card counts them in `🔵 N delegated`, and opening it shows `(standing)` and the scope. To take one back, say so; the dispatch deletes the line.

---

## Watching

### "What's going on?"

> Where is everyone?

The dispatch looks at each worker (`status`) rather than trusting the ledger, and answers with one table. `#` is the board's card number:

| # | worker | Claude | running outside |
|---|---|---|---|
| 1, 3 | web, blog | idle | - |
| 2 | report | working: version 13 — the figure is left | - |
| 4 | trainer | question: which split to evaluate on | retraining · 04:30 |
| 5 | eval | idle | - |

Below it only what you must decide (here, trainer's question with its options), or one line: "Nothing to decide".

### You type straight into a worker

You type "the panel button is gone" into `web`'s own window. `watch` still tells the dispatch when `web` finishes or asks, marked `by: user`, and the ledger notes it as typed by you. The question `web` puts up reaches you through the dispatch like any other.

### Long jobs that run outside Claude

> Start the retraining on trainer and evaluate it when it finishes.

- The dispatch asks `trainer` to chain the evaluation after the training in its own run script and to start it in the background. The reply ends with one line above its summary:

  ```
  Still running: pid=48121 · retraining · 04:30
  ```

- The card's label turns **Running** with "retraining · 04:30" (`late?` once that time passes and it is still alive). When that pid ends, `watch` tells the dispatch once more (`event: job`) and it sends the next step.

### Numbers in notes are not facts

The ledger says "9 changes waiting", written hours ago. When the dispatch passes that on, it says when and where it was written and has the worker count again on the spot. (This came from a real slip: an old count from notes went on as fact and hid the real one.)

### The full reply is on the board

The dispatch passes on one line ("report finished: version 12, pushed") and reads only the worker's 3-line `Summary:`. You read the full reply on the board: Last reply on the card, or the web board (`w`) in a browser. A Need! card shows the whole question with its numbered options.

---

## Codex

### A Codex review, through the worker's Claude

> Have Codex review the code that made the report's numbers. Read-only; check each finding, don't fix anything yet.

- The dispatch sends this to `report`'s Claude; it never drives Codex itself. The card gets a teal Codex box (`review`, `Running · N min`).
- When the run ends, `watch` returns `event: "codex"`, and the dispatch asks `report` to read the result (`/codex:result`) and check each finding. `report` sorts them into right, not an error, and could not check, and names what goes into the next version.
- With the standing delegation above, the dispatch then carries the confirmed fixes on to the worker that owns those numbers, and asks you only when the two disagree.

---

## The dispatch's own conversation

- **When it grows long** (each step re-reads more than about a hundred thousand tokens), the dispatch updates the ledger and notes, commits, and suggests `/clear`.
- **After `/clear`, or in a new conversation,** it starts by running `status` on every worker named in the ledger's last lines and reports the table above, since the ledger tells only what was true when it was written.
