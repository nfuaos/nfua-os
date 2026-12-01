"""The window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in the
sandbox's ~/.config/nfua/import/windows.json): the first open lies inside the work area; moved and
resized, closed and opened again it comes back at the same rectangle; a stored place off every
screen comes back inside the work area. Private hidden screen with a window manager (nfua_hidden),
the fenced fake world of the other window tests; nothing is scanned or imported (start() is never
called)."""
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

from nfua_import import wire   # noqa: E402,F401
from nfua_common import config, scale, testing   # noqa: E402
import sandbox   # noqa: E402

testing.require_harness()
before = sandbox.fingerprint()
scale.qt_scaling_off("nfua-import")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402
from nfua_common.qt import widgets   # noqa: E402

with widgets.plain_platform_theme():
    qapp = QApplication(["nfua-import"])

w = sandbox.World()
w.apply()
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_import import CFG_APP   # noqa: E402
from nfua_import.ui import app as appmod   # noqa: E402

t = Checks("place")
PATH = config.path("nfua/" + CFG_APP, "windows.json")
t.ok(PATH.startswith(os.environ["HOME"] + os.sep) and os.environ["HOME"] != sandbox.REAL_HOME,
     "the place file is in the sandbox HOME", PATH)


def pump(ms=400):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()


def rect(win):
    return (win.x(), win.y(), win.width(), win.height())


def inside(win):
    a = (win.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = win.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def close(win):
    win.leaving = True
    win.close()
    pump()


wins = []
try:
    _app, win = appmod.build(scale_factor=1)
    wins.append(win)
    win.show()
    pump()
    t.ok(inside(win), "first open: inside the work area", rect(win))
    win.resize(win.width() + 40, win.height() + 30)
    win.move(win.x() + 120, win.y() + 60)
    pump()
    want = rect(win)
    close(win)
    saved = json.load(open(PATH)).get("main", {})
    t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
    _app, win2 = appmod.build(scale_factor=1)
    wins.append(win2)
    win2.show()
    pump()
    t.eq(rect(win2), want, "opened again: the same place and size")
    close(win2)
    with open(PATH, "w") as fh:
        json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
    _app, win3 = appmod.build(scale_factor=1)
    wins.append(win3)
    win3.show()
    pump()
    t.ok(inside(win3), "a place off every screen comes back inside the work area", rect(win3))
    close(win3)
finally:
    for x in wins:
        try:
            x.leaving = True
            x.close()
        except Exception:
            pass
    w.close()
t.eq(sandbox.fingerprint(), before, "the real state, Pictures and Videos are unchanged")
testing.qt_exit(t)
