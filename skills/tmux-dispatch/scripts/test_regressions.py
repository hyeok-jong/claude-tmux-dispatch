"""Every dispatch fault seen so far, replayed on this machine: fake_claude.py on a tmux server
of its own (test_tmux.py; each case closes its windows), a temporary HOME and dispatch folder, the real worker.py / state_hook.py / watch_check.py. Touches no real
worker. Run: python3 -B test_regressions.py [name ...]   -> one line per case, a table at the end; exit 1 if any failed."""
import glob, json, os, shutil, subprocess, sys, tempfile, time, uuid
from concurrent.futures import ThreadPoolExecutor
import test_tmux

HERE = os.path.dirname(os.path.abspath(__file__))
W, HOOK, FAKE, CHECK = (os.path.join(HERE, f) for f in ("worker.py", "state_hook.py", "fake_claude.py", "watch_check.py"))
TMP = tempfile.mkdtemp(prefix="dregr-")
HOME = os.path.join(TMP, "home")
DISP = os.path.join(TMP, "dispatch-home")
os.makedirs(os.path.join(DISP, "dispatch"))
TAG = "dregr" + uuid.uuid4().hex[:12]  # in the command line of everything a case leaves running
os.environ.pop("CLAUDE_CONFIG_DIR", None)  # run from a second account's Claude: the fake panes must not write into its real folder
test_tmux.private_server(TAG)
ENV = dict(os.environ, HOME=HOME, TMPDIR=TMP, DISPATCH_WATCH_EVERY="1")
# this dispatch as its asks sign themselves: SKILL.md's own FROM line, run in the dispatch folder. A watch started with no
# --from must name itself the same (worker.py dispatch_name), or every ask of its own dispatch reads as another's
FROM = subprocess.run(["sh", "-c", next(l for l in open(os.path.join(HERE, "..", "SKILL.md"), encoding="utf-8") if l.startswith('FROM="')) + 'printf %s "$FROM"'],
                      capture_output=True, text=True, cwd=DISP).stdout
panes = {}


def tm(*a):
    return subprocess.run(["tmux", *a], capture_output=True, text=True).stdout.strip()


def open_pane(name, folder=None, **env):
    d = os.path.join(TMP, "proj-" + (folder or name))
    os.makedirs(d, exist_ok=True)
    s = f"{TAG}-{name}"
    extra = [x for k, v in {"HOME": HOME, "FAKE_HOOK": HOOK, "FAKE_TAG": TAG, **env}.items() for x in ("-e", f"{k}={v}")]
    subprocess.run(["tmux", "new-session", "-d", "-s", s, "-x", "200", "-y", "50", "-c", d, *extra, sys.executable, FAKE], check=True)
    panes[name] = s + ":0.0"
    time.sleep(1.5)
    board()
    return panes[name]


def board():
    with open(os.path.join(DISP, "dispatch", "board.json"), "w") as f:
        json.dump({"workers": [{"name": n, "host": "local", "pane": p} for n, p in panes.items()]}, f)


def note_file(p, ext=".json"):
    """The pane's state file: on the tests' own tmux server its name carries that server's tag (worker.py state_file())."""
    i, d = tm("display", "-p", "-t", p, "#{pane_id}").lstrip("%"), os.path.join(HOME, ".claude", "dispatch-state")
    return next(iter(sorted(glob.glob(os.path.join(d, f"{i}-*{ext}")))), os.path.join(d, i + ext))


def w(*a, inp=None, timeout=60, cwd=None, env=None):
    r = subprocess.run([sys.executable, "-B", W, *a], capture_output=True, text=True, env=env or ENV, input=inp, timeout=timeout, cwd=cwd)
    try:
        return r.returncode, json.JSONDecoder().raw_decode(r.stdout)[0]
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def ask(p, msg, *more, sender=None):
    return w("ask", p, "--from", sender or FROM, "--b64", __import__("base64").b64encode(msg.encode()).decode(), *more)


def watch_once(secs):
    return w("watch", DISP, "--timeout", str(secs), timeout=secs + 60)[1]


def events(secs, quiet=4):
    """Every watch event in the next secs (watch restarted after each, as the dispatch does), until quiet s with none."""
    got, end = [], time.time() + secs
    while time.time() < end:
        d = watch_once(max(1, min(quiet, int(end - time.time()))))
        if d.get("timeout"):
            if got:
                break
            continue
        got.append(d)
    return got


def settle():
    """Take every pending event so the case starts clean."""
    events(6, quiet=3)


def status(p):
    return w("status", p)[1]


def until(p, pred, secs=20):
    end = time.time() + secs
    while time.time() < end:
        d = status(p)
        if pred(d):
            return d
        time.sleep(0.5)
    return status(p)


RESULTS = []


def case(name, when, how):
    def deco(fn):
        RESULTS.append([name, when, how, fn, None, ""])
        return fn
    return deco


# ---- the seven planned tests ----

@case('① dispatch ask → one end (by=dispatch, id)', 'plan 1', 'ask SLEEP 2 → count watch events')
def t1():
    p = open_pane("t1"); settle()
    t0 = time.time(); code, r = ask(p, "SLEEP 2")
    assert code == 0 and r.get("sent") is True and time.time() - t0 < 15, r  # sends and returns, no waiting
    ev = events(25)
    assert [(e["event"], e["by"], e["id"]) for e in ev] == [("end", "dispatch", r["id"])], ev


@case('② choice question → one question, then one end after choose', 'plan 2 · end missed after choose', 'ask ASK 1 → choose 1')
def t2():
    p = open_pane("t2"); settle()
    ask(p, "ASK 1")
    ev = events(20)
    assert [e["event"] for e in ev] == ["menu"] and ev[0]["questions"], ev
    code, r = w("choose", p, "1")
    assert code == 0 and r.get("answered"), r
    ev = events(20)
    assert [e["event"] for e in ev] == ["end"], ev


@case('③ a person types into the pane → one end, by=user', 'plan 3 · work typed into a pane was never told', 'send-keys SLEEP 1')
def t3():
    p = open_pane("t3"); settle()
    tm("send-keys", "-t", p, "-l", "SLEEP 1"); time.sleep(0.3); tm("send-keys", "-t", p, "Enter")
    ev = events(20)
    assert [(e["event"], e["by"]) for e in ev] == [("end", "user")], ev


@case('④ watch off → the Stop hook blocks; started again, the missed end comes once', 'plan 4 · watch stopped for 9 hours', 'watch_check.py, 3 inputs + an end while off')
def t4():
    p = open_pane("t4"); settle()
    run = lambda **e: subprocess.run([sys.executable, CHECK], input=json.dumps({"cwd": DISP, **e}), capture_output=True, text=True, env=ENV).stdout
    pidf = os.path.join(DISP, "dispatch", "watch.pid")
    if os.path.exists(pidf):
        os.remove(pidf)
    assert '"block"' in run(), "no watch: blocked"
    assert run(stop_hook_active=True) == "", "already blocked once: let it stop"
    assert run(cwd=TMP) == "", "not a dispatch folder: silent"
    quiet = subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "30"], env=ENV, stdout=subprocess.PIPE, text=True)
    time.sleep(1.5)
    blocked = run()
    quiet.terminate(); quiet.wait()
    assert blocked == "", "watch running: no block"
    ask(p, "SLEEP 1"); time.sleep(6)  # ends while no watch runs
    bgw = subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "30"], env=ENV, stdout=subprocess.PIPE, text=True)
    out = json.JSONDecoder().raw_decode(bgw.communicate(timeout=40)[0])[0]
    assert out.get("event") == "end", out  # the missed end, told once on start
    assert events(8) == []


@case('⑤ wakes itself on a background end → one end, by=self', 'plan 5 · end of an outside job missed', 'ask BG 4 / WAKESTOP 4')
def t5():
    p = open_pane("t5"); settle()
    ask(p, "BG 4")  # no shell of its own while it waits: the first reply is its own end (a real Claude's bg shell merges them, see doc)
    ev = events(25, quiet=8)
    assert [(e["event"], e["by"]) for e in ev] == [("end", "dispatch"), ("end", "self")], ev
    ask(p, "WAKESTOP 4")  # if Claude Code ever wakes with no prompt hook: a Stop alone is a self turn
    ev = events(25, quiet=8)
    assert [(e["event"], e["by"]) for e in ev] == [("end", "dispatch"), ("end", "self")], ev


@case('⑥ two watches → the second ends at once, one notice', 'plan 6', 'two watches at once')
def t6():
    p = open_pane("t6"); settle()
    a = subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "40"], env=ENV, stdout=subprocess.PIPE, text=True)
    time.sleep(1.5)
    t0 = time.time(); b = watch_once(30)
    assert b.get("already") == a.pid and time.time() - t0 < 10, b
    ask(p, "SLEEP 1")
    out = json.JSONDecoder().raw_decode(a.communicate(timeout=50)[0])[0]
    assert out.get("event") == "end" and events(6) == [], out


@case('two watches started at the same moment both ran', "", "two watches started together on an empty board, ten times: one is always 'already'")
def r_watch_race():
    board()
    for i in range(10):
        ps = [subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "1"], env=ENV, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        outs = [x.communicate(timeout=30)[0] for x in ps]
        assert sum("already" in o for o in outs) == 1, (i, outs)


@case('⑦ stopped with Esc → one end, no question left', 'plan 7 · stayed busy after Esc', 'ask SLEEP 30 → esc / ASK 1 → esc')
def t7():
    p = open_pane("t7"); settle()
    ask(p, "SLEEP 30"); until(p, lambda d: d["state"] == "busy")
    w("esc", p)
    ev = events(15)
    assert [e["event"] for e in ev] == ["end"] and ev[0].get("interrupted") and status(p)["state"] == "idle", ev
    ask(p, "ASK 1")
    assert [e["event"] for e in events(15)] == ["menu"]
    w("esc", p)
    ev = events(15)
    assert [e["event"] for e in ev] == ["end"] and status(p)["state"] == "idle", ev


# ---- every fault seen so far ----

@case('ask pressed Yes with Enter while a question was up', '', 'ask on a PERM screen → refused, turn unchanged')
def r_menu_ask():
    p = open_pane("menuask"); settle()
    ask(p, "PERM"); until(p, lambda d: d["state"] == "menu")
    before = status(p)["turn"]
    code, r = ask(p, "SLEEP 1")
    assert code == 3 and "question" in r.get("error", ""), r
    assert status(p)["turn"] == before and status(p)["state"] == "menu"
    w("choose", p, "1"); settle()


# a pane that puts up an approval screen on the first Enter, with the pasted text still in its box; a later Enter approves
PERM_PANE = r'''
import json, os, subprocess, sys, time, tty
fd = sys.stdin.fileno(); tty.setcbreak(fd)
def hook(ev, **kw):
    subprocess.run([sys.executable, os.environ["FAKE_HOOK"]], input=json.dumps({"hook_event_name": ev, "session_id": "s", **kw}), text=True)
hook("SessionStart")
buf, n, last = "", 0, time.time()
while True:
    c = os.read(fd, 4096).decode(errors="replace")
    if c.strip("\r\n") == "" and time.time() - last > 0.3:  # a lone Enter, not a line end inside the paste
        n += 1
        if n == 1:
            hook("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash")
            print("Do you want to proceed?\n❯ 1. Yes\n  2. No", flush=True)
        else:
            print("APPROVED", flush=True)
        continue
    buf, last = buf + c, time.time()
    print("\n" + "─" * 40 + "\n❯ " + buf.replace("\r", " ")[:60] + "\n" + "─" * 40, flush=True)
'''


@case('the Enter pressed again after a paste hit an approval screen that came up in between', "", 'ask on a pane that shows an approval screen after the first Enter -> refused (3), no more Enters')
def r_enter_on_menu():
    prog = os.path.join(TMP, "perm_claude.py")
    with open(prog, "w") as f:
        f.write(PERM_PANE)
    p = f"{TAG}-permpane:0.0"
    subprocess.run(["tmux", "new-session", "-d", "-s", p[:-4], "-x", "200", "-y", "50", "-e", f"HOME={HOME}", "-e", f"FAKE_HOOK={HOOK}", sys.executable, prog], check=True)
    time.sleep(1.5)
    code, r = ask(p, "do it")
    scr = tm("capture-pane", "-p", "-t", p)
    assert "Do you want to proceed?" in scr and "APPROVED" not in scr, scr.strip()[-80:]
    assert code == 3 and r.get("sent") is False and "question" in r.get("error", ""), (code, r)


@case('same tmux buffer name: parallel sends failed', '', 'ask into two panes at once')
def r_parallel():
    a, b = open_pane("para"), open_pane("parb"); settle()
    with ThreadPoolExecutor(2) as ex:
        rs = list(ex.map(lambda p: ask(p, "SLEEP 1"), [a, b]))
    assert all(c == 0 and r.get("sent") for c, r in rs), rs
    ev = events(25)
    assert sorted(e["name"] for e in ev) == ["para", "parb"], ev


@case('a slow pane swallows the Enter', 'slow remote pane', 'FAKE_SWALLOW: first Enter ignored')
def r_swallow():
    p = open_pane("swallow", FAKE_SWALLOW="1"); settle()
    code, r = ask(p, "SLEEP 1")
    assert code == 0 and r.get("sent"), r
    assert [e["event"] for e in events(20)] == ["end"]


@case('wait with an empty --id sat on a finished reply', '', "wait --id ''")
def r_empty_id():
    p = open_pane("emptyid")
    code, r = w("wait", p, "--id", "")
    assert code == 2 and "empty" in r.get("error", ""), r


@case("message sent while busy: queued but sent:false, wait --id gave the earlier turn's reply", 'docker worker',
      'second ask during SLEEP 6 → sent, wait --id, two ends')
def r_queued():
    p = open_pane("queued"); settle()
    _, r1 = ask(p, "SLEEP 6"); until(p, lambda d: d["state"] == "busy")
    code, r2 = ask(p, "SLEEP 1")
    assert code == 0 and r2.get("sent"), r2
    _, got = w("wait", p, "--id", r2["id"], "--timeout", "30", timeout=60)
    assert "SLEEP done" in got.get("summary", "") and got.get("id") == r2["id"], got
    ev = events(25)
    assert [(e["event"], e["id"]) for e in ev][-1] == ("end", r2["id"]) and len(ev) in (1, 2), ev  # 1 if both ended before watch looked


@case('stop: error when the pane closes after /exit', '', 'stop')
def r_stop():
    p = open_pane("stop"); settle()
    code, r = w("stop", p)
    assert code == 0 and r.get("stopped"), r
    panes.pop("stop"); board()


@case('watch given dispatch/ slept silently', '', 'watch <…/dispatch>')
def r_bad_folder():
    t0 = time.time()
    code, r = w("watch", os.path.join(DISP, "dispatch"), "--timeout", "60")
    assert code != 0 and "board.json" in r.get("error", "") and time.time() - t0 < 10, r


@case('watch waited silently to its timeout when a worker window closed', "", 'close a window left on the board -> lost once, never again; a window of the same name coming back is told as usual')
def r_lost():
    p = open_pane("lost"); settle()
    tm("kill-session", "-t", "=" + p.split(":")[0])
    d = watch_once(15)
    assert (d.get("name"), d.get("event")) == ("lost", "lost") and d.get("error"), d
    assert watch_once(6).get("timeout"), "told twice"
    p = open_pane("lost"); settle()
    ask(p, "SLEEP 1")
    ev = events(20)
    assert [(e["name"], e["event"]) for e in ev] == [("lost", "end")], ev


@case('the numbers seen of a worker taken off the board stayed in watch.json', "", 'a name not on the board in watch.json -> gone after one round of watch')
def r_watch_forget():
    board()
    sp = os.path.join(DISP, "dispatch", "watch.json")
    with open(sp, "w") as f:
        json.dump({"removed worker": {"turn": 7, "ask": 2}}, f)
    assert watch_once(1).get("timeout")
    assert json.load(open(sp)) == {}, open(sp).read()


@case('a tabbed form of questions read as idle', '', 'ASK 2 → menu · 2 questions → choose --each')
def r_tabs():
    p = open_pane("tabs"); settle()
    ask(p, "ASK 2")
    ev = events(20)
    assert [e["event"] for e in ev] == ["menu"] and len(ev[0]["questions"]) == 2, ev
    code, r = w("choose", p, "1")
    assert code == 2, r  # one number for two questions: refused
    code, r = w("choose", p, "--each", "1,2")
    assert code == 0 and r.get("answered"), r
    assert [e["event"] for e in events(20)] == ["end"]


@case("a background subagent's tools overwrote the question's state with busy → choose refused", 'subagent tools during a question', 'ASKSUB: one menu event (with questions) → choose')
def r_sub_tools():
    p = open_pane("sub"); settle()
    ask(p, "ASKSUB 1")
    ev = events(20)
    assert [e["event"] for e in ev] == ["menu"] and ev[0]["questions"], ev  # once, with its questions
    assert status(p)["state"] == "menu"
    code, r = w("choose", p, "1")
    assert code == 0 and r.get("answered"), r
    assert [e["event"] for e in events(20)] == ["end"]


@case('a multi-select question could not be answered (none picked, two or more)', 'multi-select question', 'ASKM 2: --each 1+2,2 / 0,1')
def r_multi():
    p = open_pane("multi"); settle()
    for each, got in (("1+2,2", "1+2,2"), ("0,1", "0,1")):
        ask(p, "ASKM 2")
        assert [e["event"] for e in events(20)] == ["menu"]
        code, r = w("choose", p, "--each", "1,1+2")
        assert code == 2, r  # two numbers for a pick-one question: refused
        code, r = w("choose", p, "--each", each)
        assert code == 0 and r.get("answered"), r
        ev = events(20)
        assert [e["event"] for e in ev] == ["end"] and got in json.dumps(ev[0], ensure_ascii=False), ev


@case('a claude -p inside the pane overwrote the state', '', 'INNER: still busy after the inner Stop')
def r_inner():
    p = open_pane("inner"); settle()
    ask(p, "INNER 12")  # 12 s of work after the inner Stop: on a busy machine the look below came after a 3 s turn had ended
    d = until(p, lambda d: d["state"] == "busy")
    time.sleep(1)
    assert status(p)["state"] == "busy", "inner Stop must not end the outer turn"
    assert [e["event"] for e in events(30)] == ["end"]


@case("a dispatch request's reply told twice (ask/wait and watch)", '22 of 45 notices', 'ask returns no reply + one watch')
def r_double():
    p = open_pane("double"); settle()
    _, r = ask(p, "SLEEP 1")
    assert "summary" not in r, r
    assert len(events(20)) == 1


@case("a hook's helper taken for a job: same reply told twice", '', 'HOOKHELPER: a hooks/ helper left at Stop')
def r_hook_helper():
    p = open_pane("hookhelper"); settle()
    ask(p, "HOOKHELPER")
    ev = events(20, quiet=10)
    assert [e["event"] for e in ev] == ["end"] and not ev[0].get("job"), ev


@case('the compaction summary read as a user request', '', 'COMPACT: by=dispatch and task kept after the summary line')
def r_compact():
    p = open_pane("compact"); settle()
    ask(p, "COMPACT")
    ev = events(20)
    assert [(e["event"], e["by"]) for e in ev] == [("end", "dispatch")] and ev[0]["task"] == "COMPACT", ev


@case('end missed after --no-wait', 'four workers at once', 'an old --no-wait call → watch still tells')
def r_nowait():
    p = open_pane("nowait"); settle()
    code, r = w("ask", p, "--from", "t", "--no-wait", inp="SLEEP 1")
    assert code == 0 and r.get("sent"), r
    assert [e["event"] for e in events(20)] == ["end"]


@case('end of an outside job (caught by session id)', '', 'JOB 6: one end + one job end')
def r_job():
    p = open_pane("job"); settle()
    ask(p, "JOB 6")
    ev = events(40, quiet=15)  # the job end can come >10 s after the turn end when the machine is busy
    assert [e["event"] for e in ev] == ["end", "job"], ev


@case('training end in a separate tmux window missed (Still running line)', '7-hour training run', 'TMUXJOB 6: end + job end')
def r_tmuxjob():
    p = open_pane("tmuxjob"); settle()
    ask(p, "TMUXJOB 6")
    ev = events(40, quiet=15)  # the job end can come >10 s after the turn end when the machine is busy
    assert [e["event"] for e in ev] == ["end", "job"], ev


@case('a finished reply not told while shells were left', 'a find with no CPU for 20 min', 'SHELL 8: reply → end at once with bg·shells, nothing more when the shell ends')
def r_shell():
    p = open_pane("shell"); settle()
    t0 = time.time(); ask(p, "SHELL 8")
    ev = events(30, quiet=12)
    assert [e["event"] for e in ev] == ["end"] and ev[0]["bg"] == 1 and ev[0]["shells"][0]["cpu"] < 5, ev
    assert time.time() - t0 < 40  # told while the shell still ran, not after it


@case('background shell with no CPU (wait loop) = stuck?', 'a pgrep loop for 6 hours', 'stalled() table')
def r_stalled():
    ns = {}
    src = open(W).read()
    exec(src[src.index("def stalled("):src.index("def stall(")], ns)
    rows = [(10, 1, 0.0, 0, "claude"), (11, 10, 0.0, 4000, "bash -c source shell-snapshots/x; while"), (12, 11, 0.1, 4000, "sleep 5")]
    assert ns["stalled"](rows, 10).startswith("1 background shell(s) 66m")
    assert ns["stalled"]([*rows[:2], (12, 11, 5.0, 4000, "train")], 10) == ""


@case('a request another hook blocked left the pane busy for good (esc and stop could not free it)', "", "ask BLOCKED -> sent:false with the hook's words, the pane idle, one end")
def r_blocked():
    p = open_pane("blocked"); settle()
    code, r = ask(p, "BLOCKED")
    assert code == 1 and r.get("sent") is False and "another Claude Code window" in r.get("blocked", ""), (code, r)
    d = status(p)
    assert d["state"] == "idle" and "another Claude Code window" in d.get("blocked", ""), d
    ev = events(15)
    assert [(e["event"], e["by"], e["id"]) for e in ev] == [("end", "dispatch", r["id"])] and "another Claude Code window" in ev[0].get("blocked", ""), ev
    assert events(6, quiet=3) == [] and w("stop", p)[0] == 0   # told once; stop is no longer refused


def cut_by_limit(p, how):
    """ask `how` (LIMIT or LIMITHOOK) -> the turn reads idle with the error's words, its end is told once with them, and
    the next request runs and ends as any other, the words gone."""
    n = status(p).get("turn", 0)
    r = ask(p, how)[1]
    assert r.get("sent"), r
    d = until(p, lambda d: d["state"] == "idle" and d.get("turn") == n + 1)
    assert d["state"] == "idle" and "resets Jan 9 at 8am" in d.get("failed", "") and not d.get("interrupted"), {k: d.get(k) for k in ("state", "turn", "done", "failed", "interrupted")}
    ev = events(15)
    assert [(e["event"], e["by"], e["id"], e["state"]) for e in ev] == [("end", "dispatch", r["id"], "idle")] and "resets Jan 9 at 8am" in ev[0].get("failed", ""), ev
    assert "not finished" in ev[0].get("note", "") and events(6, quiet=3) == [], ev   # told once
    b = ask(p, "SLEEP 0")[1]  # the limit lifted: asked again
    assert b.get("sent"), b
    ev = events(15)
    assert [(e["event"], e["by"], e["id"], "failed" in e, bool(e.get("late"))) for e in ev] == [("end", "dispatch", b["id"], False, False)], ev
    d = status(p)
    assert d["state"] == "idle" and "failed" not in d and d.get("done") == n + 2, d


@case('a turn cut by a usage limit left the pane busy for good with no notice (no Stop hook comes)', "", 'ask LIMIT (only the error entry in the record, no hook) -> idle and failed (when it resets), one end, the next request as usual, stop works')
def r_limit():
    p = open_pane("limit"); settle()
    cut_by_limit(p, "LIMIT")
    assert ask(p, "LIMIT")[1].get("sent") and "failed" in until(p, lambda d: "failed" in d) and w("stop", p)[0] == 0   # stop is not refused


@case('the state hook did not take the StopFailure hook of a turn cut by a limit or API error', "", 'ask LIMITHOOK -> state file idle and failed, one end (even when the record was seen first), when the next turn also ended between two looks: late end with failed; hook alone: numbers, by, id, ends')
def r_stopfailure():
    hook = bare_hook("a7")
    hook("SessionStart", source="startup")
    hook("UserPromptSubmit", sent="abcd1234", prompt="[dispatch · t · #abcd1234]\nlong work")
    s = hook("StopFailure", error="rate_limit", last_assistant_message="You've hit your usage limit · resets Jan 9 at 8am")
    assert (s["state"], s["turn"], s["done"], s["open"], s["by"], s["id"]) == ("idle", 1, 1, False, "dispatch", "abcd1234") and "resets" in s["failed"], s
    assert s["ends"] == [{"n": 1, "by": "dispatch", "id": "abcd1234", "failed": s["failed"]}], s
    s = hook("UserPromptSubmit", prompt="go on")  # asked again: an ordinary turn, the words gone, nothing merged
    assert (s["state"], s["turn"], s["done"]) == ("busy", 2, 1) and "failed" not in s and "merged" not in s, s
    s = hook("Stop")
    assert [x.get("failed", "") != "" for x in s["ends"]] == [True, False] and "failed" not in s, s
    assert hook("StopFailure", error="server_error")["failed"] == "server_error"   # no words given: the error type
    p = open_pane("stopfail"); settle()
    cut_by_limit(p, "LIMITHOOK")
    f = json.load(open(note_file(p)))
    assert f["event"] == "Stop" and "failed" not in f, f   # the next request's own end
    n = f["done"]
    a = ask(p, "LIMITHOOK")[1]
    f = until(p, lambda d: d.get("done") == n + 1) and json.load(open(note_file(p)))
    assert (f["event"], f["state"], f["done"]) == ("StopFailure", "idle", n + 1) and "resets" in f["failed"], f
    b = ask(p, "SLEEP 0")[1]  # both ended between two looks of a watch: the cut turn is told late, with its own words
    until(p, lambda d: d.get("done") == n + 2)
    ev = events(20)
    assert [(e["event"], e["id"], bool(e.get("late")), "resets" in e.get("failed", "")) for e in ev] == [("end", a["id"], True, True), ("end", b["id"], False, False)], ev


@case('a dim suggestion in the input box was read as unsent text', "", 'pane without the state hook and a dim suggestion (FAKE_SUGGEST) -> ask returns sent:true')
def r_dim_hint():
    noop = os.path.join(TMP, "noop.py")
    open(noop, "w").close()
    p = open_pane("dim", FAKE_HOOK=noop, FAKE_SUGGEST="1")  # no state hook: only the screen says whether the text went in
    assert 'Try "fix lint errors"' in tm("capture-pane", "-p", "-t", p)
    code, r = ask(p, "SLEEP 0", "--no-hook")
    assert code == 0 and r.get("sent") is True, (code, r)


@case('guessing a pane without the hook from its screen', '', 'pane with no state file → unknown')
def r_nohook():
    p = open_pane("nohook"); settle()
    f = note_file(p)
    os.rename(f, os.path.join(TMP, "moved.json"))
    try:
        assert status(p)["state"] == "unknown"
        # a question could be up there and nobody would know: the paste and its Enter closed it with the request's text.
        # Refused with the screen; --no-hook is for a machine that has no state hook
        code, r = ask(p, "SLEEP 0")
        assert code == 2 and r.get("state") == "unknown" and "sent" not in r and r.get("screen"), (code, r)
        code, r = ask(p, "SLEEP 0", "--no-hook")
        assert code == 0 and r.get("sent") is True, (code, r)
    finally:
        os.rename(os.path.join(TMP, "moved.json"), f)


@case('a Codex run not on the card and its end not told', 'Codex coding runs', 'fake plugin record + detached task-worker → codex line, not a job, codex once at the end')
def r_codex():
    p = open_pane("codex"); ask(p, "SLEEP 0"); settle()
    sid = status(p)["sid"]
    worker_ = [sys.executable, "-c", "import time; time.sleep(60)", "/x/openai-codex/scripts/codex-companion.mjs", "task-worker", "fake-" + TAG]
    subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *worker_], env=dict(ENV, CLAUDE_CODE_SESSION_ID=sid))
    time.sleep(1)
    # only this test's fake: a bare "task-worker" pattern once killed a real Codex run
    pid = int(subprocess.run(["pgrep", "-f", "task-worker fake-" + TAG], capture_output=True, text=True).stdout.split()[0])
    st = os.path.join(HOME, ".claude/plugins/data/codex-openai-codex/state/proj-codex-0123456789abcdef")
    os.makedirs(st, exist_ok=True)
    job = {"id": "task-1", "kind": "task", "title": "fix login", "status": "running", "startedAt": "2026-01-05T05:00:00Z",
           "pid": pid, "sessionId": sid, "write": True}
    json.dump({"version": 1, "jobs": [job, {**job, "id": "task-0", "status": "completed"}, {**job, "id": "o", "sessionId": "other"}]}, open(st + "/state.json", "w"))
    try:
        d = status(p)
        assert [(c["id"], c["kind"]) for c in d["codex"]] == [("task-1", "coding")] and not d["job"], d  # shown as Codex, not a job
        assert events(6, quiet=3) == []                      # a run starting is no news
    finally:
        os.kill(pid, 15)
    time.sleep(1)
    ev = events(15)
    assert [(e["event"], e.get("codex_done")) for e in ev] == [("codex", ["fix login"])], ev  # no summary in this record: title   # its end: once
    assert status(p)["codex"] == []                          # record still says running, pid gone: not shown


@case('Codex runs of a Claude opened before the plugin was installed not shown', '',
      'records in the temp folder + empty sessionId → only on that worker\'s card, by the process environment; write false = review; one codex event at the end')
def r_codex_tmp():
    p, q = open_pane("codextmp"), open_pane("codexother")
    for x in (p, q):
        ask(x, "SLEEP 0")
    settle()
    sid = status(p)["sid"]
    fake = [sys.executable, "-c", "import time; time.sleep(90)", "/x/codex-companion.mjs", "task-worker", "faketmp-" + TAG]
    subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *fake], env=dict(ENV, CLAUDE_CODE_SESSION_ID=sid))
    time.sleep(1)
    pid = int(subprocess.run(["pgrep", "-f", "task-worker faketmp-" + TAG], capture_output=True, text=True).stdout.split()[0])
    st = os.path.join(TMP, "codex-companion/codex_review-0123456789abcdef")  # worker.py runs with TMPDIR=TMP here
    os.makedirs(st)
    now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    job = {"id": "task-t", "kind": "task", "title": "Codex Task", "summary": "read-only review", "status": "running", "startedAt": now(), "pid": pid, "write": False}
    lost = {**job, "id": "task-lost", "status": "completed", "completedAt": now(), "pid": None}  # ended before anyone looked: nobody's card
    alien = {**job, "id": "task-alien", "pid": os.getpid()}                         # alive, but not a Codex process of this worker
    put = lambda j: json.dump({"jobs": [j, lost, alien]}, open(st + "/state.json", "w"))
    put(job)
    try:
        assert [(c["id"], c["kind"]) for c in status(p)["codex"]] == [("task-t", "review")], status(p)["codex"]
        assert status(q)["codex"] == []
        assert events(6, quiet=3) == []
    finally:
        os.kill(pid, 15)
    put({**job, "status": "completed", "completedAt": now(), "pid": None})
    ev = events(15)
    assert [(e["name"], e["event"], e.get("codex_done")) for e in ev] == [("codextmp", "codex", ["read-only review"])], ev
    d = status(p)
    assert d["codex"] == [] and [(c["id"], c["state"], c["title"]) for c in d["codex_log"]] == [("task-t", "completed", "read-only review")], d["codex_log"]
    assert status(q)["codex"] == [] and status(q)["codex_log"] == []
    shutil.rmtree(os.path.join(TMP, "codex-companion"))


@case('short Codex runs missed (on no card, end not told)', 'batches of 20-30 s runs',
      'only ended records: session id lost in state.json / nowhere → the card of the conversation that was starting Codex then, one end; two such conversations: nobody')
def r_codex_quick():
    p, q = open_pane("codexquick"), open_pane("codexquick2")
    for x in (p, q):
        ask(x, "SLEEP 0")
    settle()
    sid, other = status(p)["sid"], status(q)["sid"]
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % (t % 1 * 1000)
    b36 = lambda n: (b36(n // 36) if n >= 36 else "") + "0123456789abcdefghijklmnopqrstuvwxyz"[n % 36]
    t0 = time.time()

    def call(s, i, start, end, text="23", cmd="for f in *.md; do node $C/codex-companion.mjs task --background --prompt-file $f; done > jobs.tsv"):
        f = next(os.path.join(r, s + ".jsonl") for r, _, fs in os.walk(os.path.join(HOME, ".claude/projects")) if s + ".jsonl" in fs)
        with open(f, "a") as fh:
            fh.write(json.dumps({"type": "assistant", "timestamp": iso(start), "message": {"id": "m" + i, "content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}}) + "\n")
            fh.write(json.dumps({"type": "user", "timestamp": iso(end), "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": text}]}}) + "\n")
    call(sid, "toolu_p", t0, t0 + 2)
    call(other, "toolu_q1", t0, t0 + 2, cmd="node $C/codex-companion.mjs status task-abc")  # only looks at Codex: starts none
    call(sid, "toolu_p2", t0 + 3, t0 + 5)
    call(other, "toolu_q2", t0 + 3, t0 + 3.1, text="Command running in background with ID: b1.")  # goes on in the background
    st = os.path.join(TMP, "codex-companion/codex_src-0123456789abcdef")
    os.makedirs(st + "/jobs")
    jobs = []
    for name, at, s in (("quick", t0 + 1, None), ("both", t0 + 4, None), ("raced", t0 + 1, sid)):
        j = {"id": f"task-{b36(int(at * 1000))}-{name}", "status": "completed", "createdAt": iso(at), "completedAt": iso(at + 20), "pid": None, "summary": "result line"}
        jobs.append(j)
        json.dump({**j, "workspaceRoot": "/x", "startedAt": iso(at), "write": False, "summary": name, "rendered": "ok", **({"sessionId": s} if s else {})}, open(f"{st}/jobs/{j['id']}.json", "w"))
    json.dump({"jobs": jobs[:2] + [{**jobs[2], "createdAt": iso(t0 + 21)}]}, open(st + "/state.json", "w"))
    time.sleep(10)
    try:
        d = status(p)
        assert sorted(c["title"] for c in d["codex_log"]) == ["quick", "raced"] and all(c["since"] == iso(t0 + 1) for c in d["codex_log"]), d["codex_log"]
        assert status(q)["codex_log"] == []
        ev = events(15)
        assert [(e["name"], e["event"], sorted(e.get("codex_done") or [])) for e in ev] == [("codexquick", "codex", ["quick", "raced"])], ev
    finally:
        shutil.rmtree(os.path.join(TMP, "codex-companion"))


@case("Codex's helper left after a run counted as a Still running job", 'card stayed Running', 'codex-code-mode-host under an npm path + a child of it → no job')
def r_codex_helper():
    p = open_pane("codexhelp"); ask(p, "SLEEP 0"); settle()
    nap = "import subprocess, sys, time; len(sys.argv) > 4 and subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', sys.argv[4]]); time.sleep(60)"
    host = [sys.executable, "-c", nap, "/n/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x/bin/codex-code-mode-host", "--listen", "grpc+stdio://", "help-" + TAG]
    subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *host], env=dict(ENV, CLAUDE_CODE_SESSION_ID=status(p)["sid"]))
    time.sleep(1.5)
    assert len(subprocess.run(["pgrep", "-f", "help-" + TAG], capture_output=True, text=True).stdout.split()) == 2
    assert status(p)["job"] == {}, status(p)["job"]


@case('ended Codex runs · Codex limits', 'Codex box on the board', 'fake records (ended now and 20 min ago) + fake rollout rate_limits')
def r_codex_done_usage():
    p = open_pane("codexdone"); ask(p, "SLEEP 0"); settle()
    sid = status(p)["sid"]
    iso = lambda dt: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - dt))
    st = os.path.join(HOME, ".claude/plugins/data/codex-openai-codex/state/proj-done-0123456789abcdef")
    os.makedirs(st, exist_ok=True)
    base = {"kind": "review", "status": "completed", "sessionId": sid, "startedAt": iso(400)}
    json.dump({"jobs": [{**base, "id": "r-new", "summary": "new", "completedAt": iso(0)},
                        {**base, "id": "r-old", "summary": "old", "completedAt": iso(1200)}]}, open(st + "/state.json", "w"))
    rd = os.path.join(HOME, ".codex/sessions/2026/12/21")
    os.makedirs(rd, exist_ok=True)
    rl = lambda pct, m, reset: {"used_percent": pct, "window_minutes": m, "resets_at": reset}
    with open(rd + "/rollout-x.jsonl", "w") as f:
        f.write(json.dumps({"type": "session_meta", "payload": {"creator_account_id": "acct-x"}}) + "\n")
        f.write(json.dumps({"payload": {"rate_limits": {"primary": rl(1.0, 300, time.time() - 5), "secondary": rl(9.0, 10080, time.time() + 9)}}}) + "\n")
        f.write(json.dumps({"timestamp": "2026-12-21T07:32:43.510Z", "payload": {"rate_limits": {"primary": rl(72.4, 300, time.time() + 99), "secondary": rl(5.0, 43200, time.time() - 1), "plan_type": "plus"}}}) + "\n")
    try:
        d = status(p)
        assert d["codex"] == [] and [c["id"] for c in d["codex_log"]] == ["r-new", "r-old"], d   # the box goes at once, the record stays
        assert [(u["name"], u["pct"], u["at"]) for u in d["codex_usage"]] == [("5h", 72, 1797838363.51)], d["codex_usage"]  # the last line wins, a past reset is dropped
        assert (d["codex_usage"][0]["acct"], d["codex_usage"][0]["plan"]) == ("f6b0daab", "plus"), d["codex_usage"]  # sha256("acct-x")[:8], never the id
        ev = events(8, quiet=3)  # the watch knew this worker: a run that ended since is told though never seen running, an older one is not
        assert [(e["event"], e["codex_done"]) for e in ev] == [("codex", ["new"])], ev
    finally:
        shutil.rmtree(st); shutil.rmtree(os.path.join(HOME, ".codex"))


@case('ended Codex runs all looked alike, titled by the first line of their result · result not on the card', 'four reviews at once',
      'requests with the same preamble + failed, cancelled, lost → codex_log, title as first asked, codex --id only for that conversation')
def r_codex_log():
    p, q = open_pane("codexlog"), open_pane("codexlog2")
    for x in (p, q):
        ask(x, "SLEEP 0")
    settle()
    sid = status(p)["sid"]
    st = os.path.join(HOME, ".claude/plugins/data/codex-openai-codex/state/proj-log-0123456789abcdef")
    os.makedirs(st + "/jobs")
    gone = subprocess.Popen(["true"]); gone.wait()
    iso = lambda dt: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - dt))
    jobs = []
    for i, status_ in enumerate(["completed", "failed", "cancelled", "running", "completed", "completed"]):
        j = {"id": f"task-{i}", "kind": "task", "title": "Codex Task", "status": status_, "sessionId": sid, "write": False, "pid": gone.pid if status_ == "running" else None,
             "startedAt": iso(900 - i * 60), "updatedAt": iso(600 - i * 60), "summary": "## Confirmed errors",
             "request": {"prompt": f"READ-ONLY CODE REVIEW. Do not edit.\n\nSCOPE (bundle {i}). a.py"}}
        if i == 5:  # a review has no request in its record; its first summary is in the job file
            del j["request"]
        jobs.append(j)
        json.dump({**j, "summary": "Review working tree diff", "rendered": f"result {i} " + "x" * 9000 + ("\n\nSummary: old line\n**Summary: Fixed the login error.**\n" if i == 4 else "")}, open(f"{st}/jobs/task-{i}.json", "w"))
    json.dump({"jobs": jobs}, open(st + "/state.json", "w"))
    try:
        d = status(p)
        assert [(c["id"], c["state"], c["title"]) for c in d["codex_log"]] == [("task-5", "completed", "Review working tree diff"),
            ("task-4", "completed", "SCOPE (bundle 4). a.py"), ("task-3", "lost", "SCOPE (bundle 3). a.py"),
            ("task-2", "cancelled", "SCOPE (bundle 2). a.py"), ("task-1", "failed", "SCOPE (bundle 1). a.py"),
            ("task-0", "completed", "SCOPE (bundle 0). a.py")], d["codex_log"]  # the 6th too: all of the last 30 min
        assert d["codex_log"][1]["did"] == "Fixed the login error.", d["codex_log"][1]
        assert len(json.dumps(d["codex_log"])) < 2500 and "x" * 300 not in json.dumps(d)  # the text stays out of the 20 s status
        assert w("codex", p, "--id", "task-1")[1]["text"].startswith("result 1 xxx")
        assert "error" in w("codex", q, "--id", "task-1")[1] and status(q)["codex_log"] == []
    finally:
        shutil.rmtree(st)


@case('quoted interrupt words read as Esc: an end told while still working', '', 'QUOTE 8: stays busy, one end')
def r_quote():
    p = open_pane("quote"); settle()
    _, r = ask(p, "QUOTE 8")
    time.sleep(4)
    d = status(p)
    assert d["state"] == "busy" and not d.get("interrupted"), d   # quoted words are not an Esc
    ev = events(25)
    assert [(e["event"], e.get("interrupted")) for e in ev] == [("end", None)] and ev[0]["id"] == r["id"], ev


@case('a wrongly read Esc used up the turn number, the real end was missed', '', 'news(): esc end 25 → the real end 25 is told too')
def r_esc_mark():
    fr = {"json": json, "time": time}
    src = open(W).read()
    exec(src[src.index("def news("):src.index("def probe(")], fr)
    news = fr["news"]
    busy = {"state": "busy", "turn": 25, "done": 24, "ask": 3, "reply": "x"}
    _, k = news(None, busy)
    ev, k = news(k, {**busy, "state": "idle", "done": 25, "interrupted": True})
    assert ev == "end"                                   # an Esc end is told once...
    assert news(k, {**busy, "state": "idle", "done": 25, "interrupted": True})[0] is None
    ev, k = news(k, {**busy, "state": "idle", "done": 25})
    assert ev == "end", (ev, k)                          # ...and the turn's real Stop (same number) still is
    assert news(k, {**busy, "state": "idle", "done": 25})[0] is None


@case('a job told on every pid swap while the worker is busy', '6 job notices in 10 min', 'news(): busy and pid swaps quiet; one job event once idle with everything gone')
def r_job_busy():
    fr = {"json": json, "time": time}
    src = open(W).read()
    exec(src[src.index("def news("):src.index("def probe(")], fr)
    news = fr["news"]
    job = lambda pid: {"where": f"pid={pid}", "pid": pid, "what": "binB/ +7 more", "alive": True, "auto": True}
    idle = {"state": "idle", "turn": 5, "done": 5, "ask": 1, "reply": "x", "job": job(1)}
    _, k = news(None, idle)
    ev, k = news(k, {**idle, "state": "busy", "turn": 6, "job": job(2)})
    assert ev is None
    ev, k = news(k, {**idle, "state": "idle", "done": 6, "job": job(3)})
    assert ev == "end", ev                       # the turn's end is told (its job goes along)
    for pid in (4, 5, 6):                        # busy again: auto jobs come and go, pids change -> quiet
        ev, k = news(k, {**idle, "state": "busy", "turn": 7, "done": 6, "job": job(pid)})
        assert ev is None, (pid, ev)
    ev, k = news(k, {**idle, "state": "busy", "turn": 7, "done": 6, "job": {}})
    assert ev is None, ev                        # ended while busy: rides on the end
    ev, k = news(k, {**idle, "state": "idle", "done": 7, "job": job(8)})
    assert ev == "end", ev
    ev, k = news(k, {**idle, "state": "idle", "done": 7, "job": job(9)})
    assert ev is None, ev                        # idle, first pid swapped but others still run -> quiet
    ev, k = news(k, {**idle, "state": "idle", "done": 7, "job": {}})
    assert ev == "job", ev                       # idle and all gone -> told once
    for _ in range(2):
        assert news(k, {**idle, "state": "idle", "done": 7, "job": {}})[0] is None


@case('two panes in one folder read each other\'s conversation', 'one pane told the other\'s Esc end', 'two panes in one folder, both busy, Esc on one → the other stays busy, conversation ids differ')
def r_same_folder():
    a, b = open_pane("same1", folder="same"), open_pane("same2", folder="same"); settle()
    ask(a, "SLEEP 12"); ask(b, "SLEEP 12")
    until(b, lambda d: d["state"] == "busy")
    tm("send-keys", "-t", b, "Escape")                    # b's record is now the folder's newest, ending in the interrupt marker
    db = until(b, lambda d: d.get("interrupted"))
    da = status(a)
    assert db.get("interrupted") and db["state"] == "idle", db
    assert da["state"] == "busy" and not da.get("interrupted"), da
    assert da["sid"] != db["sid"], (da["sid"], db["sid"])


@case("two windows in one folder showed each other's model (panel card)", "", 'two windows in one folder, a different model in each record -> info.py gives each window its own')
def r_info_same_folder():
    a, b = open_pane("infa", folder="infsame"), open_pane("infb", folder="infsame"); settle()
    for p, m in ((b, "claude-b"), (a, "claude-a")):  # a's record is the newer file
        st = json.load(open(note_file(p)))
        with open(st["transcript"], "a") as f:
            f.write(json.dumps({"type": "assistant", "message": {"model": m}}) + "\n")
        time.sleep(1.1)
    bin_ = os.path.join(TMP, "bin")  # tmux only: info.py must not find (and run) the real claude for the login
    os.makedirs(bin_)
    os.symlink(shutil.which("tmux"), os.path.join(bin_, "tmux"))
    info = os.path.join(HERE, "..", "board", "assets", "info.py")
    got = [json.loads(subprocess.run([sys.executable, info, p], capture_output=True, text=True, env=dict(ENV, PATH=bin_ + ":/usr/bin:/bin")).stdout).get("model") for p in (a, b)]
    assert got == ["claude-a", "claude-b"], got


@case("a window with its own config folder showed the main account's account and plan before its first record", "", "pane without the state hook and its own CLAUDE_CONFIG_DIR -> info.py reads that folder's .claude.json")
def r_info_second_account():
    noop = os.path.join(TMP, "noop.py")
    open(noop, "w").close()
    second = os.path.join(TMP, "second-acct")
    os.makedirs(second)
    for d, mail in ((HOME, "main@example.com"), (second, "second@example.com")):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".claude.json"), "w") as f:
            json.dump({"oauthAccount": {}, "emailAddress": mail, "organizationType": "claude_pro" if d == second else "claude_max"}, f)
    p = open_pane("infsec", FAKE_HOOK=noop, CLAUDE_CONFIG_DIR=second)
    bin_ = os.path.join(TMP, "bin2")
    os.makedirs(bin_)
    os.symlink(shutil.which("tmux"), os.path.join(bin_, "tmux"))
    info = os.path.join(HERE, "..", "board", "assets", "info.py")
    got = json.loads(subprocess.run([sys.executable, info, p], capture_output=True, text=True, env=dict(ENV, PATH=bin_ + ":/usr/bin:/bin")).stdout)
    assert (got.get("email"), got.get("plan")) == ("second@example.com", "Pro"), got  # was main@example.com, Max


@case('dispatch picked for the user and left no ledger line or notice', 'approvals picked under "do it yourself" left no ledger line', 'PERM → choose: no ledger, empty ledger, closed delegation → note; a user decision line or an open delegation (group name) → no note')
def r_picked_note():
    p = open_pane("pick"); settle()
    log = os.path.join(DISP, "dispatch", "log.md")
    with open(os.path.join(DISP, "dispatch", "board.json")) as f:
        b = json.load(f)
    b["groups"] = [{"name": "group a", "workers": ["pick"]}, {"name": "group b", "workers": ["other worker"]}]
    b["workers"].append({"name": "pick-hooks", "host": "local", "pane": "nope:0.0"})
    with open(os.path.join(DISP, "dispatch", "board.json"), "w") as f:
        json.dump(b, f)
    for ledger, cwd, want in [(None, TMP, True), ("", DISP, True),
                              ("- {now} · dispatch · decided: approval screen → 1\n", DISP, False),
                              ("- {now} · dispatch · decided: approval screen → 1 (why: the user approved it earlier)\n", DISP, True),
                              ("- {now} · dispatch · decided: group b deploy → 1\n", DISP, True),  # another group's decision
                              ("- {now} · dispatch · decided: pick-hooks deploy → 1\n", DISP, True),  # a worker whose name holds this one's
                              ("- {now} · dispatch · note: delegated: group a · deploy — approval screens are the dispatch's\n", DISP, False),
                              ("- {now} · dispatch · note: delegated: pick · deploy — scope\n- {now} · dispatch · note: delegation done: pick · deploy\n", DISP, True)]:
        ask(p, "PERM"); until(p, lambda d: d["state"] == "menu")
        if ledger is not None:  # written once the question is up, with that moment's minute, as dispatch does: a time made at the
            with open(log, "w") as f:  # start fell out of worker.py's 60 s when the case began late in a minute
                f.write(ledger.replace("{now}", time.strftime("%Y-%m-%d %H:%M")))
        code, r = w("choose", p, "1", cwd=cwd)
        assert code == 0 and ("note" in r) == want, (ledger, r)
        settle()


@case('a question told up to 20 s late', 'the other panel saw it at once, watch every 20 s', 'watch every 30 s, fast look 1 s: a question after the first full look is told within 15 s, looks on the clock marks')
def r_fast_look():
    p = open_pane("fast"); settle()
    env = dict(ENV, DISPATCH_WATCH_EVERY="30", DISPATCH_WATCH_FAST="1")
    wt = subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "40"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        time.sleep(4)                      # the first full look is over: only the fast look can tell what comes now
        t0 = time.time(); ask(p, "ASK 1")
        got = json.JSONDecoder().raw_decode(wt.communicate(timeout=25)[0])[0]
        assert got.get("event") == "menu" and time.time() - t0 < 15, (got, time.time() - t0)
    finally:
        wt.kill()
    src = open(W).read()
    fr = {"json": json, "os": os, "subprocess": subprocess, "zlib": __import__("zlib"), "STATE_DIR": os.path.join(HOME, ".claude/dispatch-state"),
          "tm": lambda *a: subprocess.run(["tmux", *a], capture_output=True, text=True, check=True).stdout}
    exec(src[src.index("def state_file("):src.index("def noted(")] + src[src.index("def peek("):src.index("def watching(")], fr)
    got = fr["peek"]([p, "nope:0.0"])
    assert got[p][0] == "menu" and got["nope:0.0"] is None, got
    sf = note_file(p)
    h = json.load(open(sf))
    json.dump({**h, "pane_pid": 1}, open(sf, "w"))  # a file another pane wrote under this pane id
    assert fr["peek"]([p])[p] is None, fr["peek"]([p])
    json.dump(h, open(sf, "w"))
    # the looks fall on the clock's marks: a watch with a 2 s step sleeps to an even second, whenever it was started
    # (the nearer mark of the two steps: at 1000.7 the 2 s one is 1.3 s away, the 15 s one 4.3 s)
    slept = []
    fr2 = {"time": type("T", (), {"time": staticmethod(lambda: 1000.7), "sleep": staticmethod(lambda x: (slept.append(x), (_ for _ in ()).throw(KeyboardInterrupt))[0])})}
    line = "time.sleep(min(step - time.time() % step for step in (fast, every)) + 0.02)"
    try:
        exec(line, dict(fr2, fast=2, every=15))
    except KeyboardInterrupt:
        pass
    assert abs(slept[0] - 1.32) < 1e-6 and line in src, slept


@case("the look at this machine's workers could not be chosen (always 10 s)", "", 'board.json localEvery 1 s, the environment 30 s: a question within 15 s (the file wins). Reading the value and the table of marks')
def r_local_every():
    p = open_pane("every"); settle()
    own = os.path.join(TMP, "every-home")  # a board of its own: the shared one is written over by every open_pane
    os.makedirs(os.path.join(own, "dispatch"))
    with open(os.path.join(own, "dispatch", "board.json"), "w") as f:
        json.dump({"localEvery": 1, "workers": [{"name": "every", "host": "local", "pane": p}]}, f)
    env = dict(ENV, DISPATCH_WATCH_EVERY="30", DISPATCH_WATCH_FAST="30")
    wt = subprocess.Popen([sys.executable, "-B", W, "watch", own, "--timeout", "40"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        time.sleep(4)                      # the first full look is over: with the environment's 30 s nothing would come in time
        t0 = time.time(); ask(p, "ASK 1")
        got = json.JSONDecoder().raw_decode(wt.communicate(timeout=25)[0])[0]
        assert got.get("event") == "menu" and time.time() - t0 < 15, (got, time.time() - t0)
    finally:
        wt.kill()
    src = open(W).read()
    fr = {"os": type("O", (), {"environ": {}})}
    exec(src[src.index("LOCAL_EVERY = 10"):src.index("def watch(")], fr)
    le, ld = fr["local_every"], fr["looks_due"]
    assert [le(b) for b in ({}, {"localEvery": 5}, {"localEvery": "20"}, {"localEvery": 0}, {"localEvery": "x"}, {"localEvery": True}, [])] == [10, 5, 20, 10, 10, 10, 10]
    assert le({}, 1) == 1                  # a test's 1 s rounds
    fr["os"].environ["DISPATCH_WATCH_FAST"] = "2"
    assert le({}) == 2 and le({"localEvery": 60}) == 60  # the environment only when board.json says nothing
    assert 'os.environ.get("DISPATCH_WATCH_EVERY", 15)' in src  # SSH and docker workers: every 15 s
    m = 60 * 1000000                       # a whole minute of the clock
    due = lambda a, b, local: tuple(ld(m + b, m + a, local, 15)[k] for k in ("fast", "near", "far"))
    assert tuple(ld(m + 3, None, 10, 15).values()) == (True, True, True)  # the first round: all
    # 10 s (the default): :10 the hooks' state of this machine's panes, :15 a full status of all
    assert [due(0.02, 10.02, 10), due(10.02, 15.02, 10), due(15.02, 20.02, 10), due(20.02, 30.02, 10)] == [(True, False, False), (False, True, True), (True, False, False), (True, True, True)]
    assert [due(0.02, 5.02, 5), due(10.02, 15.02, 5)] == [(True, False, False), (True, True, True)]
    # 20 s, 60 s: this machine's workers only on their own marks, SSH and docker ones still every 15 s
    assert [due(0.02, 15.02, 20), due(15.02, 20.02, 20), due(30.02, 45.02, 60), due(45.02, 60.02, 60)] == [(False, False, True), (True, True, False), (False, False, True), (True, True, True)]


@case('peek could not read the state of a window named in another form than session:window.pane', "", 'peek the same window by session name and by %number -> all the same state, a missing window is null')
def r_peek_forms():
    p = open_pane("peekf"); settle()
    sess, pid, none = p.split(":")[0], tm("display", "-p", "-t", p, "#{pane_id}"), f"{TAG}-none:0.0"
    got = w("peek", ",".join([p, sess, pid, none]))[1]
    assert got.get(p) and got[sess] == got[pid] == got[p] and got[none] is None, got


@case('a missing tmux pane died with ValueError', '', 'status · ask on a missing pane → no such pane error')
def r_no_pane():
    for cmd in (["status"], ["ask", "--from", "t"]):
        code, r = w(cmd[0], f"dregr-none-{TAG}:0.0", *cmd[1:], inp="x")
        assert code == 2 and r.get("error", "").startswith("no such pane"), r


@case('a request was pasted into the window of a program that only has the word claude on its command line', "", 'ask to a window running python -c … claude-notes.md -> refused (2), no request on the screen')
def r_not_claude():
    p = f"{TAG}-notclaude:0.0"
    subprocess.run(["tmux", "new-session", "-d", "-s", p[:-4], sys.executable, "-c", "import time; time.sleep(60)", "claude-notes.md"], check=True)
    time.sleep(1)
    code, r = ask(p, "SLEEP 1")
    assert code == 2 and "not claude" in r.get("error", ""), (code, r)
    assert "dispatch" not in tm("capture-pane", "-p", "-t", p)


@case('a decision written only in the summary: no Need!', '', 'the header asks for a choice question')
def r_header():
    assert "AskUserQuestion" in open(W).read().split("# ask")[-1]


@case('Codex version missing on the panel', 'panel card shows versions', 'codex --version is read only at SessionStart and stays for the next turns')
def r_codex_version():
    home = os.path.join(TMP, "cv-home"); bin_ = os.path.join(TMP, "cv-bin")
    os.makedirs(bin_, exist_ok=True)
    with open(os.path.join(bin_, "codex"), "w") as f:
        f.write("#!/bin/sh\necho codex-cli 9.9.9\n")
    os.chmod(os.path.join(bin_, "codex"), 0o755)
    env = dict(os.environ, HOME=home, PATH=bin_ + ":/usr/bin:/bin", TMUX_PANE="%cv-none")  # no such pane: the hook writes
    hook = lambda ev: subprocess.run([sys.executable, "-B", HOOK], input=json.dumps({"hook_event_name": ev, "session_id": "s"}), text=True, env=env, check=True)
    f = os.path.join(home, ".claude", "dispatch-state", "cv-none.json")
    hook("SessionStart")
    assert json.load(open(f)).get("codex_version") == "9.9.9", open(f).read()
    os.remove(os.path.join(bin_, "codex"))  # gone now: only a start reads it again
    hook("UserPromptSubmit"); hook("Stop")
    assert json.load(open(f)).get("codex_version") == "9.9.9", open(f).read()


def bare_hook(name):
    """The real hook with no Claude and no pane (the pane id names none, so the hook writes): -> a call that fires one event and returns the state file."""
    home = os.path.join(TMP, name + "-home")
    env = dict(os.environ, HOME=home, PATH="/usr/bin:/bin", TMUX_PANE="%" + name)
    f = os.path.join(home, ".claude", "dispatch-state", name + ".json")
    os.makedirs(os.path.dirname(f), exist_ok=True)

    def hook(ev, sent=None, **kw):
        if sent:  # as worker.py ask leaves it just before it pastes
            with open(f[:-5] + ".sent", "w") as fh:
                json.dump({"id": sent}, fh)
        subprocess.run([sys.executable, "-B", HOOK], input=json.dumps({"hook_event_name": ev, "session_id": "s", **kw}), text=True, env=env, check=True)
        return json.load(open(f))
    return hook


@case("the end of a long job dispatch asked for came as 'asked by the user' (end notice and summary mid-turn)", "", "hooks only: dispatch request -> a <task-notification> and another conversation's words as prompt hooks mid-turn -> summary (SessionStart compact) -> Stop: number, by, id unchanged")
def r_notice_midturn():
    hook = bare_hook("a9")
    hook("SessionStart", source="startup")
    hook("UserPromptSubmit", sent="abcd1234", prompt="[dispatch · t · #abcd1234]\nlong work")
    for notice in ("<task-notification>\n<status>completed</status>\n</task-notification>", '<agent-message from="sub">report</agent-message>',
                   "Another Claude session sent a message: report"):
        s = hook("UserPromptSubmit", prompt=notice)
        assert (s["turn"], s["by"], s["id"], s["open"]) == (1, "dispatch", "abcd1234", True), (notice, s)
    s = hook("SessionStart", source="compact")
    assert (s["turn"], s["by"], s["id"], s["open"], s["state"]) == (1, "dispatch", "abcd1234", True, "busy"), s
    s = hook("Stop")
    assert (s["turn"], s["done"], s["by"], s["id"], s["state"]) == (1, 1, "dispatch", "abcd1234", "idle"), s
    s = hook("UserPromptSubmit", prompt="<task-notification>\n</task-notification>")  # after the turn ended: woke on its own, as before
    assert (s["turn"], s["by"], s["id"]) == (2, "self", None), s
    s = hook("UserPromptSubmit", prompt="typed while it works")  # the user's own words are a new turn even mid-turn
    assert (s["turn"], s["by"], s["id"]) == (3, "user", None), s


@case("after a turn ended, a subagent's tool turned the state back to busy and the end was not told", "", "hooks only: request -> Stop -> a subagent's (agent_id) tool -> idle stays, the main conversation's tool is busy")
def r_sub_tool_after_end():
    hook = bare_hook("a10")
    hook("SessionStart", source="startup"); hook("UserPromptSubmit", prompt="go")
    assert hook("PostToolUse", tool_name="Bash", agent_id="a1")["state"] == "busy"  # mid-turn: a subagent's tool is work
    hook("Stop")
    for ev in ("PreToolUse", "PostToolUse"):
        s = hook(ev, tool_name="Bash", agent_id="a1")
        assert (s["state"], s["done"]) == ("idle", 1), (ev, s)
    assert hook("PostToolUse", tool_name="Bash")["state"] == "busy"  # the pane's own Claude working again


@case('a turn end blocked by another hook and ended again made the second end by=self', "", 'hooks only: dispatch request -> Stop -> tool -> Stop (stop_hook_active): by and id unchanged, a plain Stop with no request is still self')
def r_stop_blocked():
    hook = bare_hook("a11")
    hook("SessionStart", source="startup")
    hook("UserPromptSubmit", sent="abcd1234", prompt="[dispatch · t · #abcd1234]\nwork")
    hook("Stop"); hook("PostToolUse", tool_name="Bash")
    s = hook("Stop", stop_hook_active=True)
    assert (s["turn"], s["done"], s["by"], s["id"], s["state"]) == (2, 2, "dispatch", "abcd1234", "idle"), s
    s = hook("Stop", stop_hook_active=False)  # woke with no request and no block before it
    assert (s["turn"], s["by"], s["id"]) == (3, "self", None), s


@case('a new window inherited the turn number, by, request id and step of an old state file', "", 'hooks only: turn 1 ends -> resume (same conversation) changes nothing -> another conversation starts from 0 and since changes')
def r_new_conversation():
    hook = bare_hook("c2")
    hook("SessionStart", source="startup")
    hook("UserPromptSubmit", sent="abcd1234", prompt="[dispatch · t · #abcd1234]\nwork"); hook("PostToolUse", tool_name="Bash")
    old = hook("Stop")
    s = hook("SessionStart", source="resume")  # the same conversation again: nothing starts over
    assert (s["turn"], s["done"], s["by"], s["id"], s["step"], s["since"]) == (1, 1, "dispatch", "abcd1234", "Bash", old["since"]), s
    s = hook("SessionStart", source="startup", session_id="another")
    assert (s["turn"], s["done"], s["ask"], s.get("by"), s.get("id"), s.get("step"), s["state"]) == (0, 0, 0, None, None, None, "idle"), s
    assert s["since"] != old["since"], s
    s = hook("UserPromptSubmit", session_id="another", prompt="hi")
    assert (s["turn"], s["by"]) == (1, "user"), s


@case("a new window with the same name missed its first end (equal to the number seen) and read another pane's state file as its own", "",
      "end 1 told -> close the window and open a new one of the same name -> its first end is told too / state file changed to another pane's or older than the tmux server -> unknown")
def r_same_name_new_window():
    p = open_pane("again"); settle()
    ask(p, "SLEEP 1")
    assert [e["event"] for e in events(20)] == ["end"]
    tm("kill-session", "-t", "=" + p.split(":")[0])
    p = open_pane("again")  # no watch in between, as when dispatch opens the window and asks at once
    ask(p, "SLEEP 1"); until(p, lambda d: d.get("done") == 1 and d["state"] == "idle")
    ev = events(20)
    assert [(e["name"], e["event"]) for e in ev] == [("again", "end")], ev
    f = note_file(p)
    mine = json.load(open(f))
    assert mine.get("pane_pid") == int(tm("display", "-p", "-t", p, "#{pane_pid}")), mine
    for other in ({**mine, "state": "busy", "pane_pid": 1}, {k: v for k, v in {**mine, "state": "busy", "at": 1}.items() if k != "pane_pid"}):
        with open(f, "w") as fh:
            json.dump(other, fh)
        d = status(p)
        assert d["state"] == "unknown" and "turn" not in d, (other, d)


@case('hooks running at the same moment wrote one temp file together and failed', "", 'hooks only: 60 at once for one pane -> all exit code 0')
def r_hook_tmp():
    hook = bare_hook("tmpf"); hook("SessionStart")
    env = dict(os.environ, HOME=os.path.join(TMP, "tmpf-home"), PATH="/usr/bin:/bin", TMUX_PANE="%tmpf")
    ps = [subprocess.Popen([sys.executable, "-B", HOOK], stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for _ in range(60)]
    for x in ps:  # all fed first, so they run at the same moment
        x.stdin.write(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "s"})); x.stdin.close()
    bad = [x.stderr.read()[-200:] for x in ps if x.wait()]
    assert not bad, (len(bad), bad[0])


@case("a window with another config folder could not read its own reply or read the first config folder's conversation", "", 'a default window and a CLAUDE_CONFIG_DIR window in one folder -> each its own record, config and transcript in the state file')
def r_other_config():
    two = os.path.join(HOME, ".claude-two")
    a, b = open_pane("conf1", folder="conf"), open_pane("conf2", folder="conf", CLAUDE_CONFIG_DIR=two + "/"); settle()
    ask(a, "first-account\nSLEEP 1"); ask(b, "second-account\nSLEEP 1")
    da = until(a, lambda d: "first-account" in d.get("task", "") and d["state"] == "idle")
    db = until(b, lambda d: "second-account" in d.get("task", "") and d["state"] == "idle")
    assert "first-account" in da.get("task", "") and "second-account" in db.get("task", ""), (da, db)
    note = note_file
    sa, sb = json.load(open(note(a))), json.load(open(note(b)))
    assert sa["config"] == os.path.join(HOME, ".claude") and sa["transcript"].startswith(sa["config"] + "/projects/"), sa
    assert sb["config"] == two and sb["transcript"].startswith(two + "/projects/"), sb
    sb.pop("transcript")  # a hook input without the path: still found through the pane's config folder
    with open(note(b), "w") as f:
        json.dump(sb, f)
    assert "second-account" in status(b).get("task", ""), status(b)


def leave(p, text, name="left"):
    """Type text into the pane's input box without sending it (pasted: its line breaks stay in the box)."""
    subprocess.run(["tmux", "load-buffer", "-b", name, "-"], input=text, text=True, check=True)
    tm("paste-buffer", "-d", "-b", name, "-t", p); time.sleep(0.6)
    assert text.splitlines()[-1] in tm("capture-pane", "-p", "-t", p)


@case('text left in the input box was sent together with the next ask', "", "a refused request, an old dispatch text, a request that did not go in -> box emptied and only the new request goes / the user's own typing -> refused, text kept / no --from -> refused")
def r_leftover():
    p = open_pane("left"); settle()
    last = lambda p, word: until(p, lambda d: d["state"] == "idle" and d.get("task") == word).get("task")
    bad = []  # every part is tried, so a failure names its part

    def blocked():  # a request a hook refused comes back into the box (Claude Code puts it there): taken out there and then
        assert ask(p, "BLOCKED")[0] == 1
        assert ask(p, "one\nSLEEP 0")[1].get("sent") is True and last(p, "one") == "one", status(p).get("task")

    def users():  # the user's own half-typed line: refused, nothing sent, the line stays as it is
        tm("send-keys", "-t", p, "-l", "half typed by the user"); time.sleep(0.6)
        turn = status(p)["turn"]
        code, r = ask(p, "two\nSLEEP 0")
        time.sleep(1)
        kept = "half typed by the user" in tm("capture-pane", "-p", "-t", p).split("─" * 40)[-2]
        assert code == 2 and "sent" not in r and "half typed" in r.get("input", "") and status(p)["turn"] == turn and kept, (code, r, kept)
        assert ask(p, "two\nSLEEP 0", "--over-input")[1].get("sent") is True   # said to send over it (a hint of Claude's own read as typed)
        until(p, lambda d: d["state"] == "idle" and d["turn"] == turn + 1)

    def old_request():  # a dispatch request sitting there (an ask of before this fix that did not go in): taken out, the new one goes in alone
        leave(p, "[dispatch · old · #00000000]\n(Sent by a dispatch Claude on the user's behalf.)\nOLD LINE")
        assert ask(p, "three\nSLEEP 0")[1].get("sent") is True and last(p, "three") == "three", status(p).get("task")

    def never_in():  # every Enter swallowed, as on a slow pane: the request is taken back out, so the next ask goes alone
        q = open_pane("left2", FAKE_SWALLOW="4")
        code, r = ask(q, "lost\nSLEEP 0")
        assert code == 1 and r.get("sent") is False, (code, r)
        assert ask(q, "four\nSLEEP 0")[1].get("sent") is True and last(q, "four") == "four", status(q).get("task")

    def no_from():  # without a name the header would read "[dispatch · None · …]"
        code, r = w("ask", p, "--b64", "eA==")
        assert code == 2 and "--from" in r.get("error", ""), (code, r)

    for part in (blocked, users, old_request, never_in, no_from):
        try:
            part()
        except AssertionError as e:
            bad.append(f"{part.__name__}: {str(e)[:120]}")
    assert not bad, " / ".join(bad)


@case('stop on a window with text left in the box: /exit was appended to it and the window did not close', "", 'stop on a window with a multi-line text left in the input box -> the window closes')
def r_stop_leftover():
    p = open_pane("stopleft"); settle()
    leave(p, "line one\nline two\nline three")
    assert w("stop", p)[0] == 0
    gone = lambda: subprocess.run(["tmux", "has-session", "-t", "=" + p.split(":")[0]], capture_output=True).returncode != 0
    end = time.time() + 10
    while time.time() < end and not gone():
        time.sleep(0.5)
    assert gone(), tm("capture-pane", "-p", "-t", p)[-400:]


@case('same pane numbers on two tmux servers wrote one state file and read unknown in turn', "", 'a fake window with the same pane number on a second tmux server -> both windows keep their own state, ask goes to its own')
def r_two_servers():
    p = open_pane("srv1"); settle()
    n = int(tm("display", "-p", "-t", p, "#{pane_id}").lstrip("%"))
    two = ["tmux", "-L", "second"]
    try:
        for i in range(n):  # panes %0 … %n-1 of the second server: its next one gets this pane's number
            subprocess.run([*two, "new-session", "-d", "-s", f"{TAG}-hold{i}", "sleep 600"], check=True)
        d = os.path.join(TMP, "proj-srv2")
        os.makedirs(d, exist_ok=True)
        extra = [x for k, v in {"HOME": HOME, "FAKE_HOOK": HOOK, "FAKE_TAG": TAG}.items() for x in ("-e", f"{k}={v}")]
        subprocess.run([*two, "new-session", "-d", "-s", f"{TAG}-srv2", "-x", "200", "-y", "50", "-c", d, *extra, sys.executable, FAKE], check=True)
        time.sleep(1.5)
        sock, pane = subprocess.run([*two, "display", "-p", "-t", f"{TAG}-srv2:0.0", "#{socket_path} #{pane_id}"], capture_output=True, text=True).stdout.split()
        assert pane == f"%{n}", (pane, n)  # the same pane number on both servers
        assert status(p)["state"] == "idle", status(p)  # was "unknown": the other server's window had written this pane's file
        other = w("status", f"{TAG}-srv2:0.0", env=dict(ENV, TMUX=f"{sock},0,0"))[1]
        assert other.get("state") == "idle", other
        r = ask(p, "SLEEP 0")[1]
        assert r.get("sent") is True and [(e["event"], e["by"], e["id"]) for e in events(15)] == [("end", "dispatch", r["id"])], r
    finally:
        subprocess.run([*two, "kill-server"], capture_output=True)


@case("only the last of several quickly ended turns was told, so a dispatch request's end was missed", "", 'two dispatch requests (one queued) end between two looks of watch -> two ends, each its own id, the first one late')
def r_two_ends():
    p = open_pane("ends"); settle()
    n = status(p).get("done", 0)
    a = ask(p, "SLEEP 6")[1]
    until(p, lambda d: d["state"] == "busy")
    b = ask(p, "SLEEP 0")[1]  # queued behind the first: both end within a moment, between two looks of a watch
    assert a.get("sent") and b.get("sent"), (a, b)
    d = until(p, lambda d: d.get("done") == n + 2 and d["state"] == "idle", secs=30)
    assert d.get("done") == n + 2, d
    ev = events(20)
    assert [(e["event"], e["by"], e["id"], bool(e.get("late"))) for e in ev] == [("end", "dispatch", a["id"], True), ("end", "dispatch", b["id"], False)], ev
    assert a["id"] in ev[0].get("note", ""), ev[0]  # how to read that turn's own reply


@case('a request sent while busy and merged into the running turn lost the end of the earlier request', "", 'ask ABSORB 6 -> one more ask meanwhile (read into the same turn) -> two ends, each its own id')
def r_absorbed():
    p = open_pane("absorb"); settle()
    a = ask(p, "ABSORB 6")[1]
    until(p, lambda d: d["state"] == "busy")
    b = ask(p, "also this")[1]  # Claude Code reads it into the running turn: one Stop for both
    assert a.get("sent") and b.get("sent"), (a, b)
    ev = events(25)
    assert [(e["event"], e["by"], e["id"], bool(e.get("late"))) for e in ev] == [("end", "dispatch", a["id"], True), ("end", "dispatch", b["id"], False)], ev


@case("a stale watch.pid holding another project's watch pid let this project go unwatched", "", "write another folder's watch pid into this folder's watch.pid -> the Stop hook says 'off', watch runs")
def r_watch_other_project():
    open_pane("wop"); settle()
    other = os.path.join(TMP, "other-proj")
    os.makedirs(os.path.join(other, "dispatch"))
    shutil.copy(os.path.join(DISP, "dispatch", "board.json"), os.path.join(other, "dispatch", "board.json"))
    o = subprocess.Popen([sys.executable, "-B", W, "watch", other, "--timeout", "30"], env=ENV, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)
        with open(os.path.join(DISP, "dispatch", "watch.pid"), "w") as f:
            f.write(str(o.pid))  # this project's stale pid, since given to that other watch
        said = subprocess.run([sys.executable, CHECK], input=json.dumps({"cwd": DISP}), capture_output=True, text=True, env=ENV).stdout
        assert '"block"' in said, said
        got = watch_once(2)
        assert got.get("timeout") is True, got  # it watched (to its own timeout): was {"already": <that pid>}
    finally:
        o.terminate(); o.wait()


@case('a dim suggestion followed by its own colour was read as unsent text', "", 'a suggestion whose colour comes after the dim code (FAKE_SUGGEST=colour) -> ask returns sent:true')
def r_dim_colour():
    noop = os.path.join(TMP, "noop.py")
    open(noop, "w").close()
    p = open_pane("dimc", FAKE_HOOK=noop, FAKE_SUGGEST="colour")
    assert 'Try "fix lint errors"' in tm("capture-pane", "-p", "-t", p) and "\x1b[38;5;244m" in tm("capture-pane", "-p", "-e", "-t", p)
    code, r = ask(p, "SLEEP 0", "--no-hook")
    assert code == 0 and r.get("sent") is True, (code, r)  # was exit 2: the hint read as typed text


@case("the pid of another folder's watch started with a relative path in watch.pid counted as 'already running'", "", "`watch .` in another folder -> its pid into this folder's watch.pid -> the Stop hook blocks and watch runs")
def r_watch_relative():
    open_pane("wrel"); settle()
    other = os.path.join(TMP, "rel-proj")
    os.makedirs(os.path.join(other, "dispatch"))
    shutil.copy(os.path.join(DISP, "dispatch", "board.json"), os.path.join(other, "dispatch", "board.json"))
    o = subprocess.Popen([sys.executable, "-B", W, "watch", ".", "--timeout", "30"], env=ENV, cwd=other, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)
        with open(os.path.join(DISP, "dispatch", "watch.pid"), "w") as f:
            f.write(str(o.pid))
        said = subprocess.run([sys.executable, CHECK], input=json.dumps({"cwd": DISP}), capture_output=True, text=True, env=ENV).stdout
        assert '"block"' in said, said
        assert watch_once(2).get("timeout") is True
    finally:
        o.terminate(); o.wait()


def hook_run(pane, ev, tmux=None, **kw):
    """state_hook.py by hand for a pane number that no Claude holds (it then writes, as for any pane it cannot place)."""
    env = dict(ENV, TMUX_PANE="%" + pane, **({"TMUX": tmux + ",1,0"} if tmux else {}))
    subprocess.run([sys.executable, "-B", HOOK], input=json.dumps({"hook_event_name": ev, "session_id": "s1", **kw}), text=True, env=env, check=True)
    return json.load(open(os.path.join(HOME, ".claude", "dispatch-state", pane + ".json")))


@case('stop on a window with its own shell running: the close question came up, the window stayed, yet stopped: true; choosing there made choose die', "",
      "ask HOLD -> stop gives stopped: false and the screen, exit 1 -> choose 1 gives state gone, exit 0 -> the window is closed")
def r_stop_dialog():
    p = open_pane("stopdlg"); settle()
    assert ask(p, "HOLD")[1].get("sent"); until(p, lambda d: d.get("done") == 1)
    code, d = w("stop", p, env=dict(ENV, DISPATCH_STOP_WAIT="3"))
    assert code == 1 and d.get("stopped") is False and d.get("state") == "menu" and any("Background work is running" in l for l in d.get("screen", [])), (code, d)
    code, r = w("choose", p, "1")
    assert code == 0 and r.get("state") == "gone", (code, r)   # was a traceback: the state of a pane that is no longer there
    assert subprocess.run(["tmux", "has-session", "-t", "=" + p.split(":")[0]], capture_output=True).returncode != 0
    panes.pop("stopdlg"); board()


@case('a turn whose end a Stop hook had blocked once was told twice with the same id', "", 'state hook: start, prompt, Stop, Stop (stop_hook_active) -> only the second end marked again, the watch notice carries again and a note')
def r_stop_twice():
    hook_run("71", "SessionStart"); hook_run("71", "UserPromptSubmit", prompt="do it")
    hook_run("71", "Stop")
    h = hook_run("71", "Stop", stop_hook_active=True)
    assert (h["turn"], h["done"], h["state"]) == (2, 2, "idle") and [bool(x.get("again")) for x in h["ends"]] == [False, True], h  # was two ends alike
    h = hook_run("71", "UserPromptSubmit", prompt="next"); h = hook_run("71", "Stop")
    assert (h["turn"], bool(h["ends"][-1].get("again"))) == (3, False), h  # the next request's end is a plain one
    src = open(W).read()  # watch puts the mark and its note in what it tells
    assert 'if end.get("again") else {})})' in src and '"again": True, "note": "the same request ended once more' in src


@case("the task of an end notice came out as a ! command's tag text or Esc's text", "", "the record holds a request, a ! command's input and output, Esc's text -> task is the request itself")
def r_task_noise():
    tr = os.path.join(TMP, "task.jsonl")
    msgs = ["fix the build", "<bash-input>ls</bash-input>", "<bash-stdout>a\nRC=0</bash-stdout><bash-stderr>", "[Request interrupted by user for tool use]"]
    with open(tr, "w") as f:
        for m in msgs:
            f.write(json.dumps({"type": "user", "message": {"content": m}}) + "\n")
    src = open(W).read()
    ns = {"json": json, "os": os, "convo": lambda t, sid=None: tr, "hooked": lambda t: {}}
    exec(src[src.index("def doing("):src.index("def wait(")], ns)
    assert ns["doing"]("x")["task"] == "fix the build", ns["doing"]("x")


@case('state files of closed windows piled up with no way out', "", "only files of gone panes older than 7 days are removed when a new window starts: live panes, recent files and another server's mark stay")
def r_state_cleanup():
    p = open_pane("clean1"); settle()
    sf = note_file(p)
    d, tag = os.path.dirname(sf), os.path.basename(sf)[:-5].partition("-")[1:]
    tag = "".join(tag)
    old = time.time() - 8 * 86400
    keep, gone = [], []
    for name, age, dies in (("90", old, True), ("91", time.time(), False), ("92-deadbeef", old, False)):
        for ext in (".json", ".lock", ".sent"):
            f = os.path.join(d, (name if "-" in name else name + tag) + ext)
            open(f, "w").close(); os.utime(f, (age, age))
            (gone if dies else keep).append(f)
    os.utime(sf, (old, old))  # a live pane's file, old: kept
    keep.append(sf)
    open_pane("clean2")  # a window starting: its SessionStart tidies
    time.sleep(2)
    assert not [f for f in gone if os.path.exists(f)] and all(os.path.exists(f) for f in keep), (d, os.listdir(d))


@case('wait --id waited to its timeout when the turn was cut by an API error', "", 'wait --id after ask LIMIT -> returns failed at once')
def r_wait_failed():
    p = open_pane("waitf"); settle()
    r = ask(p, "LIMIT")[1]
    assert r.get("sent"), r
    t0 = time.time()
    code, got = w("wait", p, "--id", r["id"], "--timeout", "40", timeout=60)
    assert code == 1 and "resets Jan 9 at 8am" in got.get("failed", "") and not got.get("timeout") and time.time() - t0 < 30, (code, got)


@case("a request put into a window another dispatch looks after: neither side knew", "",
      "ask with another --from into a watched window -> it goes in, owner and warning; end and question notices carry from and other / none for its own requests and the user's typing / "
      "the same on a refused ask while a question is up and on choose --from / ask --check sends nothing and leaves no mark, only owner / the owner's watch gets one start when another puts a request in, none for its own")
def r_other_dispatch():
    assert FROM.endswith(" · dispatch-home") and len(FROM) > len(" · dispatch-home"), FROM
    p = open_pane("od"); settle()  # this dispatch's watch has looked at the pane: it is its worker
    marks = json.load(open(note_file(p, ".watch")))
    assert list(marks) == [FROM], marks  # the watch named itself as SKILL.md's FROM does
    with open(note_file(p, ".watch"), "w") as f:  # a dispatch whose watch last looked an hour ago holds it no more
        json.dump({**marks, "laptop · gone": time.time() - 3600}, f)
    other = "laptop · other"
    # before sending: who holds the pane, read only (nothing goes in, no mark is left, the pane stays idle)
    before = open(note_file(p, ".watch")).read()
    code, r = w("ask", p, "--from", other, "--check")
    assert code == 0 and r.get("check") is True and r.get("state") == "idle" and r.get("owner") == FROM and "another dispatch" in r.get("warning", "") and "sent" not in r, (code, r)
    assert open(note_file(p, ".watch")).read() == before and not os.path.exists(note_file(p, ".sent")) and status(p)["state"] == "idle"
    code, r = w("ask", p, "--from", FROM, "--check")  # its own worker: no owner
    assert code == 0 and r == {"check": True, "state": "idle"}, (code, r)
    assert w("ask", p, "--check")[0] == 2  # who is asking must be said
    code, r = ask(p, "SLEEP 6")  # its own request: nothing said, and no "start" while it runs
    assert code == 0 and r.get("sent") and "owner" not in r and "warning" not in r, r
    ev = events(30)
    assert [(e["event"], e["id"], e.get("from"), e.get("other")) for e in ev] == [("end", r["id"], FROM, None)], ev
    code, r = ask(p, "SLEEP 6", sender=other)  # another dispatch's: it goes in all the same, and both sides are told
    assert code == 0 and r.get("sent") is True and r.get("owner") == FROM and "another dispatch" in r.get("warning", ""), (code, r)
    ev = events(30, quiet=10)  # the owner hears of it the moment it goes in (once), then of its end
    assert [(e["event"], e["by"], e["id"], e.get("from"), e.get("other")) for e in ev] == [("start", "dispatch", r["id"], other, True), ("end", "dispatch", r["id"], other, True)], ev
    assert ev[0]["state"] == "busy" and "summary" not in ev[0] and "at once" in ev[0].get("note", ""), ev[0]
    tm("send-keys", "-t", p, "-l", "SLEEP 1"); time.sleep(0.3); tm("send-keys", "-t", p, "Enter")  # typed in the window: nobody's name stays on it
    ev = events(20)
    assert [(e["event"], e["by"], "from" in e, "other" in e) for e in ev] == [("end", "user", False, False)], ev
    ask(p, "ASK 1", sender=other)  # a question on the other's request: the owner's watch tells whose it is
    ev = [e for e in events(20) if e["event"] != "start"]  # "start" comes first only when a look falls before the question
    assert [(e["event"], e.get("from"), e.get("other")) for e in ev] == [("menu", other, True)], ev
    code, r = ask(p, "SLEEP 1", sender=other)  # refused as ever while a question is up, with the same words
    assert code == 3 and r.get("owner") == FROM and "warning" in r, (code, r)
    code, r = w("choose", p, "1", "--from", other)
    assert code == 0 and r.get("answered") and r.get("owner") == FROM, (code, r)
    events(20)
    ask(p, "ASK 1"); events(20)
    code, r = w("choose", p, "1")  # no --from: who answers is not known, nothing is said
    assert code == 0 and r.get("answered") and "owner" not in r and "warning" not in r, (code, r)


@case("the end after a cut turn (limit, API error, Esc) vanished or came twice", "",
      "news(): ends 6 and 7 together after a cut 5 -> 6, then 7. A 5 that only lost its failed -> quiet")
def r_cut_then_ends():
    fr = {"json": json, "time": time}
    src = open(W).read()
    exec(src[src.index("def news("):src.index("def probe(")], fr)
    news = fr["news"]
    idle = {"state": "idle", "turn": 5, "done": 5, "ask": 0, "reply": "x"}
    end = lambda n, **kw: {"n": n, "by": "dispatch", "id": f"m{n}", **kw}
    for cut in ({"failed": "limit", "ends": [end(5, failed="limit")]}, {"interrupted": True, "ends": []}):
        _, k = news(None, {**idle, "state": "busy", "done": 4})
        ev, k = news(k, {**idle, **cut})
        assert ev == "end", (cut, ev, k)                  # the cut turn itself: once
        assert news(k, {**idle, **cut})[0] is None, cut
        if "failed" in cut:  # the hook's next event (a SessionStart too) drops "failed": still that end, not another
            ev, k = news(k, {**idle, "ends": cut["ends"]})
            assert ev is None, (ev, k)
        two = {**idle, "turn": 7, "done": 7, "ends": [*cut["ends"], end(6), end(7, by="self")]}
        got = []
        for _ in range(3):
            ev, k = news(k, two)
            got.append((ev, k["turn"]))
        assert got == [("end", 6), ("end", 7), (None, 7)], (cut, got)


@case("a watch starting while another process held watch.pid for reading ended with already 0 and no watch ran", "",
      "watch.pid held with a read lock for 0.7 s while watch starts -> no already, it runs")
def r_watch_looker():
    import fcntl
    board()
    with open(os.path.join(DISP, "dispatch", "watch.pid"), "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_SH)
        a = subprocess.Popen([sys.executable, "-B", W, "watch", DISP, "--timeout", "3"], env=ENV, stdout=subprocess.PIPE, text=True)
        time.sleep(0.7)
    out = a.communicate(timeout=30)[0]
    assert "already" not in out and '"timeout"' in out, out


@case("peek died with a traceback when no tmux server runs", "", "peek with a TMUX_TMPDIR that has no server -> exit 0, null for every pane")
def r_peek_no_server():
    d = tempfile.mkdtemp(dir=TMP)
    code, r = w("peek", "a:0.0,b:0.0", env=dict(ENV, TMUX_TMPDIR=d))
    assert code == 0 and r == {"a:0.0": None, "b:0.0": None}, (code, r)


@case("a pane or window that is not there, in a session that is alive, died with a traceback, and peek gave another pane's state", "",
      "a missing pane and a missing window: status, ask, esc, stop all say no such pane and exit 2, peek says null")
def r_gone_pane():
    p = open_pane("gp"); settle()
    for t in (p[:-1] + "7", p[:-3] + "5.0"):
        for cmd in (("status", t), ("esc", t), ("stop", t), ("ask", t, "--from", FROM, "--b64", "eA==")):
            code, r = w(*cmd)
            assert code == 2 and "no such pane" in r.get("error", ""), (cmd, code, r)
    code, r = w("peek", f"{p[:-1]}7,{p[:-3]}5.0,{p}")
    assert code == 0 and r[p[:-1] + "7"] is None and r[p[:-3] + "5.0"] is None and r[p] and r[p][0] == "idle", (code, r)
    assert status(p)["state"] == "idle"  # the pane itself is untouched


@case("after a turn cut by a limit, the same conversation starting again turned the end notice into a plain end", "",
      "ask LIMITHOOK -> SessionStart (resume) before watch looks -> the end notice carries failed and the note")
def r_limit_resume():
    p = open_pane("lr"); settle()
    n = status(p).get("turn", 0)
    a = ask(p, "LIMITHOOK")[1]
    until(p, lambda d: d["state"] == "idle" and d.get("done") == n + 1)
    f = json.load(open(note_file(p)))
    assert "resets" in f.get("failed", ""), f
    env = dict(ENV, TMUX_PANE=tm("display", "-p", "-t", p, "#{pane_id}"), TMUX=tm("display", "-p", "-t", p, "#{socket_path}") + ",1,0")
    subprocess.run([sys.executable, "-B", HOOK], input=json.dumps({"hook_event_name": "SessionStart", "source": "resume", "session_id": f["sid"],
                                                                 "transcript_path": f.get("transcript")}), text=True, env=env, check=True)
    f = json.load(open(note_file(p)))
    assert "failed" not in f and "resets" in f["ends"][-1].get("failed", ""), f  # the hook dropped it from the top; the turn's own entry keeps it
    ev = events(15)
    assert [(e["event"], e["id"]) for e in ev] == [("end", a["id"])] and "resets" in ev[0].get("failed", "") and "not finished" in ev[0].get("note", ""), ev


@case("the job-ended notice repeated while the worker rested (a job never told, 6-7 shells left)", "5 job notices in 30 minutes",
      "news(): a job that came and went without ever being told stays quiet while the worker's shells run; a told one, or none left, is told once as before")
def r_job_untold():
    fr = {"json": json, "time": time}
    src = open(W).read()
    exec(src[src.index("def news("):src.index("def probe(")], fr)
    news = fr["news"]
    job = lambda pid: {"where": f"pid={pid}", "pid": pid, "what": "tmux new-session", "alive": True, "auto": True}
    idle = {"state": "idle", "turn": 5, "done": 5, "ask": 1, "reply": "x"}
    _, k = news(None, idle)
    for pid, n in ((1, 7), (2, 6)):  # what the worker's background agents leave outside the pane comes and goes: quiet
        ev, k = news(k, {**idle, "job": job(pid), "bg": n})
        assert ev is None, (pid, ev)
        ev, k = news(k, {**idle, "bg": n})
        assert ev is None, (pid, ev, k)
    ev, k = news(k, {**idle, "bg": 6, "stalled": "6 background shell(s) 40m with no CPU"})  # shells nothing will end do not hold it
    assert ev == "job", (ev, k)
    _, k = news(None, idle)  # never told, and nothing of the worker's own runs: told as before
    ev, k = news(k, {**idle, "job": job(1)})
    ev, k = news(k, idle)
    assert ev == "job", (ev, k)
    _, k = news(None, {**idle, "state": "busy", "done": 4})  # told with a turn's end: its end is told whatever still runs
    ev, k = news(k, {**idle, "job": job(3), "bg": 2})
    assert ev == "end", ev
    ev, k = news(k, {**idle, "job": job(4), "bg": 2})  # the told job goes on under another first pid
    assert ev is None, ev
    ev, k = news(k, {**idle, "bg": 2})
    assert ev == "job", (ev, k)
    old = {"turn": 5, "ask": 1, "since": None, "job": "pid=9", "codex": {}, "codex_since": "x", "codex_told": []}
    assert news(old, {**idle, "bg": 2})[0] == "job"  # a watch.json from before "job_told": as told


@case("a board.json row missing its name or pane killed watch with a traceback", "",
      "board.json with incomplete and numeric rows, and workers null -> watch does not die and runs to its timeout")
def r_broken_rows():
    p = open_pane("br"); settle()
    d = tempfile.mkdtemp(dir=TMP)
    os.makedirs(os.path.join(d, "dispatch"))
    for rows in ([{"name": "no-pane"}, {"pane": "x:0.0"}, 7, {"name": "ok", "host": "local", "pane": p}], None):
        with open(os.path.join(d, "dispatch", "board.json"), "w") as f:
            json.dump({"workers": rows}, f)
        code, r = w("watch", d, "--timeout", "3", "--from", FROM)
        assert code == 1 and r == {"timeout": True}, (rows, code, r)
        seen = list(json.load(open(os.path.join(d, "dispatch", "watch.json"))))
        assert seen == (["ok"] if rows else []), (rows, seen)  # the good row was looked at


# already tested statically (test_worker.py, board tests): cursor on a menu without numbers, the folder-trust screen,
# a titled input-box border, the board with job {}, the board finding board.json from cwd.
STATIC = [("choose pressed Go Back on a menu without numbers", "", "test_worker.py plain_options"),
          ("the folder-trust screen not read as a question", "", "test_worker.py plain_options"),
          ("a titled input-box border → sent:false every time", "", "test_worker.py pending_input"),
          ("board: crashed on j.eta for a worker without a job", "", "claude plugin test board"),
          ("board: board.json not looked up from cwd", "", "claude plugin test board")]
NOT = [("the probe itself over SSH and docker", "", "real server panes are left alone; the same worker.py only runs on ssh stdin there"),
       ("a --model alias resolved to an old model", "", "a rule (use the full name), not code"),
       ("old numbers from notes handed to a worker as fact", "", "a rule (the worker counts), not code")]

AT_ONCE = 8  # cases at the same time; each is its own process, so its own folders, tmux server and TAG


def run_here(r):
    t0 = time.time()
    try:
        r[3](); r[4] = "pass"
    except Exception as e:
        r[4], r[5] = "FAIL", f"{type(e).__name__}: {str(e)[:300]}"
    finally:
        test_tmux.end_sessions(); panes.clear()
        subprocess.run(["pkill", "-f", TAG], capture_output=True)
    print(f"{r[4]}  {r[0]}  ({time.time() - t0:.0f}s) {r[5]}", flush=True)


def run_apart(r):
    """The case in a process of its own; anything but a clean pass line and exit 0 is a failure, never run again."""
    c = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), r[3].__name__], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    line = c.stdout.split("\n| fault |")[0].strip()
    r[4] = "pass" if c.returncode == 0 and line.startswith("pass") else "FAIL"
    if r[4] == "FAIL":
        r[5] = line.partition("s) ")[2] or (line + c.stderr)[-300:]
    print(line if line.startswith(r[4]) else f"{r[4]}  {r[0]}  {r[5]}", flush=True)


if __name__ == "__main__":
    pick = sys.argv[1:]
    todo = [r for r in RESULTS if not pick or r[3].__name__ in pick]
    try:
        if len(todo) == 1:
            run_here(todo[0])
        else:
            with ThreadPoolExecutor(AT_ONCE) as ex:
                try:
                    list(ex.map(run_apart, todo))
                except BaseException:  # stopped: start no more, those running clean up after themselves
                    ex.shutdown(wait=False, cancel_futures=True)
                    raise
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("\n| fault | seen | how tested | result | note |\n|---|---|---|---|---|")
    for r in RESULTS:
        if r[4]:
            print(f"| {r[0]} | {r[1]} | {r[2]} | {r[4]} | {r[5]} |")
    if not pick:
        for n, wh, how in STATIC:
            print(f"| {n} | {wh} | {how} | static test | |")
        for n, wh, why in NOT:
            print(f"| {n} | {wh} | - | not tested | {why} |")
    sys.exit(1 if any(r[4] == "FAIL" for r in RESULTS) else 0)
