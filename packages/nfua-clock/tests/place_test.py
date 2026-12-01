"""The window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in the
sandbox's ~/.config/nfua-clock/windows.json): the first open lies inside the work area; moved and
resized, closed and opened again it comes back at the same rectangle; a stored place off every screen
comes back inside the work area. Hidden screen with a window manager; built through Shell.window() (the
same path as `nfua-clock`), fake clock, no notifications or sound."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_clock import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
os.environ["NFUA_CLOCK_PLAYER"] = "true"

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-clock")
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from nfua_clock import engine, store  # noqa: E402
from nfua_clock.ui import app as appmod  # noqa: E402

config.merge_write(store.settings_path(), {"notify": False, "sound": "off"})
t = Checks("place")
PATH = config.path("nfua-clock", "windows.json")
t.ok(PATH.startswith(os.environ["W"] + os.sep), "the place file is in the sandbox HOME", PATH)
clock = engine.FakeClock(1_800_000_000.0)
sh = appmod.Shell(scale_factor=2, clock=clock)
qa = sh.app


def spin(ms=400):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def fresh():
    """Throw the window away, so the next show builds it again as a new process would."""
    if sh.win is not None:
        sh.win.deleteLater()
        sh.win = None
        spin(100)
    return sh.show("timer")


w = sh.show("timer")
spin()
t.ok(inside(w), "first open: inside the work area", rect(w))
w.resize(w.width() + 40, w.height() + 30)
w.move(w.x() + 60, w.y() + 40)
spin()
want = rect(w)
w.close()
spin()
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = fresh()
spin()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
spin()
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = fresh()
spin()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
spin()
testing.qt_exit(t)
