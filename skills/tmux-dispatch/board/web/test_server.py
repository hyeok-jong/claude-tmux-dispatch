"""python3 test_server.py — the web board's guards (Host, content type, bad JSON, parallel confirms)."""
import json, os, sys, tempfile, threading, urllib.request
from http.server import ThreadingHTTPServer

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server

folder = tempfile.mkdtemp()
os.makedirs(os.path.join(folder, "dispatch"))
open(os.path.join(folder, "dispatch", "board-state.json"), "w").write("[1, 2]")  # not an object
ThreadingHTTPServer.request_queue_size = 64
srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(folder))
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]


def req(path, body=None, ctype="application/json", host=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body and json.dumps(body).encode(),
                               headers={"Content-Type": ctype, **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read() or b"{}") if path.startswith("/api") else None
    except urllib.error.HTTPError as e:
        return e.code, None


assert req("/api/state?t=1") == (200, {"seen": {}}), req("/api/state?t=1")
assert req("/?x=1")[0] == 200
assert req("/api/state", host=f"attacker.example:{port}")[0] == 403
assert req("/api/confirm", {"name": "a", "sig": "x"}, ctype="text/plain")[0] == 415
open(server.seen_path(folder), "w").write("[1]")
assert req("/api/confirm", {"name": "a", "sig": "x"}) == (200, {"a": "x"})
ts = [threading.Thread(target=req, args=("/api/confirm", {"name": f"w{i}", "sig": "s"})) for i in range(40)]
[t.start() for t in ts]
[t.join() for t in ts]
assert len(server.read_seen(folder)) == 41, len(server.read_seen(folder))
srv.shutdown()
print("ALL PASS")
