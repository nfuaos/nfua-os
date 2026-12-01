#!/usr/bin/env python3
"""Background jobs paused while Game Mode is on, on stand-ins only: a stub `systemctl` (timers),
a stand-in Search socket (status / pause) and a stand-in qBittorrent Web API on a free local
port. Off by default; only what was running is paused and exactly that resumed; a Search the
user paused is left alone; without the test's stand-ins nothing real is reached."""
import http.server, json, os, socket, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("jobs")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
BIN = os.path.join(W, "bin")
os.makedirs(BIN, exist_ok=True)
CALLS = os.path.join(W, "systemctl.log")
with open(os.path.join(BIN, "pactl"), "w") as f:
    f.write("#!/bin/sh\necho '[]'\n")
with open(os.path.join(BIN, "systemctl"), "w") as f:
    f.write('''#!/bin/sh
echo "$*" >> %s
case "$2" in
  list-timers) echo '[{"unit": "backup.timer", "activates": "backup.service", "next": 1}, {"unit": "clean.timer", "activates": "clean.service", "next": 2}]';;
  is-active) if [ "$3" = backup.timer ]; then echo active; else echo inactive; exit 3; fi;;
esac
''' % CALLS)
for n in ("pactl", "systemctl"):
    os.chmod(os.path.join(BIN, n), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]

import core, jobs  # noqa: E402

# ---- stand-in Search socket: one JSON object per line each way
SOCK = os.path.join(W, "search.sock")
SEARCH = {"manual": False, "paused": False, "calls": []}


def search_server():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    srv.listen(8)
    while True:
        c, _a = srv.accept()
        f = c.makefile("rwb")
        for line in f:
            req = json.loads(line)
            SEARCH["calls"].append(req)
            ans = {"id": req.get("id"), "ok": True}
            if req["op"] == "status":
                ans["indexer"] = {"manual_pause": SEARCH["manual"], "state": "complete"}
            elif req["op"] == "pause":
                SEARCH["paused"] = bool(req.get("on"))
                ans["sent"] = True
            f.write((json.dumps(ans) + "\n").encode())
            f.flush()
        c.close()


threading.Thread(target=search_server, daemon=True).start()

# ---- stand-in qBittorrent Web API (version 5 names)
QBT = {"torrents": {"aaa": "running", "bbb": "running", "ccc": "stopped"}, "calls": []}


class Q(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/api/v2/torrents/info"):
            flt = self.path.split("filter=")[-1]
            out = [{"hash": h} for h, s in QBT["torrents"].items() if flt == "running" and s == "running"]
            body = json.dumps(out).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = dict(x.split("=", 1) for x in self.rfile.read(n).decode().split("&") if "=" in x)
        hashes = data.get("hashes", "").replace("%7C", "|").split("|")
        QBT["calls"].append((self.path, sorted(hashes)))
        if self.path.endswith("/stop"):
            for h in hashes:
                QBT["torrents"][h] = "stopped"
        elif self.path.endswith("/start"):
            for h in hashes:
                QBT["torrents"][h] = "running"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()


httpd = http.server.HTTPServer(("127.0.0.1", 0), Q)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
QURL = "http://127.0.0.1:%d" % httpd.server_port
time.sleep(0.3)


def calls():
    return open(CALLS).read() if os.path.exists(CALLS) else ""


def sec_fenced():
    for k in ("NFUA_GAMEMODE_TIMERS_OK", "NFUA_GAMEMODE_SEARCH_SOCKET", "NFUA_GAMEMODE_QBT_URL"):
        os.environ.pop(k, None)
    t.eq(jobs.list_timers(), [], "in a test without the stand-ins: no timers listed")
    t.eq(jobs._search_client(), None, "...no Search reached")
    t.eq(jobs.qbt_url(dict(core.DEFAULTS, jobs={"qbt_url": "http://127.0.0.1:8080"})), "",
         "...and no qBittorrent, whatever the settings say")
    t.ok(not os.path.exists(CALLS), "systemctl never ran")
t.section(sec_fenced)

os.environ.update(NFUA_GAMEMODE_TIMERS_OK="1", NFUA_GAMEMODE_SEARCH_SOCKET=SOCK, NFUA_GAMEMODE_QBT_URL=QURL)


def sec_off_by_default():
    core.on(dict(core.DEFAULTS))
    core.off()
    t.ok("stop" not in calls() and not SEARCH["calls"] and not QBT["calls"], "off by default: nothing paused")
t.section(sec_off_by_default)


def sec_paused_and_resumed():
    t.eq([x["unit"] for x in jobs.list_timers()], ["backup.timer", "clean.timer"], "the user's timers are listed")
    s = dict(core.DEFAULTS, jobs={"timers": ["backup.timer", "clean.timer"], "search": True, "qbittorrent": True})
    r = core.on(s)
    t.ok(r.get("on"), "on")
    st = core.read_state()
    t.eq(st.get("paused_jobs", {}).get("timers"), ["backup.timer"], "only the active timer is stopped")
    t.ok("stop backup.timer" in calls() and "stop clean.timer" not in calls(), "...nothing else", calls())
    t.ok(SEARCH["paused"], "Search indexing paused")
    t.eq(sorted(st["paused_jobs"].get("qbt", [])), ["aaa", "bbb"], "only the running torrents are stopped")
    t.eq(QBT["torrents"]["ccc"], "stopped", "...the one the user stopped stays as it was")
    core.off()
    t.ok("start backup.timer" in calls() and "start clean.timer" not in calls(), "off: the timer starts again", calls())
    t.ok(not SEARCH["paused"], "Search indexing goes on")
    t.eq(QBT["torrents"], {"aaa": "running", "bbb": "running", "ccc": "stopped"}, "exactly the stopped torrents run again")
    log = open(core.modes_path()).read().splitlines()
    t.ok('"resumed"' in log[-1] and "backup.timer" in log[-1], "the journal says what was paused and resumed", log[-1])
    # the user paused Search themselves: left alone
    SEARCH.update(manual=True, paused=True)
    n = len(SEARCH["calls"])
    core.on(s)
    core.off()
    t.ok(SEARCH["paused"] and not any(c["op"] == "pause" for c in SEARCH["calls"][n:]),
         "a Search the user paused is neither paused nor resumed by Game Mode")
t.section(sec_paused_and_resumed)


def sec_crash_safe():
    s = dict(core.DEFAULTS, jobs={"qbittorrent": True})
    SEARCH.update(manual=False, paused=False)
    core.on(s)
    t.eq(QBT["torrents"]["aaa"], "stopped", "on: stopped")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--off"], capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "--off from another process (e.g. the watcher after a crash)", r.stderr[-200:])
    t.eq(QBT["torrents"]["aaa"], "running", "...resumes from the state file")
t.section(sec_crash_safe)
sys.exit(t.finish())
