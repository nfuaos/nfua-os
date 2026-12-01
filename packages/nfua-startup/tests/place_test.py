#!/usr/bin/env python3
"""The window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in
the sandbox's ~/.config/nfua/startup/windows.json): the first open lies inside the work area; moved
and resized, closed and opened again it comes back at the same rectangle; a stored place off every
screen comes back inside the work area. Run only inside the hidden harness (tests/all.sh:
nfua_hidden); the window is built through app.open_window, the inventory is never loaded."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
if os.environ.get("DISPLAY", "") in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("place_test: run it through tests/all.sh (private hidden screen only)")

from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402
from nfua_common import config  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("place")
qa = QApplication(sys.argv)
qa.setStyleSheet(appmod.STYLE)
PATH = config.path("nfua/startup", "windows.json")
t.ok(PATH.startswith(os.environ["HOME"]) and os.environ["HOME"].startswith(os.environ["W"]),
     "the place file is in the sandbox HOME", PATH)


def pump(s=0.4):
    end = time.monotonic() + s
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.01)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def never():
    raise AssertionError("the inventory must not load in this test")


w = appmod.open_window(never)
w.show()
pump()
t.ok(inside(w), "first open: inside the work area", rect(w))
t.ok(rect(w)[:2] != (0, 0), "first open: not at the top left", rect(w))
w.resize(w.width() - 60, w.height() - 40)
w.move(w.x() + 50, w.y() + 30)
pump()
want = rect(w)
w.close()
pump()
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = appmod.open_window(never)
w2.show()
pump()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
pump()
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = appmod.open_window(never)
w3.show()
pump()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
pump()
sys.stdout.flush()
os._exit(t.finish())
