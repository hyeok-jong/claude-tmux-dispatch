"""Every dispatch fault seen so far, replayed on this machine: fake_claude.py on a tmux server
of its own (test_tmux.py; each case closes its windows), a temporary HOME and dispatch folder, the real worker.py / state_hook.py / watch_check.py. Touches no real
worker. Run: python3 -B test_regressions.py [name ...]   -> one line per case, a table at the end; exit 1 if any failed."""
import json, os, shutil, subprocess, sys, tempfile, time, uuid
from concurrent.futures import ThreadPoolExecutor
import test_tmux

HERE = os.path.dirname(os.path.abspath(__file__))
W, HOOK, FAKE, CHECK = (os.path.join(HERE, f) for f in ("worker.py", "state_hook.py", "fake_claude.py", "watch_check.py"))
TMP = tempfile.mkdtemp(prefix="dregr-")
HOME = os.path.join(TMP, "home")
DISP = os.path.join(TMP, "dispatch-home")
os.makedirs(os.path.join(DISP, "dispatch"))
TAG = "dregr" + uuid.uuid4().hex[:12]  # in the command line of everything a case leaves running
test_tmux.private_server(TAG)
ENV = dict(os.environ, HOME=HOME, TMPDIR=TMP, DISPATCH_WATCH_EVERY="1")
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


def w(*a, inp=None, timeout=60, cwd=None):
    r = subprocess.run([sys.executable, "-B", W, *a], capture_output=True, text=True, env=ENV, input=inp, timeout=timeout, cwd=cwd)
    try:
        return r.returncode, json.JSONDecoder().raw_decode(r.stdout)[0]
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def ask(p, msg):
    return w("ask", p, "--from", "test", "--b64", __import__("base64").b64encode(msg.encode()).decode())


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
    ask(p, "INNER")
    d = until(p, lambda d: d["state"] == "busy")
    time.sleep(1)
    assert status(p)["state"] == "busy", "inner Stop must not end the outer turn"
    assert [e["event"] for e in events(20)] == ["end"]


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


@case('guessing a pane without the hook from its screen', '', 'pane with no state file → unknown')
def r_nohook():
    p = open_pane("nohook"); settle()
    pane = tm("display", "-p", "-t", p, "#{pane_id}").lstrip("%")
    os.rename(os.path.join(HOME, ".claude/dispatch-state", pane + ".json"), os.path.join(TMP, "moved.json"))
    try:
        assert status(p)["state"] == "unknown"
    finally:
        os.rename(os.path.join(TMP, "moved.json"), os.path.join(HOME, ".claude/dispatch-state", pane + ".json"))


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
        f.write(json.dumps({"payload": {"rate_limits": {"primary": rl(1.0, 300, time.time() - 5), "secondary": rl(9.0, 10080, time.time() + 9)}}}) + "\n")
        f.write(json.dumps({"timestamp": "2026-12-21T07:32:43.510Z", "payload": {"rate_limits": {"primary": rl(72.4, 300, time.time() + 99), "secondary": rl(5.0, 43200, time.time() - 1)}}}) + "\n")
    try:
        d = status(p)
        assert d["codex"] == [] and [c["id"] for c in d["codex_log"]] == ["r-new", "r-old"], d   # the box goes at once, the record stays
        assert [(u["name"], u["pct"], u["at"]) for u in d["codex_usage"]] == [("5h", 72, 1797838363.51)], d["codex_usage"]  # the last line wins, a past reset is dropped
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


@case('dispatch picked for the user and left no ledger line or notice', 'approvals picked under "do it yourself" left no ledger line', 'PERM → choose: no ledger, empty ledger, closed delegation → note; a user decision line or an open delegation (group name) → no note')
def r_picked_note():
    p = open_pane("pick"); settle()
    log = os.path.join(DISP, "dispatch", "log.md")
    with open(os.path.join(DISP, "dispatch", "board.json")) as f:
        b = json.load(f)
    b["groups"] = [{"name": "group a", "workers": ["pick"]}]
    with open(os.path.join(DISP, "dispatch", "board.json"), "w") as f:
        json.dump(b, f)
    now = time.strftime("%Y-%m-%d %H:%M")
    for ledger, cwd, want in [(None, TMP, True), ("", DISP, True),
                              (f"- {now} · dispatch · decided: approval screen → 1\n", DISP, False),
                              (f"- {now} · dispatch · decided: approval screen → 1 (why: the user approved it earlier)\n", DISP, True),
                              (f"- {now} · dispatch · note: delegated: group a · deploy — approval screens are the dispatch's\n", DISP, False),
                              (f"- {now} · dispatch · note: delegated: pick · deploy — scope\n- {now} · dispatch · note: delegation done: pick · deploy\n", DISP, True)]:
        if ledger is not None:
            with open(log, "w") as f:
                f.write(ledger)
        ask(p, "PERM"); until(p, lambda d: d["state"] == "menu")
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
    fr = {"json": json, "os": os, "STATE_DIR": os.path.join(HOME, ".claude/dispatch-state"),
          "tm": lambda *a: subprocess.run(["tmux", *a], capture_output=True, text=True, check=True).stdout}
    exec(src[src.index("def peek("):src.index("def watching(")], fr)
    got = fr["peek"]([p, "nope:0.0"])
    assert got[p][0] == "menu" and got["nope:0.0"] is None, got
    # the looks fall on the clock's marks: a watch with a 2 s step sleeps to an even second, whenever it was started
    slept = []
    fr2 = {"time": type("T", (), {"time": staticmethod(lambda: 1000.7), "sleep": staticmethod(lambda x: (slept.append(x), (_ for _ in ()).throw(KeyboardInterrupt))[0])})}
    step = 2
    try:
        exec("time.sleep(step - time.time() % step + 0.02)", dict(fr2, step=step))
    except KeyboardInterrupt:
        pass
    assert abs(slept[0] - 1.32) < 1e-6 and "time.sleep(fast - time.time() % fast + 0.02)" in src, slept


@case('a missing tmux pane died with ValueError', '', 'status · ask on a missing pane → no such pane error')
def r_no_pane():
    for cmd in (["status"], ["ask", "--from", "t"]):
        code, r = w(cmd[0], f"dregr-none-{TAG}:0.0", *cmd[1:], inp="x")
        assert code == 2 and r.get("error", "").startswith("no such pane"), r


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
