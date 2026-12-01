#!/usr/bin/env python3
"""X5 + X2 on a hidden 1366x768 screen at 100 % (tests/all.sh: nfua_hidden): the main window opens
inside the work area and its minimum fits; a confirmation with a long list (a session profile that
switches many items) keeps its buttons on the screen: the text scrolls inside the dialog; a short
one is shown whole, as before; the window font is the shell's ui font role (no font name in the
code). The inventory is never loaded."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
if os.environ.get("DISPLAY", "") in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("fit_test: run it through tests/all.sh (private hidden screen only)")

from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402
from nfua_common import fonts  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("fit")
qa = QApplication(sys.argv)
qa.setStyleSheet(appmod.STYLE)
qa.setFont(appmod.app_font())
area = qa.primaryScreen().availableGeometry()
t.ok(area.width() <= 1366 and area.height() <= 768, "the hidden screen is 1366x768", (area.width(), area.height()))
t.eq(appmod.app_font().family(), fonts.family("ui"), "window font = the ui font role")


def pump(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.01)


def never():
    raise AssertionError("the inventory must not load in this test")


def inside(w):
    fr = w.frameGeometry()
    return area.contains(fr.topLeft()) and fr.right() <= area.right() + 1 and fr.bottom() <= area.bottom() + 1


w = appmod.open_window(never)
w.show()
pump()
ms = w.minimumSizeHint().expandedTo(w.minimumSize())
t.ok(ms.width() <= area.width() and ms.height() <= area.height(), "main window minimum fits", (ms.width(), ms.height()))
t.ok(inside(w), "main window opens inside the work area", (w.x(), w.y(), w.width(), w.height()))
lines = []
for i in range(40):
    lines.append(("Item %d & friends" % i, appmod.C_TEXT, True))
    lines.append(("Off: it no longer starts at login; it is started again at the next login when switched on.",
                  appmod.C_TEXT, False))
d = appmod.Confirm(w, "Apply a long profile", lines, ["Apply", "Cancel"], default=1)
d.show()
pump()
t.ok(d.scroll is not None, "a long list scrolls inside the dialog")
t.ok(d.height() <= area.height() and inside(d), "long confirmation: fits the work area, buttons on screen",
     (d.x(), d.y(), d.width(), d.height()))
t.ok(all(b.isVisible() for b in d.buttons) and all(area.contains(b.mapToGlobal(b.rect().bottomRight())) for b in d.buttons),
     "long confirmation: both buttons inside the work area")
d.close()
d = appmod.Confirm(w, "Turn off", [("Turn it off?", appmod.C_TEXT, True)], ["Turn off", "Keep it on"], default=1)
d.show()
pump()
t.ok(d.scroll is None and inside(d), "a short confirmation is shown whole, as before")
d.close()
w.close()
pump()
sys.stdout.flush()
qt_exit(t)
