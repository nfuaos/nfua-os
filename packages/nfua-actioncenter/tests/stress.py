"""Crash and stability pass: a real daemon (offscreen Qt, private D-Bus via dbus-run-session)
is the notification server; a hostile client sends it malformed types, floods, revokes,
while the panel is opened and closed; signals and SIGKILL at random moments; read-only data
folder; damaged history; leak rounds.  Run: tests/stress.sh  (wraps dbus-run-session)."""
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time

import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TMP = tempfile.mkdtemp(prefix="w10ac-stress-", dir=os.path.expanduser("~/.cache"))
ENV = dict(os.environ, QT_QPA_PLATFORM="offscreen", NFUA_AC_STUB=os.path.join(TMP, "stub"),
           NFUA_AC_DATA=os.path.join(TMP, "data"), NFUA_AC_CONFIG=os.path.join(TMP, "c.json"),
           NFUA_AC_LOG=os.path.join(TMP, "ac.log"), NFUA_AC_SERVER=os.path.join(TMP, "ac.sock"),
           NFUA_AC_NO_TRAY="1", XDG_CONFIG_HOME=os.path.join(TMP, "cfg"),
           XDG_DATA_HOME=os.path.join(TMP, "share"), XDG_CACHE_HOME=os.path.join(TMP, "cache"),
           PYTHONDEVMODE="1", XDG_CURRENT_DESKTOP="XFCE")
ENV.pop("DISPLAY", None)
ENV.pop("CLAUDECODE", None)
for d in ("stub", "cfg", "share", "cache"):
    os.makedirs(os.path.join(TMP, d), exist_ok=True)
RC = os.path.join(TMP, "notifyrc")             # next to config.json
FAULT = os.path.join(TMP, "actioncenter-faulthandler.log")   # next to the log
sys.path.insert(0, ROOT)
os.environ["NFUA_AC_SERVER"] = ENV["NFUA_AC_SERVER"]
import run as runmod

FAILS, PASS = [], [0]
random.seed(1112)


def check(c, name, detail=""):
    if c:
        PASS[0] += 1
        print("ok  ", name, flush=True)
    else:
        FAILS.append(name)
        print("FAIL", name, detail, flush=True)


# ---------------------------------------------------------------------------- hostile client
NAME = "org.freedesktop.Notifications"
OPATH = "/org/freedesktop/Notifications"


class Client:
    """Talks to the daemon's own org.freedesktop.Notifications with any hint types."""

    def __init__(self):
        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.fake_id = 900000

    def send(self, app="App", summary="s", body="b", actions=(), hints=None, replaces=0, nid=None):
        hv = {}
        for k, v in (hints or {}).items():
            hv[k] = v if isinstance(v, GLib.Variant) else GLib.Variant("s", str(v))
        args = GLib.Variant("(susssasa{sv}i)", (app, replaces or (nid or 0), "", summary, body, list(actions), hv, -1))
        try:
            r = self.conn.call_sync(NAME, OPATH, NAME, "Notify", args, GLib.VariantType("(u)"),
                                    Gio.DBusCallFlags.NO_AUTO_START, 5000, None)
            return r.unpack()[0]
        except GLib.Error:
            self.fake_id += 1
            return self.fake_id

    def close(self, nid):
        self.conn.call(NAME, OPATH, NAME, "CloseNotification", GLib.Variant("(u)", (nid,)),
                       None, Gio.DBusCallFlags.NO_AUTO_START, 5000, None, None, None)

    def owned(self):
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "NameHasOwner", GLib.Variant("(s)", (NAME,)), None, 0, -1, None)
        return r.unpack()[0]


def pump(sec=0.0):
    ctx = GLib.MainContext.default()
    end = time.time() + sec
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if time.time() >= end:
            break
        time.sleep(0.005)


def stats(timeout=3.0):
    r = runmod.ask("STATS", timeout=timeout)
    try:
        return json.loads(r) if r else None
    except ValueError:
        return None


def wait_for(fn, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        pump()
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    return fn()


def start_daemon():
    p = subprocess.Popen([sys.executable, "-X", "faulthandler", os.path.join(ROOT, "run.py"), "--daemon"],
                         env=ENV, stderr=open(os.path.join(TMP, "stderr.log"), "a"))
    _procs.append(p)
    wait_for(lambda: (stats() or {}).get("registered") and srv.owned(), 10)
    return p


def rss(pid):
    for line in open(f"/proc/{pid}/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1])


def log_text():
    try:
        return open(ENV["NFUA_AC_LOG"]).read()
    except OSError:
        return ""


def fault_text():
    try:
        return open(FAULT).read()
    except OSError:
        return ""


import atexit
_procs = []
atexit.register(lambda: [p.kill() for p in _procs if p.poll() is None])

srv = Client()
d = start_daemon()
st = stats()
check(st and st["registered"] and srv.owned(), "daemon up, owns org.freedesktop.Notifications")

# ---------------------------------------------------------------- 1. malformed notifications
V = GLib.Variant
img_png = os.path.join(TMP, "x.png")
open(img_png, "wb").write(b"\x89PNG\r\n\x1a\n" + os.urandom(200))           # broken PNG
os.mkfifo(os.path.join(TMP, "fifo.png"))
hostile = [
    {"image-data": V("(iiibiiay)", (2, 1, 8, True, 8, 4, b"\x00" * 3))},            # too short
    {"image-data": V("(iiibiiay)", (0, 0, 0, True, 8, 4, b""))},
    {"image-data": V("(iiibiiay)", (100000, 100000, 400000, True, 8, 4, b"\x00" * 16))},
    {"image-data": V("(iiibiiay)", (2, 2, -8, True, 8, 4, b"\x00" * 16))},
    {"image-data": V("(iiibiiay)", (2, 2, 8, True, 16, 4, b"\x00" * 16))},
    {"image-data": V("(iiibiiay)", (2, 2, 6, False, 8, 3, b"\x00" * 12))},
    {"image-data": V("s", "not a struct")},
    {"image-data": V("(ii)", (1, 2))},
    {"image_data": V("(iiibiiay)", (1, 1, 4, True, 8, 4, b"\xff" * 4))},
    {"image-path": V("s", "/dev/zero")},
    {"image-path": V("s", TMP)},
    {"image-path": V("s", os.path.join(TMP, "fifo.png"))},
    {"image-path": V("s", "file://" + img_png)},
    {"image-path": V("s", "file:///nonexistent/" + "x" * 3000)},
    {"image-path": V("i", 5)},
    {"urgency": V("s", "high")}, {"urgency": V("y", 7)}, {"urgency": V("x", -1)}, {"urgency": V("ay", b"")},
    {"desktop-entry": V("i", 3)}, {"desktop-entry": V("s", "../../etc/passwd")},
    {"sender-pid": V("s", "abc")}, {"sender-pid": V("x", -5)}, {"sender-pid": V("t", 2 ** 63)},
    {"transient": V("s", "yes")}, {"resident": V("as", ["x"])},
    {"sound-file": V("s", "/dev/zero")}, {"sound-name": V("s", "../../../../dev/zero")},
    {"sound-file": V("s", os.path.join(TMP, "fifo.png"))},
    {"x-kde-urls": V("as", ["file:///etc"])},
    {"category": V("a{sv}", {"a": V("i", 1)})},
]
for h in hostile:
    srv.send(app="Hostile", summary=str(list(h)), body="x", hints=h)
weird_text = [
    ("A" * 200000, "B" * 1000000),
    ("<" * 50000, "&" * 50000 + "<a href='" + "h" * 10000),
    ("‮ right to left ‭", "é́́" * 2000),
    ("emoji \U0001F600" * 1000, "\U0001F468‍\U0001F469‍\U0001F467" * 3000),
    ("", ""), ("   ", "\n\n\n"),
    ("tabs\t\t\t", "<b><i><u>" * 3000 + "x"),
    ("<img src='/etc/passwd'/>", "<a href='javascript:alert(1)'>x</a> https://" + "a" * 5000),
]
for s_, b_ in weird_text:
    srv.send(app="Weird", summary=s_, body=b_)
srv.send(app="Acts", actions=["default"])                                    # odd count
srv.send(app="Acts", actions=[str(i) for i in range(20000)])
srv.send(app="Acts", actions=["", "", "default", ""])
srv.send(app="", summary="no app")
srv.send(app="R", replaces=999999, summary="replaces nothing")
n = srv.send(app="R", summary="self")
srv.send(app="R", replaces=n, nid=n, summary="self again")
pump(1.5)
st = stats(10)
check(st is not None, "alive after malformed notifications")
check(st and st["received"] >= len(hostile) + len(weird_text), "malformed ones processed", st and st["received"])
check("unhandled" not in log_text() and "notification failed" not in log_text(), "no unhandled errors",
      [l for l in log_text().splitlines() if "unhandled" in l or "failed" in l][:3])
runmod.ask("SHOW")
pump(0.5)
st = stats(10)
check(st and st["visible"] and st["paints"] > 0, "panel paints the malformed history")
runmod.ask("HIDE")

# ---------------------------------------------------------------- 2. flood + revokes + panel spam
t0 = time.time()
ids = []
for i in range(3000):
    ids.append(srv.send(app=f"Flood{i % 25}", summary=f"flood {i}", body="lorem " * (i % 40),
                        actions=["default", "Open"] if i % 3 == 0 else [],
                        hints={"urgency": V("y", 2 if i % 500 == 0 else 1)}))
    if i % 7 == 0:
        srv.close(random.choice(ids))
    if i % 200 == 0:
        runmod.ask(random.choice(["SHOW", "HIDE", "TOGGLE"]))
    if i % 50 == 0:
        pump()
pump(0.5)
lat = time.time()
st = wait_for(lambda: (lambda s: s if s and s["received"] >= 3000 else None)(stats(10)), 30)
print(f"flood of 3000: sent in {lat - t0:.1f} s, all processed {time.time() - t0:.1f} s after the start")
check(st is not None, "alive after flood")
check(st and st["entries"] <= 300, "history capped at 300", st and st["entries"])
check(st and st["toast_queue"] <= 30 and len(st["toasts"]) <= 3, "toasts bounded", st and (st["toast_queue"], st["toasts"]))
t1 = time.perf_counter()
stats()
check((time.perf_counter() - t1) < 0.5, "responsive after the flood")
check(st and st["threads"] <= 12 and st["fds"] < 80, "threads/fds bounded", st and (st["threads"], st["fds"]))

# ---------------------------------------------------------------- 4. read-only data folder
data = ENV["NFUA_AC_DATA"]
os.chmod(data, 0o500)
for i in range(20):
    srv.send(app="RO", summary=f"ro {i}", hints={"image-data": V("(iiibiiay)", (1, 1, 4, True, 8, 4, b"\xff" * 4))})
pump(1.5)
check(stats() is not None, "alive with a read-only data folder")
check("cannot save history" in log_text(), "save failure logged")
os.chmod(data, 0o700)
srv.send(app="RO", summary="writable again")
pump(1.2)
h = json.load(open(os.path.join(data, "history.json")))
check(any(e["summary"] == "writable again" for e in h["entries"]), "saves again once writable")

# ---------------------------------------------------------------- 5. leak rounds
pid = stats()["pid"]
samples = []
for rnd in range(11):    # at 2x the caches fill until round ~9 since the tiles moved down (measured flat to 16)
    for i in range(400):
        srv.send(app=f"Leak{i % 30}", summary=f"r{rnd} {i}", body="x " * 50,
                 hints={"image-data": V("(iiibiiay)", (8, 8, 32, True, 8, 4, os.urandom(256)))})
        if i % 20 == 0:
            runmod.ask("SHOW")
            pump(0.01)
            runmod.ask("HIDE")
            pump()
    wait_for(lambda: (stats() or {}).get("received", 0) >= 0, 5)
    pump(1.0)
    samples.append(rss(pid))
print("RSS per round (kB):", samples)
check(max(samples[8:]) - min(samples[8:]) < 12000, "no RSS growth over rounds 9-11", samples)
check(len(os.listdir(os.path.join(data, "img"))) <= 300, "picture files bounded", len(os.listdir(os.path.join(data, "img"))))

# ---------------------------------------------------------------- 6. signals at random moments
for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    at = random.randint(20, 120)
    for i in range(150):
        srv.send(app="Sig", summary=f"{sig.name} {i}")
        if i == at:
            os.kill(d.pid, sig)
        if i == at + 3:
            os.kill(d.pid, sig)             # a second one while it is quitting
    pump()
    try:
        rc = d.wait(5)
    except subprocess.TimeoutExpired:
        rc = None
        d.kill()
    check(rc == 0, f"{sig.name} mid-traffic: clean exit", rc)
    check(not srv.owned(), f"{sig.name}: name released")
    hist = json.load(open(os.path.join(data, "history.json")))
    check(isinstance(hist.get("entries"), list), f"{sig.name}: history readable")
    d = start_daemon()
    check(stats() is not None, f"restarted after {sig.name}")

# ---------------------------------------------------------------- 7. SIGKILL: history intact, name free again
for k in range(4):
    for i in range(300):
        srv.send(app="Kill", summary=f"kill {k} {i}")
        if i == 150 + k * 30:
            os.kill(d.pid, signal.SIGKILL)
            break
    d.wait(5)
    check(wait_for(lambda: not srv.owned(), 3), f"SIGKILL {k + 1}: bus frees the name")
    try:
        json.load(open(os.path.join(data, "history.json")))
        ok = True
    except ValueError:
        ok = False
    check(ok, f"SIGKILL {k + 1}: history.json still valid")
    d = start_daemon()
    check(stats() is not None and not os.path.exists(os.path.join(data, "history.json.corrupt")),
          f"restart after SIGKILL {k + 1} without recovery")

# ---------------------------------------------------------------- 8. damaged history at start
runmod.ask("QUIT")
d.wait(5)
open(os.path.join(data, "history.json"), "w").write('{"entries": [{"uid": "x"}, 5, null')
d = start_daemon()
st = stats()
check(st is not None and os.path.exists(os.path.join(data, "history.json.corrupt")), "damaged history: kept aside, starts")
open(os.path.join(data, "history.json"), "w").write('{"entries": [{"uid": 1, "key": 5, "summary": null, "actions": "x"}, 7]}')
runmod.ask("QUIT")
d.wait(5)
d = start_daemon()
runmod.ask("SHOW")
pump(0.4)
check((stats() or {}).get("visible"), "odd but parseable history still shows")

# ---------------------------------------------------------------- end
runmod.ask("QUIT")
rc = d.wait(5)
check(rc == 0, "QUIT exits cleanly")
check(fault_text().strip() == "", "no native crash (faulthandler log empty)", fault_text()[:500])
err = open(os.path.join(TMP, "stderr.log")).read()
bad = [l for l in err.splitlines() if "Traceback" in l or "Fatal" in l or "Segmentation" in l]
check(not bad, "no tracebacks on stderr", bad[:3])
check("unhandled" not in log_text(), "no unhandled exceptions logged",
      [l for l in log_text().splitlines() if "unhandled" in l][:2])
print(f"stress: {PASS[0]} passed, {len(FAILS)} failed  (files: {TMP})")
if not FAILS:
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAILS else 0)
