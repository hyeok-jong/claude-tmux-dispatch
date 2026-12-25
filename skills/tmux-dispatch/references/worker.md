# `worker.py` and the state hook in detail

## When `ask` returns without sending

If a hook on the worker's side refuses the request (for example one that allows only one open window per project), `ask` returns `{"sent":false,"blocked":"<the hook's words>"}` with exit code 1: nothing was asked, and `ask` takes the text that came back into the input box out again. Hand the job to the window that was opened first. `status` and the end notice of `watch` carry the same `blocked`.

**Returned with exit code 2 and nothing sent:**

1. **There is already text in that pane's input box** (the user's own typing): `{"error","input"}`. It would have gone in together with this request as one prompt. If what is there is a dispatch request (it starts with `[dispatch ·`) it is cleared and the new one goes. Add `--over-input` and send again only when `input` is a hint of Claude Code's own that nobody typed (a dim `Try "…"` placeholder on a new window, read as typed text).
2. **The pane's state is `unknown`** (a machine without the state hook): a question could be up and nobody would know. Look at `screen`, and only when it is at its prompt send again with `--no-hook`. The end of a request sent that way cannot be told by `watch` (`unknown` is not `idle`): read the answer with `wait <pane> --id <id>`.
3. **`--from` is missing.**

## A pane that another dispatch looks after

A worker belongs to the dispatch that has it registered and watches it. Each time `watch` looks at a worker it leaves that dispatch's name and the time next to the pane's state file (`~/.claude/dispatch-state/<pane>.watch`). The file stays on the worker's machine, so workers over SSH and docker work the same way. `watch` builds its own name in the same form as `FROM` (`<machine> · <project folder name>`). A dispatch whose `--from` for `ask` differs from that form starts `watch <project folder> --from "$FROM"` to give it the same name (otherwise its own requests read as someone else's).

- **The one sending:** before sending, read `ask <pane> --from "$FROM" --check`. It sends nothing and leaves no mark on the pane (`status --from` leaves the caller's name, so do not use it for this). If `{"check":true,"state"}` comes back with `owner` and `warning`, another dispatch looks after that pane: tell the user in one line which dispatch it is and ask whether to send (if the user has already clearly said to send straight into that pane, only tell them). When you send: if the name in `ask --from` differs from the one that looks after the pane, the result carries `owner` and `warning`. The request goes in all the same (`"sent":true`). They also come when `ask` is refused because a question is up (exit code 3), so you know before answering that question. `choose` cannot tell who is answering, so it adds them only when given `--from`. The end and question notices go only to the owner's `watch`, so after sending straight in, tell the user which dispatch's pane got what.
- **The one that looks after it:** the moment another dispatch puts a request in, `watch` says so with `event: "start"` (once per request, never for a request this dispatch sent; when a question comes up or the turn ends before `watch`'s next look, only that notice comes, with no `start`). When it comes, tell the user at once in one line who put what in. `from` in the `watch` notice is the dispatch that sent the request. An end or question with `"other": true` is not this dispatch's work: tell the user who put it in and note it in the ledger. This dispatch does not answer the question that request raises, even inside a delegated scope.
- **How long a pane counts as looked after:** one that `watch` looked at within 30 minutes. `watch` looks every round: 15 s for SSH and docker workers, and for this machine's workers the longer of 15 s and the step chosen with the panel's `Local` button (60 s if `Local` is 60). If "looked N s ago" in `warning` is far beyond that, that `watch` is not looking at the pane now (the worker was put down, or the `watch` is off).

## Exit codes

Every command prints one line of JSON and ends (except `screen`, which prints the screen as it is). The reason of an error is in `error`.

| command | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| `ask` | sent (`sent:true`); `--check` only reads (`check:true`) | put in but did not go in (4 Enters), or a hook on the worker's side refused it (`blocked`) | not sent: no `--from`, a pane whose state is unknown (without `--no-hook`), text already in the input box | a question screen is up, or came up while sending |
| `choose` | answered (`state: gone` when the chosen option closed the window) | pressed, but the question is still up (`answered:false`) | that number is not on screen, the number of questions and of `--each` differ, a pane without the state hook (`unknown`) | — |
| `wait` | got the answer | timeout (`timeout`), or the turn was cut by an API error (`failed`) | no conversation record for that pane, an empty `--id` | stopped on a question (`state: menu`) |
| `watch` | something to tell, or a `watch` already runs for that project (`{"already": <pid>}`, no new one starts) | timeout (`timeout`), no `board.json` | — | — |
| `stop` | seen closed (`stopped:true`) | `/exit` went in but the window is still there (`stopped:false`: the screen shows the close confirmation, or it is still closing) | refused: busy, on a question, or a pane without the state hook (`unknown`) | — |
| `codex` | the result text | no such Codex run in that conversation | — | — |
| `status`, `screen`, `peek`, `esc` | 0 when the pane exists (`peek` also when the pane is gone or there is no tmux server: that pane is `null`) | — | no such pane, or not Claude Code (not `peek`) | — |

Except for `watch` and `peek`, any command ends with `{"error":"no such pane: …"}` and exit code 2 when there is no such pane, and with `{"error":"pane <pane> runs '<program>', not claude"}` and exit code 2 when that pane is not Claude Code (nothing is pasted into a shell: it would run as commands).

## How a worker's state is known

**A worker's state comes from hooks on the worker's side.** `install.sh` adds `scripts/state_hook.py` to `settings.json` on every machine that runs workers. A Claude inside a tmux pane writes working, question (**with the question itself**) or idle, turn and question numbers (`turn`, `done`, `ask`) and who asked (`by`, `id`, from the `.sent` file `ask` leaves) to `~/.claude/dispatch-state/<tmux pane>.json` on each request, tool call, question and turn end (on a tmux server other than the usual one the name ends with that server's mark: each server numbers its panes from `%0`, so two servers would overwrite one file). `status`, `ask`, `wait`, `watch` and the board read that file. Outside tmux the hook does nothing; each run takes about 16 ms and no tokens.

Guessing from screen text breaks with every new screen layout (a two-tab question was taken for idle and nobody was told), and a question is not in the transcript until it is answered. Esc runs no hook, so an `[Request interrupted by user` line in the transcript after the hook's time means idle. A usage limit or API error cuts a turn without a `Stop`: the `StopFailure` hook writes it, and without that hook the last line of the transcript (the error entry Claude Code leaves) says the same. A running conversation picks the hook up from its next request. Only the folder-trust and account screens, which come before the session and its hooks, are read from the screen. A pane without the hook is `unknown` (NO HOOK on the board): run `install.sh` on that machine.

## Testing changes to this skill's code

While changing `worker.py` or a hook, run only the replays that matter, by name (`python3 -B scripts/test_regressions.py r_codex …`), and all of them (8 at a time, about 1.5 minutes) once before you push. They run on a tmux server of their own (`scripts/test_tmux.py`), so their windows stay out of your list and none is left behind when a run is cut short. New tests that use tmux use that server too.
