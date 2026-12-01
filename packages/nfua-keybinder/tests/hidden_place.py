#!/usr/bin/python3
"""The main window reopens at its last place and size (inside nfua_hidden only; nfua_common.qt.
winstate.remember, key "main" in the stand-in desktop's ~/.config/nfua/keybinder/windows.json):
the first open lies inside the work area; moved and resized, closed and opened again it comes back
at the same rectangle; a stored place off every screen comes back inside the work area. The
stand-in desktop of the other tests (fixture_env) is read for bindings; nothing is written."""
import json
import os
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(TESTS)
sys.path.insert(0, REPO)
sys.path.insert(0, TESTS)
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("place")
DISPLAY = os.environ.get("DISPLAY", "")
num = DISPLAY.split(":")[-1].split(".")[0]
if not num.isdigit() or int(num) < 100:
    print("FAIL not on a hidden screen (%r): nothing done" % DISPLAY)
    sys.exit(t.finish() or 1)
W = os.environ["W"]
import fixture_env  # noqa: E402
fixture_env.make(os.path.join(W, "place-fx"))

from nfua_common import config  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
with widgets.plain_platform_theme():
    app = QApplication.instance() or QApplication(sys.argv[:1])
from nfua_keybinder import app as appmod  # noqa: E402

PATH = config.path("nfua/keybinder", "windows.json")
t.ok(os.path.realpath(PATH).startswith(os.path.realpath(W) + os.sep), "the place file is in the test's own folder", PATH)


def pump(sec=0.4):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def open_win():
    w = appmod.open_window()
    w.show()
    pump()
    return w


w = open_win()
t.ok(inside(w), "first open: inside the work area", rect(w))
w.resize(w.width() - 60, w.height() - 40)
w.move(w.x() + 80, w.y() + 50)
pump()
want = rect(w)
w.close()
pump()
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = open_win()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
pump()
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = open_win()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
pump()
testing.qt_exit(t, app=app)
