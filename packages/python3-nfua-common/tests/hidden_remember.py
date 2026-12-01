#!/usr/bin/python3
"""0.2.24: qws.remember on a real screen with xfwm4 (frames counted): a first open lands centred
on the screen under the pointer with its WHOLE frame (title bar included) inside the work area,
also for a window taller than the screen; a restored place keeps its frame inside too.
Run inside nfua_hidden (any --screen / --scale): the checks read the screen it gives."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import sys
import time

from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("remember(%s)" % os.environ.get("NFUA_REMEMBER_CASE", ""))
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout, QWidget  # noqa: E402

app = QApplication(sys.argv)
from nfua_common import config  # noqa: E402
from nfua_common.qt import winstate as qws  # noqa: E402

APP = "nfua-remember-hidden"
p = config.path(APP, "windows.json")
if os.path.exists(p):
    os.remove(p)


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def settled(w, seconds=4.0):
    """Wait until the window manager has framed W (a frame bigger than the client) and it stays put."""
    end, last, same = time.monotonic() + seconds, None, 0
    while time.monotonic() < end:
        app.processEvents()
        f = w.frameGeometry()
        cur = (f.x(), f.y(), f.width(), f.height(), w.width(), w.height())
        framed = f.height() > w.height()
        same = same + 1 if cur == last and framed else 0
        last = cur
        if same >= 15:
            break
        time.sleep(0.02)
    return w.frameGeometry()


def inside(f, a):
    return f.left() >= a.left() and f.top() >= a.top() and f.right() <= a.right() and f.bottom() <= a.bottom()


area = qws.pointer_area()
scr = QApplication.screenAt(app.primaryScreen().geometry().center()) or app.primaryScreen()
A = scr.availableGeometry()
print("screen %dx%d, work area %s, dpr %.2f" % (scr.geometry().width(), scr.geometry().height(),
                                               (A.x(), A.y(), A.width(), A.height()), scr.devicePixelRatio()))
for i, (label, size, kind) in enumerate((("taller than the screen", (900, A.height() + 300), QWidget),
                                         ("wider and taller", (A.width() + 200, A.height() + 200), QWidget),
                                         ("ordinary", (640, 420), QWidget),
                                         ("a dialog", (480, 320), QDialog))):
    w = kind()
    w.setWindowTitle("remember-%d" % i)
    lay = QVBoxLayout(w)
    lay.addWidget(QLabel("remember test %d" % i))
    qws.remember(w, APP, "win%d" % i, default=size)
    w.show()
    f = settled(w)
    t.ok(f.height() > w.height(), "%s: framed by the window manager (title bar %d px)" % (label, f.height() - w.height()))
    t.ok(inside(f, A), "%s: the whole frame is inside the work area on first open" % label,
         ((f.x(), f.y(), f.width(), f.height()), (A.x(), A.y(), A.width(), A.height())))
    cx, cy = f.center().x(), f.center().y()
    t.ok(abs(cx - A.center().x()) <= 2 + (f.width() - w.width()) and abs(cy - A.center().y()) <= 2 + (f.height() - w.height()),
         "%s: centred on the work area (frame centre %s, area centre %s)" % (label, (cx, cy), (A.center().x(), A.center().y())))
    w.close()
    pump(0.2)
    w2 = kind()
    w2.setWindowTitle("remember-%d-again" % i)
    QVBoxLayout(w2).addWidget(QLabel("again"))
    qws.remember(w2, APP, "win%d" % i, default=size)
    w2.show()
    f2 = settled(w2)
    t.ok(inside(f2, A) and abs(f2.x() - f.x()) <= 2 and abs(f2.y() - f.y()) <= 2,
         "%s: re-opened at the same place, frame inside" % label, ((f.x(), f.y()), (f2.x(), f2.y())))
    w2.close()
    pump(0.2)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
