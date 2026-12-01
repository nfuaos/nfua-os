"""A stand-in for Steam's Web API and picture server on 127.0.0.1 (tests only; never the network).

    srv = standin_api.start(key="0123...", steamid="7656...", games=[...])
    srv.url          -> http://127.0.0.1:PORT          (the API)
    srv.cdn          -> http://127.0.0.1:PORT/cdn      (pictures)
    srv.requests     -> [{"path", "key_in_header", "key_in_query"}]   (the key itself is never kept)
    srv.mode = "header" | "param-only" | "error"
    srv.stop()
"""
import json
import struct
import threading
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def tiny_png():
    raw = zlib.compress(b"".join(b"\x00" + b"\x30\x60\x90" * 4 for _ in range(6)))

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 6, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def start(key, steamid, games):
    state = {"mode": "header", "requests": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if u.path.startswith("/cdn/"):
                parts = u.path.split("/")
                if len(parts) >= 4 and parts[3] in ("library_600x900.jpg", "library_600x900_2x.jpg") and parts[2] != "404":
                    body = tiny_png() if parts[2] != "666" else b"<html>not a picture</html>"
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()
                return
            hk = self.headers.get("x-webapi-key") == key
            qk = q.get("key", [""])[0] == key
            state["requests"].append({"path": u.path, "key_in_header": hk, "key_in_query": qk,
                                      "steamid": q.get("steamid", [""])[0]})
            if state["mode"] == "error":
                self.send_response(500)
                self.end_headers()
                return
            ok = qk if state["mode"] == "param-only" else (hk or qk)
            if u.path != "/IPlayerService/GetOwnedGames/v1/" or not ok or q.get("steamid", [""])[0] != steamid:
                self.send_response(403)
                self.end_headers()
                return
            body = json.dumps({"response": {"game_count": len(games), "games": games}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    class S:
        url = "http://127.0.0.1:%d" % srv.server_address[1]
        cdn = url + "/cdn"
        requests = state["requests"]

        @property
        def mode(self):
            return state["mode"]

        @mode.setter
        def mode(self, v):
            state["mode"] = v

        def stop(self):
            srv.shutdown()
            srv.server_close()
    return S()
