"""Dispatch board in the browser: the terminal pane, shown again on this machine only.

  python3 server.py <master folder> [--port 8787]

Asks no worker. The pane writes what it holds to <folder>/dispatch/board-state.json; this serves that file with
seen.json. POST /api/confirm {name, sig} marks a reply as read in seen.json, which the pane reads too.
Stdlib only. The pane's Web button starts and stops it.
"""
import argparse, json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))


def seen_path(folder):
    return os.path.join(folder, "dispatch", "seen.json")


def read_seen(folder):
    try:
        return json.load(open(seen_path(folder)))
    except Exception:
        return {}


def handler(folder):
    class H(BaseHTTPRequestHandler):
        def send(self, code, body, ctype="application/json"):
            b = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self.send(200, open(os.path.join(HERE, "index.html"), "rb").read(), "text/html")
            if self.path == "/api/state":
                try:
                    body = json.load(open(os.path.join(folder, "dispatch", "board-state.json")))
                except Exception:
                    body = {}
                return self.send(200, json.dumps({**body, "seen": read_seen(folder)}, ensure_ascii=False))
            self.send(404, "{}")

        def do_POST(self):
            if self.path != "/api/confirm":
                return self.send(404, "{}")
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0))
                name, sig = str(d["name"]), str(d["sig"])
            except Exception:
                return self.send(400, '{"error":"name and sig"}')
            seen = read_seen(folder)
            seen[name] = sig
            tmp = seen_path(folder) + ".tmp"
            json.dump(seen, open(tmp, "w"), ensure_ascii=False)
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
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler(folder))  # this machine only
    print(f"dispatch web on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()
