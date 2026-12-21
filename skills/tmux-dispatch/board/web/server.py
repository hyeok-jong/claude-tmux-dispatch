"""Dispatch board in the browser: the terminal pane, shown again on this machine only.

  python3 server.py <master folder> [--port 8787]

Asks no worker. The pane writes what it holds to <folder>/dispatch/board-state.json; this serves that file,
and the Codex results it kept in <folder>/dispatch/codex/<id>.json (/api/codex?id=).
Stdlib only. The pane's Web button starts and stops it.
"""
import argparse, json, os, re
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))


def read_json(path):
    """The file's JSON object, or {} when missing, half-written or not an object."""
    try:
        d = json.load(open(path))
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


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
            """Only this machine's own page: a Host other than 127.0.0.1/localhost is DNS rebinding."""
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
                return self.send(200, json.dumps(body, ensure_ascii=False))
            if path == "/api/codex":
                i = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
                body = read_json(os.path.join(folder, "dispatch", "codex", i + ".json")) if re.fullmatch(r"[\w-]+", i, re.A) else {}
                return self.send(200 if body else 404, json.dumps(body, ensure_ascii=False))
            self.send(404, "{}")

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
