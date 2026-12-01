#!/usr/bin/python3
"""Runs INSIDE a hidden session: xfwm4's own shortcuts as seeded by --wm-key (argument "seeded")
or absent (argument "plain"). Real keys through nfua_common.testing.keys."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import subprocess
import sys
import time

from nfua_common import x11
from nfua_common.testing import keys
from nfua_common.testing.check import Checks
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QWidget
from nfua_common.qt import widgets

seeded = sys.argv[1] == "seeded"
t = Checks("hidden wm keys (%s)" % sys.argv[1])
app = QApplication(["wmkeys"])


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def showing_desktop():
    with x11.Display() as d:
        return (d.cardinals(d.root, "_NET_SHOWING_DESKTOP") or [0])[0]


r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-l", "-v"], capture_output=True, text=True).stdout
t.ok("/commands/custom/<" not in r, "no command shortcut in the sandbox, seeded or not", r[:300])
t.eq(("/xfwm4/custom/<Alt>F4" in r and "close_window_key" in r, "/xfwm4/custom/<Primary><Alt>d" in r), (seeded, seeded),
     "xfwm4 shortcuts in xfconf: %s" % ("the two seeded ones" if seeded else "none"))
w = QWidget()
w.setWindowTitle("WM keys")
w.resize(300, 200)
w.show(); spin(400)
widgets.raise_window(w)
t.ok(until(lambda: x11.active_window() == int(w.winId())), "(the window is active)")
keys.target(int(w.winId()))
keys.press("ctrl+alt+d")
if seeded:
    t.ok(until(lambda: showing_desktop() == 1), "Ctrl+Alt+D: xfwm4 shows the desktop")
    keys.target(0)
    keys.press("ctrl+alt+d")
    t.ok(until(lambda: showing_desktop() == 0), "...and again brings the windows back")
    widgets.raise_window(w)
    until(lambda: x11.active_window() == int(w.winId()))
    keys.target(int(w.winId()))
    keys.press("alt+F4")
    t.ok(until(lambda: not w.isVisible()), "Alt+F4: xfwm4 closes the window")
else:
    spin(600)
    t.eq(showing_desktop(), 0, "without --wm-key Ctrl+Alt+D does nothing")
    keys.press("alt+F4")
    spin(600)
    t.ok(w.isVisible(), "...and Alt+F4 does not close the window")
keys.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
