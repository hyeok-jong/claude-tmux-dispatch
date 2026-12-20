"""python3 test_server.py — the web board's guards (Host, bad state file) and what it serves."""
import json, os, sys, tempfile, threading, urllib.request
from http.server import ThreadingHTTPServer

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server

folder = tempfile.mkdtemp()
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
assert req("/?x=1")[0] == 200
assert req("/api/state", host=f"attacker.example:{port}")[0] == 403
assert req("/api/confirm", {"name": "a", "sig": "x"})[0] == 501   # confirms are gone: no POST at all

# a worker idle with a Still running job, and its board number, reach the page as the pane wrote them
row = {"name": "trainer", "n": 2, "state": "idle", "running": True, "activity": "M3 training · 14:30 · late?"}
open(state, "w").write(json.dumps({"rows": [row]}))
assert req("/api/state")[1]["rows"] == [row]
page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")).read()
assert "state === 'busy' ? 'Working' : running ? 'Running' : 'Done'" in page and "r.n ?? i + 1" in page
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
# a Need! card shows the whole question and its options from the state hook, through board-state.json
qs = [{"header": "Format", "question": "Which format?", "options": [{"label": "Existing CSV", "description": "one row per run"}]}]
open(state, "w").write(json.dumps({"rows": [{"name": "lab-train", "state": "menu", "questions": qs}]}))
assert req("/api/state")[1]["rows"][0]["questions"] == qs
assert "questions: r.questions" in page and "state === 'menu' && questions?.length" in page and "'Question'" in page
qt = page[page.index("const questionText"):page.index("function card(")]
assert "${j + 1}. ${o.label}" in qt and "${i + 1}/${qs.length}" in qt   # same text as the pane's questionText
assert "shells: r.shells" in page and "lines.push(['└ Shells'" in page   # shells left after a reply
# Codex runs: a teal box per run in the worker card, no number; Codex limits beside Claude's
assert "...(codex ?? []).map(codexBox)" in page and "codexUsage: r.codexUsage" in page and "--t: #14b8a6" in page
assert "`Running · ${m} min`" in page and "`Done · took ${m} min`" in page and "'│>✓ │'" in page
assert "`Codex ${u.map(x => `${x.name} ${x.pct}%`).join(' · ')}`" in page and "top >= 90 ? ' danger' : top >= 70 ? ' warn'" in page
srv.shutdown()
print("ALL PASS")
