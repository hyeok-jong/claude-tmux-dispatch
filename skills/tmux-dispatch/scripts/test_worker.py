"""Self-checks for worker.py on real Claude Code screens and transcripts. Run: python3 test_worker.py (no tmux needed)."""
import re, pathlib
src = pathlib.Path(__file__).with_name("worker.py").read_text()
ns = {"re": re}
exec(src[src.index("def plain_options"):src.index("def state(t):")], ns)
po = ns["plain_options"]

echo = ["❯ [dispatch · laptop · demo-master · 2026-01-05 15:58 UTC+0000 ·", "  Compute the merged threshold, please.", "▔▔▔▔"]
account = echo + ["  This session belongs to another account", "  Started as    a@example.com", "  Logged in as  b@example.com",
                  "  ❯ Exit Claude Code", "    Change login", "    Copy to b@example.com and continue",
                  "    Continue, and don't ask again", "", "", "  enter to confirm · esc to exit"]
confirm = echo + ["  Copy this session to b@example.com?", "  Continuing this conversation in a new account shares its history.",
                  "    Continue", "  ❯ Go Back", "  enter to confirm · esc to cancel"]

o = po(account)
assert len(o) == 4 and "Exit" in o[0] and "❯" in o[0], o          # the echoed `❯ [dispatch` is not the list
o = po(confirm)
assert len(o) == 2 and "Continue" in o[0] and "❯" in o[1], o      # cursor opens on the 2nd line
trust = [" Security guide", "", " ❯ No, exit", "   Yes, I trust this folder", "", " enter to confirm · esc to cancel"]
o = po(echo + trust)
assert len(o) == 2 and "No, exit" in o[0] and "Yes" in o[1], o     # real folder-trust screen: cursor at 1 space, options at 3
assert po(echo + ["  plain text, no menu"]) == []
# a reply that quotes such a screen is no question: the input box is drawn below it (an idle worker was read as menu)
quoted = confirm + ["● That screen comes up when the account changes.", "─" * 40, "❯ ", "─" * 40, "  ⏵⏵ auto mode on"]
assert po(quoted) == [], po(quoted)
assert len(po(confirm + ["─" * 40])) == len(po(confirm)) > 0        # a rule under it alone is no input box: still a question
o = po(quoted + trust)
assert len(o) == 2 and "No, exit" in o[0], o                       # the real screen under a quoted one: the last hint counts
print("ok")

# wait --id: the reply is the turn after the message is read, not the turn running when it was queued
import atexit, json, os, shutil, tempfile, types
_mkdtemp = tempfile.mkdtemp
def _mk(*a, **kw):  # every folder made below goes when the run ends: they piled up in $TMPDIR
    d = _mkdtemp(*a, **kw)
    atexit.register(shutil.rmtree, d, True)
    return d
tempfile.mkdtemp = _mk
csrc = src[src.index("def convo("):src.index("def interrupted_after(")]  # which record is the pane's: used by wait, doing, hooked
wsrc = csrc + src[src.index("def wait("):src.index("ap = argparse.ArgumentParser()")]
class Done(Exception): pass
def run_wait(lines):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "s.jsonl"), "w") as f:
        f.write("\n".join(json.dumps(x) for x in lines) + "\n")
    def out(x, code=0): raise Done(x)
    w = {"glob": __import__("glob"), "os": os, "json": json, "time": __import__("time"), "out": out,
         "projdir": lambda t, n=None: d, "noted": lambda t: {}, "hooked": lambda t: None, "state": lambda t: ("busy", []), "screen": lambda t, n: [], "brief": lambda x: {"summary": x}}
    exec(wsrc, w)
    try:
        w["wait"]("p", "abcd1234", 5, 0)
    except Done as e:
        return e.args[0]
say = lambda t: {"type": "assistant", "message": {"id": t, "content": [{"type": "text", "text": t}]}}
end = {"type": "system", "subtype": "turn_duration"}
msg = "[dispatch · #abcd1234] do it"
queued = [{"type": "queue-operation", "operation": "enqueue", "content": msg}, say("old reply"), end,
          {"type": "user", "message": {"role": "user", "content": msg}}, say("new reply"), end]
assert run_wait(queued)["summary"] == "new reply"
merged = [say("working"), {"type": "queue-operation", "operation": "enqueue", "content": msg},
          {"type": "attachment", "attachment": {"type": "queued_command", "prompt": msg}}, say("merged reply"), end]
assert run_wait(merged)["summary"] == "merged reply"
idle = [{"type": "user", "message": {"role": "user", "content": msg}}, say("idle reply"), end]
assert run_wait(idle)["summary"] == "idle reply"
print("wait ok")

# usage: "<5h %> <reset> <week %> <reset> <written>" in the pane's config folder; a limit past its reset is dropped
usrc = src[src.index("USAGE_FILE ="):src.index("def screen(")]
for line, want in [("78 2000 25 3000 900", {"five": 78, "five_reset": 2000.0, "week": 25, "week_reset": 3000.0, "at": 900.0}),
                   ("78 500 25 3000 900", {"week": 25, "week_reset": 3000.0, "at": 900.0}),   # 5h already reset
                   ("- - 52 3000 900", {"week": 52, "week_reset": 3000.0, "at": 900.0}),
                   ("garbage", {})]:
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "dispatch-usage"), "w").write(line)
        ns = {"re": re, "os": os, "time": types.SimpleNamespace(time=lambda: 1000), "open": open, "noted": lambda t: {"config": d}}
        exec(usrc, ns)
        got = ns["usage"]("p")
        assert got == want, (line, got)
# two logins on one machine: a pane reads the file of its own config folder, ~/.claude when its hook noted none
with tempfile.TemporaryDirectory() as d:
    for folder, line in ((".claude", "11 2000 12 3000 900"), (".claude-two", "21 2000 22 3000 900")):
        os.makedirs(os.path.join(d, folder))
        open(os.path.join(d, folder, "dispatch-usage"), "w").write(line)
    home, os.environ["HOME"] = os.environ.get("HOME"), d
    try:
        ns["noted"] = lambda t: {"config": os.path.join(d, ".claude-two")}
        assert ns["usage"]("p")["five"] == 21, ns["usage"]("p")
        ns["noted"] = lambda t: {}
        assert ns["usage"]("p")["five"] == 11, ns["usage"]("p")
    finally:
        os.environ["HOME"] = home
print("ok usage")

# pending_input: a queued message leaves only the "Press up to edit queued messages" hint in the box
psrc = src[src.index("def pending_text("):src.index("def paste(")]
rule = "─" * 40
for box, want in [("❯ Press up to edit queued messages", False), ("❯ ", False), ("❯ [dispatch · x · #ab12] still here", True)]:
    ns = {"re": re, "tm": lambda *a, box=box: "\n".join(["  ⎿  Queued · ctrl+x ctrl+s to send now", rule, box, rule, "  ⏵⏵ auto mode on"])}
    exec(psrc, ns)
    assert ns["pending_input"]("p") is want, (box, want)
titled = "─" * 30 + " [dispatch · laptop · demo-master · 2026-01-05 02:35 UTC+0000 · #1a2b3c4d] ( (Branch 3) ─"
ns = {"re": re, "tm": lambda *a: "\n".join(["✻ Bloviating… (2m 10s)", rule, "cost", "$1.20", "last $0.10", "", titled, "❯ ", rule, "  ⏵⏵ auto mode on"])}
exec(psrc, ns)
assert ns["pending_input"]("p") is False                         # a titled rule above the box is a rule
# dim text in the box is Claude's own hint, not unsent text (the codes are capture-pane -e of 2.1.352)
grey, dim, off = "\x1b[38;5;244m", "\x1b[2m", "\x1b[0m"
for box, want in [(f'\x1b[39m❯\xa0{dim}Try "refactor <filepath>"{off}', False),        # the placeholder of a new window
                  (f"\x1b[39m❯\xa0{dim}Where were we?\n  second line{off}", False),            # a suggestion over two lines: dim stays on
                  ("\x1b[39m❯\xa0[dispatch · x · #ab12] still here", True),
                  ("\x1b[39m❯\xa0\x1b[38;2;2;2;2mtyped in a colour\x1b[39m", True),     # a colour's own numbers are not the dim attribute
                  (f"\x1b[39m❯\xa0typed {dim}and a ghost ending{off}", True)]:
    for line in (f"{grey}\x1b[49m{rule}", f"{dim}{rule}{off}"):                         # the rules count even if drawn dim
        ns = {"re": re, "tm": lambda *a, box=box, line=line: "\n".join([line, box, line, "\x1b[39m  ⏵⏵ auto mode on"])}
        exec(psrc, ns)
        assert ns["pending_input"]("p") is want, (box, line, want)
# clear_input: Ctrl-U takes one line per press and a tall box shows only its last lines under "↑ N more" (seen on 2.1.352),
# so it presses until the box reads empty (one press left the rest, and "/exit" or the next request went in after it)
left = [f"[dispatch · x · #ab12] line {i}" for i in range(60)]
def tm_box(*a):
    if a[0] == "send-keys":
        del left[len(left) - min(len(left), a.count("C-u")):]
        return ""
    shown = left[-20:]
    top = rule if len(left) <= 20 else "─── ↑ %d more " % (len(left) - 20) + rule
    return "\n".join([top, *(["❯ " + shown[0]] + ["  " + l for l in shown[1:]] if shown else ["❯ "]), rule, "  ⏵⏵ auto mode on"])
ns = {"re": re, "tm": tm_box, "time": types.SimpleNamespace(sleep=lambda x: None)}
exec(psrc, ns)
assert "line 40" in ns["pending_text"]("p") and "line 39" not in ns["pending_text"]("p")   # only what is on screen
assert ns["clear_input"]("p") is True and left == [] and ns["pending_text"]("p") == ""
presses = []
ns = {"re": re, "time": types.SimpleNamespace(sleep=lambda x: None),   # text the presses take nothing from (a hint read as typed): given up at once
      "tm": lambda *a: presses.append(a) if a[0] == "send-keys" else "\n".join([rule, '❯ Try "fix lint errors"', rule])}
exec(psrc, ns)
assert ns["clear_input"]("p") is False and len(presses) == 1, presses
print("ok pending")

# probe: the pane's name goes into the SSH command quoted (unquoted, "a b:0.0; id" is two commands to the remote shell)
import shlex
calls = []
pn = {"sys": __import__("sys"), "json": json, "shlex": shlex,
      "subprocess": types.SimpleNamespace(run=lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(stdout='{"state": "idle"}'))}
exec(src[src.index("def probe("):src.index("def peek(")], pn)
assert pn["probe"]({"host": "gpu", "pane": "a b:0.0; id"}, __file__) == {"state": "idle"}
assert shlex.split(calls[-1][-1]) == ["python3", "-", "status", "a b:0.0; id"], calls[-1]
assert calls[-1][-1].endswith("python3 - status 'a b:0.0; id'") and pn["probe"]({"host": "gpu", "pane": "demo:0.0"}, __file__) and calls[-1][-1] == "python3 - status demo:0.0"
# the docker name and the host too: board.json's words reach a remote shell and ssh's own options
pn["probe"]({"host": "-oProxyCommand=evil", "docker": "box; id", "pane": "w:0.0"}, __file__)
assert calls[-1][-3:-1] == ["--", "-oProxyCommand=evil"] and shlex.split(calls[-1][-1])[:4] == ["docker", "exec", "-i", "box; id"], calls[-1]
print("ok probe quoting")

# must_be_claude: the program is Claude, not a command line that mentions it
cc = {"re": re, "os": os}
exec(src[src.index("def claude_cmd("):src.index("def must_be_claude(")], cc)
for args, want in [("claude", True), ("claude --model claude-opus-5-5 --effort xhigh", True), ("/opt/homebrew/Caskroom/claude-code/2.1.352/claude", True),
                   ("/home/u/.local/share/claude/versions/2.1.352 --resume", True), ("node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js", True),
                   ("/x/bin/python3 /t/scripts/fake_claude.py", True),
                   ("claude.exe", True), ("claude-mem serve", False), ("/usr/local/bin/claude-monitor --watch", False),
                   ("vim claude-notes.md", False), ("tail -f /home/u/.claude/x.log", False), ("-zsh", False), ("", False),
                   ("python3 /home/u/.claude/skills/tmux-dispatch/scripts/worker.py watch /p", False), ("python3 -c import time; time.sleep(60) claude-notes.md", False)]:
    assert cc["claude_cmd"](args) is want, (args, want)
print("ok claude_cmd")

# watch: what counts as news for master — numbers from the worker's hook
fr = {"json": json, "time": __import__("time")}
exec(src[src.index("def news("):src.index("def probe(")], fr)
f = fr["news"]
idle = {"state": "idle", "reply": "done", "bg": 0, "turn": 3, "done": 3, "ask": 1, "by": "dispatch"}
ev, base = f(None, idle)
assert ev is None and base["turn"] == 3                          # first sight: baseline only
assert f(base, idle) == (None, base)                              # same turn again: nothing new
ev, k = f(base, {**idle, "turn": 4, "done": 4})
assert ev == "end" and f(k, {**idle, "turn": 4, "done": 4})[0] is None   # new turn ended: once, even when dispatch asked it
assert f(base, {**idle, "state": "busy", "turn": 4})[0] is None  # working: nothing
assert f(base, {**idle, "turn": 4, "done": 4, "bg": 2})[0] == "end"  # its own shells still running: the turn is told anyway
assert f(base, {**idle, "turn": 4, "done": 4, "reply": "done"})[0] == "end"  # same reply text, new turn: told (text no longer decides)
m = f(base, {**idle, "state": "menu", "ask": 2})
assert m[0] == "menu" and f(m[1], {**idle, "state": "menu", "ask": 2})[0] is None  # a question: once
old = {"state": "idle", "reply": "old hook reply", "bg": 0}                   # a machine with an older hook: no numbers
assert f(f(None, old)[1], {**old, "reply": "new reply"})[0] == "end"
assert f(None, idle)[0] is None and f("idle:3:x", idle)[0] is None  # an old watch.json string: baseline again
# another conversation in the pane (the hook's "since" changed: a new window under the same name, /clear): the numbers seen are
# dropped, so its end is told even when it has the number already seen
b1 = f(None, {**idle, "since": 1})[1]
assert f(b1, {**idle, "since": 2})[0] == "end"
ev, k = f(b1, {**idle, "since": 2, "turn": 0, "done": 0, "ask": 0})
assert ev is None and f(k, {**idle, "since": 2, "turn": 1, "done": 1, "ask": 0})[0] == "end"
assert f(b1, {**idle, "since": 2, "state": "menu", "turn": 1, "done": 0, "ask": 1})[0] == "menu"
assert f(base, {**idle, "turn": 0, "done": 0})[0] is None       # numbers went down without "since" (a hook before it): no end of nothing
# several turns ended between two looks: each is told, the oldest first, from the hook's list of ends. Only the newest was
# told, and a dispatch request's end was lost when the worker woke by itself right after it
ends = [{"n": 3, "by": "user", "id": None}, {"n": 4, "by": "dispatch", "id": "aa"}, {"n": 5, "by": "dispatch", "id": "bb"}, {"n": 6, "by": "self", "id": None}]
six = {**idle, "turn": 6, "done": 6, "by": "self", "ends": ends}
ev, k4 = f(base, six)
assert ev == "end" and k4["turn"] == 4, k4
ev, k5 = f(k4, six)
assert ev == "end" and k5["turn"] == 5, k5
ev, k6 = f(k5, six)
assert ev == "end" and k6["turn"] == 6 and f(k6, six)[0] is None, k6
assert f(base, {**six, "ends": ends[-1:]})[1]["turn"] == 6      # an end the hook no longer lists (or a hook before the list): the newest only, as before
assert f(base, {**six, "state": "busy", "turn": 7})[0] is None   # working again: told when it is idle, as before
# Codex: every end once, also a run that started and ended between two looks 
cxl = lambda *ids, at="2999-01-01T00:00:00Z": [{"id": i, "title": "t" + i, "ended": at} for i in ids]
k = f(None, {**idle, "codex": [{"id": "a", "title": "ta"}], "codex_log": cxl("old")})[1]
assert f(k, {**idle, "codex_log": cxl("old")})[0] is None          # a done run seen first is no news; "a" is in neither list for a moment: not ended
ev, k = f(f(k, {**idle, "codex_log": cxl("old")})[1], {**idle, "codex_log": cxl("b", "a", "old")})
assert ev == "codex" and k["codex_told"] == ["old", "b", "a"]        # the one it saw running and the one it never did
assert f(k, {**idle, "codex_log": cxl("b", "a", "old")})[0] is None and f(k, {**idle, "codex_log": cxl("x", at="2026-01-01T00:00:00Z")})[0] is None  # once; an old conversation resumed: silent
was = {"turn": 3, "ask": 1, "job": None, "codex": {"a": "ta"}}       # watch.json from before codex_told
ev, k = f(was, {**idle, "codex_log": cxl("a", "z", at="2026-01-01T00:00:00Z")})
assert ev == "codex" and k["codex_told"] == ["a"] and f(k, {**idle, "codex_log": cxl("a", "z", at="2026-01-01T00:00:00Z")})[0] is None
print("ok watch")

# Still running: a job left running outside Claude (nohup training)
jn = {"re": re, "os": os}
exec(src[src.index("JOB = "):src.index("def out(")], jn)
live = jn["job"]("Training started.\n`Still running: pid=%d · model training · 14:30`\n\nSummary:\nTraining started." % os.getpid())
assert live == {"where": "pid=%d" % os.getpid(), "pid": os.getpid(), "what": "model training", "eta": "14:30", "alive": True}, live
assert jn["job"]("Still running: pid=999999999 · eval · 09:00")["alive"] is False
assert jn["job"]("no line") == {}
t5 = {**idle, "turn": 5, "done": 5, "job": live}
ev, k = f(base, t5)
assert ev == "end" and k["job"] == "pid=%d" % os.getpid()        # the turn that left a job running: told now, job remembered
assert f(k, t5)[0] is None                                        # job still running: nothing more
gone = {**t5, "job": {**live, "alive": False}}
ev, k2 = f(k, gone)
assert ev == "job" and f(k2, gone)[0] is None                     # job ended: told once (dispatch's request too)
two = jn["job"]("Still running: pid=999999999 · old job · 01:00\nStill running: gpu-box:pid=4242 · rsync results back · 06:10")
assert two == {"where": "gpu-box:pid=4242", "what": "rsync results back", "eta": "06:10", "alive": None}, two  # last line wins; elsewhere: unchecked
assert jn["job"]("Still running: ~/logs/dl.log · data download · 07:00")["alive"] is None                 # a log path: unchecked
ev, k = f(base, {**t5, "job": two})
assert ev == "end" and k["job"] == "gpu-box:pid=4242"            # unchecked job elsewhere: the turn is still told
auto = {**t5, "job": {"where": "pid=7", "what": "python train.py", "alive": True, "auto": True}}
k = f(base, auto)[1]
ev, k = f(k, {**t5, "job": {}})
assert ev == "job" and f(k, {**t5, "job": {}})[0] is None          # an auto-found job vanished: told once
print("ok job")

# one line on what a Codex run did: its last Summary line, else the first sentence that is no heading
cn = {"re": re}
exec(src[src.index("def codex_did("):src.index("def codex(sid)")], cn)
did = cn["codex_did"]
assert did("Summary: first\n\nbody\n- **Summary:** fixed the second one\n") == "fixed the second one"
assert did("# Codex Review\n\nTarget: working tree diff\nVerdict: ok\n\nThe change is fine. More text.\n") == "The change is fine."
assert did("### F1\n\n- **Severity:** Medium\n\n```python\nx = [...]\nrun(). ok\n```\n**Problem:** It rounds first. Then\n") == "Problem: It rounds first."
assert did("## Confirmed errors\n\nNone found.\n") == "None found." and did("") == "" and did("no summary here\n") == "no summary here"
print("ok codex did")

# detached: a process left running from the conversation carries its CLAUDE_CODE_SESSION_ID
import subprocess, sys, time as _t
dn = {"re": re, "os": os, "subprocess": subprocess, "functools": __import__("functools")}
exec(src[src.index("def secs("):src.index("def stalled(")] + src[src.index("def detached("):src.index("def jobs(")], dn)
sid = "test-" + os.urandom(4).hex()
nap = [sys.executable, "-c", "import time; time.sleep(60)", sid]   # python, not /bin/sleep: a Mac hides a system binary's env
subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *nap], env={**os.environ, "CLAUDE_CODE_SESSION_ID": sid})
_t.sleep(1)
got = dn["detached"](sid, os.getpid(), dn["ps_rows"]())
assert len(got) == 1 and sid in got[0][1], got                     # nohup'd, reparented: caught
os.kill(got[0][0], 15)
# a hook's detached helper (a helper started at Stop) carries the sid too but is no job (it woke the master twice)
hooknap = [sys.executable, "-c", "import time; time.sleep(60)", "/p/.claude/hooks/after_turn.py", "--worker", sid]
subprocess.run(["sh", "-c", 'nohup "$@" >/dev/null 2>&1 &', "sh", *hooknap], env={**os.environ, "CLAUDE_CODE_SESSION_ID": sid})
_t.sleep(1)
hp = [int(l.split()[0]) for l in subprocess.run(["pgrep", "-f", "after_turn.py --worker " + sid], capture_output=True, text=True).stdout.split()]
try:
    assert hp and dn["detached"](sid, os.getpid(), dn["ps_rows"]()) == [], hp
finally:
    for x in hp:
        os.kill(x, 15)
print("ok detached hook helper")
import test_tmux
test_tmux.private_server()  # not the user's list; already up with a clean env, so the session below does not get sid from it
subprocess.run(["tmux", "new-session", "-d", "-s", sid, *nap], env={**os.environ, "CLAUDE_CODE_SESSION_ID": sid}, check=True)
_t.sleep(1)
tpid = int(subprocess.run(["tmux", "display", "-p", "-t", sid, "#{pane_pid}"], capture_output=True, text=True).stdout)
try:
    assert dn["detached"](sid, os.getpid(), dn["ps_rows"]()) == []  # tmux new-session: env from the tmux server, not caught
    assert jn["job"]("Still running: pid=%d · eval · 09:00" % tpid)["alive"] is True   # ...so only the Still running line shows it
finally:
    subprocess.run(["tmux", "kill-session", "-t", sid])
print("ok detached")

# a worker's AskUserQuestion screen reads as menu (real screen)
sn = {"re": re, "MENU": re.compile(r"^\s*❯\s*\d+\.\s"), "screen": lambda t: ask_screen, "os": os, "json": json, "glob": __import__("glob"), "datetime": __import__("datetime"), "hooked": lambda t: None}
exec(src[src.index("def plain_options"):src.index("def bg(")], sn)
ask_screen = ['──────────────────────────────────────────────────────────────────────────────',
          '  Ask · Pick a fruit',
          '  Apple or pear?',
          '  ❯ 1. Apple (Recommended)',
          '       Pick the apple.',
          '    2. Pear',
          '       Pick the pear.',
          '    3. Type something else',
          '  ↑/↓ to navigate · enter to select · esc to cancel']
assert sn["state"]("p")[0] == "unknown", sn["state"]("p")        # no hook in that pane: no screen guess
sn["hooked"] = lambda t: {"state": "menu"}
assert sn["state"]("p")[0] == "menu"                               # the hook says it
print("ok no screen guess")


# hooks: the worker's Claude writes its state; a question is not in the transcript until answered
import subprocess, sys, time as _t, datetime as _dt
home = tempfile.mkdtemp()
hk = {"os": os, "json": json, "glob": __import__("glob"), "datetime": _dt, "time": _t}
HOOK = pathlib.Path(__file__).with_name("state_hook.py").read_text()
def fire(ev, **kw):
    env = dict(os.environ, HOME=home, TMUX_PANE="%7"); env.pop("TMUX", None)  # run from a tmux server of its own, the file's name carries its tag
    subprocess.run([sys.executable, "-c", HOOK], input=json.dumps({"hook_event_name": ev, "session_id": "s1", **kw}),
                   text=True, env=env, check=True)
    return json.load(open(os.path.join(home, ".claude/dispatch-state/7.json")))
two = [{"question": "Format?", "options": [{"label": "A"}, {"label": "B"}]}, {"question": "Cohort?", "options": [{"label": "C"}, {"label": "D"}]}]
assert fire("UserPromptSubmit")["state"] == "busy"
q = fire("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": two})
assert q["state"] == "menu" and len(q["questions"]) == 2, q                    # a two-tab form
n = fire("Notification", notification_type="permission_prompt", message="Claude needs your permission")
assert n["state"] == "menu" and n["questions"] == two, n                         # its notice keeps the questions
assert fire("PostToolUse", tool_name="AskUserQuestion")["state"] == "busy"       # answered
assert "questions" not in fire("Notification", notification_type="permission_prompt")  # a plain permission prompt
assert fire("Stop")["state"] == "idle"
fire("Notification", notification_type="idle_prompt")                            # other notices change nothing
assert json.load(open(os.path.join(home, ".claude/dispatch-state/7.json")))["state"] == "idle"
env = dict(os.environ, HOME=home); env.pop("TMUX_PANE", None)
subprocess.run([sys.executable, "-c", HOOK], input='{"hook_event_name":"Stop"}', text=True, env=env, check=True)  # no tmux: no-op
# the hook lists who asked each of the last turns that ended, for watch
home = tempfile.mkdtemp()
for i in range(10):
    fire("UserPromptSubmit", prompt="x"); st = fire("Stop")
assert [x["n"] for x in st["ends"]] == list(range(3, 11)) and st["ends"][-1] == {"n": 10, "by": "user", "id": None}, st["ends"]
assert "ends" not in fire("SessionStart", session_id="s2")       # another conversation in the pane: its numbers start again
# a prompt that comes while a turn is open (queued, then read into the running turn): no Stop ever comes for the turn before
# it, so that turn's by/id are listed with the next end
fire("UserPromptSubmit", prompt="first"); fire("UserPromptSubmit", prompt="second, read into the first's turn")
st = fire("Stop")
assert [x["n"] for x in st["ends"]] == [1, 2] and "merged" not in st, st
# a tmux server other than the usual one has files of its own: each numbers its panes from %0, and two servers wrote over
# each other's. worker.py and the panel's info.py name the file as the hook does.
sf = {"os": os, "zlib": __import__("zlib"), "STATE_DIR": os.path.join(home, ".claude/dispatch-state")}
exec(src[src.index("def state_file("):src.index("def noted(")], sf)
usual, other = "/tmp/tmux-%d/default" % os.getuid(), "/tmp/elsewhere/tmux-%d/default" % os.getuid()
for sock in (usual, other):
    env = dict(os.environ, HOME=home, TMUX_PANE="%7", TMUX=sock + ",1,0")
    subprocess.run([sys.executable, "-c", HOOK], input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": sock}), text=True, env=env, check=True)
    assert json.load(open(sf["state_file"]("%7", sock)))["sid"] == sock, sock
assert sf["state_file"]("%7", usual).endswith("/7.json") and re.search(r"/7-[0-9a-f]{8}\.sent$", sf["state_file"]("%7", other, ".sent"))
assert sf["state_file"]("%7", "") == sf["state_file"]("%7", usual)                 # a tmux too old to tell its socket: the plain name
assert '"-%08x" % zlib.crc32(sock.encode())' in pathlib.Path(__file__).parent.joinpath("..", "board", "assets", "info.py").read_text()
# install.sh puts the state hook on StopFailure too: a turn cut by a usage limit gets no Stop.
# Only where install.sh sits three folders up (the repository)
inst = pathlib.Path(__file__).resolve().parents[3] / "install.sh"
assert not inst.exists() or re.search(r'\("StopFailure", None, "state_hook\.py"\)', inst.read_text(encoding="utf-8"))
# a turn's Stop and a background subagent's tool hook at the same moment: both read "open" and the tool's "busy" landed on
# the finished turn . One hook of a pane at a time now, from reading the file to writing it.
env = dict(os.environ, HOME=home, TMUX_PANE="%9"); env.pop("TMUX", None)
busy_again = 0
for i in range(20):
    subprocess.run([sys.executable, "-c", HOOK], input=json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "s1"}), text=True, env=env, check=True)
    ps = [subprocess.Popen([sys.executable, "-c", HOOK], stdin=subprocess.PIPE, text=True, env=env) for _ in range(2)]
    _t.sleep(0.25)  # both wait for their input: fed together, they run at the same moment
    for x, e in zip(ps, ({"hook_event_name": "PostToolUse", "tool_name": "Bash", "agent_id": "a1"}, {"hook_event_name": "Stop"})):
        x.stdin.write(json.dumps({**e, "session_id": "s1"})); x.stdin.close()
    assert not any(x.wait() for x in ps)
    busy_again += json.load(open(os.path.join(home, ".claude/dispatch-state/9.json")))["state"] != "idle"
assert busy_again == 0, f"{busy_again} of 20 finished turns read busy again"
print("ok hook")

# hooked(): Esc runs no hook, the transcript's interrupt line after the hook's time ends menu/busy (tested on a real pane)
tr = tempfile.mkdtemp()
ns2 = dict(hk, tm=lambda *x: "%7", projdir=lambda t, n=None: tr, STATE_DIR=os.path.join(home, ".claude/dispatch-state"), zlib=__import__("zlib"))
exec(src[src.index("def state_file("):src.index("def plain_options")], ns2)
fire("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": two})
assert ns2["hooked"]("p")["state"] == "menu"
at = json.load(open(os.path.join(home, ".claude/dispatch-state/7.json")))["at"]
iso = lambda x: _dt.datetime.fromtimestamp(x, _dt.timezone.utc).isoformat().replace("+00:00", "Z")
with open(os.path.join(tr, "a.jsonl"), "w") as f:
    f.write(json.dumps({"type": "user", "timestamp": iso(at - 60), "message": {"content": "[Request interrupted by user]"}}) + "\n")
assert ns2["hooked"]("p")["state"] == "menu"                                     # an older interrupt does not count
with open(os.path.join(tr, "a.jsonl"), "a") as f:
    f.write(json.dumps({"type": "user", "timestamp": iso(at + 5), "message": {"content": "[Request interrupted by user for tool use]"}}) + "\n")
assert ns2["hooked"]("p")["state"] == "idle"
ns2["tm"] = lambda *x: "%8"
assert ns2["hooked"]("p") is None                                                # no hook in that pane: screen guess
print("ok hooked")



# watch on a wrong folder ends at once with an error, not a silent day-long sleep
import tempfile as _tf, time as _tw
bad = os.path.join(_tf.mkdtemp(), "dispatch")
t0 = _tw.time()
r = subprocess.run([sys.executable, "-B", str(pathlib.Path(__file__).with_name("worker.py")), "watch", bad, "--timeout", "60"], capture_output=True, text=True, timeout=30)
assert r.returncode != 0 and "board.json" in r.stdout and _tw.time() - t0 < 10, (r.returncode, r.stdout, r.stderr)
print("ok watch bad folder")


# the compaction summary is no request: a dispatch turn stays by=dispatch; an indented /clear echo is no request either
import json as _j
dd = {"glob": __import__("glob"), "os": os, "json": _j, "hooked": lambda t: None}
exec(csrc + src[src.index("def doing("):src.index("def wait(")], dd)
td = _tf.mkdtemp()
with open(os.path.join(td, "s.jsonl"), "w") as f:
    for e in [{"type": "user", "message": {"content": "[dispatch · m · p · 01:00 UTC+0900 · #1]\n(Sent by a dispatch Claude on the user's behalf.)\nbuild v36"}},
              {"type": "user", "isCompactSummary": True, "isVisibleInTranscriptOnly": True, "message": {"content": "This session is being continued from a previous conversation that ran out of context."}},
              {"type": "user", "message": {"content": "<command-name>/clear</command-name>\n            <command-message>clear</command-message>"}},
              {"type": "assistant", "message": {"id": "a", "content": [{"type": "text", "text": "done\n\nSummary:\nv36 built"}]}}]:
        f.write(_j.dumps(e, ensure_ascii=False) + "\n")
dd["projdir"] = lambda t, n=None: td; dd["noted"] = lambda t: {}
with open(os.path.join(td, "mine.jsonl"), "w") as f:  # two panes in one folder : the hook's session id picks the record, not the newest
    f.write(_j.dumps({"type": "user", "message": {"content": "my task"}}) + "\n")
os.utime(os.path.join(td, "mine.jsonl"), (1, 1))
dd["hooked"] = lambda t: {"sid": "mine"}
assert dd["doing"]("x")["task"] == "my task" and dd["doing"]("x")["sid"] == "mine"
dd["hooked"] = lambda t: {"sid": "gone"}             # no such record (hook from before a move): the newest, as before
assert dd["doing"]("x")["sid"] == "s"
print("ok own record by session id")
dd["hooked"] = lambda t: None
got = dd["doing"]("x")
assert "by" not in got and got["task"] == "build v36", got   # who asked comes from the hook now
print("ok doing compaction")

# a long record is read line by line, not held whole in memory on every status
import tracemalloc
with open(os.path.join(td, "mine.jsonl"), "a") as f:   # the request at the top, 30 MB after it: the second pass reads from the start
    for _ in range(30_000):
        f.write(_j.dumps({"type": "system", "pad": "x" * 1000}) + "\n")
dd["hooked"] = lambda t: {"sid": "mine"}
tracemalloc.start()
assert dd["doing"]("x")["task"] == "my task"
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
os.remove(os.path.join(td, "mine.jsonl"))
assert peak < 10_000_000, peak
print("ok doing long record")

# picked_note: a ledger line with a wrong time is passed over (choose died after its key was pressed); a decided: line
# naming another worker and not this one is not this question's
pn = {"os": os, "json": _j, "re": re, "datetime": _dt}
exec(src[src.index("PICKED_NOTE ="):src.index("def tm(")], pn)
pd = _tf.mkdtemp(); os.makedirs(os.path.join(pd, "dispatch"))
with open(os.path.join(pd, "dispatch", "board.json"), "w") as f:
    _j.dump({"workers": [{"name": "w1", "pane": "p"}, {"name": "w2", "pane": "q"}]}, f)
asked = _dt.datetime(2026, 12, 24, 10, 5, 30).timestamp()   # the ledger time is local
def noted_(line):
    with open(os.path.join(pd, "dispatch", "log.md"), "w", encoding="utf-8") as f:
        f.write(line + "\n")
    cwd = os.getcwd(); os.chdir(pd)
    try:
        return "note" in pn["picked_note"]("p", asked)
    finally:
        os.chdir(cwd)
for line, want in [("- 2026-12-24 24:10 · dispatch · decided: approval → 1", True),
                   ("- 2026-12-24 10:05 · dispatch · decided: approval → 1", False),
                   ("- 2026-12-24 10:05 · dispatch · decided: w2 deploy → 1", True),
                   ("- 2026-12-24 10:05 · dispatch · decided: w1 deploy, w2 later → 1", False)]:
    assert noted_(line) is want, line
print("ok picked_note")
