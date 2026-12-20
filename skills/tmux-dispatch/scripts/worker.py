"""Drive a Claude Code session that is already open in tmux: see it, send to it, answer its questions, stop it.

Runs on the machine where that tmux is (Python 3.8+, no install). Over SSH the script goes on stdin:
  ssh host "python3 - <cmd> <tmux-target> [options]" < worker.py      (docker: ... docker exec -i box python3 - ...)

  status <t>                      {"state": idle|busy|menu|unknown, "screen": [...], "task", "step", "reply", "bg", "shells", "stalled", "usage", "job", "codex", "codex_usage"}
                                  menu = a permission or choice question is up, bg = background shells still running (shells: [{min, cpu}] each),
                                  stalled = why they look stuck (else ""), usage = account 5h/week limit % (see usage()),
                                  job = the last reply's "Still running: pid=…" line with alive, else a process left running
                                  from this conversation (found by CLAUDE_CODE_SESSION_ID, "auto": true), else {}
                                  codex = Codex runs this conversation started (codex-plugin-cc job records): [{id, kind, title, since,
                                  state: running|done (ended < 10 min ago)}]; codex_usage = Codex account limits (~/.codex/sessions)
                                  task/step/reply: last request, last tool call and last reply text, read from the transcript
  screen <t> [--lines N]          the last N screen lines as text
  ask <t> --from "<machine · project>" [--b64 MSG | stdin]
                                  paste the message and return -> {"id","sent":true}; its end and any question reach master
                                  through watch. --no-wait is accepted and does nothing.
  wait <t> [--id ID] [--timeout S]  for a person at the keyboard: wait for the reply to message ID (without --id, the next turn)
  choose <t> N [--b64 TEXT]       answer the question on screen with option N (TEXT: typed after it, for "type something else")
                                  a list without numbers (the folder-trust question): N counts its lines from the top
  choose <t> --each 1,2           a form of several questions (tabs): one number per question, then Submit; answered = hook saw it
  (state)                         state_hook.py, put on every machine by install.sh: the worker's own Claude writes
                                  busy/menu(+questions)/idle, turn/done/ask numbers and by/id to ~/.claude/dispatch-state/<pane>.json;
                                  every command reads that, not the screen. A pane without it is "unknown".
  esc <t>                         interrupt what it is doing
  stop <t>                        leave Claude with /exit (refuses while busy or on a question)
  watch <project folder> [--timeout S]  every worker in dispatch/board.json, local or SSH: return as soon as one ends a
                                  turn, puts up a question or its Still running job stops -> {"name","event": end|menu|job,"by": dispatch|user|self,
                                  "id","task", summary | questions+screen, "job"}; event "codex" = a Codex run it started ended
                                  ("codex_done": titles; its result: /codex:result in that worker). The numbers already told are kept per worker in
                                  dispatch/watch.json; a worker seen for the first time only sets that baseline. One per project
                                  (dispatch/watch.pid; a second one returns {"already": pid}). Removed from board.json = not watched.

`ask` never presses Enter on a question: with a menu up it refuses and returns the screen, so nothing gets approved by accident.
"""
import argparse, base64, datetime, glob, json, os, re, subprocess, sys, time

MENU = re.compile(r"^\s*❯\s*\d+\.\s")


FULL = False  # --full: the whole reply; by default the master reads only the worker's Summary: block (saves its tokens)


def brief(text):
    """The reply as the master should read it: the last 'Summary:' block, else the last 600 chars, plus the full length (and its Still running line)."""
    if FULL:
        return {"result": text}
    i = text.rfind("Summary:")
    j = job(text)  # the Still running line sits just above Summary:, so pass it on
    return {"summary": text[i:].strip() if i >= 0 else text[-600:], "chars": len(text), **({"job": j} if j else {})}


JOB = re.compile(r"^[\s`*-]*Still running:\s*(\S+)\s*·\s*(.+?)\s*·\s*(.+?)[\s`*]*$", re.M)


def job(text):
    """The reply's last `Still running: <where> · <what> · <eta>` line: something left running after Claude's turn (training,
    scp/rsync, a download, a server). where = pid=<n> here, or <host>:pid=<n> / a log path elsewhere.
    -> {"where","what","eta","alive"} (+ "pid" here); alive = that pid still runs on this machine (or container),
    None = elsewhere, not checked; {} without the line. One line only: the last one wins (one Now line per card).
    shortcut: a reused pid after the job ended reads as alive; fine for the hours a job runs, add a start time if it bites."""
    m = list(JOB.finditer(text or ""))
    if not m:
        return {}
    where, what, eta = m[-1].groups()
    here = re.fullmatch(r"pid=(\d+)", where)
    if not here:
        return {"where": where, "what": what, "eta": eta, "alive": None}
    pid = here.group(1)
    try:
        os.kill(int(pid), 0)
        alive = True
    except PermissionError:
        alive = True  # runs as another user
    except (OSError, OverflowError):
        alive = False
    return {"where": where, "pid": int(pid), "what": what, "eta": eta, "alive": alive}


def out(d, code=0):
    print(json.dumps(d, ensure_ascii=False)); sys.exit(code)


def tm(*a):
    return subprocess.run(["tmux", *a], capture_output=True, text=True, check=True).stdout


USAGE_FILE = "~/.claude/dispatch-usage"


def usage(t, now=None):
    """Account limits as the board plugin's session.measure hook leaves them in ~/.claude/dispatch-usage (one file per
    login, and limits are per account). "<5h %> <reset> <week %> <reset> <written>", epoch seconds, "-" = none.
    -> {"five": %, "five_reset": epoch, "week": %, "week_reset": epoch, "at": epoch}; a limit past its reset is dropped (stale)."""
    try:
        v = open(os.path.expanduser(USAGE_FILE)).read().strip()
    except OSError:
        return {}
    w = v.split()
    if len(w) != 5:
        return {}
    num = lambda s: float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None
    now = now or time.time()
    d = {}
    for k, p, r in (("five", w[0], w[1]), ("week", w[2], w[3])):
        if num(p) is not None and not (num(r) and num(r) <= now):
            d[k], d[k + "_reset"] = round(num(p)), num(r)
    if d:
        d["at"] = num(w[4])
    return d


def screen(t, lines=40):
    return [l.rstrip() for l in tm("capture-pane", "-p", "-t", t).splitlines() if l.strip()][-lines:]


# The worker's own Claude Code says what it is doing, through hooks: a question is in its transcript only once it is
# answered (a two-tab question up on screen was read as idle and nobody was told). The screen is only shown.
STATE_DIR = os.path.expanduser("~/.claude/dispatch-state")  # written by state_hook.py (install.sh puts it on every machine)


def interrupted_after(t, at):
    """Esc (on a question or mid-work) runs no hook; the transcript gets '[Request interrupted by user' (tested on a real pane)."""
    files = glob.glob(projdir(t) + "/*.jsonl")
    if not files:
        return False
    path = max(files, key=os.path.getmtime)
    if os.path.getmtime(path) < at:
        return False
    with open(path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(path) - 400_000))
        lines = fh.read().splitlines()
    for ln in reversed(lines):
        if b"[Request interrupted by user" not in ln:
            continue
        try:
            ts = json.loads(ln).get("timestamp", "")
            when = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except (ValueError, AttributeError):
            continue
        return when > at
    return False


def hooked(t):
    """The hook's state for this pane, or None when the hook is not on this machine / has not run in this pane yet."""
    pane = tm("display", "-p", "-t", t, "#{pane_id}").strip().lstrip("%")
    try:
        h = json.load(open(os.path.join(STATE_DIR, pane + ".json")))
    except (OSError, ValueError):
        return None
    if h.get("state") in ("menu", "busy") and interrupted_after(t, h.get("at", 0)):
        h.update(state="idle", done=h.get("turn"), interrupted=True)  # Esc ended that turn: no Stop hook comes for it, nor a reply
    return h


def plain_options(s):
    """Lines of a list without numbers (folder trust, account switch): the cursor line just above the confirm hint and
    its neighbours indented 2 more than it (past the `❯ `). Read up from the hint, so a `❯` echoed in the conversation
    above the question is not taken for the cursor."""
    end = next((i for i, l in enumerate(s) if "enter to confirm" in l.lower()), None)
    cur = next((i for i in range(end - 1, max(end - 12, -1), -1) if re.match(r"^\s*❯\s+\S", s[i])), None) if end else None
    if cur is None:
        return []
    ind = " " * (len(s[cur]) - len(s[cur].lstrip()) + 2)
    opt = lambda l: l.startswith(ind) and l[len(ind):len(ind) + 1].strip() != ""
    top, bot = cur, cur
    while top > 0 and opt(s[top - 1]):
        top -= 1
    while bot + 1 < end and opt(s[bot + 1]):
        bot += 1
    return s[top:bot + 1]



def state(t):
    s = screen(t)
    if plain_options(s):  # folder trust / account screens come before the session and its hooks
        return "menu", s
    h = hooked(t)
    # no screen guess: a pane without the hook is "unknown" until install.sh puts it there
    # shortcut: a Claude that crashes mid-turn stays "busy" here (no Stop hook); upgrade if a worker is ever seen so
    return (h["state"], s) if h else ("unknown", s)


def shells(rows, root):
    """Claude's own shells still running under the pane (its Bash wrappers source shell-snapshots): idle at the prompt
    but not done. From the process tree, not the screen footer."""
    kids = {}
    for r in rows:
        kids.setdefault(r[1], []).append(r)

    def tree(pid):
        return [r for k in kids.get(pid, []) for r in [k, *tree(k[0])]]

    sh = [r for r in tree(root) if "shell-snapshots" in r[4]]
    # -> [{"min": age in minutes, "cpu": % with everything under it}] for each top shell
    return [{"min": r[3] // 60, "cpu": round(r[2] + sum(c[2] for c in tree(r[0])), 1)}
            for r in sh if not any(r[1] == o[0] for o in sh)]


def bg(t):
    try:
        return shells(ps_rows(), int(tm("display", "-p", "-t", t, "#{pane_pid}").strip()))
    except Exception:
        return []


def secs(etime):
    """ps etime "[[dd-]hh:]mm:ss" -> seconds."""
    d, _, hms = etime.rpartition("-")
    n = 0
    for part in hms.split(":"):
        n = n * 60 + int(part)
    return n + int(d or 0) * 86400


def stalled(rows, root, min_s=1800):
    """Background shells under root (Claude's Bash wrappers source shell-snapshots) all older than min_s with
    their whole subtree near 0% CPU: a wait loop nothing will end (seen: a `pgrep -f` loop that matched itself for 6h).
    rows: (pid, ppid, pcpu, etime_s, args). Returns a short reason or ""."""
    kids = {}
    for r in rows:
        kids.setdefault(r[1], []).append(r)

    def tree(pid):
        return [r for k in kids.get(pid, []) for r in [k, *tree(k[0])]]

    shells = [r for r in tree(root) if "shell-snapshots" in r[4]]
    tops = [r for r in shells if not any(r[1] == o[0] for o in shells)]
    if not tops or any(r[3] < min_s or r[2] + sum(c[2] for c in tree(r[0])) >= 1.0 for r in tops):
        return ""
    return f"{len(tops)} background shell(s) {min(r[3] for r in tops) // 60}m with no CPU"


def stall(t):
    try:
        root = int(tm("display", "-p", "-t", t, "#{pane_pid}").strip())
        return stalled(ps_rows(), root)
    except Exception:
        return ""


def detached(sid, root, rows):
    """Processes left running from this worker's conversation: they carry CLAUDE_CODE_SESSION_ID=<sid> (nohup, setsid and &
    keep it) but are no longer under the pane (Claude itself, its shells, MCP servers and hooks are). rows: ps rows as in
    stalled. -> [(pid, args)]. Not caught: started by `tmux new-session` (env from the tmux server), elsewhere (ssh,
    docker exec), and on a Mac system binaries such as /usr/bin/rsync (ps -E hides their env): the Still running line covers those.
    shortcut: only the current session id; a job started before /clear or a resume is missed, the Still running line covers it."""
    if not sid:
        return []
    kids = {}
    for r in rows:
        kids.setdefault(r[1], []).append(r[0])
    under, todo = {root}, [root]
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in under:
                under.add(k); todo.append(k)
    tag = "CLAUDE_CODE_SESSION_ID=" + sid
    if os.path.exists("/proc/self/environ"):
        def has(pid):
            try:
                return tag.encode() in open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
            except OSError:
                return False
        env = {r[0] for r in rows if r[0] not in under and has(r[0])}
    else:
        ps = subprocess.run(["ps", "-E", "-ww", "-eo", "pid=,command="], capture_output=True, text=True).stdout
        env = {int(l.split(None, 1)[0]) for l in ps.splitlines() if re.search(re.escape(tag) + r"(\s|$)", l)}
    # a hook's own detached helper (e.g. a backup helper started at Stop) is not a job: it showed up as one right after
    # each turn and, once it ended, woke master a second time for a reply already told
    # Codex runs (codex-plugin-cc's detached task worker, its app-server broker) are shown by codex(), not as a job
    return [(r[0], r[4]) for r in rows if r[0] in env and r[0] not in under
            and not re.search(r"/\.claude/\S*hooks/|openai-codex|codex-companion|app-server-broker|codex app-server|/\.codex/packages/", r[4])]


CODEX_STATE = os.path.expanduser("~/.claude/plugins/data/codex-openai-codex/state")


def iso_secs(v):
    try:
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def codex(sid, now=None):
    """Codex runs this worker's Claude started, from codex-plugin-cc's own job records (state/<folder>-<hash>/state.json;
    sessionId there is the Claude session id its SessionStart hook passes on). No model call.
    -> [{"id","kind": coding|review,"title","since","ended","state": running|done,"write"}]: queued/running with its
    pid alive, and ended less than 10 min ago (done: the card keeps it a moment, then drops it)."""
    now, found = now or time.time(), []
    for f in glob.glob(CODEX_STATE + "/*/state.json") if sid else []:
        try:
            jobs = json.load(open(f)).get("jobs") or []
        except (OSError, ValueError):
            continue
        for j in jobs:
            if j.get("sessionId") != sid:
                continue
            alive = j.get("status") in ("queued", "running")
            if alive and j.get("pid"):
                try:
                    os.kill(int(j["pid"]), 0)
                except PermissionError:
                    pass
                except (OSError, ValueError, OverflowError):
                    alive = False  # its process is gone: a run cut off without a final record
            ended = None if alive else iso_secs(j.get("completedAt") or j.get("updatedAt") or "")
            if not alive and not (ended and now - ended < 600):
                continue
            found.append({"id": j.get("id"), "kind": "coding" if j.get("kind") == "task" else "review",
                          # title is generic ("Codex Task"); summary says what
                          "title": (j.get("summary") or j.get("title") or "")[:80], "state": "running" if alive else "done",
                          "since": j.get("startedAt") or j.get("createdAt"), "ended": j.get("completedAt") or j.get("updatedAt") if not alive else None,
                          "write": bool(j.get("write"))})
    return found


CODEX_WINDOWS = {300: "5h", 10080: "Week", 43200: "30d"}


def codex_usage(now=None):
    """Codex account limits as Codex itself last saw them: the newest ~/.codex/sessions/**/rollout-*.jsonl, its last
    rate_limits (primary/secondary: used_percent, window_minutes, resets_at). No model call.
    -> [{"name": 5h|Week|30d|…, "pct", "reset"}]; a window past its reset is dropped (stale)."""
    now = now or time.time()
    files = sorted(glob.glob(os.path.expanduser("~/.codex/sessions/**/rollout-*.jsonl"), recursive=True), key=os.path.getmtime)
    for path in reversed(files[-3:]):
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 500_000))
            data = fh.read().decode(errors="replace")
        m = list(re.finditer(r'"rate_limits":\s*', data))
        if not m:
            continue
        try:
            rl = json.JSONDecoder().raw_decode(data, m[-1].end())[0] or {}
        except ValueError:
            continue
        out_ = []
        for w in (rl.get("primary"), rl.get("secondary")):
            if not w or w.get("used_percent") is None or (w.get("resets_at") or now + 1) <= now:
                continue
            m = int(w.get("window_minutes") or 0)
            name = CODEX_WINDOWS.get(m) or (f"{m // 60}h" if m < 1440 else f"{m // 1440}d")
            out_.append({"name": name, "pct": round(w["used_percent"]), "reset": w.get("resets_at")})
        return out_
    return []


def ps_rows():
    ps = subprocess.run(["ps", "-eo", "pid=,ppid=,pcpu=,etime=,args="], capture_output=True, text=True).stdout
    return [(int(a), int(b), float(c), secs(e), rest) for a, b, c, e, rest in
            (l.split(None, 4) + [""] * (5 - len(l.split(None, 4))) for l in ps.splitlines() if l.strip())]


def jobs(t, reply, sid):
    """The Still running line while it may still run, else what detached() finds (named by its command, no eta)."""
    line = job(reply)
    if line and line.get("alive") is not False:
        return line
    try:
        found = detached(sid, int(tm("display", "-p", "-t", t, "#{pane_pid}").strip()), ps_rows())
    except Exception:
        found = []
    if not found:
        return line
    pid, args = found[0]
    more = f" +{len(found) - 1} more" if len(found) > 1 else ""
    return {"where": f"pid={pid}", "pid": pid, "what": args[:60] + more, "eta": "", "alive": True, "auto": True}


def must_be_claude(t):
    # tmux names the pane after the binary; a native install can show a version number, so check the processes too.
    try:
        cmd, pid = tm("display", "-p", "-t", t, "#{pane_current_command} #{pane_pid}").split()
    except (ValueError, subprocess.CalledProcessError):  # a pane not on this machine died with a ValueError
        out({"error": f"no such pane: {t} (check with tmux list-panes -a)"}, 2)
    if "claude" in cmd:
        return
    ps = subprocess.run(["ps", "-ax", "-o", "pid=,ppid=,command="], capture_output=True, text=True).stdout
    for row in ps.splitlines():
        p = row.split(None, 2)
        if len(p) == 3 and pid in p[:2] and "claude" in p[2]:
            return
    out({"error": f"pane {t} runs '{cmd}', not claude"}, 2)  # never paste into a shell: it would run as commands


def pending_input(t):
    """Text still sitting in Claude's input box (between the last two ─── rules). The grey prompt suggestion Claude
    Code shows in an empty box is drawn dim: drop dim text, so a suggestion does not read as an unsent message."""
    raw = tm("capture-pane", "-e", "-p", "-t", t)
    raw = re.sub(r"\x1b\[2m.*?(?=\x1b\[(?:0|22)?m|$)", "", raw, flags=re.M)
    s = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw).replace("\xa0", " ").splitlines()
    # a rule can carry the session's name as a title ("─── [dispatch · … #8ed43717] ( (Branch 2) ─"): missed, the box
    # ran up to the rule above the status line and its "cost $5.60" read as unsent text
    rules = [i for i, l in enumerate(s) if l.strip().startswith("───")]
    box = "".join(s[rules[-2] + 1:rules[-1]]).replace("❯", "").strip() if len(rules) >= 2 else ""
    # sent while busy, the message is queued and the box shows only this hint: that is sent, not pending
    return bool(box) and box != "Press up to edit queued messages"


def sent_file(t):
    return os.path.join(STATE_DIR, tm("display", "-p", "-t", t, "#{pane_id}").strip().lstrip("%") + ".sent")


def paste(t, text, verify=True, sent=None):
    """Paste and press Enter. A slow remote pane can swallow the Enter into the paste,
    so check the input box emptied and press again, up to 3 times. Returns False if the text is still there."""
    buf = f"dispatch-{os.getpid()}"  # one buffer per call: parallel asks sharing one buffer lost a paste
    subprocess.run(["tmux", "load-buffer", "-b", buf, "-"], input=text, text=True, check=True)
    tm("paste-buffer", "-d", "-b", buf, "-t", t)
    time.sleep(0.5)
    tm("send-keys", "-t", t, "Enter")
    if not verify:
        return True
    for _ in range(3):
        time.sleep(1.5)
        if sent and not os.path.exists(sent):  # the worker's hook took it: the request went in
            return True
        if not pending_input(t):  # the screen still tells a queued message (no hook until it is read) and why it failed
            return True
        tm("send-keys", "-t", t, "Enter")
    time.sleep(1.5)
    return not pending_input(t)


def projdir(t):
    cwd = tm("display", "-p", "-t", t, "#{pane_current_path}").strip()
    return os.path.expanduser("~/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", cwd))


def doing(t):
    """What the worker is on, from the tail of its newest transcript (no model call):
    task = first line of the last request typed in, step = what its last tool call does."""
    files = glob.glob(projdir(t) + "/*.jsonl")
    if not files:
        return {}
    path = max(files, key=os.path.getmtime)
    size = os.path.getsize(path)
    for start in (max(0, size - 3_000_000), 0):  # the last typed request may be further back: then read it all
        with open(path, "rb") as fh:
            fh.seek(start)
            lines = fh.read().splitlines()
        task = step = reply = ""
        rid = None
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content")
            if e.get("type") == "user" and not e.get("isMeta") and not e.get("isCompactSummary"):  # the compaction summary is no request
                txt = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if x.get("type") == "text")
                # skip tool results, slash-command echoes and the dispatch header lines
                body = [l.strip() for l in txt.splitlines() if l.strip() and not l.strip().startswith(("[dispatch ·", "(Sent by a dispatch Claude", "<"))]
                if body:
                    task, step = body[0], ""
            elif e.get("type") == "assistant":
                said = "\n".join(x["text"] for x in c or [] if x.get("type") == "text")
                if said:  # the last message that has text is the reply; one message can span several entries
                    mid_ = (e.get("message") or {}).get("id")
                    reply = reply + "\n" + said if mid_ == rid else said
                    rid = mid_
                for x in c or []:
                    if x.get("type") == "tool_use":
                        i = x.get("input") or {}
                        d = i.get("description") or i.get("file_path") or i.get("pattern") or (i.get("command") or "").split("\n")[0]
                        step = f"{x.get('name')}: {d}".strip()
        if task or start == 0:
            break
    return {"task": task[:200], "step": step[:200], "reply": reply[-20_000:], "sid": os.path.basename(path)[:-6]}


def wait(t, mid, timeout, since):
    """Follow the one transcript that holds message `mid`; the turn is over at the turn_duration entry.
    Without `mid`: the next turn that ends from now on (a worker woken by its own background task)."""
    tag = ("#" + (mid or "")).encode()
    proj, path, pos, buf = projdir(t), None, 0, b""
    if mid is None:
        files = glob.glob(proj + "/*.jsonl")
        if not files:
            out({"error": "no conversation record for this pane"}, 2)
        path = max(files, key=os.path.getmtime)  # the open conversation is the one written last
        pos = os.path.getsize(path)
    texts, last = {}, None
    read = mid is None  # with an id, a turn counts only once the message was read (not just queued)
    end = time.time() + timeout
    while time.time() < end:
        if path is None and mid:
            for f in glob.glob(proj + "/*.jsonl"):
                if os.path.getmtime(f) < since - 5:
                    continue
                with open(f, "rb") as fh:
                    data = fh.read()
                i = data.find(tag)
                if i >= 0:
                    path, pos = f, data.rfind(b"\n", 0, i) + 1  # from the start of that line: it may be the "user" entry
                    break
        if path:
            with open(path, "rb") as fh:
                fh.seek(pos)
                buf = fh.read()
            cut = buf.rfind(b"\n") + 1  # only whole lines; the rest is read again next time
            pos += cut
            for ln in buf[:cut].splitlines():
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue  # also drops a line cut in half at the starting position
                m = e.get("message") or {}
                if not read:
                    # sent while busy, it is queued first, then read as a new turn ("user") or into the running one
                    # ("attachment"); the turn that was running when it was queued is not its reply
                    if e.get("type") in ("user", "attachment") and tag in ln:
                        read, texts = True, {}
                    continue
                if e.get("type") == "assistant":
                    last = m.get("id")
                    texts.setdefault(last, []).extend(
                        x["text"] for x in m.get("content") or [] if x.get("type") == "text")
                elif e.get("type") == "system" and e.get("subtype") == "turn_duration":
                    out({"id": mid, "session_id": os.path.basename(path)[:-6],
                         **brief("\n".join(texts.get(last, [])))})
        st, s = state(t)
        if st == "menu":
            out({"id": mid, "state": "menu", "questions": (hooked(t) or {}).get("questions"), "screen": s[-25:]}, 3)
        time.sleep(2)
    out({"id": mid, "timeout": True, "state": state(t)[0], "screen": screen(t, 15)}, 1)


def news(seen, d):
    """What in this status the master has not been told -> (event or None, what to keep in watch.json). Numbers from the
    worker's hook, not reply text: "end" once per finished turn (done), "menu" once per question (ask), "job" once when
    a Still running job the master was told of stops running. seen None = first sight: only the baseline.
    A turn is told as soon as it ends, even with Claude's own shells still running (they go along as bg/shells): a stuck
    shell once kept a finished reply from the master for 20 min. If they later wake the worker, that turn is told too."""
    reply = d.get("reply") or ""
    # shortcut: a machine whose hook has no numbers yet (older install) is compared by reply/screen text; drop once all updated
    done = d.get("done", "r:%d:%s" % (len(reply), reply[-200:]))
    ask = d.get("ask", "q:" + json.dumps(d.get("questions") or (d.get("screen") or [])[-8:], ensure_ascii=False))
    j = d.get("job") or {}
    run = j.get("where") if j.get("what") and j.get("alive") is not False else None
    cx = {c["id"]: c.get("title", "") for c in d.get("codex") or [] if c.get("id") and c.get("state", "running") == "running"}
    if not isinstance(seen, dict):  # first sight (or a watch.json from before the numbers)
        return None, {"turn": done, "ask": ask, "job": run, "codex": cx}
    keep = dict(seen)
    if set(seen.get("codex") or {}) - set(cx):  # a Codex run the master could see has ended: its result waits in that worker
        keep["codex"] = cx
        return "codex", keep
    if d.get("state") == "menu" and ask != seen.get("ask"):
        keep["ask"] = ask
        return "menu", keep
    if seen.get("job") and seen["job"] != run:  # the job the master was told of has stopped
        keep["job"] = run
        return "job", keep
    if d.get("state") == "idle" and done != seen.get("turn"):
        keep.update(turn=done, job=run)
        return "end", keep
    if run and not seen.get("job") and d.get("state") == "idle":
        keep["job"] = run  # a job seen without a new turn: its end still gets told
    if cx != (seen.get("codex") or {}):
        keep["codex"] = cx  # a Codex run started: its end gets told
    return None, keep


def probe(w, me):
    """status of one board.json worker, here or over SSH (this file goes on stdin); None when it cannot be read."""
    if w.get("host", "local") == "local":
        cmd, inp = [sys.executable, me, "status", w["pane"]], None
    else:
        inner = (f"docker exec -i {w['docker']} " if w.get("docker") else "") + f"python3 - status {w['pane']}"
        cmd, inp = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", w["host"], inner], open(me).read()
    try:
        r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=90)
        return json.JSONDecoder().raw_decode(r.stdout)[0]
    except Exception:
        return None


def watching(pidf):
    """The pid in dispatch/watch.pid if that process is a live worker.py watch, else None."""
    try:
        pid = int(open(pidf).read().split()[0])
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    except (OSError, ValueError, IndexError):
        return None
    return pid if pid != os.getpid() and "worker.py" in cmd and " watch " in cmd else None


def watch(folder, timeout, every=int(os.environ.get("DISPATCH_WATCH_EVERY", 20))):  # env: fast rounds in tests
    """The one way the master hears from workers: return when any registered worker ends a turn, puts up a question or
    its Still running job stops, whoever asked it (dispatch, the user in its window, the worker itself). One per
    project: dispatch/watch.pid, a second watch ends at once."""
    if not os.path.exists(os.path.join(folder, "dispatch", "board.json")) and os.path.exists(os.path.join(folder, "docs", "dispatch", "board.json")):
        folder = os.path.join(folder, "docs")  # the ledger may live under docs/ (SKILL.md "Ledger folder")
    cfg, sp = os.path.join(folder, "dispatch", "board.json"), os.path.join(folder, "dispatch", "watch.json")
    if not os.path.exists(cfg):  # a wrong folder would otherwise sleep silently for the whole timeout
        out({"error": f"no board.json at {cfg}: give watch the project folder (the parent of dispatch/)"}, 1)
    pidf = os.path.join(folder, "dispatch", "watch.pid")
    other = watching(pidf)
    if other:  # two watches told the same reply twice
        out({"already": other, "note": "a watch is already running for this project"})
    with open(pidf, "w") as f:
        f.write(str(os.getpid()))
    try:
        seen = json.load(open(sp))
    except Exception:
        seen = {}
    me, end = os.path.abspath(__file__), time.time() + timeout
    while time.time() < end:
        try:
            workers = json.load(open(cfg)).get("workers", [])  # read again each round: a worker taken off is not watched
        except (OSError, ValueError):  # caught mid-write: try next round instead of dying silently
            time.sleep(every)
            continue
        for w in workers:
            d = probe(w, me)
            if not d or "state" not in d:
                continue
            seen_before = (seen.get(w["name"]) or {}).get("codex") if isinstance(seen.get(w["name"]), dict) else None
            ev, keep = news(seen.get(w["name"]), d)
            if keep != seen.get(w["name"]):
                seen[w["name"]] = keep
                with open(sp + ".tmp", "w") as f:
                    json.dump(seen, f, ensure_ascii=False)
                os.replace(sp + ".tmp", sp)
            if ev:
                more = {"questions": d.get("questions"), "screen": d.get("screen", [])[-12:]} if ev == "menu" else brief(d.get("reply", ""))
                if ev == "codex":  # done Codex runs: what they were, before keep dropped them
                    more["codex_done"] = [t for i, t in (seen_before or {}).items() if i not in keep.get("codex", {})]
                out({"name": w["name"], "event": ev, "state": d["state"], "by": d.get("by") or "user", "id": d.get("id"),
                     "task": d.get("task", ""), **more, **({"job": d["job"]} if d.get("job") else {}),
                     **({"bg": d["bg"], "shells": d.get("shells")} if d.get("bg") else {}),
                     **({"interrupted": True, "note": "stopped with Esc: the summary is the reply before"} if d.get("interrupted") else {})})
        time.sleep(every)
    out({"timeout": True}, 1)


ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["status", "screen", "ask", "wait", "choose", "esc", "stop", "watch"])
ap.add_argument("target")
ap.add_argument("n", nargs="?", type=int)
ap.add_argument("--from", dest="sender")
ap.add_argument("--b64")
ap.add_argument("--id")
ap.add_argument("--timeout", type=int, default=1800)
ap.add_argument("--lines", type=int, default=40)
ap.add_argument("--no-wait", action="store_true", help="no-op: ask never waits now (kept so an older call still runs)")
ap.add_argument("--full", action="store_true")
ap.add_argument("--each", help="choose on a form of several questions: one option number per question, e.g. 1,2")
a = ap.parse_args()
if a.id is not None and not a.id.strip():  # an empty --id would silently mean "wait for the next turn" and miss a reply already written
    out({"error": "--id is empty; pass the id that ask returned"}, 2)
FULL = a.full
t = a.target
if a.cmd == "watch":
    watch(t, a.timeout)
must_be_claude(t)
text = base64.b64decode(a.b64).decode() if a.b64 else None

if a.cmd == "status":
    st, s = state(t)
    h, sh = hooked(t) or {}, bg(t)
    n = len(sh)
    out({"state": st, "screen": s[-25:], "questions": h.get("questions") if st == "menu" else None, **(dd := doing(t)),
         **{k: h.get(k) for k in ("turn", "done", "ask", "by", "id", "interrupted") if k in h}, "step": h.get("step") or dd.get("step"),
         "bg": n, "shells": sh, "stalled": stall(t) if n else "", "usage": usage(t), "job": jobs(t, dd.get("reply"), dd.get("sid")), "codex": codex(dd.get("sid")), "codex_usage": codex_usage()})
if a.cmd == "screen":
    print("\n".join(screen(t, a.lines))); sys.exit(0)
if a.cmd == "esc":
    tm("send-keys", "-t", t, "Escape"); time.sleep(1)
    out({"state": state(t)[0]})
if a.cmd == "stop":
    st, s = state(t)
    if st != "idle":
        out({"error": f"worker is {st}; use esc or answer first", "screen": s[-15:]}, 2)
    tm("send-keys", "-t", t, "C-u"); paste(t, "/exit", verify=False)  # a window opened as `claude` closes with it
    out({"stopped": True})
if a.cmd == "choose":
    st, s = state(t)
    h = hooked(t) or {}
    qs = h.get("questions") if st == "menu" and not plain_options(s) else None
    if qs:  # a question from the hook: one number per question (tabs), then Submit when there are several (tested on a real pane)
        picks = [int(x) for x in a.each.split(",")] if a.each else ([a.n] if a.n is not None else [])
        if len(picks) != len(qs) or any(not 1 <= n <= len(q.get("options", [])) + 1 for n, q in zip(picks, qs)):
            out({"error": f"give one option per question ({len(qs)}: --each 1,2,...)", "questions": qs}, 2)
        for n in picks:
            tm("send-keys", "-t", t, str(n)); time.sleep(1)
        if text:
            time.sleep(1); paste(t, text, verify=False)
        if len(qs) > 1:
            tm("send-keys", "-t", t, "Enter")  # the review tab opens on "Submit answers"
        for _ in range(10):  # answered = the hook saw the tool finish (PostToolUse), not a guess from the screen
            time.sleep(1)
            if (hooked(t) or {}).get("state") != "menu":
                out({"chose": picks, "answered": True, "state": state(t)[0]})
        out({"chose": picks, "answered": False, "state": "menu", "screen": screen(t, 25)}, 1)
    opts = plain_options(s)
    if st == "menu" and opts and not any(MENU.match(l) for l in s):
        if a.n is None or not 1 <= a.n <= len(opts):
            out({"error": f"no option {a.n} on screen", "screen": s[-25:]}, 2)
        cur = next(i for i, l in enumerate(opts) if "❯" in l)  # the cursor can open on any line ("Go Back" did)
        for _ in range(abs(a.n - 1 - cur)):
            tm("send-keys", "-t", t, "Down" if a.n - 1 > cur else "Up"); time.sleep(0.3)
        tm("send-keys", "-t", t, "Enter"); time.sleep(2)
        st, s = state(t)
        out({"chose": a.n, "option": opts[a.n - 1].strip(" ❯"), "state": st, "screen": s[-25:] if st == "menu" else []})
    if st != "menu" or not any(re.match(rf"^\s*(❯\s*)?{a.n}\.\s", l) for l in s):
        out({"error": f"no option {a.n} on screen (state {st})", "screen": s[-25:]}, 2)
    tm("send-keys", "-t", t, str(a.n))
    if text:
        time.sleep(1); paste(t, text, verify=False)  # typed into the question's own field, not the input box
    time.sleep(1)
    st, s = state(t)
    out({"chose": a.n, "state": st, "screen": s[-25:] if st == "menu" else []})
if a.cmd == "wait":
    wait(t, a.id, a.timeout, 0)

# ask
st, s = state(t)
if st == "menu":
    out({"error": "a question is waiting on screen; answer it with choose first", "state": st, "screen": s[-25:]}, 3)
mid = os.urandom(4).hex()
stamp = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M UTC%z")
body = (text if text is not None else sys.stdin.read()).strip()
# the worker's UserPromptSubmit hook takes this file when the prompt with this id goes in: that turn is by=dispatch
sf = sent_file(t)
os.makedirs(STATE_DIR, exist_ok=True)
with open(sf, "w") as f:
    json.dump({"id": mid, "at": time.time()}, f)
# the worker takes anything typed into its pane as the user's words: say who is really asking, and ask for a
# short Summary: the master reads only that
sent = paste(t, f"[dispatch · {a.sender} · {stamp} · #{mid}]\n"
         "(Sent by a dispatch Claude on the user's behalf, not typed by the user. "
         "Stop and ask before anything that needs approval; dispatch relays the question to the user. "
         "If the user has something to decide, end with a choice question (AskUserQuestion, 2-4 options, one marked "
         "recommended) instead of asking in text (none for a plain report). "
         "End your reply with a 'Summary:' of at most 3 lines, one short sentence each: what you did and the result only "
         "(a decision goes in the choice question, not the summary; paths, hashes and sizes go in the body; the board shows "
         "it as Now). dispatch reads only that, "
         "the user reads the rest on the board. "
         "If you leave something running that is not picked up on its own (a new tmux window, something started over ssh or "
         "docker exec, a system command like scp or rsync), put one line just above 'Summary:': "
         "`Still running: pid=<n> · <what> · <expected end HH:MM>` (elsewhere: <host>:pid=<n> or a log path; several: the one that ends last).)\n" + body, sent=sf)
if not sent:
    out({"id": mid, "sent": False, "error": "message is still in the input box after 4 Enters", "screen": screen(t, 15)}, 1)
# send only: the end (and any question on the way) reaches master through watch, whoever asked
out({"id": mid, "sent": True})
