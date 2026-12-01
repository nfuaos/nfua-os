"""Xfce mode: the Action Center as org.freedesktop.Notifications (notifserver.Server).

Run inside a private bus:  dbus-run-session -- python3 tests/test_server.py
A) the Server class in-process, driven by a GLib (Gio) client like a real app;
B) a real daemon (offscreen, XDG_CURRENT_DESKTOP=XFCE) fed by notify-send / gdbus,
   checked through its STATS socket command; it must never create the switch file.
"""
import os
import subprocess
import sys
import time

import common  # noqa: F401  (private dirs, offscreen, XDG_CURRENT_DESKTOP=XFCE)
from common import check, done, TMP, ROOT
from nfua_common import testing

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from PyQt6.QtCore import QCoreApplication

if os.environ.get("DBUS_SESSION_BUS_ADDRESS", "") in ("", f"unix:path=/run/user/{os.getuid()}/bus"):
    print("run me under dbus-run-session (never on the real session bus)")
    sys.exit(2)

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"

app = QCoreApplication(sys.argv[:1])
conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
signals = []
conn.signal_subscribe(None, NAME, None, PATH, None, Gio.DBusSignalFlags.NONE,
                      lambda c, s, p, i, name, params: signals.append((name, tuple(params.unpack()))))


def pump(sec=0.0):
    ctx = GLib.MainContext.default()
    end = time.time() + sec
    while True:
        app.processEvents()
        while ctx.pending():
            ctx.iteration(False)
        if time.time() >= end:
            break
        time.sleep(0.005)


def call(method, args=None, sig=None):
    """Async call, pumping both loops (the server lives in this process too)."""
    box = []
    conn.call(NAME, PATH, NAME, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, 3000, None,
              lambda c, res: box.append(c.call_finish(res)), )
    end = time.time() + 3
    while not box and time.time() < end:
        pump(0.01)
    return box[0].unpack() if box else None


def notify(summary, replaces=0, actions=(), hints=None, timeout=-1, app_name="TestApp"):
    hv = {k: v for k, v in (hints or {}).items()}
    r = call("Notify", GLib.Variant("(susssasa{sv}i)",
                                    (app_name, replaces, "", summary, "body", list(actions), hv, timeout)))
    return r[0] if r else None


def wait_sig(name, nid, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        pump(0.01)
        for s in signals:
            if s[0] == name and s[1][0] == nid:
                return s
    return None


# ---------------------------------------------------------------- A: Server in-process
sys.path.insert(0, ROOT)
from notifserver import Server

logs = []
srv = Server(log=logs.append)
got, closed = [], []
srv.received.connect(got.append)
srv.closed.connect(lambda o, n, r: closed.append((o, n, r)))
check(srv.register(), "server owns the name")
check(srv.owner == conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "GetNameOwner", GLib.Variant("(s)", (NAME,)), None, 0, 2000, None).unpack()[0],
      "owner = our unique name")

info = call("GetServerInformation")
check(info and info[0] == "NFUA Notification Center" and info[3] == "1.2", "GetServerInformation", repr(info))
caps = call("GetCapabilities")
check(caps and "actions" in caps[0] and "persistence" in caps[0], "GetCapabilities", repr(caps))

n1 = notify("first", actions=["default", "Open", "reply", "Reply"],
            hints={"desktop-entry": GLib.Variant("s", "org.test.App"), "urgency": GLib.Variant("y", 2)})
check(isinstance(n1, int) and n1 > 0, "Notify returns an id", repr(n1))
pump(0.05)
check(got and got[-1]["summary"] == "first" and got[-1]["nid"] == n1, "received emitted")
check(got and got[-1]["hints"].get("desktop-entry") == "org.test.App", "hints passed")
check(got and got[-1]["actions"] == ["default", "Open", "reply", "Reply"], "actions passed")
check(got and got[-1]["owner"] == srv.owner, "entry owner is the server")

n1b = notify("first, updated", replaces=n1)
pump(0.05)
check(n1b == n1, "replaces keeps the id", f"{n1b} vs {n1}")
check(got[-1]["replaces"] == n1, "replaces reported to the daemon")
n_bogus = notify("unknown replace", replaces=99999)
check(n_bogus not in (99999, n1), "unknown replaces_id gets a new id", repr(n_bogus))

call("CloseNotification", GLib.Variant("(u)", (n1,)))
s = wait_sig("NotificationClosed", n1)
check(s and s[1][1] == 3, "CloseNotification -> NotificationClosed reason 3", repr(s))
check((srv.owner, n1, 3) in closed, "daemon told: closed by app")

n2 = notify("expires", timeout=250)
s = wait_sig("NotificationClosed", n2, 1.5)
check(s and s[1][1] == 1, "expire_timeout -> reason 1", repr(s))

n3 = notify("click me", actions=["default", "Open"])
pump(0.05)
check(srv.invoke_action(n3, "default"), "invoke_action on a live id")
check(wait_sig("ActionInvoked", n3) is not None, "ActionInvoked emitted")
s = wait_sig("NotificationClosed", n3)
check(s and s[1][1] == 2, "non-resident closes after its action (2)", repr(s))
check(srv.invoke_action(n3, "default") is None, "invoke on a closed id does nothing")

n4 = notify("resident", actions=["default", "Open"], hints={"resident": GLib.Variant("b", True)})
pump(0.05)
signals.clear()
srv.invoke_action(n4, "default")
pump(0.1)
check(any(x[0] == "ActionInvoked" for x in signals), "resident: ActionInvoked")
check(not any(x[0] == "NotificationClosed" and x[1][0] == n4 for x in signals), "resident stays open")
srv.close_notification(n4)
s = wait_sig("NotificationClosed", n4)
check(s and s[1][1] == 2, "dismissed in the Action Center -> reason 2", repr(s))

c = call("Inhibit", GLib.Variant("(ssa{sv})", ("x", "test", {})))
check(c and c[0] > 0 and srv.inhibited(), "Inhibit gives a cookie", repr(c))
call("UnInhibit", GLib.Variant("(u)", (c[0],)))
check(not srv.inhibited(), "UnInhibit")

# a second server must not steal the name, and must say so
logs2 = []
from PyQt6.QtDBus import QDBusConnection
bus2 = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, "second")
srv2 = Server(bus=bus2, log=logs2.append)
check(not srv2.register(), "second server refused while the name is held")
check(any("held by" in m for m in logs2), "refusal logged")
srv2._retry.stop()
srv.unregister()
pump(0.1)
check(srv2.register(), "second server takes the free name")
srv2.unregister()
pump(0.1)

# ---------------------------------------------------------------- B: real daemon, Xfce mode
sys.path.insert(0, ROOT)
import run as runmod  # noqa: E402
import json  # noqa: E402

ENV = dict(os.environ, XDG_CURRENT_DESKTOP="XFCE", QT_QPA_PLATFORM="offscreen")
ENV.pop("NFUA_AC_NO_DBUS", None)
err = open(os.path.join(TMP, "daemon-stderr.log"), "a")
p = subprocess.Popen([sys.executable, "-X", "faulthandler", os.path.join(ROOT, "run.py"), "--daemon"],
                     env=ENV, stderr=err)


def stats():
    r = runmod.ask("STATS", timeout=3)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def wait_for(fn, t=8.0):
    end = time.time() + t
    while time.time() < end:
        pump(0.02)
        v = fn()
        if v:
            return v
    return fn()


st = wait_for(lambda: (stats() or {}).get("registered") and stats())
check(st and st.get("registered"), "daemon owns the name")
subprocess.run(["notify-send", "-a", "Tester", "-h", "string:desktop-entry:org.test.Tester",
                "Hello from notify-send", "body text"], env=ENV, timeout=5)
st = wait_for(lambda: (stats().get("entries") or 0) >= 1 and stats())
check(st and st.get("entries") == 1 and st.get("received") == 1, "notify-send lands in the history", repr(st and st.get("entries")))
check(st and len(st.get("toasts") or []) == 1, "Win10 toast shown", repr(st and st.get("toasts")))
alog = os.path.join(os.environ["NFUA_AC_STUB"], "actions.log")
ok = wait_for(lambda: os.path.exists(alog) and "--plugin-event=genmon-25:refresh:bool:true" in open(alog).read(), 3)
check(ok, "Xfce panel button asked to refresh on a new notification")
r = subprocess.run(["gdbus", "call", "--session", "--dest", NAME, "--object-path", PATH, "--method",
                    f"{NAME}.Notify", "Tester", "0", "", "revoked", "x", "[]", "{}", "-1"],
                   env=ENV, capture_output=True, text=True, timeout=5)
nid = int(r.stdout.strip().strip("(),").split()[-1]) if r.returncode == 0 else 0
wait_for(lambda: stats().get("entries") == 2)
subprocess.run(["gdbus", "call", "--session", "--dest", NAME, "--object-path", PATH, "--method",
                f"{NAME}.CloseNotification", str(nid)], env=ENV, capture_output=True, timeout=5)
st = wait_for(lambda: stats().get("entries") == 1 and stats())
check(st and st.get("entries") == 1, "CloseNotification from the app removes it from the history")
rc = os.path.join(os.path.dirname(os.environ["NFUA_AC_CONFIG"]), "notifyrc")
check(not os.path.exists(rc), "switch file not created")
runmod.ask("QUIT", timeout=3)
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    p.kill()
check(p.returncode == 0, "daemon quits cleanly", repr(p.returncode))
r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",
                    "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.NameHasOwner", NAME],
                   capture_output=True, text=True, timeout=5)
check("false" in r.stdout, "name released after quit", r.stdout.strip())
err.close()
e = open(os.path.join(TMP, "daemon-stderr.log")).read()
check("Traceback" not in e and "Fatal Python" not in e, "no tracebacks in daemon stderr", e[-800:])

# ---------------------------------------------------------------- C: Xfce tiles (fake xfconf-query)
fake = os.path.join(TMP, "fakebin")
os.makedirs(fake, exist_ok=True)
state = os.path.join(TMP, "use_compositing")
open(state, "w").write("false")
with open(os.path.join(fake, "xfconf-query"), "w") as f:
    f.write(f"""#!/bin/sh
# fake: only -c xfwm4 -p /general/use_compositing [-s value]
echo "$@" >> {TMP}/xfconf.log
if [ "$5" = "-s" ]; then printf %s "$6" > {state}; else cat {state}; echo; fi
""")
os.chmod(os.path.join(fake, "xfconf-query"), 0o755)
code = r"""
import os, sys, json
sys.path.insert(0, sys.argv[1])
import tiles
c = tiles.Compositor(None)
a = c.read(); b = c.activate(a["on"]); d = c.activate(b["on"])
print(json.dumps([a["on"], b["on"], d["on"], c.settings, tiles.Settings.args]))
"""
env = dict(os.environ, XDG_CURRENT_DESKTOP="XFCE", PATH=fake + ":" + os.environ["PATH"])
env.pop("NFUA_AC_STUB", None)
r = subprocess.run([sys.executable, "-c", code, ROOT], env=env, capture_output=True, text=True, timeout=20)
try:
    a, b, d, sett, allset = json.loads(r.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    a = b = d = sett = allset = None
check((a, b, d) == (False, True, False), "compositor tile reads/toggles xfwm4 via xfconf", repr((a, b, d)))
check(sett == ["xfwm4-tweaks-settings"] and allset[0].endswith("/nfua-settings"), "settings apps (xfwm4 tweaks, nfua-settings)", repr((sett, allset)))
check("/general/use_compositing -s true" in open(os.path.join(TMP, "xfconf.log")).read(), "xfconf set called")

testing.qt_exit(done("server"))
