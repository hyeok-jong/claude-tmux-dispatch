"""Drive a Claude Code session that is already open in tmux: see it, send to it, answer its questions, stop it.

Runs on the machine where that tmux is (Python 3.8+, no install). Over SSH the script goes on stdin:
  ssh host "python3 - <cmd> <tmux-target> [options]" < worker.py      (docker: ... docker exec -i box python3 - ...)

  status <t>                      {"state": idle|busy|menu, "screen": [...], "task", "step", "reply", "bg", "stalled", "usage", "job"}
                                  menu = a permission or choice question is up, bg = background shells still running,
                                  stalled = why they look stuck (else ""), usage = account 5h/week limit % (see usage()),
                                  job = the last reply's "Still running: pid=…" line with alive, else a process left running
                                  from this conversation (found by CLAUDE_CODE_SESSION_ID, "auto": true), else {}
                                  task/step/reply: last request, last tool call and last reply text, read from the transcript
  screen <t> [--lines N]          the last N screen lines as text
  ask <t> --from "<machine · project>" [--b64 MSG | stdin] [--timeout S] [--no-wait]
                                  paste the message and wait for the reply -> {"id","session_id","summary","chars"} (--full: "result")
                                  a question comes up while waiting -> {"id","state":"menu","screen":[...]}  (answer, then `wait`)
  wait <t> [--id ID] [--timeout S]  keep waiting for the reply to message ID; without --id, for the next turn that ends
  choose <t> N [--b64 TEXT]       answer the question on screen with option N (TEXT: typed after it, for "type something else")
                                  a list without numbers (the folder-trust question): N counts its lines from the top
  choose <t> --each 1,2           a form of several questions (tabs): one number per question, then Submit; answered = hook saw it
  (state)                         state_hook.py, put on every machine by install.sh: the worker's own Claude writes
                                  busy/menu(+questions)/idle to ~/.claude/dispatch-state/<pane>.json; every command reads that,
                                  not the screen. Only a pane the hook has not run in yet falls back to the screen.
  esc <t>                         interrupt what it is doing
  stop <t>                        leave Claude with /exit (refuses while busy or on a question)
  watch <project folder> [--timeout S]  every worker in dispatch/board.json, local or SSH: return as soon as one has a new
                                  reply or a question -> {"name","state","by": dispatch|user,"task", summary | screen}
                                  what it already reported is kept in dispatch/watch.json; a worker seen for the first time
                                  only sets that baseline. Removed from board.json = no longer watched.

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
        h["state"] = "idle"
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
    if h:
        # shortcut: a Claude that crashes mid-turn stays "busy" here (no Stop hook); upgrade if a worker is ever seen so
        return h["state"], s
    if any(MENU.match(l) for l in s) and any("esc to cancel" in l or "Do you want" in l for l in s):
        return "menu", s
    if plain_options(s):
        return "menu", s
    if any("esc to interrupt" in l or re.search(r"… \(\d+", l) for l in s):
        return "busy", s
    return "idle", s


def bg(s):
    """Background shells still running, from the footer ("· 1 shell ·"): idle at the prompt but not done."""
    m = next((re.search(r"\b(\d+) shells?\b", l) for l in reversed(s[-4:]) if re.search(r"\b\d+ shells?\b", l)), None)
    return int(m.group(1)) if m else 0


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
    return [(r[0], r[4]) for r in rows if r[0] in env and r[0] not in under]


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
    cmd, pid = tm("display", "-p", "-t", t, "#{pane_current_command} #{pane_pid}").split()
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


def paste(t, text, verify=True):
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
        if not pending_input(t):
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
        task = step = reply = by = ""
        rid = None
        for ln in lines:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content")
            if e.get("type") == "user" and not e.get("isMeta"):
                txt = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if x.get("type") == "text")
                # skip tool results, slash-command echoes and the dispatch header lines
                body = [l.strip() for l in txt.splitlines() if l.strip() and not l.startswith(("[dispatch ·", "(Sent by a dispatch Claude", "<"))]
                if body:
                    task, step = body[0], ""
                    by = "dispatch" if any(l.startswith("[dispatch ·") for l in txt.splitlines()) else "user"
                elif task and "<task-notification>" in txt:
                    by = "self"  # woke on its own background job: no ask/wait is waiting for this turn, so watch reports it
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
    return {"task": task[:200], "step": step[:200], "reply": reply[-20_000:], "by": by, "sid": os.path.basename(path)[:-6]}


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


def fresh(prev, d):
    """Does this status hold something the master has not been told? -> (fire, signature to keep).
    Busy, or idle with background shells or a Still running job not known to be over (alive or unchecked), is still working:
    nothing to tell, keep the old signature.
    No old signature (first sight) only records the baseline."""
    j = d.get("job") or {}
    if d.get("state") == "idle" and j and j.get("alive") is not False:  # a job runs: remember it, so its end fires once
        return False, "job:" + j.get("where", "")
    st = "busy" if d.get("state") == "idle" and d.get("bg") else d.get("state")
    if st == "menu":
        sig = "menu:" + (json.dumps(d["questions"], ensure_ascii=False) if d.get("questions") else "\n".join(d.get("screen", [])[-8:]))
    elif st == "idle" and d.get("reply"):
        sig = "idle:%d:%s" % (len(d["reply"]), d["reply"][-200:])
    else:
        return False, "" if prev is None else prev  # "" = seen with nothing to tell, so its first reply still counts
    if st == "idle" and (j or (prev or "").startswith("job:")):  # its outside job ended: tell the master once even for
        sig += ":job"                                                 # a dispatch request, so the next step gets sent
        return prev is not None and sig != prev, sig
    # a dispatch request's reply already reaches dispatch through its own ask/wait: waking it twice costs a full re-read
    if st == "idle" and d.get("by") == "dispatch":
        return False, sig
    return prev is not None and sig != prev, sig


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


def watch(folder, timeout, every=20):
    """Return when any registered worker finishes a turn or puts up a question, whoever asked for it: work the user
    typed straight into a worker's window would otherwise never reach the master."""
    if not os.path.exists(os.path.join(folder, "dispatch", "board.json")) and os.path.exists(os.path.join(folder, "docs", "dispatch", "board.json")):
        folder = os.path.join(folder, "docs")  # the ledger may live under docs/ (SKILL.md "Ledger folder")
    cfg, sp = os.path.join(folder, "dispatch", "board.json"), os.path.join(folder, "dispatch", "watch.json")
    if not os.path.exists(cfg):  # a wrong folder would otherwise sleep silently for the whole timeout
        out({"error": f"no board.json at {cfg}: give watch the project folder (the parent of dispatch/)"}, 1)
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
            fire, sig = fresh(seen.get(w["name"]), d)
            if sig != seen.get(w["name"]):
                seen[w["name"]] = sig
                with open(sp + ".tmp", "w") as f:
                    json.dump(seen, f, ensure_ascii=False)
                os.replace(sp + ".tmp", sp)
            if fire:
                more = {"questions": d.get("questions"), "screen": d.get("screen", [])[-12:]} if d["state"] == "menu" else brief(d.get("reply", ""))
                out({"name": w["name"], "state": d["state"], "by": d.get("by") or "user", "task": d.get("task", ""), **more,
                     **({"job": d["job"]} if d.get("job") else {})})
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
ap.add_argument("--no-wait", action="store_true")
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
    out({"state": st, "screen": s[-25:], "questions": (hooked(t) or {}).get("questions") if st == "menu" else None, **(dd := doing(t)), "bg": bg(s), "stalled": stall(t) if bg(s) else "", "usage": usage(t), "job": jobs(t, dd.get("reply"), dd.get("sid"))})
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
since = time.time()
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
         "`Still running: pid=<n> · <what> · <expected end HH:MM>` (elsewhere: <host>:pid=<n> or a log path; several: the one that ends last).)\n" + body)
if not sent:
    out({"id": mid, "sent": False, "error": "message is still in the input box after 4 Enters", "screen": screen(t, 15)}, 1)
if a.no_wait:
    out({"id": mid, "sent": True})
wait(t, mid, a.timeout, since)
