"""A stand-in for ThirteenAG's GitHub release list and its downloads on 127.0.0.1 (tests only).

    srv = standin_fixes.start(releases, files)    releases: GitHub-shaped dicts; files: {asset name: bytes}
    srv.url        -> http://127.0.0.1:PORT       (NFUA_GAMES_FIXES_API)
    srv.requests   -> [path, ...]
    srv.stop()
Pages of 100 like GitHub (?per_page=100&page=N)."""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def start(releases, files):
    state = {"requests": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            state["requests"].append(self.path)
            if u.path.startswith("/download/"):
                name = urllib.parse.unquote(u.path[len("/download/"):])
                if name not in files:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(files[name])
                return
            if u.path in ("", "/"):
                q = urllib.parse.parse_qs(u.query)
                page = int(q.get("page", ["1"])[0])
                per = int(q.get("per_page", ["30"])[0])
                body = json.dumps(releases[(page - 1) * per:page * per]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    class S:
        url = "http://127.0.0.1:%d" % srv.server_address[1]
        requests = state["requests"]

        @staticmethod
        def stop():
            srv.shutdown()
            srv.server_close()
    return S
