"""python3 test_server.py — the web board's guards (Host, bad state file) and what it serves."""
import atexit, json, os, re, shutil, sys, tempfile, threading, urllib.request
from http.server import ThreadingHTTPServer

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server

folder = tempfile.mkdtemp()
atexit.register(shutil.rmtree, folder, True)
os.makedirs(os.path.join(folder, "dispatch"))
state = os.path.join(folder, "dispatch", "board-state.json")
open(state, "w").write("[1, 2]")  # not an object
srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(folder))
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


def req(path, body=None, host=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body and json.dumps(body).encode(),
                               headers={"Content-Type": "application/json", **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read() or b"{}") if path.startswith("/api") else None
    except urllib.error.HTTPError as e:
        return e.code, None


assert req("/api/state?t=1") == (200, {}), req("/api/state?t=1")

# the panel's port check (register.tsx FREE_PORT), run as the Web button runs it: a port whose server answered a request and
# closed is free again at once (a plain bind refused it for ~30 s: off-and-on opened another port),
# a port something listens on is not — also a listener on 0.0.0.0, which a bind with SO_REUSEADDR alone does not see on a Mac
import socket, subprocess
probe = re.search(r"FREE_PORT = `(.*?)`", open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "register.tsx"), encoding="utf-8").read(), re.S).group(1)
free_port = lambda p: int(subprocess.run([sys.executable, "-c", probe.replace("${WEB_PORT}", str(p))], capture_output=True, text=True, timeout=20).stdout)
used = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(folder))
threading.Thread(target=used.serve_forever, daemon=True).start()
p = used.server_address[1]
urllib.request.urlopen(f"http://127.0.0.1:{p}/api/state").read()
assert free_port(p) != p, "a port its server still listens on was taken"
used.shutdown(), used.server_close()
assert free_port(p) == p, "a port just closed was read as in use"
wild = socket.socket()
wild.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
wild.bind(("0.0.0.0", 0)), wild.listen(1)
assert free_port(wild.getsockname()[1]) != wild.getsockname()[1], "a port another program listens on (0.0.0.0) was taken"
wild.close()
held = socket.socket()
held.bind(("127.0.0.1", 0))  # bound, not listening
assert free_port(held.getsockname()[1]) != held.getsockname()[1], "a port another program holds was taken"
held.close()
assert req("/?x=1")[0] == 200
assert req("/api/state", host=f"attacker.example:{port}")[0] == 403
assert req("/api/confirm", {"name": "a", "sig": "x"})[0] == 501   # confirms are gone: no POST at all

# a worker idle with a Still running job, and its board number, reach the page as the pane wrote them
row = {"name": "trainer", "n": 2, "state": "idle", "running": True, "activity": "model training · 14:30 · late?"}
open(state, "w").write(json.dumps({"rows": [row]}))
assert req("/api/state")[1]["rows"] == [row]
page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")).read()
assert "state === 'busy' ? 'Working' : stopped ? 'Stopped' : running ? 'Running' : 'Done'" in page and "r.n ?? i + 1" in page
# a turn cut by a usage limit (or Esc, a hook) is not drawn as Done: the pane's "stopped" reaches the card
assert "stopped: r.stopped" in page and "function card({ name, n, state, running, stopped," in page and ".l-stopped" in page
assert ".lines dt.l-working { color: var(--claude); }" in page and "l-${k.toLowerCase()}" in page
assert "idle: ['Break'" in page and "menu: ['Need!'" in page and "busy: ['Working'" in page   # Claude's badge: WORKING or BREAK
# dispatch's open decisions come through board-state.json and the page shows them on the dispatch card
open(state, "w").write(json.dumps({"rows": [], "decisions": ["eval model"]}))
assert req("/api/state")[1]["decisions"] == ["eval model"]
assert "data.decisions ?? []" in page and "(k === 'menu' ? decisions.length : 0)" in page
# dispatch's open jobs come through board-state.json: Running label, Now line, running count
open(state, "w").write(json.dumps({"rows": [], "jobs": ["fetching checkpoints · 15:40 · late?"]}))
assert req("/api/state")[1]["jobs"] == ["fetching checkpoints · 15:40 · late?"]
assert "data.jobs ?? []" in page and "running: jobs.length > 0" in page and "`${jobs.length} running · ${jobs.join('; ')}`" in page
assert "cards.filter(c => c.running).length + jobs.length" in page
# open delegations come the same way: blue on the worker's card, all of them on dispatch's, a count at the top
dg = [{"who": "w2", "what": "pick the figures", "scope": "colors and order too", "workers": ["w2"]}]
open(state, "w").write(json.dumps({"rows": [], "delegations": dg}))
assert req("/api/state")[1]["delegations"] == dg
assert "(data.delegations ?? []).filter(d => d.workers.includes(r.name))" in page and "dels: data.delegations ?? []" in page and "' delegated')" in page
# a Need! card shows the whole question and its options from the state hook, through board-state.json
qs = [{"header": "Format", "question": "Which format?", "options": [{"label": "Existing CSV", "description": "one row per run"}]}]
open(state, "w").write(json.dumps({"rows": [{"name": "lab-train", "state": "menu", "questions": qs}]}))
assert req("/api/state")[1]["rows"][0]["questions"] == qs
assert "questions: r.questions" in page and "state === 'menu' && questions?.length" in page and "'Question'" in page
qt = page[page.index("const questionText"):page.index("function card(")]
assert "${j + 1}. ${o.label}" in qt and "${i + 1}/${qs.length}" in qt   # same text as the pane's questionText
assert "shells: r.shells" in page and "lines.push(['└ Shells'" in page   # shells left after a reply
# Codex runs: a teal box per run in the worker card, no number; Codex limits beside Claude's
assert "...(codex ?? []).map(c => codexBox(c, codexUsage))" in page and "codexUsage: r.codexUsage" in page and "--t: #14b8a6" in page
cx = page[page.index("const CODEX_TYPE"):page.index("// a question screen")]
assert "`Running · ${" in cx and " min`" in cx
assert "< 30 * 60000 && !closed.includes(c.id)" in cx and "codexShown(codexLog, data.codexClosed).map(c => codexDoneBox(c, codexUsage))" in page and "closeCodex" not in page   # view only
assert "(cu ?? []).map(x => `${x.name} ${x.pct}%${resetText(x.reset)}`)" in page and "${resetText(u.five_reset)}" in page and "${resetText(u.week_reset)}" in page and "top >= 90 ? 'used danger' : top >= 70 ? 'used warn'" in page
# the info rows: pieces split by a faint bar, versions included, no backgrounds or padding to other cards
assert "'\\u00a0│ '" in page and "title: 'Claude Code version'" in page and "title: 'Codex version'" in page and "chipW" not in page and "background: var(--sunk); white-space" not in page
assert cx.count("codexLeftEl(u)") == 2 and "% used · ${Math.max(0, 100 - x.pct)}% left${resetText(x.reset)}`" in page   # used and left in every box
# ended Codex runs: one line each in the state, the result only on request, by a plain id
os.makedirs(os.path.join(folder, "dispatch", "codex"))
open(os.path.join(folder, "dispatch", "codex", "task-1.json"), "w").write(json.dumps({"text": "## Confirmed errors"}))
assert req("/api/codex?id=task-1") == (200, {"text": "## Confirmed errors"})
assert [req("/api/codex?id=" + i)[0] for i in ("task-2", "", "..%2Fboard-state", "../board-state")] == [404] * 4
assert req("/api/codex?id=task-1", host=f"attacker.example:{port}")[0] == 403
assert "codexLogBox(name, (codexLog ?? []).slice(0, 5), codexNotes ?? [])" in page and "codexLog: r.codexLog" in page
# the picture option comes through board-state.json; the page draws what the pane draws
open(state, "w").write(json.dumps({"rows": [], "icon": "motion", "localEvery": 5}))
assert req("/api/state")[1]["icon"] == "motion"
# how often this machine's workers are checked: the page only shows what the pane's Local button chose
assert req("/api/state")[1]["localEvery"] == 5 and "'local every ', el('b', {}, `${data.localEvery}s`)" in page
assert "data.icon === 'none' ? null" in page and "data.icon === 'motion' ? motionEls(state, tick) : mascot(state, tick)" in page
pane = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "register.tsx")).read()
arts = [re.findall(r"'([ ▀-▟()]*[▀-▟(][ ▀-▟()]*|    \) \)   )'", s[s.index("function motion("):s.index("\n}\n", s.index("function motion("))]) for s in (page, pane)]
assert arts[0] == arts[1] and len(arts[0]) == 10, arts
# a state the page cannot draw is told as that, not as "Server not reachable"
load = page[page.index("async function load()"):page.index("const root = document.documentElement")]
assert "json() }\n  catch { document.getElementById('checked').textContent = 'Server not reachable." in load and "try { keepScroll(render) }\n  catch (e)" in load and "Cannot draw dispatch/board-state.json" in load
# the pane's port probe (register.tsx FREE_PORT): the usual port when free, another when a board already listens there
import socket, subprocess
probe = re.search(r"const FREE_PORT = `(.*?)`", pane, re.S).group(1)
free = socket.socket(); free.bind(("127.0.0.1", 0)); spare = free.getsockname()[1]; free.close()
got = [int(subprocess.run([sys.executable, "-c", probe.replace("${WEB_PORT}", str(x))], capture_output=True, text=True).stdout) for x in (port, spare)]
assert got[0] not in (port, 0) and got[1] == spare, (got, port, spare)
# the page's own fixes: label column as wide as its words; a log day that is still ahead is last year's
assert "grid-template-columns: max-content minmax(0, 1fr)" in page and "48px minmax" not in page
assert "logDay(mo, dd).toLocaleDateString" in page and "t - n > 864e5 ? new Date(n.getFullYear() - 1" in page
srv.shutdown()
print("ALL PASS")
