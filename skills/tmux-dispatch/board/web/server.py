"""Dispatch board in the browser: the terminal pane, shown again on this machine only.

  python3 server.py <master folder> [--port 8787]

Asks no worker. The pane writes what it holds to <folder>/dispatch/board-state.json; this serves that file with
seen.json. POST /api/confirm {name, sig} marks a reply as read in seen.json, which the pane reads too.
Stdlib only. The pane's Web button starts and stops it.
"""
import argparse, json, os, threading
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()  # read-modify-write of seen.json; requests run in threads


def seen_path(folder):
    return os.path.join(folder, "dispatch", "seen.json")


def read_json(path):
    """The file's JSON object, or {} when missing, half-written or not an object."""
    try:
        d = json.load(open(path))
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def read_seen(folder):
    return read_json(seen_path(folder))


def handler(folder):
    class H(BaseHTTPRequestHandler):
        def send(self, code, body, ctype="application/json"):
            b = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def local(self):
            """Only this Mac's own page: a Host other than 127.0.0.1/localhost is DNS rebinding."""
            port = self.server.server_address[1]
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self.send(403, "{}")
            return False

        def do_GET(self):
            if not self.local():
                return
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                return self.send(200, open(os.path.join(HERE, "index.html"), "rb").read(), "text/html")
            if path == "/api/state":
                body = read_json(os.path.join(folder, "dispatch", "board-state.json"))
                return self.send(200, json.dumps({**body, "seen": read_seen(folder)}, ensure_ascii=False))
            self.send(404, "{}")

        def do_POST(self):
            if not self.local():
                return
            if urlsplit(self.path).path != "/api/confirm":
                return self.send(404, "{}")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):  # other sites can send text/plain
                return self.send(415, '{"error":"application/json"}')
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0))
                name, sig = str(d["name"]), str(d["sig"])
            except Exception:
                return self.send(400, '{"error":"name and sig"}')
            with LOCK:
                seen = read_seen(folder)
                seen[name] = sig
                tmp = f"{seen_path(folder)}.{os.getpid()}.{threading.get_ident()}.tmp"
                with open(tmp, "w") as f:
                    json.dump(seen, f, ensure_ascii=False)
                os.replace(tmp, seen_path(folder))
            self.send(200, json.dumps(seen, ensure_ascii=False))

        def log_message(self, *a):
            pass

    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args()
    folder = os.path.abspath(a.folder)
    if not os.path.isdir(os.path.join(folder, "dispatch")) and os.path.isdir(os.path.join(folder, "docs", "dispatch")):
        folder = os.path.join(folder, "docs")  # ledger under docs/ (SKILL.md "Ledger folder")
    ThreadingHTTPServer.request_queue_size = 64  # default 5 refuses connections when many tabs poll at once
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler(folder))  # this machine only
    print(f"dispatch web on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()
