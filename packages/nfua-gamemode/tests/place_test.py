#!/usr/bin/env python3
"""The Game Mode window reopens at its last place and size (nfua_common.qt.winstate.remember, key
"main" in the sandbox's ~/.config/nfua/gamemode/windows.json): the first open lies inside the work
area; moved and resized, closed and opened again it comes back at the same rectangle; a stored
place off every screen comes back inside the work area. Hidden screen, the setup of gui_test.py
(only this test's own children are touched: NFUA_GAMEMODE_TEST_ROOT)."""
import json, os, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check, qt_exit
require_harness()
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
os.environ["NFUA_GAMEMODE_NO_SYSTEMD"] = "1"
os.makedirs(os.environ["NFUA_GAMEMODE_LOGS"], exist_ok=True)

from PyQt6.QtGui import QGuiApplication
from nfua_common import config
import core, app as gm

t = check.Checks("place")
PATH = config.path(gm.PLACE_APP, "windows.json")
t.ok(PATH.startswith(os.environ["HOME"]), "the place file is in the sandbox HOME", PATH)
t.eq(PATH, os.path.join(core.config_dir(), "windows.json"), "... in the app's own config folder")

app, win = gm.build(scale_factor=1)        # 860 x 720: fits the hidden screen with its frame


def pump(n=30):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


win.show()
pump()
t.ok(inside(win), "first open: inside the work area", rect(win))
win.resize(win.width() + 40, win.height() + 30)
win.move(win.x() + 120, win.y() + 60)
pump()
want = rect(win)
win.close()
pump()
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = gm.open_window(win.look)
w2.show()
pump()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
pump()
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = gm.open_window(win.look)
w3.show()
pump()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
pump()
qt_exit(t)
