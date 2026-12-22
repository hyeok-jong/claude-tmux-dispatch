# dispatch state hook (install.sh puts it in settings.json on every machine): the tmux pane's Claude state, for worker.py status
import json, os, sys, time
pane = os.environ.get("TMUX_PANE", "").lstrip("%")
if not pane:
    sys.exit(0)  # not in tmux: no dispatch worker


def proc(pid):
    """(parent pid, argv[0] and argv[1]) of a process: /proc on Linux, ps elsewhere (Mac). argv[1] too: an npm install
    runs as `node …/claude-code/cli.js`."""
    try:
        with open(f"/proc/{pid}/stat") as fh:
            ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return ppid, [a.decode(errors="replace") for a in fh.read().split(b"\0")[:2]]
    except OSError:
        import subprocess
        r = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
        return (int(r[0]), r[1:3]) if len(r) >= 2 else (0, [])


def top_claude():
    """Only the pane's own Claude writes: a `claude -p` run inside a worker's command inherits TMUX_PANE and would
    overwrite its parent's state. Walk up to the pane's process; exactly one Claude on the way."""
    import subprocess
    try:
        root = int(subprocess.run(["tmux", "display", "-p", "-t", "%" + pane, "#{pane_pid}"],
                                  capture_output=True, text=True, timeout=3).stdout.strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        return True  # cannot tell: write, as before
    pid, claudes = os.getppid(), 0
    for _ in range(30):
        ppid, args = proc(pid)
        if any("claude" in os.path.basename(x) or "claude-code" in x for x in args) and not any("state_hook" in x for x in args):
            claudes += 1
        if pid == root:
            return claudes <= 1  # 0 = could not spot Claude by name: write, as before; 2+ = a Claude inside a Claude
        if ppid <= 1:
            return True  # not under that pane after all (e.g. reached through another way): write, as before
        pid = ppid
    return True


if not top_claude():
    sys.exit(0)
e = json.load(sys.stdin)
ev, tool = e.get("hook_event_name"), e.get("tool_name")
d = os.path.expanduser("~/.claude/dispatch-state")
f = os.path.join(d, pane + ".json")
try:
    prev = json.load(open(f))
except Exception:
    prev = {}
# numbers, not text, say what is new: turn +1 per request, done = the turn that ended, ask +1 per question.
# watch tells master once per number; by/id say who asked that turn.
keep = {k: prev[k] for k in ("turn", "done", "ask", "by", "id", "open", "step", "codex_version") if k in prev}
s = {"turn": 0, "done": 0, "ask": 0, **keep, "at": time.time(), "sid": e.get("session_id"), "event": ev}
if ev == "PreToolUse" and tool == "AskUserQuestion":
    s.update(state="menu", questions=(e.get("tool_input") or {}).get("questions"), ask=s["ask"] + 1)
elif ev == "Notification" and e.get("notification_type") == "permission_prompt":
    s.update(state="menu", message=e.get("message", ""))
    if prev.get("state") == "menu" and prev.get("questions"):
        s["questions"] = prev["questions"]  # the question's own notice: keep its questions, same question number
    else:
        s["ask"] += 1
elif ev == "UserPromptSubmit":
    # worker.py ask writes <pane>.sent just before it pastes; the prompt carrying that id is dispatch's (else the user's).
    # A background task's notice also comes in as a prompt: the worker woke on its own.
    sent = f[:-5] + ".sent"
    try:
        mid = json.load(open(sent)).get("id")
    except Exception:
        mid = None
    prompt = e.get("prompt") or ""
    if mid and "#" + mid in prompt:
        os.remove(sent)
        s.update(by="dispatch", id=mid)
    else:
        s.update(by="self" if prompt.lstrip().startswith("<task-notification>") else "user", id=None)
    s.update(state="busy", turn=s["turn"] + 1, open=True, step="")
elif ev == "Stop":
    if not s.get("open"):  # a Stop with no request before it: woke on its own
        s.update(turn=s["turn"] + 1, by="self", id=None)
    s.update(state="idle", done=s["turn"], open=False)
elif ev == "SessionStart":
    s.update(state="idle", open=False)
    # Codex's version for the panel, read once per start and not on every look 
    import shutil, subprocess
    try:
        exe = shutil.which("codex") or os.path.expanduser("~/.local/bin/codex")
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5).stdout.split()
        s["codex_version"] = out[-1] if out else None
    except (OSError, subprocess.SubprocessError):
        s["codex_version"] = None  # no Codex on this machine
elif ev in ("PreToolUse", "PostToolUse"):
    # a question that is up ends only with its own PostToolUse: a background subagent's tools (agent_id) and the end of a
    # tool called beside it (the Agent that launched one) wrote busy over it and choose was refused .
    # A permission prompt may be a subagent's own, so there only subagent tool starts are passed over.
    # shortcut: a tool ending while a permission prompt is up still writes busy (the notice does not say whose it is), and a
    # question another hook blocked stays "menu" until the turn ends; upgrade if either is seen
    if prev.get("state") == "menu" and (tool != "AskUserQuestion" if prev.get("questions") else e.get("agent_id") and ev == "PreToolUse"):
        sys.exit(0)
    s.update(state="busy", step=tool or "")
else:
    sys.exit(0)
os.makedirs(d, exist_ok=True)
with open(f + ".tmp", "w") as fh:
    json.dump(s, fh, ensure_ascii=False)
os.replace(f + ".tmp", f)
