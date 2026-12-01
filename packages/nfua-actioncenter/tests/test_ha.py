"""The Home Assistant link comes only from the user's own home-assistant.json: no file = no
Ventilation state and no header climate; with a file, a fake Home Assistant on 127.0.0.1 is read and
switched (entity domain from the entity id, bearer token from token_file, URLs tried in order).
Nothing personal in tiles.py.  python3 tests/test_ha.py (inside w10_hidden, see all.sh)"""
import common
from common import check
import http.server
import json
import os
import re
import threading

os.environ.pop("NFUA_AC_STUB", None)            # the real code paths, against a fake server
import importlib
import tiles
importlib.reload(tiles)
check(tiles.STUB == "", "stub off")

HA = os.path.join(common.TMP, "home-assistant.json")
os.environ["NFUA_AC_HA"] = HA

# ---------------------------------------------------------------- no file
v = tiles.Ventilation(None)
check(tiles.ha_config() == {}, "no file: empty config")
st = v.read()
check(st["available"] is False and st["on"] is None, "no file: tile unavailable", st)
check(tiles.home_glance() == {}, "no file: no climate")
check("ventilation" not in tiles.DEFAULT_ORDER and "ventilation" in [c.id for c in tiles.ALL],
      "not pinned by default, still addable")
with open(HA, "w") as f:
    f.write("{broken")
check(tiles.ha_config() == {} and v.read()["available"] is False, "broken file = no Home Assistant")
with open(HA, "w") as f:
    json.dump({"switch": "fan.x"}, f)
check(tiles.ha_config() == {}, "no urls = no Home Assistant")

# ---------------------------------------------------------------- fake Home Assistant
STATE = {"fan.room": "off", "sensor.co2": "1142.4", "sensor.t": "22.5", "sensor.h": "41"}
SEEN = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("Authorization")))
        m = re.match(r"/api/states/(.+)$", self.path)
        if m and m.group(1) in STATE:
            return self._send({"state": STATE[m.group(1)]})
        self._send({"message": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        SEEN.append(("POST", self.path, self.headers.get("Authorization"), body))
        m = re.match(r"/api/services/(\w+)/(turn_on|turn_off)$", self.path)
        if m and body.get("entity_id") in STATE:
            STATE[body["entity_id"]] = "on" if m.group(2) == "turn_on" else "off"
            return self._send([])
        self._send({"message": "bad"}, 400)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
TOKEN = os.path.join(common.TMP, "token")
with open(TOKEN, "w") as f:
    f.write("secret-test-token\n")
dead = srv.server_address[0] + ":1"             # nothing listens: the next URL is tried
with open(HA, "w") as f:
    json.dump({"urls": [f"http://{dead}", f"http://127.0.0.1:{port}/"], "token_file": TOKEN,
               "switch": "fan.room", "title": "Fan", "co2": "sensor.co2",
               "temperature": "sensor.t", "humidity": "sensor.h"}, f)

st = v.read()
check(st["available"] and st["on"] is False and st["label"] == "Fan", "read: off, own title", st)
check(st.get("sub") == "1142 ppm" and st.get("warn") is True, "CO2 under the tile, amber", st)
check(all(s[2] == "Bearer secret-test-token" for s in SEEN), "bearer token from token_file")
st = v.activate(False)
check(STATE["fan.room"] == "on" and st["on"] is True, "activate: turn_on", st)
check(any(s[0] == "POST" and s[1] == "/api/services/fan/turn_on" and s[3] == {"entity_id": "fan.room"}
          for s in SEEN), "service domain from the entity id", SEEN[-3:])
st = v.activate(True)
check(STATE["fan.room"] == "off" and st["on"] is False, "activate: turn_off")
check(tiles.home_glance() == {"temp": 22.5, "hum": 41.0, "co2": 1142.4}, "header climate from the named sensors",
      tiles.home_glance())

# only some keys: no CO2 line, no glance entries for missing sensors
with open(HA, "w") as f:
    json.dump({"url": f"http://127.0.0.1:{port}", "token_file": TOKEN, "switch": "fan.room"}, f)
st = v.read()
check(st["available"] and "sub" not in st and st["label"] == "Ventilation", "switch only", st)
check(tiles.home_glance() == {}, "no sensors named: no climate")
# a missing token file = unavailable, no request sent
n = len(SEEN)
with open(HA, "w") as f:
    json.dump({"urls": [f"http://127.0.0.1:{port}"], "token_file": TOKEN + ".missing", "switch": "fan.room"}, f)
check(v.read()["available"] is False and len(SEEN) == n, "missing token: unavailable, nothing sent")
srv.shutdown()

# ---------------------------------------------------------------- default path, nothing personal in the code
os.environ.pop("NFUA_AC_HA")
check(tiles.ha_config_path() == os.path.join(os.path.dirname(os.environ["NFUA_AC_CONFIG"]), "home-assistant.json"),
      "default: next to config.json", tiles.ha_config_path())
with open(os.path.join(common.ROOT, "tiles.py")) as f:
    src = f.read()
check(not re.search(r"192\.168\.|homeassistant\.local|qingping|input_boolean\.ventilation", src),
      "tiles.py names no LAN address or entity")

raise SystemExit(common.done("ha"))
