"""A stand-in Claude Code for test_regressions.py: runs in a tmux pane, fires the real state_hook.py at the same moments
Claude Code does, writes a transcript like Claude Code's, and draws an input box between ─── rules.
The last line of each request is a command: SLEEP n · ASK k · ASKSUB k (a subagent's tools run while the question is up) ·
ASKM k (the first question is multi-select: digits toggle, Right moves on) · PERM · BG n (wakes itself with a task notice after n s) ·
WAKESTOP n (wakes with a Stop only) · JOB n (a detached process with the session id) · TMUXJOB n (in a new tmux session,
reported by a Still running line) · SHELL n (a background shell under Claude) · HOOKHELPER (a hook helper left at Stop) ·
INNER (a claude -p inside fires a Stop) · ABSORB n (what is typed in the next n s is read into this turn, as Claude Code
does with a queued message: its prompt hook fires, no turn of its own) · BLOCKED (another hook refuses the request: Claude Code's own entry, no turn, the text back in the box) ·
HOLD (the next /exit asks first, as Claude Code does while a shell of its own runs: 1 leaves, anything else stays) ·
LIMIT (a usage limit cuts the turn: Claude Code's own error entry and no Stop hook, as a real window left it) · LIMITHOOK (the same, and the
StopFailure hook the docs name for it) · QUOTE n (interrupt words quoted mid-turn, then n s more work) · COMPACT (a compaction summary) · /exit. Esc stops a turn without a Stop hook.
FAKE_TAG: a word unique to the test run. FAKE_SWALLOW=n: the first n Enters are swallowed (a slow remote pane).
Ctrl-U takes the last line of the box, one line per press, as Claude Code's does (seen on 2.1.352).
FAKE_SUGGEST=1: an empty box shows a dim suggestion, as Claude Code's does (`Try "fix lint errors"`)."""
import datetime, json, os, re, select, subprocess, sys, termios, time, tty, uuid

HOOK = os.environ["FAKE_HOOK"]
if "--inner" in sys.argv:  # a `claude -p` run inside the worker: its own hooks fire with the pane's TMUX_PANE
    subprocess.run([sys.executable, HOOK], input=json.dumps({"hook_event_name": "Stop", "session_id": "inner"}), text=True)
    sys.exit(0)
sid = str(uuid.uuid4())
proj = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects", re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()))
os.makedirs(proj, exist_ok=True)
tr = os.path.join(proj, sid + ".jsonl")
fd = sys.stdin.fileno()
old = termios.tcgetattr(fd)
tty.setcbreak(fd)
swallow = int(os.environ.get("FAKE_SWALLOW") or 0)
wake = []  # (at, how)
holding = []  # HOLD: /exit asks first


def hook(ev, **kw):
    subprocess.run([sys.executable, HOOK], input=json.dumps({"hook_event_name": ev, "session_id": sid, "cwd": os.getcwd(), "transcript_path": tr, **kw}), text=True)


def log(**e):
    e["timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    with open(tr, "a") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def box(text="", hint=""):
    if not (hint or text.strip()) and os.environ.get("FAKE_SUGGEST") in ("1", "colour"):  # also after a lone Enter: it does nothing there
        # "colour": a colour of its own after the dim, as a themed Claude Code draws it
        hint = ('\x1b[2m\x1b[38;5;244m' if os.environ.get("FAKE_SUGGEST") == "colour" else '\x1b[2m') + 'Try "fix lint errors"\x1b[0m'
    print("\n" + "─" * 40 + "\n❯ " + (hint or text.replace("\r", "\n").rstrip("\n").replace("\n", "\n  ")) + "\n" + "─" * 40, flush=True)  # a line a row, as Claude Code draws it


def getc(timeout=None):
    r, _, _ = select.select([fd], [], [], timeout)
    return os.read(fd, 4096).decode(errors="replace") if r else None


queued = []


def work(secs):
    """Busy for secs; Esc ends it (False). Typed meanwhile = queued, shown as Claude shows it."""
    end = time.time() + secs
    while time.time() < end:
        c = getc(0.2)
        if c and "\x1b" in c:
            return False
        if c:
            queued.append(c)
            box(hint="Press up to edit queued messages")
    return True


def reply(text):
    rid = uuid.uuid4().hex
    log(type="assistant", message={"id": rid, "role": "assistant", "content": [{"type": "text", "text": text}]})
    log(type="system", subtype="turn_duration", durationMs=1)
    print(text, flush=True)
    hook("Stop")
    box()


def interrupted():
    log(type="user", message={"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]})
    print("Interrupted", flush=True)
    box()


def detach(argv, env_sid=True):
    env = dict(os.environ, **({"CLAUDE_CODE_SESSION_ID": sid} if env_sid else {}))
    subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *argv, os.environ["FAKE_TAG"]], env=env)  # FAKE_TAG: how the test finds what it left running


def answer(n):
    """Wait for n digits (+ Enter when several, the Submit tab); Esc = interrupted."""
    got = ""
    while len(got) < n:
        c = getc() or ""
        if "\x1b" in c:
            return None
        got += "".join(x for x in c if x.isdigit())
    if n > 1:
        while "\r" not in (c := getc() or "") and "\n" not in c:
            pass
    return got


def answers(qs):
    """As answer(), for a form with multi-select questions: there a digit toggles and Right (not a digit) moves on."""
    got = []
    for q in qs:
        on = set()
        while True:
            c = getc() or ""
            on ^= set(x for x in c.split("\x1b")[0] if x.isdigit())
            if "\x1b[C" in c or (on and not q.get("multiSelect")):
                break
            if "\x1b" in c:
                return None
        got.append("+".join(sorted(on)) or "0")
    while "\r" not in (c := getc() or "") and "\n" not in c:
        pass
    return ",".join(got)


def turn(prompt):
    hook("UserPromptSubmit", prompt=prompt)
    w = (prompt.strip().splitlines() or [""])[-1].split()
    cmd, n = (w[0] if w else ""), (int(w[1]) if len(w) > 1 and w[1].isdigit() else 0)
    if cmd == "BLOCKED":  # the state hook above ran beside the one that refused; this entry is all Claude Code 2.1.352 leaves
        why = "another Claude Code window was opened in this project first: the request was not sent"
        log(type="system", subtype="informational", content=f"UserPromptSubmit operation blocked by hook:\n{why}\nOriginal prompt: {prompt}",
            promptSubmitEnding={"ending": {"kind": "blocked_by_hook", "reason": why}, "promptKept": False})
        print(f"UserPromptSubmit operation blocked by hook:\n  {why}", flush=True)
        box(prompt)
        return prompt + " "
    log(type="user", message={"role": "user", "content": prompt})
    if cmd in ("LIMIT", "LIMITHOOK"):  # the entry Claude Code 2.1.352 left when a real window hit its limit, cut down; no Stop
        words = "You've hit your usage limit · resets Jan 9 at 8am"
        log(type="assistant", message={"id": str(uuid.uuid4()), "model": "<synthetic>", "role": "assistant", "stop_reason": "stop_sequence", "type": "message",
                                       "content": [{"type": "text", "text": words}]},
            apiError="usage_limit_reached", error="rate_limit", isApiErrorMessage=True, apiErrorStatus=429, apiErrorType="rate_limit_error")
        print(words, flush=True)
        if cmd == "LIMITHOOK":  # input as the hooks reference gives it; not seen on a real limit
            hook("StopFailure", error="rate_limit", error_details="429 Too Many Requests", last_assistant_message=words)
        return box()
    if cmd == "/exit":
        if holding:  # the screen Claude Code put up when its own shell was running, cut down
            print("Background work is running\nThe following will stop when you exit:\n\n❯ 1. Exit and stop tasks\n  2. Move to background and exit\n"
                  "  3. Stay\n\nenter to confirm · esc to cancel", flush=True)
            if answer(1) != "1":
                return box()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.exit(0)
    if cmd == "HOLD":
        holding.append(1)
    if cmd == "SLEEP" and not work(n):
        return interrupted()
    if cmd == "ABSORB":
        if not work(n):
            return interrupted()
        if queued:  # read into the running turn: the prompt hook fires mid-turn, and the reply below answers both
            more = "".join(queued).replace("\x1b", "").strip()
            queued.clear()
            hook("UserPromptSubmit", prompt=more)
            log(type="attachment", attachment={"type": "queued_command", "prompt": more})
    if cmd in ("ASK", "ASKSUB", "ASKM"):
        qs = [{"question": f"q{i}?", "header": f"h{i}", "options": [{"label": "A"}, {"label": "B"}]} for i in range(n or 1)]
        qs[0]["multiSelect"] = cmd == "ASKM"
        sub = lambda: cmd == "ASKSUB" and [hook(ev, tool_name="Bash", agent_id="a1") for ev in ("PreToolUse", "PostToolUse")]
        hook("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": qs})
        sub()  # a background subagent's tools: before the question's notice and after it
        if cmd == "ASKSUB":
            hook("PostToolUse", tool_name="Agent")  # the call that launched it, made beside the question, ends after the question is up
        hook("Notification", notification_type="permission_prompt", message="Claude needs your input")
        sub()
        print("\n".join(f"{q['question']}\n❯ 1. A\n  2. B" for q in qs) + "\nEnter to select · Esc to cancel", flush=True)
        got = answers(qs) if cmd == "ASKM" else answer(len(qs))
        if got is None:
            return interrupted()
        hook("PostToolUse", tool_name="AskUserQuestion")
        return reply(f"chose {got}\n\nSummary:\nchose {got}")
    if cmd == "PERM":
        hook("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash")
        print("Do you want to proceed?\n❯ 1. Yes\n  2. No\nEsc to cancel", flush=True)
        if answer(1) is None:
            return interrupted()
        hook("PostToolUse", tool_name="Bash")
    if cmd in ("BG", "WAKESTOP"):
        wake.append((time.time() + n, cmd))
    if cmd == "JOB":
        detach([sys.executable, "-c", f"import time; time.sleep({n})", "fakejob"])
    if cmd == "SHELL":
        subprocess.Popen(["sh", "-c", f": ~/.claude/shell-snapshots/fake.sh; sleep {n}; true"])  # two commands: sh stays, as Claude's do
    if cmd == "INNER":
        subprocess.run([sys.executable, __file__, "--inner"])
        if not work(n or 3):
            return interrupted()
    if cmd == "QUOTE":  # the interrupt words quoted mid-turn (a prompt and a tool result), with no Esc: still working
        hook("PostToolUse", tool_name="Bash")
        time.sleep(0.2)  # written after the hook, as Claude Code does: later than the hook's time
        log(type="user", message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
            "content": "[Request interrupted by user] quoted in a grep result"}]})
        log(type="user", message={"role": "user", "content": "symptom: a '[Request interrupted by user' line ended the turn"})
        if not work(n):
            return interrupted()
    if cmd == "COMPACT":
        log(type="user", isCompactSummary=True, message={"role": "user", "content": "This session is being continued from a previous conversation."})
    extra = ""
    if cmd == "TMUXJOB":
        name = "fakejob-" + uuid.uuid4().hex[:6]
        subprocess.run(["tmux", "new-session", "-d", "-s", name, f"sleep {n}"])
        pid = subprocess.run(["tmux", "display", "-p", "-t", name, "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
        extra = f"\nStill running: pid={pid} · fake job · 23:59"
    reply(f"done {cmd}{extra}\n\nSummary:\n{cmd or 'ok'} done")
    if cmd == "HOOKHELPER":
        detach([sys.executable, "-c", "import time; time.sleep(8)", "/x/.claude/hooks/after_turn.py", "--worker"])


hook("SessionStart")
box()
buf = ""
while True:
    due = min((a for a, _ in wake), default=None)
    if queued:  # a message typed while busy runs as the next turn
        buf, queued[:] = "".join(queued), []
    timeout = 0.3 if buf.endswith(("\r", "\n")) else (max(0, due - time.time()) if due else None)
    c = getc(timeout)
    if c is None and due and time.time() >= due and not buf.strip():
        _, how = wake.pop(0)
        if how == "BG":  # a background task's notice comes in as a prompt
            hook("UserPromptSubmit", prompt="<task-notification>\n<status>completed</status>\n</task-notification>")
        log(type="user", message={"role": "user", "content": "<task-notification>done</task-notification>"})
        reply("background job finished\n\nSummary:\nbackground done")
        continue
    if c is None:
        if buf.endswith(("\r", "\n")):
            if swallow:
                swallow -= 1
                box(buf)
                buf = buf.rstrip("\r\n") + " "
                continue
            p, buf = buf.replace("\x1b", "").strip(), ""
            if p:
                box()  # sent: the box empties, as Claude Code's does
                buf = turn(p) or ""  # a refused request stays in the box
        continue
    if c.replace("\x1b", "").strip() == "" and "\x1b" in c:
        continue  # Esc at the prompt does nothing
    for part in re.split("(\x15)", c):  # C-u: the last line goes, with the line break before it
        buf = buf[:max(buf.rfind("\r"), buf.rfind("\n"), 0)] if part == "\x15" else buf + part
    box(buf)
