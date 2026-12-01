"""The window and the reply box reopen at their last place and size (nfua_common.qt.winstate.remember,
keys "main" and "reply" in the sandbox's ~/.config/nfua/phonelink/windows.json): the first open lies
inside the work area; moved and resized, closed and opened again each comes back at the same
rectangle; a stored place off every screen comes back inside the work area. Private hidden screen
with a window manager (nfua_hidden), no daemon (the window's offline page, as signal_test.py);
nothing is sent."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import config, scale, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import sandbox   # noqa: E402

testing.require_harness()
t = Checks("place")
before = sandbox.fingerprint()
w = sandbox.World().apply()
scale.qt_scaling_off("nfua-phonelink")

from PyQt6.QtGui import QGuiApplication   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402
from nfua_common.qt import widgets   # noqa: E402

with widgets.plain_platform_theme():
    qapp = QApplication(["nfua-phonelink"])
qapp.setQuitOnLastWindowClosed(False)

from nfua_phonelink import APP   # noqa: E402
from nfua_phonelink.ui import reply as reply_mod, window   # noqa: E402

PATH = config.path("nfua/" + APP, "windows.json")
t.ok(PATH.startswith(w.home + os.sep) and os.environ["HOME"] == w.home, "the place file is in the sandbox HOME", PATH)


def pump(sec=0.4):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.02)


def rect(x):
    return (x.x(), x.y(), x.width(), x.height())


def inside(x):
    a = (x.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = x.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def main_win():
    _app, win = window.build(scale_factor=1)
    return win


def reply_box():
    _app, lk = window.build_app(scale_factor=1)
    return reply_mod.open_box(lk, "a" * 32, "r1", "Chat", "Bob", "Lunch at one?")


def close(x):
    x.leaving = True
    x.close()
    pump()


def round_trip(key, make):
    x = make()
    x.show()
    pump()
    t.ok(inside(x), "%s: first open inside the work area" % key, rect(x))
    x.resize(x.width() + 40, x.height() + 30)
    x.move(x.x() + 120, x.y() + 60)
    pump()
    want = rect(x)
    close(x)
    saved = json.load(open(PATH)).get(key, {})
    t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want,
         "%s: close saves the place and size" % key)
    x2 = make()
    x2.show()
    pump()
    t.eq(rect(x2), want, "%s: opened again at the same place and size" % key)
    close(x2)
    return want


want_main = round_trip("main", main_win)
want_reply = round_trip("reply", reply_box)
t.eq(set(json.load(open(PATH))), {"main", "reply"}, "both keys kept side by side in one file")
for key, make, want in (("main", main_win, want_main), ("reply", reply_box, want_reply)):
    data = json.load(open(PATH))
    data[key] = {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}
    with open(PATH, "w") as fh:
        json.dump(data, fh)
    x = make()
    x.show()
    pump()
    t.ok(inside(x), "%s: a place off every screen comes back inside the work area" % key, rect(x))
    close(x)
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
testing.qt_exit(t)
