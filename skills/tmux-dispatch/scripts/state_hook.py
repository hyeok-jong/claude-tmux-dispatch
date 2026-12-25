# dispatch state hook (install.sh puts it in settings.json on every machine): the tmux pane's Claude state, for worker.py status
import fcntl, json, os, sys, time, zlib
pane = os.environ.get("TMUX_PANE", "").lstrip("%")
if not pane:
    sys.exit(0)  # not in tmux: no dispatch worker


def server_tag(sock):
    """"" for the user's usual tmux server, "-<8 hex>" for any other (tmux -L/-S, TMUX_TMPDIR: a test server, a second
    one). Each server numbers its panes from %0, so two servers wrote over each other's <pane>.json and both panes
    turned "unknown" in turn. worker.py and board/assets/info.py name the file the same way."""
    sock = os.path.realpath(sock) if sock else ""
    usual = os.path.realpath("/tmp/tmux-%d/default" % os.getuid())
    return "" if not sock or sock == usual else "-%08x" % zlib.crc32(sock.encode())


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
    global root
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


root = None  # the pane's first process, when tmux tells it
if not top_claude():
    sys.exit(0)
e = json.load(sys.stdin)
ev, tool = e.get("hook_event_name"), e.get("tool_name")
d = os.path.expanduser("~/.claude/dispatch-state")
f = os.path.join(d, pane + server_tag(os.environ.get("TMUX", "").split(",")[0]) + ".json")
os.makedirs(d, exist_ok=True)
codex_version = None
if ev == "SessionStart" and e.get("source") != "compact":
    # Codex's version for the panel, read once per start and not on every look .
    # Before the lock below: it can take seconds
    import shutil, subprocess
    try:
        exe = shutil.which("codex") or os.path.expanduser("~/.local/bin/codex")
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5).stdout.split()
        codex_version = out[-1] if out else None
    except (OSError, subprocess.SubprocessError):
        pass  # no Codex on this machine
# One hook of this pane at a time, from reading the file to writing it: a turn's Stop and a background subagent's tool
# hook at the same moment both read "open", and the tool's "busy" landed on top of the finished turn. Released when this process ends.
lock = open(f[:-5] + ".lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
try:
    prev = json.load(open(f))
except Exception:
    prev = {}
# numbers, not text, say what is new: turn +1 per request, done = the turn that ended, ask +1 per question.
# watch tells master once per number; by/id say who asked that turn.
keep = {k: prev[k] for k in ("turn", "done", "ask", "by", "id", "from", "open", "step", "since", "codex_version", "ends", "merged") if k in prev}
s = {"turn": 0, "done": 0, "ask": 0, **keep, "at": time.time(), "sid": e.get("session_id"), "event": ev,
     # one machine can run two accounts, each Claude started with its own CLAUDE_CONFIG_DIR: only this pane knows which
     # folder holds its record and its login. The state folder itself stays in ~/.claude, where master looks.
     "config": (os.environ.get("CLAUDE_CONFIG_DIR") or "").rstrip("/") or os.path.expanduser("~/.claude"),
     "transcript": e.get("transcript_path"),
     # pane ids start again from %0 with each tmux server and this file stays: a reader drops one whose pane is not its own
     **({"pane_pid": root} if root else {})}
# who asked the turn that is open: "from" = the dispatch that sent it (worker.py ask leaves its --from in <pane>.sent), so
# the watch of the pane's own dispatch can tell a request another dispatch put in
who = lambda: {"by": s.get("by") or "user", "id": s.get("id"), **({"from": s["from"]} if s.get("from") else {})}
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
    # A background task's notice and another conversation's words (a subagent's report) also come in as prompts: the worker
    # woke on its own. Mid-turn they are no new turn: each raised the number and wrote by=self/user over dispatch's, so a
    # long request's end was told as the user's own.
    # shortcut: a turn the user stopped with Esc stays open (no hook says so), so a notice after it rides on that turn; and
    # only the task notice's words are seen in real hook use, the other two are as the conversation record keeps them
    prompt = e.get("prompt") or ""
    woke = prompt.lstrip().startswith(("<task-notification>", "<agent-message ", "Another Claude session sent a message"))
    if woke and prev.get("open"):
        sys.exit(0)
    if prev.get("open"):
        # the turn before got no Stop: this prompt was queued and Claude Code read it into the running turn (or Esc ended
        # that turn, which no hook tells). Its by/id are listed with the next end, or the request that opened it is never
        # told as ended
        s["merged"] = [*(s.get("merged") or []), {"n": s["turn"], **who()}][-7:]
    sent = f[:-5] + ".sent"
    try:
        note = json.load(open(sent))
        mid = note.get("id")
    except Exception:
        mid = None
    if mid and "#" + mid in prompt:
        os.remove(sent)
        s.update({"by": "dispatch", "id": mid, "from": note.get("from")})
    else:
        s.update({"by": "self" if woke else "user", "id": None, "from": None})
    s.update(state="busy", turn=s["turn"] + 1, open=True, step="")
elif ev in ("Stop", "StopFailure"):
    # a Stop hook blocked the end and Claude went on: the same request ends once more. It keeps its by and id and takes a new
    # number, so watch tells the newer reply too, marked "again": two ends of one id read as two requests. Not counting the second end would lose what the worker said after the block.
    again = ev == "Stop" and not s.get("open") and bool(e.get("stop_hook_active"))
    if not s.get("open"):  # a Stop with no request before it: woke on its own
        s.update(turn=s["turn"] + 1)
        if not e.get("stop_hook_active"):  # another hook blocked the end and Claude went on: still that request's turn
            s.update({"by": "self", "id": None, "from": None})
    s.update(state="idle", done=s["turn"], open=False)
    # who asked each of the last turns that ended: watch looks every 10 s and told only the newest of several ends, so a
    # dispatch request's end was lost when the worker woke by itself right after it
    s["ends"] = [x for x in [*(s.get("ends") or []), *(s.pop("merged", None) or [])] if x.get("n") != s["turn"]][-7:] + [{"n": s["turn"], **who(), **({"again": True} if again else {})}]
    if ev == "StopFailure":
        # an API error (a usage limit) ended the turn: no Stop comes, the pane stayed busy for good and dispatch was told
        # nothing. The error's own words, gone with the next request
        s["failed"] = s["ends"][-1]["failed"] = str(e.get("last_assistant_message") or e.get("error") or "API error")[:300]
elif ev == "SessionStart":
    if e.get("source") == "compact":  # the summary of a long conversation, often mid-turn: nothing started or ended
        sys.exit(0)
    if prev.get("sid") != s["sid"]:
        # another conversation in this pane (a new Claude in a reused pane id, /clear): its numbers start at 0 and nothing of
        # the old one stays; "since" tells watch they started again
        for k in ("by", "id", "from", "step", "ends", "merged"):
            s.pop(k, None)
        s.update(turn=0, done=0, ask=0, since=s["at"])
    s.update(state="idle", open=False, codex_version=codex_version)
elif ev in ("PreToolUse", "PostToolUse"):
    # a question that is up ends only with its own PostToolUse: a background subagent's tools (agent_id) and the end of a
    # tool called beside it (the Agent that launched one) wrote busy over it and choose was refused .
    # A permission prompt may be a subagent's own, so there only subagent tool starts are passed over.
    # shortcut: a tool ending while a permission prompt is up still writes busy (the notice does not say whose it is), and a
    # question another hook blocked stays "menu" until the turn ends; upgrade if either is seen
    if prev.get("state") == "menu" and (tool != "AskUserQuestion" if prev.get("questions") else e.get("agent_id") and ev == "PreToolUse"):
        sys.exit(0)
    if e.get("agent_id") and not prev.get("open"):  # a background subagent still at work after the turn ended: idle stays, or watch never tells that end
        sys.exit(0)
    s.update(state="busy", step=tool or "")
else:
    sys.exit(0)
tmp = f"{f}.{os.getpid()}.tmp"  # one per run: hooks at the same moment shared one and the second replace failed (22 of 60)
with open(tmp, "w") as fh:
    json.dump(s, fh)  # ASCII only: "from" puts a "·" into every dispatch turn, and this machine's locale may not be UTF-8
os.replace(tmp, f)
if ev == "SessionStart":
    # Files of panes that are gone piled up with no way out. Most careful way:
    # only this tmux server's own files (the name's tag is this server's), only when tmux lists the panes and not this
    # file's, only 7 days after the file was last written. A live pane's file is never in that set.
    import glob, re, subprocess
    try:
        live = {x.lstrip("%") for x in subprocess.run(["tmux", "list-panes", "-a", "-F", "#{pane_id}"], capture_output=True, text=True, timeout=5).stdout.split()}
        tag = server_tag(os.environ.get("TMUX", "").split(",")[0])
        for g in glob.glob(os.path.join(d, "*")) if live else []:
            m = re.fullmatch(r"(\d+)(|-[0-9a-f]{8})\.(json|lock|sent|watch|(?:json|watch)\.\d+\.tmp)", os.path.basename(g))
            if m and m[2] == tag and m[1] not in live and time.time() - os.path.getmtime(g) > 7 * 86400:
                os.remove(g)
    except Exception:
        pass  # tidying is never worth a failed hook
