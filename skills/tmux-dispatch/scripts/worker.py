"""Drive a Claude Code session that is already open in tmux: see it, send to it, answer its questions, stop it.

Runs on the machine where that tmux is (Python 3.8+, no install). Over SSH the script goes on stdin:
  ssh host "python3 - <cmd> <tmux-target> [options]" < worker.py      (docker: ... docker exec -i box python3 - ...)

  status <t>                      {"state": idle|busy|menu|unknown, "screen": [...], "task", "step", "reply", "bg", "shells", "stalled", "usage", "job", "codex", "codex_log", "codex_usage"}
                                  menu = a permission or choice question is up, bg = background shells still running (shells: [{min, cpu}] each),
                                  stalled = why they look stuck (else ""), usage = account 5h/week limit % (see usage()),
                                  job = the last reply's "Still running: pid=…" line with alive, else a process left running
                                  from this conversation (found by CLAUDE_CODE_SESSION_ID, "auto": true), else {}
                                  codex = Codex runs this conversation started (codex-plugin-cc job records): [{id, kind, title, since}],
                                  only those still running; codex_log = ended ones, the last 5 and any of
                                  the last 30 min (+ ended, did: one line, state: completed|failed|cancelled|lost); codex_usage = Codex account limits (~/.codex/sessions)
                                  task/step/reply: last request, last tool call and last reply text, read from the transcript
  codex <t> --id JOB              the result text of one Codex run in codex or codex_log -> {"id","text"}
  screen <t> [--lines N]          the last N screen lines as text
  ask <t> --from "<machine · project>" [--b64 MSG | stdin]
                                  paste the message and return -> {"id","sent":true}; its end and any question reach master
                                  through watch. --no-wait is accepted and does nothing.
  wait <t> [--id ID] [--timeout S]  for a person at the keyboard: wait for the reply to message ID (without --id, the next turn)
  choose <t> N [--b64 TEXT]       answer the question on screen with option N (TEXT: typed after it, for "type something else")
                                  + "note" when the ledger (dispatch/log.md here) has no user decision since the question nor an open delegation for it: write the ledger line and the notice
                                  a list without numbers (the folder-trust question): N counts its lines from the top
  choose <t> --each 1,2           a form of several questions (tabs): one number per question, then Submit; answered = hook saw it
                                  a multi-select question takes several (1+3) or none (0): --each 1+3,2 · --each 0,2 · --each 1+3
  (state)                         state_hook.py, put on every machine by install.sh: the worker's own Claude writes
                                  busy/menu(+questions)/idle, turn/done/ask numbers and by/id to ~/.claude/dispatch-state/<pane>.json;
                                  every command reads that, not the screen. A pane without it is "unknown".
  esc <t>                         interrupt what it is doing
  stop <t>                        leave Claude with /exit (refuses while busy or on a question)
  watch <project folder> [--timeout S]  every worker in dispatch/board.json, local or SSH: return as soon as one ends a
                                  turn, puts up a question or its Still running job stops -> {"name","event": end|menu|job,"by": dispatch|user|self,
                                  "id","task", summary | questions+screen, "job"}; event "codex" = Codex runs it started ended (each told once)
                                  ("codex_done": titles; its result: /codex:result in that worker). The numbers already told are kept per worker in
                                  dispatch/watch.json; a worker seen for the first time only sets that baseline. One per project
                                  (dispatch/watch.pid; a second one returns {"already": pid}). Removed from board.json = not watched.

`ask` never presses Enter on a question: with a menu up it refuses and returns the screen, so nothing gets approved by accident.
"""
import argparse, base64, datetime, functools, glob, json, os, re, subprocess, sys, tempfile, time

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


PICKED_NOTE = "If you picked this yourself, write a decided: line in the ledger (and a delegated: line if there was none) and send the [chose for you] notice (ignore this if the user picked)"


def picked_note(t, at):
    """After choose: {} when the ledger (dispatch/log.md under the cwd) shows the user's own decision since the question came
    up (a `decided:` line without "(why:") or an open `delegated:` line for this worker (or its group), else a reminder.
    No ledger here (over SSH, another folder) = the reminder every time."""
    d = next((p for p in ("dispatch", os.path.join("docs", "dispatch")) if os.path.exists(os.path.join(p, "log.md"))), None)
    if not d:
        return {"note": PICKED_NOTE}
    try:
        b = json.load(open(os.path.join(d, "board.json")))
    except (OSError, ValueError):
        b = {}
    names = {w.get("name") for w in b.get("workers", []) if w.get("pane") == t and w.get("host", "local") == "local"}
    names |= {g.get("name") for g in b.get("groups", []) if names & set(g.get("workers", []))}
    opened = []
    for line in open(os.path.join(d, "log.md"), encoding="utf-8"):
        m = re.match(r"- (\d{4}-\d\d-\d\d \d\d:\d\d)(?: [^ ·]+)? · dispatch · (decided|note): (.*)", line)
        if not m:
            continue
        body = m[3].strip()
        if m[2] == "note" and body.startswith("delegation done:"):
            opened = [o for o in opened if o != body[len("delegation done:"):].strip()]
        elif m[2] == "note" and body.startswith("delegated:"):
            opened.append(body[len("delegated:"):].split(" — ")[0].strip())
        elif m[2] == "decided" and "(why:" not in body and \
                datetime.datetime.strptime(m[1], "%Y-%m-%d %H:%M").timestamp() >= at - 60:  # ledger time is local
            return {}  # minute marks: a line written in the question's own minute counts
    return {} if any(o.split(" · ")[0].strip() in names for o in opened) else {"note": PICKED_NOTE}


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


def convo(t, sid=None):
    """The record of this pane's own conversation: the session id its state hook wrote, else the folder's newest.
    Two panes in one folder once showed each other's reply and end (2026-12-22).
    shortcut: a pane without the hook still takes the newest; one worker per folder there."""
    for f in [os.path.join(projdir(t), sid + ".jsonl")] + glob.glob(os.path.expanduser(f"~/.claude/projects/*/{sid}.jsonl")) if sid else []:
        if os.path.exists(f):
            return f
    files = glob.glob(projdir(t) + "/*.jsonl")
    return max(files, key=os.path.getmtime) if files else None


def interrupted_after(t, at, sid=None):
    """Esc (on a question or mid-work) runs no hook; the transcript gets '[Request interrupted by user' (tested on a real pane).
    Only Claude Code's own marker counts: a user entry whose text starts with it, with no assistant entry after it.
    The words anywhere else (a prompt or tool result quoting them, an earlier turn) once ended a working turn."""
    path = convo(t, sid)
    if not path or os.path.getmtime(path) < at:
        return False
    with open(path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(path) - 400_000))
        lines = fh.read().splitlines()
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if e.get("type") == "assistant":
            return False  # Claude went on after any marker: not stopped
        if e.get("type") != "user" or e.get("isMeta"):
            continue
        c = (e.get("message") or {}).get("content")
        texts = [c] if isinstance(c, str) else [x.get("text", "") for x in c or [] if x.get("type") == "text"]
        if not any(x.lstrip().startswith("[Request interrupted by user") for x in texts):
            continue  # a prompt or tool result: not the marker
        try:
            when = datetime.datetime.fromisoformat(e.get("timestamp", "").replace("Z", "+00:00")).timestamp()
        except (ValueError, AttributeError):
            return False
        return when > at
    return False


def hooked(t):
    """The hook's state for this pane, or None when the hook is not on this machine / has not run in this pane yet."""
    pane = tm("display", "-p", "-t", t, "#{pane_id}").strip().lstrip("%")
    try:
        h = json.load(open(os.path.join(STATE_DIR, pane + ".json")))
    except (OSError, ValueError):
        return None
    if h.get("state") in ("menu", "busy") and interrupted_after(t, h.get("at", 0), h.get("sid")):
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
    # Codex's own processes and all they start are shown by codex(), not as a job: codex-code-mode-host stays after the run
    # and kept a card Running (seen on two servers)
    helpers = [r[0] for r in rows if re.search(r"codex app-server|app-server-broker|codex-code-mode-host|codex-companion\.mjs task-worker", r[4])]
    under, todo = {root, *helpers}, [root, *helpers]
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
    return [(r[0], r[4]) for r in rows if r[0] in env and r[0] not in under
            and not re.search(r"/\.claude/\S*hooks/|openai-codex|codex-companion|app-server-broker|codex app-server|/\.codex/packages/", r[4])]


CODEX_STATE = os.path.expanduser("~/.claude/plugins/data/codex-openai-codex/state")


def codex_files():
    """The plugin writes to its data folder, or to <temp>/codex-companion when its SessionStart hook never gave the
    conversation CLAUDE_PLUGIN_DATA (Claude opened before the plugin was installed)."""
    tmp = {tempfile.gettempdir(), "/tmp"}
    if sys.platform == "darwin":
        tmp.add(os.confstr(65537))  # _CS_DARWIN_USER_TEMP_DIR: over SSH TMPDIR may be unset
    roots = {os.path.realpath(r) for r in [CODEX_STATE] + [os.path.join(d, "codex-companion") for d in tmp if d]}
    return [f for r in roots for f in glob.glob(r + "/*/state.json")]


CODEX_RECENT = 3600  # s: how far back codex_calls looks


@functools.lru_cache(None)
def codex_calls():
    """[(start, end, session id)] of the Bash calls that may have started a Codex run, from this machine's transcripts
    (subagents' count for their conversation). A call sent to the background lasts until its task notice."""
    root, calls = os.path.expanduser("~/.claude/projects"), []
    for f in glob.glob(root + "/**/*.jsonl", recursive=True):
        going = {}
        try:
            if os.path.getmtime(f) < time.time() - CODEX_RECENT - 600:  # 600: a call still running wrote its line up to 10 min before
                continue
            sid = re.sub(r"\.jsonl$", "", os.path.relpath(f, root).split(os.sep)[1])
            for ln in open(f, "rb"):
                if b"codex-companion" not in ln and not any(i.encode() in ln for i in going):
                    continue
                try:
                    e = json.loads(ln)
                    at = datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
                except (ValueError, KeyError):
                    continue
                if b"<task-notification>" in ln:
                    calls += [(going.pop(i), at, sid) for i in list(going) if i.encode() in ln]
                c = (e.get("message") or {}).get("content")
                for x in c if isinstance(c, list) else []:
                    if x.get("type") == "tool_use" and x.get("name") == "Bash":
                        cmd = (x.get("input") or {}).get("command") or ""
                        if "codex-companion" in cmd and re.search(r"\s(task|review|adversarial-review)\s", cmd):
                            going[x["id"]] = at
                    elif x.get("type") == "tool_result" and x.get("tool_use_id") in going:
                        if not re.search(r"running in background with ID|moved to the background", json.dumps(x.get("content"))):
                            calls.append((going.pop(x["tool_use_id"]), at, sid))
        except (OSError, IndexError):
            continue
        calls += [(a, float("inf"), sid) for a in going.values()]
    return calls


def codex_caller(j):
    """Session id of the one conversation that was in a Codex-starting call when this run was made (the run's id holds
    that moment in ms), else None: with two such conversations nobody gets it.
    shortcut: a run started by a script that hides codex-companion from the command stays unknown once it has ended."""
    try:
        made = int(str(j.get("id")).split("-")[1], 36) / 1000
    except (IndexError, ValueError):
        return None
    if not 5 < time.time() - made < CODEX_RECENT:  # 5 s: let every conversation's own record of its call get written first
        return None
    who = {s for a, b, s in codex_calls() if a <= made <= b}
    return who.pop() if len(who) == 1 else None


def codex_owner(j):
    """Claude session id of a job record. The same missing hook leaves sessionId empty: read it from the job's process
    while that lives, else from the transcripts (codex_caller: runs of 20-30 s ended between two looks),
    and keep it in STATE_DIR. None = unknown, shown on no card."""
    if j.get("sessionId"):
        return j["sessionId"]
    kept = os.path.join(STATE_DIR, re.sub(r"[^A-Za-z0-9_-]", "-", str(j.get("id"))) + ".codex")
    try:
        return open(kept).read()
    except OSError:
        pass
    sid = codex_env_sid(j) or (codex_caller(j) if j.get("workspaceRoot") else None)  # a partial record may only have lost its sessionId
    if not sid:
        return None
    os.makedirs(STATE_DIR, exist_ok=True)
    for f in glob.glob(os.path.join(STATE_DIR, "*.codex")):
        try:
            if time.time() - os.path.getmtime(f) > 86400:
                os.remove(f)
        except OSError:
            pass  # another status run removed it first
    with open(kept + f".{os.getpid()}", "w") as f:
        f.write(sid)
    os.replace(kept + f".{os.getpid()}", kept)
    return sid


def codex_env_sid(j):
    try:
        pid = int(j.get("pid") or 0)
        if pid <= 0:
            return None
        if os.path.exists("/proc/self/environ"):
            line = " ".join(open(f"/proc/{pid}/{n}", "rb").read().decode(errors="replace").replace("\0", " ") for n in ("cmdline", "environ"))
        else:
            line = subprocess.run(["ps", "-E", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    except (OSError, ValueError):
        return None
    ids = re.findall(r"(?:^|\s)CLAUDE_CODE_SESSION_ID=(\S+)", line)  # last one: the environment comes after the arguments
    if "codex-companion" not in line or not ids:  # the pid may be someone else's by now
        return None
    return ids[-1]


def codex_title(prompt, others):
    """What a run was asked, told apart from its siblings: a line naming the scope or task, else the first line, but not one
    the other runs' prompts have too (four reviews in a row all began "READ-ONLY CODE REVIEW. Do not edit…")."""
    lines = [l.strip() for l in prompt.splitlines() if l.strip()]
    lines = [l for l in lines if re.match(r"[#*\s]*(SCOPE|TASK|GOAL)\b", l, re.I)] + lines
    return next((l for l in lines if l not in others), lines[0] if lines else "")


def codex_jobs(sid):
    """This conversation's Codex job records (whose: codex_owner), from codex-plugin-cc's own files: <folder>-<hash>/state.json
    and each run's jobs/<id>.json. The run's own file wins: runs going at once overwrite each other's state.json, and
    sessionId, startedAt, title or the whole record went missing there."""
    def read(f):
        try:
            return json.load(open(f))
        except (OSError, ValueError):  # caught mid-write
            return {}
    mine = []
    for f in codex_files() if sid else []:
        listed = {str(j.get("id")): j for j in read(f).get("jobs") or []}
        jobs = os.path.join(os.path.dirname(f), "jobs")
        for i in {*listed, *(os.path.basename(p)[:-5] for p in glob.glob(jobs + "/*.json"))}:
            j = listed.get(i, {})
            j = {**j, **{k: v for k, v in read(os.path.join(jobs, i + ".json")).items() if v is not None},
                 **({"status": j["status"]} if j.get("status") in ("completed", "failed", "cancelled") else {})}
            if j and codex_owner(j) == sid:
                mine.append(j)
    return mine


def codex_text(j):
    """The result as Codex wrote it ('' when there is none)."""
    res = j.get("result") if isinstance(j.get("result"), dict) else {}
    return j.get("rendered") or res.get("rawOutput") or j.get("errorMessage") or ""


def codex_did(text):
    """One line on what a run did, no model call: its last "Summary: …" line (ask for one when handing the job over), else the first
    sentence that is no heading, nor a review's "Target:"/"Verdict:" line."""
    lines = [re.sub(r"^[\s>*_-]+|[\s*_]+$", "", l).replace("**", "") for l in re.sub(r"```.*?(```|$)", "", text, flags=re.S).splitlines()]
    said = [m.group(1).strip() for l in lines if (m := re.match(r"Summary\s*:\s*(\S.*)", l))]
    if said:
        return said[-1][:200]
    plain = [l for l in lines if l and not re.match(r"#|(Target|Verdict):", l)]
    first = next((l for l in plain if re.search(r"\w[)\"'`]*[.!?。](\s|$)", l)), plain[0] if plain else "")  # "Severity: Medium" is no sentence
    return re.split(r"(?<=[.!?。])\s", first)[0][:200]


def codex(sid):
    """-> {"codex": runs still going, "codex_log": ended ones, newest first: the last 5 and any that ended in the last 30 min
    (the panel keeps a box that long)}, no model call.
    A run: {"id","kind": coding|review,"title","since"}; an ended one also "ended", "did" (codex_did) and "state": completed|
    failed|cancelled|lost (its process went away without a final record). The result text is not here (read every 20 s): `codex <t> --id`."""
    jobs, going, ended = codex_jobs(sid), [], []
    prompts = {j.get("id"): ((j.get("request") or {}).get("prompt") or "")[:4000] for j in jobs}  # one can be 230 KB; the title is near the top
    for j in jobs:
        st = j.get("status")
        if st in ("queued", "running") and j.get("pid"):
            try:
                os.kill(int(j["pid"]), 0)
            except PermissionError:
                pass
            except (OSError, ValueError, OverflowError):
                st = "lost"
        (going if st in ("queued", "running") else ended).append((j, st))
    when = lambda j: str(j.get("completedAt") or j.get("updatedAt") or "")  # ISO, UTC: compares as text
    ended.sort(key=lambda x: when(x[0]), reverse=True)
    recent = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 1800))

    def run(j, **more):
        others = {l.strip() for i, p in prompts.items() if i != j.get("id") for l in p.splitlines()}
        title = codex_title(prompts[j.get("id")], others) or j.get("summary") or j.get("title") or ""
        return {"id": j.get("id"), "kind": "coding" if j.get("write") else "review",  # a read-only task is a review
                "title": title[:80], "since": j.get("startedAt") or j.get("createdAt"), **more}
    return {"codex": [run(j, state="running", write=bool(j.get("write"))) for j, _ in going],
            "codex_log": [run(j, state=st, ended=when(j), did=codex_did(codex_text(j)))
                          for i, (j, st) in enumerate(ended) if i < 5 or when(j) >= recent]}


def codex_result(sid, i):
    """The result text of one of this conversation's runs, as Codex wrote it."""
    j = next((j for j in codex_jobs(sid) if j.get("id") == i), None)
    if not j:
        return {"error": f"no such Codex run in this conversation: {i}"}
    return {"id": i, "text": codex_text(j) or "no result"}


CODEX_WINDOWS = {300: "5h", 10080: "Week", 43200: "30d"}


def codex_usage(now=None):
    """Codex account limits as Codex itself last saw them: the newest ~/.codex/sessions/**/rollout-*.jsonl, its last
    rate_limits (primary/secondary: used_percent, window_minutes, resets_at). No model call.
    -> [{"name": 5h|Week|30d|…, "pct", "reset", "at": when Codex wrote it, epoch}]; a window past its reset is dropped (stale)."""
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
        ts = re.search(r'"timestamp":\s*"([^"]+)', data[data.rfind("\n", 0, m[-1].start()) + 1:m[-1].start()])
        try:  # which machine's reading is the newest: the board shows that one for the whole account
            at = datetime.datetime.fromisoformat(ts.group(1).replace("Z", "+00:00")).timestamp()
        except (AttributeError, ValueError):
            at = None
        out_ = []
        for w in (rl.get("primary"), rl.get("secondary")):
            if not w or w.get("used_percent") is None or (w.get("resets_at") or now + 1) <= now:
                continue
            m = int(w.get("window_minutes") or 0)
            name = CODEX_WINDOWS.get(m) or (f"{m // 60}h" if m < 1440 else f"{m // 1440}d")
            out_.append({"name": name, "pct": round(w["used_percent"]), "reset": w.get("resets_at"), **({"at": at} if at else {})})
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
    """What the worker is on, from the tail of its own transcript (convo(), no model call):
    task = first line of the last request typed in, step = what its last tool call does."""
    path = convo(t, (hooked(t) or {}).get("sid"))
    if not path:
        return {}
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
        path = convo(t, (hooked(t) or {}).get("sid"))
        if not path:
            out({"error": "no conversation record for this pane"}, 2)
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
    a Still running job the master was told of stops running and nothing else runs, only while the worker is idle. seen None = first sight: only the baseline.
    A turn is told as soon as it ends, even with Claude's own shells still running (they go along as bg/shells): a stuck
    shell once kept a finished reply from the master for 20 min. If they later wake the worker, that turn is told too."""
    reply = d.get("reply") or ""
    # shortcut: a machine whose hook has no numbers yet (older install) is compared by reply/screen text; drop once all updated
    done = d.get("done", "r:%d:%s" % (len(reply), reply[-200:]))
    if d.get("interrupted"):  # read from the transcript, not the hook: if wrong, the turn's real Stop (same number) must still count
        done = f"{done}:esc"
    ask = d.get("ask", "q:" + json.dumps(d.get("questions") or (d.get("screen") or [])[-8:], ensure_ascii=False))
    j = d.get("job") or {}
    run = j.get("where") if j.get("what") and j.get("alive") is not False else None
    cx = {c["id"]: c.get("title", "") for c in d.get("codex") or [] if c.get("id")}
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
    if not isinstance(seen, dict):  # first sight (or a watch.json from before the numbers)
        return None, {"turn": done, "ask": ask, "job": run, "codex": cx, "codex_since": since,
                      "codex_told": [c["id"] for c in d.get("codex_log") or []]}
    ended = codex_ended(seen, d)
    # a run missing from both lists for a moment (its record is being rewritten) stays, so its end still gets told
    keep = {**seen, "codex": {**(seen.get("codex") or {}), **cx}, "codex_since": seen.get("codex_since") or since,
            "codex_told": [*(seen.get("codex_told") or []), *(c["id"] for c in ended)][-500:]}
    for c in d.get("codex_log") or []:
        keep["codex"].pop(c["id"], None)
    if ended:  # its result waits in that worker
        return "codex", keep
    if d.get("state") == "menu" and ask != seen.get("ask"):
        keep["ask"] = ask
        return "menu", keep
    idle, same_turn = d.get("state") == "idle", done == seen.get("turn")
    if seen.get("job") and seen["job"] != run and idle and same_turn:  # the job the master was told of has stopped
        keep["job"] = run
        # told only when nothing is left running: auto jobs swap first pids while the rest still run, and a busy
        # worker's ends ride on its turn's end (one worker woke the master ~6 times in 10 min)
        if not run:
            return "job", keep
    if idle and not same_turn:
        keep.update(turn=done, job=run)
        return "end", keep
    if run and not seen.get("job") and idle:
        keep["job"] = run  # a job seen without a new turn: its end still gets told
    return None, keep


def codex_ended(seen, d):
    """The ended Codex runs of this status to tell master: each once, also one that started and ended between two looks.
    Not those that ended before the watch first saw this worker, unless it saw them running."""
    ran, told, since = seen.get("codex") or {}, seen.get("codex_told") or [], seen.get("codex_since")
    return [c for c in d.get("codex_log") or [] if c["id"] not in told and (c["id"] in ran or since and (c.get("ended") or "") >= since)]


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


def peek(panes):
    """{pane: [state, turn, done, ask]} from the state hooks, for all panes at once: one tmux call and one small file
    each, no ps and no transcript. Watch and the panel look here on every 10 s mark of the clock and take the full status of a pane only when
    this changed (a question showed up to 20 s late; one full status of 7 panes costs 1.3 CPU s)."""
    ids = dict(l.split(" ", 1) for l in tm("list-panes", "-a", "-F", "#{session_name}:#{window_index}.#{pane_index} #{pane_id}").splitlines() if " " in l)
    got = {}
    for t in panes:
        try:
            h = json.load(open(os.path.join(STATE_DIR, ids.get(t, "?").lstrip("%") + ".json")))
            got[t] = [h.get(k) for k in ("state", "turn", "done", "ask")]
        except (OSError, ValueError):
            got[t] = None
    return got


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
    # The looks fall on the machine clock's 10 s marks (:00 :10 :20 …), not counted from when watch started, so watch, the
    # panel change together. The first look is at once and full.
    fast = max(1, min(every, int(os.environ.get("DISPATCH_WATCH_FAST", 10))))
    per, sig, first = max(1, round(every / fast)), {}, True
    while time.time() < end:
        try:
            workers = json.load(open(cfg)).get("workers", [])  # read again each round: a worker taken off is not watched
        except (OSError, ValueError):  # caught mid-write: try next round instead of dying silently
            time.sleep(every)
            continue
        # every mark: the hooks' state of this machine's panes, read at once; a full status only of those that changed.
        # every `every` s (the marks :00 :20 :40): a full status of all (SSH and docker workers only then, as before).
        full, first = first or int(time.time() // fast) % per == 0, False
        try:
            now = peek([w["pane"] for w in workers if w.get("host", "local") == "local"])
        except Exception:
            now = {}
        for w in workers:
            if not full and (w.get("host", "local") != "local" or now.get(w["pane"]) == sig.get(w["pane"])):
                continue
            d = probe(w, me)
            if not d or "state" not in d:
                continue
            before = seen.get(w["name"])
            ev, keep = news(before, d)
            if keep != seen.get(w["name"]):
                seen[w["name"]] = keep
                with open(sp + ".tmp", "w") as f:
                    json.dump(seen, f, ensure_ascii=False)
                os.replace(sp + ".tmp", sp)
            if ev:
                more = {"questions": d.get("questions"), "screen": d.get("screen", [])[-12:]} if ev == "menu" else brief(d.get("reply", ""))
                if ev == "codex":
                    more["codex_done"] = [c.get("title", "") for c in codex_ended(before, d)]
                out({"name": w["name"], "event": ev, "state": d["state"], "by": d.get("by") or "user", "id": d.get("id"),
                     "task": d.get("task", ""), **more, **({"job": d["job"]} if d.get("job") else {}),
                     **({"bg": d["bg"], "shells": d.get("shells")} if d.get("bg") else {}),
                     **({"interrupted": True, "note": "stopped with Esc: the summary is the reply before"} if d.get("interrupted") else {})})
        sig = now
        time.sleep(fast - time.time() % fast + 0.02)  # to just past the next mark
    out({"timeout": True}, 1)


ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["status", "codex", "screen", "ask", "wait", "choose", "esc", "stop", "watch", "peek"])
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
if a.cmd == "peek":  # target: pane names joined by commas
    out(peek(t.split(",")))
must_be_claude(t)
text = base64.b64decode(a.b64).decode() if a.b64 else None

if a.cmd == "status":
    st, s = state(t)
    h, sh = hooked(t) or {}, bg(t)
    n = len(sh)
    out({"state": st, "screen": s[-25:], "questions": h.get("questions") if st == "menu" else None, **(dd := doing(t)),
         **{k: h.get(k) for k in ("turn", "done", "ask", "by", "id", "interrupted") if k in h}, "step": h.get("step") or dd.get("step"),
         "bg": n, "shells": sh, "stalled": stall(t) if n else "", "usage": usage(t), "job": jobs(t, dd.get("reply"), dd.get("sid")), **codex(h.get("sid") or dd.get("sid")), "codex_usage": codex_usage()})
if a.cmd == "codex":
    r = codex_result((hooked(t) or {}).get("sid") or doing(t).get("sid"), a.id)
    out(r, 1 if "error" in r else 0)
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
    asked = h.get("at") if h.get("state") == "menu" else time.time() - 600  # when the question came up
    qs = h.get("questions") if st == "menu" and not plain_options(s) else None
    if qs:  # a question from the hook: one number per question (tabs), then Submit when there are several (tested on a real pane)
        # multi-select (seen on 2.1.352): a number only toggles its box, Right moves on (to the next tab, or to
        # the Submit line of a lone question); nothing toggled is submitted as "Not answered". No typed answer there.
        multi = [bool(q.get("multiSelect")) for q in qs]
        try:
            picks = [[int(x) for x in p.split("+") if x != "0"] for p in a.each.split(",")] if a.each else ([[a.n]] if a.n is not None else [])
        except ValueError:
            picks = []
        if len(picks) != len(qs) or any(not (m or len(p) == 1) or any(not 1 <= n <= len(q.get("options", [])) + (not m) for n in p)
                                        for p, q, m in zip(picks, qs, multi)):
            out({"error": f"give one option per question ({len(qs)}: --each 1,2,...; a multi-select one takes 1+3, or 0 for none)", "questions": qs}, 2)
        for p, m in zip(picks, multi):
            for n in p:
                tm("send-keys", "-t", t, str(n)); time.sleep(1)
            if m:
                tm("send-keys", "-t", t, "Right"); time.sleep(1)
        if text:
            time.sleep(1); paste(t, text, verify=False)
        if len(qs) > 1 or multi[0]:
            tm("send-keys", "-t", t, "Enter")  # the review tab opens on "Submit answers"
        picks = [p if m else p[0] for p, m in zip(picks, multi)]
        for _ in range(10):  # answered = the hook saw the tool finish (PostToolUse), not a guess from the screen
            time.sleep(1)
            if (hooked(t) or {}).get("state") != "menu":
                out({"chose": picks, "answered": True, "state": state(t)[0], **picked_note(t, asked)})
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
        out({"chose": a.n, "option": opts[a.n - 1].strip(" ❯"), "state": st, "screen": s[-25:] if st == "menu" else [], **picked_note(t, asked)})
    if st != "menu" or not any(re.match(rf"^\s*(❯\s*)?{a.n}\.\s", l) for l in s):
        out({"error": f"no option {a.n} on screen (state {st})", "screen": s[-25:]}, 2)
    tm("send-keys", "-t", t, str(a.n))
    if text:
        time.sleep(1); paste(t, text, verify=False)  # typed into the question's own field, not the input box
    time.sleep(1)
    st, s = state(t)
    out({"chose": a.n, "state": st, "screen": s[-25:] if st == "menu" else [], **picked_note(t, asked)})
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
