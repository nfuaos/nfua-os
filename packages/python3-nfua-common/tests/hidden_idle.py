#!/usr/bin/python3
"""Runs INSIDE a hidden session: what wakes an idle, windowless Qt app on a real X screen.
Two children on the xcb platform, one bare QApplication (the control) and one with a
QtLineServer, a ConfigWatcher, fmt.on_change and a tray icon object: both must sleep while
nothing happens, and both wake alike when the SESSION does something (a root window property
changes, as on every window switch): those wake-ups are Qt's, not a timer's."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("hidden idle")
W = os.environ["W"]
CHILD = r"""
import os, sys
from PyQt6.QtWidgets import QApplication
app = QApplication(["idle-" + sys.argv[1]])
app.setQuitOnLastWindowClosed(False)
if sys.argv[1] == "library":
    from nfua_common import config, fmt, instance
    from nfua_common.qt.instance import QtLineServer
    from nfua_common.qt.config import ConfigWatcher
    from nfua_common.qt.tray import TrayIcon
    srv = QtLineServer(sys.argv[2], lambda line, pid: "OK", parent=app)
    srv.listen()
    cfg = config.Config(os.path.join(os.environ["W"], "idle.json"), {"a": 1})
    watch = ConfigWatcher(cfg, lambda keys: None, parent=app)
    os.environ["NFUA_SHELL_REGION"] = ""
    off = fmt.on_change(lambda: None)
    tray = TrayIcon(icon=lambda: None, tooltip="idle", parent=app)
print("ready", flush=True)
app.exec()
"""


def threads(pid):
    out = {}
    for tid in os.listdir("/proc/%d/task" % pid):
        try:
            comm = open("/proc/%d/task/%s/comm" % (pid, tid)).read().strip()
            for line in open("/proc/%d/task/%s/status" % (pid, tid)):
                if line.startswith("voluntary_ctxt_switches"):
                    out[(tid, comm)] = int(line.split()[1])
        except OSError:
            pass
    return out


def delta(a, b):
    main = sum(b[k] - a.get(k, b[k]) for k in b if k[1] == "python3")
    xcb = sum(b[k] - a.get(k, b[k]) for k in b if k[1] == "QXcbEventQueue")
    return main, xcb


kids = {}
for kind in ("bare", "library"):
    p = subprocess.Popen([sys.executable, "-c", CHILD, kind, os.path.join(W, "run", "idle.sock")], stdout=subprocess.PIPE, text=True)
    t.eq(p.stdout.readline().strip(), "ready", "(%s Qt app is up, no window)" % kind)
    kids[kind] = p
from nfua_common import instance
t.eq(instance.ask(os.path.join(W, "run", "idle.sock"), "X"), "OK", "(the library app answers a client)")
time.sleep(3.0)
a = {k: threads(p.pid) for k, p in kids.items()}
time.sleep(5.0)
b = {k: threads(p.pid) for k, p in kids.items()}
for kind in kids:
    t.eq(delta(a[kind], b[kind]), (0, 0), "%s app, quiet session: 0 wake-ups in 5 s (main thread, X event thread)" % kind)
for i in range(5):                                   # the session does something: a root property changes
    subprocess.run(["xprop", "-root", "-f", "_NFUA_TEST", "8s", "-set", "_NFUA_TEST", "v%d" % i])
    time.sleep(0.2)
time.sleep(0.5)
c = {k: threads(p.pid) for k, p in kids.items()}
bare, lib = delta(b["bare"], c["bare"]), delta(b["library"], c["library"])
t.ok(bare[0] >= 5 and bare[1] >= 5, "five root property changes wake the BARE Qt app five times (Qt itself listens on the root window)", bare)
t.ok(abs(lib[0] - bare[0]) <= 1 and abs(lib[1] - bare[1]) <= 1, "...and the library app exactly as often: the library adds nothing", (bare, lib))
for p in kids.values():
    p.kill(); p.wait()
sys.exit(t.finish())
