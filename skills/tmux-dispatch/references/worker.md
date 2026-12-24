# `worker.py` and the state hook in detail

## When `ask` returns without sending

If a hook on the worker's side refuses the request (for example one that allows only one open window per project), `ask` returns `{"sent":false,"blocked":"<the hook's words>"}` with exit code 1: nothing was asked, and `ask` takes the text that came back into the input box out again. Hand the job to the window that was opened first. `status` and the end notice of `watch` carry the same `blocked`.

**Returned with exit code 2 and nothing sent:**

1. **There is already text in that pane's input box** (the user's own typing): `{"error","input"}`. It would have gone in together with this request as one prompt. If what is there is a dispatch request (it starts with `[dispatch ·`) it is cleared and the new one goes. Add `--over-input` and send again only when `input` is a hint of Claude Code's own that nobody typed (a dim `Try "…"` placeholder on a new window, read as typed text).
2. **The pane's state is `unknown`** (a machine without the state hook): a question could be up and nobody would know. Look at `screen`, and only when it is at its prompt send again with `--no-hook`. The end of a request sent that way cannot be told by `watch` (`unknown` is not `idle`): read the answer with `wait <pane> --id <id>`.
3. **`--from` is missing.**

## Exit codes

Every command prints one line of JSON and ends. The reason of an error is in `error`.

| command | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| `ask` | sent (`sent:true`) | put in but did not go in (4 Enters), or a hook on the worker's side refused it (`blocked`) | not sent: no `--from`, a pane whose state is unknown (without `--no-hook`), text already in the input box | a question screen is up, or came up while sending |
| `choose` | answered | pressed, but the question is still up (`answered:false`) | that number is not on screen, the number of questions and of `--each` differ, a pane without the state hook (`unknown`) | — |
| `wait` | got the answer | timeout (`timeout`), or the turn was cut by an API error (`failed`) | no conversation record for that pane, an empty `--id` | stopped on a question (`state: menu`) |
| `watch` | something to tell | timeout (`timeout`), no `board.json` | — | — |
| `stop` | closed | — | refused: busy, on a question, or a pane without the state hook (`unknown`) | — |
| `codex` | the result text | no such Codex run in that conversation | — | — |
| `status`, `screen`, `peek`, `esc` | always 0 | — | — | — |

Except for `watch` and `peek`, any command ends with `{"error":"no such pane: …"}` when there is no such pane, and with `{"error":"pane <pane> runs '<program>', not claude"}` and exit code 2 when that pane is not Claude Code (nothing is pasted into a shell: it would run as commands).

## How a worker's state is known

**A worker's state comes from hooks on the worker's side.** `install.sh` adds `scripts/state_hook.py` to `settings.json` on every machine that runs workers. A Claude inside a tmux pane writes working, question (**with the question itself**) or idle, turn and question numbers (`turn`, `done`, `ask`) and who asked (`by`, `id`, from the `.sent` file `ask` leaves) to `~/.claude/dispatch-state/<tmux pane>.json` on each request, tool call, question and turn end (on a tmux server other than the usual one the name ends with that server's mark: each server numbers its panes from `%0`, so two servers would overwrite one file). `status`, `ask`, `wait`, `watch` and the board read that file. Outside tmux the hook does nothing; each run takes about 16 ms and no tokens.

Guessing from screen text breaks with every new screen layout (a two-tab question was taken for idle and nobody was told), and a question is not in the transcript until it is answered. Esc runs no hook, so an `[Request interrupted by user` line in the transcript after the hook's time means idle. A usage limit or API error cuts a turn without a `Stop`: the `StopFailure` hook writes it, and without that hook the last line of the transcript (the error entry Claude Code leaves) says the same. A running conversation picks the hook up from its next request. Only the folder-trust and account screens, which come before the session and its hooks, are read from the screen. A pane without the hook is `unknown` (NO HOOK on the board): run `install.sh` on that machine.

## Testing changes to this skill's code

While changing `worker.py` or a hook, run only the replays that matter, by name (`python3 -B scripts/test_regressions.py r_codex …`), and all of them (8 at a time, about 1.5 minutes) once before you push. They run on a tmux server of their own (`scripts/test_tmux.py`), so their windows stay out of your list and none is left behind when a run is cut short. New tests that use tmux use that server too.
