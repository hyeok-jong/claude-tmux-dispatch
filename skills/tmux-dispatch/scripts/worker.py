"""Drive a Claude Code session that is already open in tmux: see it, send to it, answer its questions, stop it.

Runs on the machine where that tmux is (Python 3.8+, no install). Over SSH the script goes on stdin:
  ssh host "python3 - <cmd> <tmux-target> [options]" < worker.py      (docker: ... docker exec -i box python3 - ...)

  status <t> [--from NAME]        {"state": idle|busy|menu|unknown, "screen": [...], "task", "step", "reply", "bg", "shells", "stalled", "usage", "job", "codex", "codex_log", "codex_usage"}
                                  menu = a permission or choice question is up, bg = background shells still running (shells: [{min, cpu}] each),
                                  stalled = why they look stuck (else ""), usage = account 5h/week limit % (see usage()),
                                  job = the last reply's "Still running: pid=…" line with alive, else a process left running
                                  from this conversation (found by CLAUDE_CODE_SESSION_ID, "auto": true), else {}
                                  codex = Codex runs this conversation started (codex-plugin-cc job records): [{id, kind, title, since}],
                                  only those still running; codex_log = ended ones, the last 5 and any of
                                  the last 30 min (+ ended, did: one line, state: completed|failed|cancelled|lost); codex_usage = Codex account limits (~/.codex/sessions)
                                  task/step/reply: last request, last tool call and last reply text, read from the transcript
                                  --from: the dispatch whose watch is looking (watch passes it): noted beside the pane's state
                                  as the one this worker belongs to, for ask and choose below
  codex <t> --id JOB              the result text of one Codex run in codex or codex_log -> {"id","text"}
  screen <t> [--lines N]          the last N screen lines as text
  ask <t> --from "<machine · project>" [--b64 MSG | stdin]
                                  paste the message and return -> {"id","sent":true}; its end and any question reach master
                                  through watch. --no-wait is accepted and does nothing.
                                  + "owner" and "warning" when another dispatch's watch looks at this pane (it is that
                                  dispatch's worker): told, never refused. The same on "a question is waiting", and on
                                  choose when it is given --from.
  ask <t> --from "<machine · project>" --check
                                  read only, before sending into a pane that may be another dispatch's: nothing is sent
                                  and no mark is left (status --from leaves one) -> {"check":true,"state"} + "owner" and
                                  "warning" as above when another dispatch's watch looks at this pane.
                                  {"sent":false,"blocked":"<the hook's words>"} (exit 1) = a hook on the worker's side refused the
                                  request (for example another window was open in that project first); nothing was asked and its
                                  text is taken back out of the input box. status and the watch event carry the same "blocked".
                                  "failed": "<the error's words>" in status and in the watch end event = an API error (a usage
                                  limit: the words say when it resets) cut that turn; it is not finished. Gone with the next request.
                                  Refused, nothing sent (exit 2): text already in the worker's input box ("input": it would go
                                  in together with this request; a left-over dispatch request is emptied first; --over-input
                                  sends anyway, for a hint of Claude's own read as typed), or the pane's state is "unknown"
                                  (a question on screen cannot be told from the prompt) — look at "screen", then --no-hook
                                  sends by the screen alone (a machine without the state hook).
  wait <t> [--id ID] [--timeout S]  for a person at the keyboard: wait for the reply to message ID (without --id, the next turn)
  choose <t> N [--b64 TEXT]       answer the question on screen with option N (TEXT: typed after it, for "type something else")
                                  + "note" when the ledger (dispatch/log.md here) has no user decision since the question nor an open delegation for it: write the ledger line and the notice
                                  a list without numbers (the folder-trust question): N counts its lines from the top
  choose <t> --each 1,2           a form of several questions (tabs): one number per question, then Submit; answered = hook saw it
                                  a multi-select question takes several (1+3) or none (0): --each 1+3,2 · --each 0,2 · --each 1+3
  (state)                         state_hook.py, put on every machine by install.sh: the worker's own Claude writes
                                  busy/menu(+questions)/idle, turn/done/ask numbers and by/id to ~/.claude/dispatch-state/<pane>.json
                                  (<pane>-<8 hex>.json on a tmux server other than the usual one: state_file());
                                  every command reads that, not the screen. A pane without it is "unknown".
  esc <t>                         interrupt what it is doing
  stop <t>                        leave Claude with /exit (refuses while busy or on a question; empties its input box first).
                                  {"stopped": true} only once the window is closed; still open (a question such as
                                  "Background work is running") -> {"stopped": false, "state", "screen"}, exit 1
  watch <project folder> [--timeout S]  every worker in dispatch/board.json, local or SSH: return as soon as one ends a
                                  turn, puts up a question or its Still running job stops -> {"name","event": end|menu|job,"by": dispatch|user|self,
                                  "id","task", summary | questions+screen, "job"}; event "codex" = Codex runs it started ended (each told once)
                                  "from" = the dispatch that sent that turn's request, "other": true = not this one (its
                                  name: --from, else "<machine> · <project folder>" as SKILL.md's FROM builds it)
                                  "late": true = a turn that ended before the worker's newest one, both since the last look: by/id are
                                  that turn's own, task and summary the newest turn's (its end is told next)
                                  ("codex_done": titles; its result: /codex:result in that worker). The numbers already told are kept per worker in
                                  dispatch/watch.json; a worker seen for the first time only sets that baseline. One per project
                                  (dispatch/watch.pid; a second one returns {"already": pid}). Removed from board.json = not watched,
                                  its numbers leave watch.json. event "lost" = a worker could not be read 3 looks in a row (window
                                  closed, SSH down): {"name","event":"lost","error"}, once until it is read again.

`ask` never presses Enter on a question: with a menu up it refuses and returns the screen, so nothing gets approved by accident.
"""
import argparse, base64, datetime, functools, glob, hashlib, json, os, re, shlex, subprocess, sys, tempfile, time, zlib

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
    others = {x.get("name") for x in b.get("workers", []) + b.get("groups", [])} - names - {None}
    opened = []
    # a name counts as a whole word: "setup" inside "setup-hooks" must not pass that worker's decision for this one's.
    # Only Latin letters, digits, _ and - bound it
    named = lambda who, body: any(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(n) + r"(?![A-Za-z0-9_-])", body) for n in who)
    for line in open(os.path.join(d, "log.md"), encoding="utf-8"):
        m = re.match(r"- (\d{4}-\d\d-\d\d \d\d:\d\d)(?: [^ ·]+)? · dispatch · (decided|note): (.*)", line)
        if not m:
            continue
        body = m[3].strip()
        if m[2] == "note" and body.startswith("delegation done:"):
            opened = [o for o in opened if o != body[len("delegation done:"):].strip()]
        elif m[2] == "note" and body.startswith("delegated:"):
            opened.append(body[len("delegated:"):].split(" — ")[0].strip())
        elif m[2] == "decided" and "(why:" not in body:
            try:
                when = datetime.datetime.strptime(m[1], "%Y-%m-%d %H:%M").timestamp()  # ledger time is local
            except ValueError:  # a wrong time (24:10) must not kill choose after its key was pressed
                continue
            # minute marks: a line written in the question's own minute counts. Not one that names another worker or group
            # and not this one: a decision on other work must not pass for this question's
            if when >= at - 60 and (named(names, body) or not named(others, body)):
                return {}
    return {} if any(o.split(" · ")[0].strip() in names for o in opened) else {"note": PICKED_NOTE}


def tm(*a):
    return subprocess.run(["tmux", *a], capture_output=True, text=True, check=True).stdout


USAGE_FILE = "dispatch-usage"  # in the pane's config folder


def usage(t, now=None):
    """Account limits as the board plugin's session.measure hook leaves them: dispatch-usage in the pane's config folder
    (the one its state hook noted, ~/.claude without the hook). Limits are per login, and a pane started with its own
    CLAUDE_CONFIG_DIR is another login. "<5h %> <reset> <week %> <reset> <written>", epoch seconds, "-" = none.
    -> {"five": %, "five_reset": epoch, "week": %, "week_reset": epoch, "at": epoch}; a limit past its reset is dropped (stale)."""
    try:
        v = open(os.path.join(noted(t).get("config") or os.path.expanduser("~/.claude"), USAGE_FILE)).read().strip()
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


def state_file(pane_id, sock, ext=".json"):
    """The pane's file in STATE_DIR, named as state_hook.py names it (its server_tag; board/assets/info.py too): <pane number>
    on the usual tmux server, <pane number>-<8 hex of the socket path> on any other (tmux -L/-S, TMUX_TMPDIR). Each server
    numbers its panes from %0, so two servers wrote over each other's file and both panes read "unknown" in turn
    sock: tmux's #{socket_path}, "" from a tmux too old to tell."""
    sock = os.path.realpath(sock) if sock else ""
    tag = "" if not sock or sock == os.path.realpath("/tmp/tmux-%d/default" % os.getuid()) else "-%08x" % zlib.crc32(sock.encode())
    return os.path.join(STATE_DIR, pane_id.lstrip("%") + tag + ext)


def noted(t):
    """What the pane's state hook wrote, as it is ({} without the hook, or when the file is another pane's: pane ids start
    again from %0 with each tmux server and the files stay, so a new window read an old one until its hook wrote)."""
    try:
        i, pid, start, sock = (tm("display", "-p", "-t", t, "#{pane_id}\t#{pane_pid}\t#{start_time}\t#{socket_path}").strip("\n").split("\t") + [""] * 3)[:4]
        h = json.load(open(state_file(i, sock)))
    except (OSError, ValueError):
        return {}
    if h.get("pane_pid") and pid:
        return h if str(h["pane_pid"]) == pid else {}
    return {} if start.isdigit() and h.get("at", 0) < int(start) else h  # written before the hook noted pane_pid: older than this tmux server


def configs():
    """Every config folder on this machine: ~/.claude and the ones the state hooks noted (a Claude started with its own
    CLAUDE_CONFIG_DIR keeps its records and plugin data there)."""
    found = set()
    for f in glob.glob(os.path.join(STATE_DIR, "*.json")):
        try:
            found.add(json.load(open(f)).get("config"))
        except (OSError, ValueError, AttributeError):
            pass
    return sorted({os.path.expanduser("~/.claude"), *filter(None, found)})


def convo(t, sid=None):
    """The record of this pane's own conversation: the file its state hook named, the session id it wrote, else the
    folder's newest — in the pane's own config folder (noted()["config"]), not always ~/.claude.
    Two panes in one folder can show each other's reply and end without that.
    shortcut: a pane without the hook still takes the newest; one worker per folder there."""
    n = noted(t)
    proj = projdir(t, n)
    for f in [n.get("transcript") if n.get("sid") == sid else None, os.path.join(proj, sid + ".jsonl"),
              *glob.glob(os.path.join(os.path.dirname(proj), "*", sid + ".jsonl"))] if sid else []:
        if f and os.path.exists(f):
            return f
    files = glob.glob(proj + "/*.jsonl")
    return max(files, key=os.path.getmtime) if files else None


def interrupted_after(t, at, sid=None):
    """Esc (on a question or mid-work) runs no hook; the transcript gets '[Request interrupted by user' (tested on a real pane).
    Only Claude Code's own marker counts: a user entry whose text starts with it, with no assistant entry after it.
    The words anywhere else (a prompt or tool result quoting them, an earlier turn) must not end a working turn.
    True for that. The hook's own words (a string) when a UserPromptSubmit hook blocked the request instead: the state hook,
    run beside the blocking one, had already written busy and no Stop comes, so the pane stayed busy for good and neither
    esc nor stop got it out. Claude Code's own entry says so: system, promptSubmitEnding.ending.kind "blocked_by_hook"
    (seen on 2.1.352 when a second window opened in a project that already had one).
    {"failed": the error's words} when an API error (a usage limit) cut the turn: Claude Code's own last entry, assistant
    with isApiErrorMessage. The StopFailure hook says the same where it runs; without it the pane stayed busy for good
    ("You've hit your … limit · resets …")."""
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
        if e.get("type") == "assistant" and not e.get("isApiErrorMessage"):
            return False  # Claude went on after any marker: not stopped
        end = (e.get("promptSubmitEnding") or {}).get("ending") or {}
        why = (end.get("reason") or "blocked by a hook") if end.get("kind") == "blocked_by_hook" else True
        if e.get("type") == "assistant":
            c = (e.get("message") or {}).get("content")
            said = " ".join(x.get("text", "") for x in (c if isinstance(c, list) else []) if isinstance(x, dict) and x.get("type") == "text")
            why = {"failed": str(said or e.get("error") or "API error")[:300]}
        elif why is True:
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
        return when > at and why
    return False


def hooked(t):
    """The hook's state for this pane, or None when the hook is not on this machine / has not run in this pane yet."""
    h = noted(t)
    if not h:
        return None
    if h.get("state") in ("menu", "busy") and (why := interrupted_after(t, h.get("at", 0), h.get("sid"))):
        # Esc ended that turn: no Stop hook comes for it, nor a reply. A request a hook blocked never started one (why = its words)
        # An API error cut it (why = {"failed": its words}): not "interrupted", nobody pressed Esc
        h.update(state="idle", done=h.get("turn"), **(why if isinstance(why, dict) else {"interrupted": True, **({} if why is True else {"blocked": why})}))
    return h


def plain_options(s):
    """Lines of a list without numbers (folder trust, account switch): the cursor line just above the confirm hint and
    its neighbours indented 2 more than it (past the `❯ `). Read up from the hint, so a `❯` echoed in the conversation
    above the question is not taken for the cursor."""
    end = next((i for i in range(len(s) - 1, -1, -1) if "enter to confirm" in s[i].lower()), None)
    below = [l.strip() for l in s[end + 1:]] if end is not None else []
    rules = [i for i, l in enumerate(below) if l.startswith("───")]
    if len(rules) > 1 and any(l[:1] in "❯>" for l in below[rules[0]:rules[-1]]):
        # the input box (a prompt line between two rules) is drawn below it: a reply quoting such a screen, not the screen
        # (an idle worker read as menu). One rule alone may be the question's own frame: that stays a question
        return []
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


CODEX_STATE = "plugins/data/codex-openai-codex/state"  # under each config folder


def codex_files():
    """The plugin writes to its data folder, or to <temp>/codex-companion when its SessionStart hook never gave the
    conversation CLAUDE_PLUGIN_DATA (Claude opened before the plugin was installed)."""
    tmp = {tempfile.gettempdir(), "/tmp"}
    if sys.platform == "darwin":
        tmp.add(os.confstr(65537))  # _CS_DARWIN_USER_TEMP_DIR: over SSH TMPDIR may be unset
    roots = {os.path.realpath(r) for r in [os.path.join(c, CODEX_STATE) for c in configs()] + [os.path.join(d, "codex-companion") for d in tmp if d]}
    return [f for r in roots for f in glob.glob(r + "/*/state.json")]


CODEX_RECENT = 3600  # s: how far back codex_calls looks


@functools.lru_cache(None)
def codex_calls():
    """[(start, end, session id)] of the Bash calls that may have started a Codex run, from this machine's transcripts
    (subagents' count for their conversation). A call sent to the background lasts until its task notice."""
    calls = []
    for root, f in ((r, f) for r in (os.path.join(c, "projects") for c in configs()) for f in glob.glob(r + "/**/*.jsonl", recursive=True)):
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
    failed|cancelled|lost (its process went away without a final record). The result text is not here (read every 15 s): `codex <t> --id`."""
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
    -> [{"name": 5h|Week|30d|…, "pct", "reset", "at": when Codex wrote it, epoch, "acct", "plan"}]; a window past its reset is
    dropped (stale). acct: the first 8 hex of sha256 of the file's session_meta creator_account_id (an id, not a secret; the id
    itself is never passed on), so the board groups machines by account; plan: rate_limits plan_type. No login file
    is read: the email is only inside auth.json's token."""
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
        try:  # session_meta is the file's first line
            with open(path, "rb") as fh:
                aid = (json.loads(fh.readline()).get("payload") or {}).get("creator_account_id")
        except (ValueError, AttributeError):
            aid = None
        who = {**({"acct": hashlib.sha256(aid.encode()).hexdigest()[:8]} if aid else {}),
               **({"plan": rl["plan_type"]} if rl.get("plan_type") else {})}
        out_ = []
        for w in (rl.get("primary"), rl.get("secondary")):
            if not w or w.get("used_percent") is None or (w.get("resets_at") or now + 1) <= now:
                continue
            m = int(w.get("window_minutes") or 0)
            name = CODEX_WINDOWS.get(m) or (f"{m // 60}h" if m < 1440 else f"{m // 1440}d")
            out_.append({"name": name, "pct": round(w["used_percent"]), "reset": w.get("resets_at"), **({"at": at} if at else {}), **who})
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


def claude_cmd(args):
    """A command line whose program is Claude: the binary (claude, or a native install's …/claude/versions/2.1.x), or the
    script an interpreter runs (node …/claude-code/cli.js). The word anywhere else does not count (vim claude-notes.md,
    tail ~/.claude/x.log, python3 ~/.claude/skills/x.py: the request was pasted into that shell's pane).
    shortcut: a script whose own file name has "claude" in it still passes; ask the hook's state file if one ever bites."""
    w = args.split()
    if not w:
        return False
    script = next((x for x in w[1:] if not x.startswith("-")), "") if re.search(r"(node|bun|python[\d.]*)$", w[0], re.I) else ""
    # the binary's own name, not the word in another program's (claude-mem, claude-monitor)
    named = re.fullmatch(r"claude(-code)?(\.exe)?", os.path.basename(w[0]))
    return bool(named) or "/claude/versions/" in w[0] or "claude" in os.path.basename(script) or "/claude-code/" in script


def runs_claude(t):
    """True: Claude runs in this pane. None: no such pane. Else the name of what runs there."""
    # tmux names the pane after the binary; a native install can show a version number, so check the processes too.
    try:
        tm("capture-pane", "-p", "-t", t)  # display -p answers for another pane of a living session when this one is gone
        cmd, pid = tm("display", "-p", "-t", t, "#{pane_current_command} #{pane_pid}").split()
    except (ValueError, subprocess.CalledProcessError):  # a pane not on this machine died with a ValueError
        return None
    if cmd == "claude":
        return True
    ps = subprocess.run(["ps", "-ax", "-o", "pid=,ppid=,command="], capture_output=True, text=True).stdout
    for row in ps.splitlines():
        p = row.split(None, 2)
        if len(p) == 3 and pid in p[:2] and claude_cmd(p[2]):
            return True
    return cmd


def must_be_claude(t):
    what = runs_claude(t)
    if what is None:
        out({"error": f"no such pane: {t} (check with tmux list-panes -a)"}, 2)
    if what is not True:
        out({"error": f"pane {t} runs '{what}', not claude"}, 2)  # never paste into a shell: it would run as commands


def pending_text(t):
    """The text sitting in Claude's input box (between the last two ─── rules; of a tall one only the lines on screen, under
    a "─── ↑ N more" rule), "" when it is empty."""
    # read with its colours (-e): dim text in the box is Claude's own (the `Try "…"` placeholder, a suggested next prompt),
    # not unsent text. Read as unsent, ask pressed Enter on it up to 3 more times and said sent:false
    rows, dim = [], False  # (the line, the same line without its dim text)
    for line in tm("capture-pane", "-p", "-e", "-t", t).splitlines():
        full = kept = ""
        for part in re.split(r"(\x1b\[[0-9;]*m)", line):
            if part.startswith("\x1b["):
                codes = re.sub(r"[34]8;(5;\d+|2;\d+;\d+;\d+)", "", part[2:-1]).split(";")  # a colour's own numbers are no attribute
                if codes == [""] and part[2:-1]:
                    continue  # a colour alone changes nothing: read as the reset `ESC[m` it ended the dim text
                dim = "2" in codes or dim and not {"", "0", "22"} & set(codes)  # stays on from line to line until it is reset
            else:
                full, kept = full + part, kept + ("" if dim else part)
        rows.append((full, kept))
    # a rule can carry the session's name as a title ("─── [dispatch · … #1a2b3c4d] ( (Branch 3) ─"):
    # missed, the box ran up to the rule above the status line and its "cost $1.20" read as unsent text
    rules = [i for i, (l, _) in enumerate(rows) if l.strip().startswith("───")]
    box = "".join(k for _, k in rows[rules[-2] + 1:rules[-1]]).replace("❯", "").strip() if len(rules) >= 2 else ""
    # sent while busy, the message is queued and the box shows only this hint: that is sent, not pending
    return "" if box == "Press up to edit queued messages" else box


def pending_input(t):
    return bool(pending_text(t))


def clear_input(t):
    """Empty Claude's input box -> True when it reads empty. Ctrl-U takes one line per press (seen on 2.1.352 with a 47-line
    request; on an empty box it does nothing), so press until nothing is left. False at once when the
    presses take nothing: that is no text in the box (a hint of Claude's own, read as typed)."""
    left = pending_text(t)
    for _ in range(40):  # 25 lines a round
        if not left:
            return True
        tm("send-keys", "-t", t, *["C-u"] * 25)
        time.sleep(0.4)
        left, was = pending_text(t), left
        if left == was:
            return False
    return not left


def pane_file(t, ext):
    i, _, sock = tm("display", "-p", "-t", t, "#{pane_id}\t#{socket_path}").strip("\n").partition("\t")
    return state_file(i, sock, ext)


WATCHED = 1800  # s a watch's mark on a pane counts: its dispatch may be at work on an event with its watch off


def watchers(t, mark=None):
    """{dispatch name: when its watch last looked at this pane}, kept in <pane>.watch beside the state file; `mark`
    notes that name first (status --from, as watch calls it). Whose worker a pane is must be told on the worker's own
    machine: a dispatch that sends over SSH or into a container sees no other dispatch's board.json.
    shortcut: two watches noting in one moment can drop one name until its next look, and a pane number given again
    by a new tmux server keeps the old marks for WATCHED s; a lock and the pane's pid if either bites."""
    f, now = pane_file(t, ".watch"), time.time()
    try:
        got = {k: v for k, v in json.load(open(f)).items() if now - v < WATCHED}
    except (OSError, ValueError, AttributeError, TypeError):
        got = {}
    if mark:
        got[mark] = now
        try:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(f"{f}.{os.getpid()}.tmp", "w") as fh:
                json.dump(got, fh)  # ASCII only: a name has "·" in it, and a worker machine's locale may not be UTF-8
            os.replace(f"{f}.{os.getpid()}.tmp", f)
        except OSError:
            pass  # a status that cannot leave its mark is still a status
    return got


def not_ours(t, sender):
    """For ask and choose: {} or the name of the dispatch(es) whose worker this pane is, when that is not `sender`.
    Told, never refused: sending straight in stays open for when it is urgent."""
    now = time.time()
    who = sorted((k, int(now - v)) for k, v in watchers(t).items() if k != sender) if sender else []
    return {"owner": ", ".join(k for k, _ in who),
            "warning": "This pane belongs to another dispatch (" + ", ".join(f"{k}: its watch looked {s} s ago" for k, s in who) + "). "
                       "Its end and question notices go to that dispatch's watch. Sending through the dispatch that looks after it is the default; "
                       "if you sent straight in, tell the user"} if who else {}


def paste(t, text, verify=True, sent=None):
    """Paste and press Enter. A slow remote pane can swallow the Enter into the paste,
    so check the input box emptied and press again, up to 3 times. Returns False if the text is still there."""
    buf = f"dispatch-{os.getpid()}"  # one buffer per call: parallel asks sharing one buffer lost a paste
    subprocess.run(["tmux", "load-buffer", "-b", buf, "-"], input=text, text=True, check=True)
    tm("paste-buffer", "-d", "-b", buf, "-t", t)
    time.sleep(0.5)
    # ask only (verify): a question that came up since ask looked takes Enter as its answer, so look again right before each
    # shortcut: the moment between this look and the key stays open; the worker's hook writes "menu" only once the screen is up
    if verify and state(t)[0] == "menu":
        return False
    tm("send-keys", "-t", t, "Enter")
    if not verify:
        return True
    for _ in range(3):
        time.sleep(1.5)
        if sent and not os.path.exists(sent):  # the worker's hook took it: the request went in
            return True
        if not pending_input(t):  # the screen still tells a queued message (no hook until it is read) and why it failed
            return True
        if state(t)[0] == "menu":
            return False
        tm("send-keys", "-t", t, "Enter")
    time.sleep(1.5)
    return not pending_input(t)


def projdir(t, n=None):
    cwd = tm("display", "-p", "-t", t, "#{pane_current_path}").strip()
    config = (noted(t) if n is None else n).get("config") or os.path.expanduser("~/.claude")
    return os.path.join(config, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))


def doing(t):
    """What the worker is on, from the tail of its own transcript (convo(), no model call):
    task = first line of the last request typed in, step = what its last tool call does."""
    path = convo(t, (hooked(t) or {}).get("sid"))
    if not path:
        return {}
    size = os.path.getsize(path)
    for start in (max(0, size - 3_000_000), 0):  # the last typed request may be further back: then read it all
        fh = open(path, "rb")  # line by line: the whole of a long record was held in memory on each status
        fh.seek(start)
        task = step = reply = ""
        rid = None
        for ln in fh:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content")
            if e.get("type") == "user" and not e.get("isMeta") and not e.get("isCompactSummary"):  # the compaction summary is no request
                txt = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if x.get("type") == "text")
                # skip tool results, slash-command echoes and the dispatch header lines
                # a `!` command's output (its lines go on past the first tag, "RC=0</bash-stdout>…") and Esc's marker are no request either
                body = [l.strip() for l in txt.splitlines() if l.strip() and not l.strip().startswith(("[dispatch ·", "(Sent by a dispatch Claude", "<", "[Request interrupted by user"))]
                if body and not txt.lstrip().startswith(("<bash-", "<local-command")):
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
        fh.close()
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
        if mid and read and (h := hooked(t) or {}).get("id") == mid and h.get("failed"):
            # an API error (a usage limit) cut that turn: no turn_duration comes, so waiting on went to the timeout
            out({"id": mid, "failed": h["failed"], "state": "idle", "note": "an API error cut this turn: it is not finished; tell the user, ask again once it is lifted"}, 1)
        if st == "menu":
            out({"id": mid, "state": "menu", "questions": (hooked(t) or {}).get("questions"), "screen": s[-25:]}, 3)
        time.sleep(2)
    out({"id": mid, "timeout": True, "state": state(t)[0], "screen": screen(t, 15)}, 1)


def news(seen, d):
    """What in this status the master has not been told -> (event or None, what to keep in watch.json). Numbers from the
    worker's hook, not reply text: "end" once per finished turn (done; several since the last look: one a call, oldest first), "menu" once per question (ask),
    "job" once when a Still running job the master was told of stops running and nothing else runs, only while the worker is idle. seen None = first sight: only the baseline.
    A turn is told as soon as it ends, even with Claude's own shells still running (they go along as bg/shells): a stuck
    shell once kept a finished reply from the master for 20 min. If they later wake the worker, that turn is told too."""
    reply = d.get("reply") or ""
    # shortcut: a machine whose hook has no numbers yet (older install) is compared by reply/screen text; drop once all updated
    done = d.get("done", "r:%d:%s" % (len(reply), reply[-200:]))
    # "failed" the same, from the hook (StopFailure) or the transcript: both name one end, told once
    # the hook drops "failed" at its next event (a SessionStart of the same conversation too), the turn's own entry in "ends" keeps it
    cut = next((x for x in d.get("ends") or [] if x.get("n") == done), {}).get("failed")
    if d.get("interrupted") or d.get("failed") or cut:  # read from the transcript, not the hook: if wrong, the turn's real Stop (same number) must still count
        done = f"{done}:esc"
    ask = d.get("ask", "q:" + json.dumps(d.get("questions") or (d.get("screen") or [])[-8:], ensure_ascii=False))
    j = d.get("job") or {}
    run = j.get("where") if j.get("what") and j.get("alive") is not False else None
    cx = {c["id"]: c.get("title", "") for c in d.get("codex") or [] if c.get("id")}
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
    if not isinstance(seen, dict):  # first sight (or a watch.json from before the numbers)
        return None, {"turn": done, "ask": ask, "since": d.get("since"), "job": run, "job_told": run, "codex": cx, "codex_since": since,
                      "codex_told": [c["id"] for c in d.get("codex_log") or []]}
    if d.get("since") != seen.get("since") or isinstance(done, int) and isinstance(seen.get("turn"), int) and seen["turn"] > done:
        # the pane's numbers started again from 0 (another conversation: a new window under the same name, /clear): the old
        # ones are dropped, or its first end, with the number already seen, was never told
        seen = {**seen, "turn": 0, "ask": 0, "since": d.get("since")}
    ended = codex_ended(seen, d)
    # a run missing from both lists for a moment (its record is being rewritten) stays, so its end still gets told
    keep = {**seen, "codex": {**(seen.get("codex") or {}), **cx}, "codex_since": seen.get("codex_since") or since,
            "codex_told": [*(seen.get("codex_told") or []), *(c["id"] for c in ended)][-500:]}
    for c in d.get("codex_log") or []:
        keep["codex"].pop(c["id"], None)
    # the job an event last carried (every event has the status's "job"); a watch.json from before this key: as told
    told = seen.get("job_told", seen.get("job"))
    if ended:  # its result waits in that worker
        return "codex", {**keep, "job_told": run or told}
    if d.get("state") == "menu" and ask != seen.get("ask"):
        keep["ask"] = ask
        return "menu", {**keep, "job_told": run or told}
    idle, same_turn = d.get("state") == "idle", done == seen.get("turn")
    if seen.get("job") and seen["job"] != run and idle and same_turn:  # the job the master was told of has stopped
        # told only when nothing is left running: auto jobs swap first pids while the rest still run, and a busy
        # worker's ends ride on its turn's end (one worker woke the master ~6 times in 10 min)
        # a job no event ever carried (it came and went between turns: what a background agent's tests leave outside the
        # pane) waits for the worker's own shells: they wake it and that turn's end is told
        if run or seen["job"] == told or not d.get("bg") or d.get("stalled"):
            keep["job"] = run
            if run and seen["job"] == told:
                keep["job_told"] = run  # the told job goes on under another first pid
            if not run:
                return "job", keep
    if idle and not same_turn:
        # turns that ended between two looks are each told, the oldest first, with their own by/id from the hook's list
        # ("late" in watch()): only the newest was told, and a dispatch request's end was lost when the worker woke by
        # itself right after it
        last, n = seen.get("turn"), d.get("done")
        if isinstance(last, str) and last.endswith(":esc") and last[:-4].isdigit():
            last = int(last[:-4])  # a cut turn was told last: the ends after it are counted from its number
        old = [x["n"] for x in d.get("ends") or [] if isinstance(x.get("n"), int) and isinstance(last, int) and isinstance(n, int) and last < x["n"] < n]
        keep.update(turn=min(old) if old else done, job=run, job_told=run)
        return "end", keep
    if run and not seen.get("job") and idle:
        keep["job"] = run  # a job seen without a new turn: its end still gets told
    return None, keep


def codex_ended(seen, d):
    """The ended Codex runs of this status to tell master: each once, also one that started and ended between two looks.
    Not those that ended before the watch first saw this worker, unless it saw them running."""
    ran, told, since = seen.get("codex") or {}, seen.get("codex_told") or [], seen.get("codex_since")
    return [c for c in d.get("codex_log") or [] if c["id"] not in told and (c["id"] in ran or since and (c.get("ended") or "") >= since)]


def probe(w, me, name=None):
    """status of one board.json worker, here or over SSH (this file goes on stdin); None when it cannot be read.
    name: the dispatch this watch is for, left on the pane as the one it belongs to (watchers())."""
    by = ["--from", name] if name else []
    if w.get("host", "local") == "local":
        cmd, inp = [sys.executable, me, "status", w["pane"], *by], None
    else:
        # board.json's words go to a remote shell and to ssh's own options: quoted, and after "--"
        inner = (f"docker exec -i {shlex.quote(w['docker'])} " if w.get("docker") else "") + "python3 - status " + " ".join(map(shlex.quote, [w["pane"], *by]))
        cmd, inp = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", w["host"], inner], open(me).read()
    try:
        r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=90)
        return json.JSONDecoder().raw_decode(r.stdout)[0]
    except Exception:
        return None


def peek(panes):
    """{pane: [state, turn, done, ask]} from the state hooks, for all panes at once: one tmux call and one small file
    each, no ps and no transcript. Watch and the panel look here on every mark of the clock (15 s over SSH and docker, 10 s on this machine unless the pane's button chose another) and take the full status of a pane only when
    this changed (a question showed up to 20 s late; one full status of 7 panes costs 1.3 CPU s)."""
    try:
        rows = [l.partition("\t") for l in tm("list-panes", "-a", "-F", "#{socket_path}\t#{session_name}:#{window_index}.#{pane_index} #{pane_id} #{pane_pid}").splitlines()]
    except (OSError, subprocess.CalledProcessError):
        rows = []  # no tmux server: every pane reads as null below, not a traceback
    sock, ids = (rows[0][0] if rows else ""), dict(r[2].split(" ", 1) for r in rows if " " in r[2])
    got = {}
    for t in panes:
        try:
            # board.json may name the pane another way ("%12", "session", "session:0"): ask tmux for that one
            row = ids.get(t)
            if not row:
                tm("capture-pane", "-p", "-t", t)  # raises for a pane that is gone: display -p would answer for another one
                row = tm("display", "-p", "-t", t, "#{pane_id} #{pane_pid}").strip()
            pid, _, first = row.partition(" ")
            h = json.load(open(state_file(pid, sock)))
            # a file another pane wrote (pane ids start again with each tmux server) is not this pane's state, as in noted()
            got[t] = [h.get(k) for k in ("state", "turn", "done", "ask")] if str(h.get("pane_pid") or first) == first else None
        except (OSError, ValueError, subprocess.CalledProcessError):
            got[t] = None
    return got


def watching(pidf):
    """The pid in dispatch/watch.pid if a watch holds its lock now, else None. The lock says it, not the pid: a stale pid
    given again to another project's watch passed for this one's, which then went unwatched, and
    one started as `watch .` names no folder in its command line to compare.
    watch_check.py reads it the same way."""
    import fcntl
    try:
        fh = open(pidf)  # not "a": must not make the file where no watch ever ran
        pid = int(fh.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    with fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)  # shared: two lookers do not make each other think a watch holds it
            return None  # nobody holds the exclusive lock: no watch is running
        except OSError:
            return None if pid == os.getpid() else pid


LOCAL_EVERY = 10  # s between the looks at this machine's workers when neither board.json nor the environment says


def local_every(board, default=LOCAL_EVERY):
    """Seconds between the looks at this machine's workers: board.json "localEvery" (the pane's button writes it: 5, 10,
    20 or 60), else DISPATCH_WATCH_FAST (tests), else `default`. Read every round, so a new choice counts from the next look."""
    for v in (board.get("localEvery") if isinstance(board, dict) else None, os.environ.get("DISPATCH_WATCH_FAST")):
        try:
            if float(v) >= 1 and not isinstance(v, bool):
                return float(v)
        except (TypeError, ValueError):
            pass
    return default


def looks_due(now, last, fast, every):
    """Which looks fall on a clock mark passed since `last` (None: the first round, all of them).
    fast: the hooks' state of this machine's panes, a full status only of those that changed (every `fast` s).
    near: a full status of this machine's workers — with the far ones when they are looked at more often than that,
          else only as often as chosen (a choice of 20 or 60 s is the whole look at them, nothing in between).
    far:  a full status of SSH and docker workers (every `every` s).
    Each on its own marks of the machine clock, so the pane and watch change together whatever the two steps are."""
    crossed = lambda step: last is None or int(now // step) != int(last // step)
    return {"fast": crossed(fast), "near": crossed(max(fast, every)), "far": crossed(every)}


def dispatch_name(folder):
    """This dispatch as its asks sign themselves (--from), built as SKILL.md's FROM is: "<machine> · <project folder>"."""
    try:
        machine = subprocess.run(["hostname", "-s"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        machine = ""
    return f"{machine.replace(chr(39), '')} · {os.path.basename(os.path.abspath(folder))}"


def watch(folder, timeout, every=int(os.environ.get("DISPATCH_WATCH_EVERY", 15)), name=None):  # env: fast rounds in tests
    """The one way the master hears from workers: return when any registered worker ends a turn, puts up a
    question or its Still running job stops, whoever asked it (dispatch, the user in its window, the worker itself). One per project:
    dispatch/watch.pid, a second watch ends at once."""
    name = name or dispatch_name(folder)
    if not os.path.exists(os.path.join(folder, "dispatch", "board.json")) and os.path.exists(os.path.join(folder, "docs", "dispatch", "board.json")):
        folder = os.path.join(folder, "docs")  # the ledger may live under docs/ (SKILL.md "Ledger folder")
    cfg, sp = os.path.join(folder, "dispatch", "board.json"), os.path.join(folder, "dispatch", "watch.json")
    if not os.path.exists(cfg):  # a wrong folder would otherwise sleep silently for the whole timeout
        out({"error": f"no board.json at {cfg}: give watch the project folder (the parent of dispatch/)"}, 1)
    pidf = os.path.join(folder, "dispatch", "watch.pid")
    other = watching(pidf)
    if other:  # two watches told the same reply twice
        out({"already": other, "note": "a watch is already running for this project"})
    import fcntl
    lock = open(pidf, "a")  # held until this watch ends: two started at the same moment both passed the check above
    for left in range(9, -1, -1):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            # a looker's shared lock (watching(), watch_check.py) is held for a moment only: ending here on it left no watch running
            other = watching(pidf)
            if other or not left:
                out({"already": other or 0, "note": "a watch is already running for this project"})
            time.sleep(0.2)
    with open(pidf, "w") as f:
        f.write(str(os.getpid()))
    try:
        seen = json.load(open(sp))
    except Exception:
        seen = {}

    def save():
        with open(sp + ".tmp", "w") as f:
            json.dump(seen, f, ensure_ascii=False)
        os.replace(sp + ".tmp", sp)
    fails = {}  # worker name -> looks in a row that could not read it
    me, end = os.path.abspath(__file__), time.time() + timeout
    # The looks fall on the machine clock's marks (:00 :15 :30 :45 for SSH and docker workers, :00 :10 :20 … or what the
    # pane's button chose for this machine's), not counted from when watch started, so watch and the panel change
    # together. The first look is at once and full.
    sig, last = {}, None
    while time.time() < end:
        try:
            board = json.load(open(cfg))  # read again each round: a worker taken off is not watched, a new localEvery counts
            # a row without its name or pane is skipped: it killed the watch with a traceback
            workers = [w for w in board.get("workers") or [] if isinstance(w, dict) and w.get("name") and w.get("pane")]
        except (OSError, ValueError, AttributeError, TypeError):  # caught mid-write: try next round instead of dying silently
            time.sleep(every)
            continue
        fast = local_every(board, min(LOCAL_EVERY, every))  # a test's 1 s rounds look at this machine's panes as often
        gone = set(seen) - {w["name"] for w in workers}
        if gone:  # taken off the board: its numbers go too, or the same name on a new window starts from them
            seen = {k: v for k, v in seen.items() if k not in gone}
            save()
        due, last = looks_due(time.time(), last, fast, every), time.time()
        try:
            now = peek([w["pane"] for w in workers if w.get("host", "local") == "local"]) if due["fast"] or due["near"] else sig
        except Exception:
            now = {}
        for w in workers:
            here = w.get("host", "local") == "local"
            if not (due["near"] if here else due["far"]) and not (here and due["fast"] and now.get(w["pane"]) != sig.get(w["pane"])):
                continue
            d = probe(w, me, name)
            before = seen.get(w["name"])
            was_lost = before == "lost" or isinstance(before, dict) and before.get("lost")
            if not d or "state" not in d:
                # its window closed or SSH is down: told once, on the 3rd look in a row, not waited out in silence to the timeout
                fails[w["name"]] = fails.get(w["name"], 0) + 1
                if fails[w["name"]] == 3 and not was_lost:
                    seen[w["name"]] = {**before, "lost": True} if isinstance(before, dict) else "lost"
                    save()
                    out({"name": w["name"], "event": "lost", "error": (d or {}).get("error") or "no answer from its window"})
                continue
            fails.pop(w["name"], None)
            if before == "lost":
                before = None  # never read before it was lost: first sight
            ev, keep = news(before, d)
            keep.pop("lost", None)
            # a request another dispatch put into this worker: told the moment it goes in, once per id, never for this
            # dispatch's own. Its end and any question come as before, with "other"
            foreign = d.get("id") if d.get("by") == "dispatch" and d.get("from") and d["from"] != name else None
            if foreign and keep.get("other") != foreign:
                keep["other"] = foreign
                if not ev and d["state"] == "busy":
                    ev = "start"
            if keep != seen.get(w["name"]):
                seen[w["name"]] = keep
                save()
            if ev == "start":
                out({"name": w["name"], "event": "start", "state": d["state"], "by": "dispatch", "id": foreign, "from": d["from"], "other": True,
                     "task": d.get("task", ""), "note": "another dispatch put this request into this worker just now: tell the user at once; "
                                                        "a question this request raises is not this dispatch's to answer"})
            if ev:
                more = {"questions": d.get("questions"), "screen": d.get("screen", [])[-12:]} if ev == "menu" else brief(d.get("reply", ""))
                if ev == "codex":
                    more["codex_done"] = [c.get("title", "") for c in codex_ended(before, d)]
                # an end told late (news): a turn that ended before the worker's newest one, with its own by/id
                old = next((x for x in d.get("ends") or [] if ev == "end" and x.get("n") == keep.get("turn") != d.get("done")), None)
                who = old or d
                end = old or next((x for x in d.get("ends") or [] if ev == "end" and x.get("n") == d.get("done")), {})
                out({"name": w["name"], "event": ev, "state": d["state"], "by": who.get("by") or "user", "id": who.get("id"),
                     # whose request it was, when the worker's hook noted it: one sent by another dispatch into this one's worker
                     **({"from": who["from"], **({"other": True} if who["from"] != name else {})} if who.get("from") else {}),
                     "task": d.get("task", ""), **more, **({"job": d["job"]} if d.get("job") else {}),
                     **({"bg": d["bg"], "shells": d.get("shells")} if d.get("bg") else {}),
                     # that turn's own, also when told late, and when the hook has dropped it from the top (the same conversation started again)
                     **({"failed": who.get("failed") or end["failed"]} if ev == "end" and (who.get("failed") or end.get("failed")) else {}),
                     **({"late": True, "note": "this turn ended before the worker's newest one (its end is told next): task and summary are the newest turn's"
                         + (f"; this turn's own reply: worker.py wait {w['pane']} --id {old['id']}" if old.get("id") else "")} if old else
                        {"note": "an API error (a usage limit: \"failed\" says when it resets) cut this turn: it is not finished; tell the user, ask again once it is lifted"} if d.get("failed") or ev == "end" and end.get("failed") else
                        {"blocked": d["blocked"], "note": "a hook blocked the request: it never went in, the summary is the reply before"} if d.get("blocked") else
                        {"interrupted": True, "note": "stopped with Esc: the summary is the reply before"} if d.get("interrupted") else
                        {"again": True, "note": "the same request ended once more (a Stop hook made it go on after its first end): this summary is the newer one"} if end.get("again") else {})})
        sig = now
        time.sleep(min(step - time.time() % step for step in (fast, every)) + 0.02)  # to just past the next mark of either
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
ap.add_argument("--no-hook", action="store_true", help="ask a pane whose state is unknown (no state hook on that machine): by the screen alone")
ap.add_argument("--over-input", action="store_true", help="ask although the input box reads as holding text: only when that text is Claude's own hint, read as typed")
ap.add_argument("--no-wait", action="store_true", help="no-op: ask never waits now (kept so an older call still runs)")
ap.add_argument("--check", action="store_true", help="ask: send nothing, only say whose worker this pane is (owner, warning)")
ap.add_argument("--full", action="store_true")
ap.add_argument("--each", help="choose on a form of several questions: one option number per question, e.g. 1,2")
a = ap.parse_args()
if a.id is not None and not a.id.strip():  # an empty --id would silently mean "wait for the next turn" and miss a reply already written
    out({"error": "--id is empty; pass the id that ask returned"}, 2)
FULL = a.full
t = a.target
if a.cmd == "watch":
    watch(t, a.timeout, name=a.sender)
if a.cmd == "peek":  # target: pane names joined by commas
    out(peek(t.split(",")))
must_be_claude(t)
text = base64.b64decode(a.b64).decode() if a.b64 else None

if a.cmd == "status":
    st, s = state(t)
    h, sh = hooked(t) or {}, bg(t)
    n = len(sh)
    if a.sender:
        watchers(t, a.sender)  # a watch is looking: this pane is its dispatch's worker
    out({"state": st, "screen": s[-25:], "questions": h.get("questions") if st == "menu" else None, **(dd := doing(t)),
         **{k: h.get(k) for k in ("turn", "done", "ask", "since", "by", "id", "from", "interrupted", "blocked", "failed", "ends") if k in h}, "step": h.get("step") or dd.get("step"),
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
    # what sits in the input box goes away with the window. One Ctrl-U took only its last line: "/exit" went in as the end
    # of the rest (a request a hook had blocked, put back there) and Claude stayed
    clear_input(t)
    paste(t, "/exit", verify=False)  # a window opened as `claude` closes with it
    # "stopped" was said without a look: with a shell of its own still running Claude Code asks first ("Background work is
    # running": exit and stop tasks / move to background / stay) and the window stayed open
    for _ in range(int(os.environ.get("DISPATCH_STOP_WAIT") or 10) * 2):  # s to wait for the window to close (env: short in tests)
        time.sleep(0.5)
        if runs_claude(t) is not True:
            out({"stopped": True})
    st, s = state(t)
    out({"stopped": False, "state": st, "screen": s[-15:],
         "note": "the window is still open after /exit. A question on screen (\"Background work is running\": its own shells are "
                 "running, and exiting stops them) is the user's to answer: show it, then choose. No question: it may still "
                 "be closing, look again with status"}, 1)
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
                out({"chose": picks, "answered": True, "state": state(t)[0], **picked_note(t, asked), **not_ours(t, a.sender)})
        out({"chose": picks, "answered": False, "state": "menu", "screen": screen(t, 25)}, 1)
    opts = plain_options(s)
    if st == "menu" and opts and not any(MENU.match(l) for l in s):
        if a.n is None or not 1 <= a.n <= len(opts):
            out({"error": f"no option {a.n} on screen", "screen": s[-25:]}, 2)
        cur = next(i for i, l in enumerate(opts) if "❯" in l)  # the cursor can open on any line ("Go Back" did)
        for _ in range(abs(a.n - 1 - cur)):
            tm("send-keys", "-t", t, "Down" if a.n - 1 > cur else "Up"); time.sleep(0.3)
        tm("send-keys", "-t", t, "Enter"); time.sleep(2)
        if runs_claude(t) is None:
            out({"chose": a.n, "option": opts[a.n - 1].strip(" ❯"), "state": "gone"})
        st, s = state(t)
        out({"chose": a.n, "option": opts[a.n - 1].strip(" ❯"), "state": st, "screen": s[-25:] if st == "menu" else [], **picked_note(t, asked), **not_ours(t, a.sender)})
    if st != "menu" or not any(re.match(rf"^\s*(❯\s*)?{a.n}\.\s", l) for l in s):
        out({"error": f"no option {a.n} on screen (state {st})", "screen": s[-25:]}, 2)
    tm("send-keys", "-t", t, str(a.n))
    if text:
        time.sleep(1); paste(t, text, verify=False)  # typed into the question's own field, not the input box
    time.sleep(1)
    if runs_claude(t) is None:  # the choice closed the window ("Exit and stop tasks"): this died with a traceback
        out({"chose": a.n, "state": "gone"})
    st, s = state(t)
    out({"chose": a.n, "state": st, "screen": s[-25:] if st == "menu" else [], **picked_note(t, asked), **not_ours(t, a.sender)})
if a.cmd == "wait":
    wait(t, a.id, a.timeout, 0)

# ask
st, s = state(t)
if a.check:  # before sending into a pane that may be another dispatch's: read only, no mark (status --from leaves one)
    if not a.sender:
        out({"error": 'ask --check needs --from "<machine · project>": who is asking'}, 2)
    out({"check": True, "state": st, **not_ours(t, a.sender)})
if st == "menu":
    out({"error": "a question is waiting on screen; answer it with choose first", "state": st, "screen": s[-25:], **not_ours(t, a.sender)}, 3)
if not a.sender:  # without a name the header would read "[dispatch · None · …]"
    out({"error": 'ask needs --from "<machine · project>": who is asking'}, 2)
if st == "unknown" and not a.no_hook:
    # no state from the pane's hook (setup not installed there, or its file is not this pane's): a question on screen could
    # not be told from the prompt, and the paste and its Enter closed it with this text
    out({"error": "this pane's state is unknown (no state hook there), so a question on screen cannot be told from the prompt. "
                  "Look at the screen: at its prompt, ask again with --no-hook; on a question, answer it first", "state": st, "screen": s[-25:]}, 2)
left = "" if a.over_input else pending_text(t)
if left and not (left.startswith("[dispatch ·") and clear_input(t)):
    # it would go in together with this request, as one prompt: a request that had not gone in was sent twice, the user's
    # half-typed line sent for them. Only a dispatch request left there is taken out.
    # --over-input: dim text is read as Claude's own hint only where capture-pane tells it so (seen on 2.1.352)
    out({"error": "the worker's input box already holds text (the user's own typing, or something left there): it would go in together "
                  "with this request. Nothing was sent. If that text is Claude's own hint (a placeholder, a suggestion) and nobody "
                  "typed it, ask again with --over-input", "input": left[:300], "state": st, "screen": screen(t, 15)}, 2)
mid = os.urandom(4).hex()
stamp = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M UTC%z")
body = (text if text is not None else sys.stdin.read()).strip()
# the worker's UserPromptSubmit hook takes this file when the prompt with this id goes in: that turn is by=dispatch
sf = pane_file(t, ".sent")
os.makedirs(STATE_DIR, exist_ok=True)
with open(sf, "w") as f:
    json.dump({"id": mid, "at": time.time(), "from": a.sender}, f)  # from: kept with by/id, for the watch of the pane's own dispatch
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
    if state(t)[0] == "menu":  # paste() pressed no (more) Enter: it would have answered the question
        out({"id": mid, "sent": False, "error": "a question came up on screen while sending; answer it with choose, then ask again", "state": "menu", "screen": screen(t, 25), **not_ours(t, a.sender)}, 3)
    # the box was empty before this ask, so what is in it is this request: taken out, or the next ask sends it again with its own
    gone = clear_input(t)
    out({"id": mid, "sent": False, "error": "the message did not go in after 4 Enters" + ("; it was taken back out of the input box" if gone else " and is still in the input box"), "screen": screen(t, 15)}, 1)
why = (hooked(t) or {}).get("blocked")
if why:  # a hook of the worker's refused it (for example a second window in the project): said here, and by watch if its entry comes later
    gone = clear_input(t)  # Claude Code puts a refused prompt back in the box
    out({"id": mid, "sent": False, "error": "a hook blocked the request: nothing was asked" + ("" if gone else "; its text is still in the input box"), "blocked": why, "screen": screen(t, 15)}, 1)
# send only: the end (and any question on the way) reaches master through watch, whoever asked
out({"id": mid, "sent": True, **not_ours(t, a.sender)})
