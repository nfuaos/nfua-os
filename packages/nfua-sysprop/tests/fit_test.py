"""1366x768 at 100 % (run on a 1366x728 hidden screen = 768 minus a 40 px taskbar, scale 1; also on
1280x680 = a 1280x720 screen): every window and dialog lies inside the work area with its buttons on
screen; a dialog taller than the work area (Startup and Recovery on 1280x720) is clamped and its body
scrolls, so its last line is still reachable."""

import os
import sys
import time

import guienv

from nfua_common import scale
scale.qt_scaling_off("nfua-sysprop")
from PyQt6 import sip                                                  # noqa: E402
from PyQt6.QtCore import QEventLoop, QPoint, QTimer                    # noqa: E402
from PyQt6.QtGui import QGuiApplication                                # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton                  # noqa: E402

from nfua_common.testing.check import Checks                          # noqa: E402

import app as appmod                                                   # noqa: E402
import envdlg                                                          # noqa: E402
import perf                                                            # noqa: E402
import props                                                           # noqa: E402
import sysinfo                                                         # noqa: E402
import ui                                                              # noqa: E402

sysinfo.du = lambda path, timeout=300: 1234567890
t = Checks("fit")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())




def fits(w, label):
    spin(400)
    fr = w.frameGeometry()
    inside = AV.contains(fr.topLeft()) and fr.right() <= AV.right() + 1 and fr.bottom() <= AV.bottom() + 1
    t.ok(inside, "%s fits the work area" % label, (fr.x(), fr.y(), fr.width(), fr.height(), AV.width(), AV.height()))
    for b in w.findChildren(QPushButton):
        if b.parent() is not None and b.parent().objectName() == "strip" and b.isVisible() and b.window() is w:
            p = b.mapTo(w, QPoint(b.width() - 1, b.height() - 1))
            if p.y() >= w.height() or p.x() >= w.width():
                t.ok(False, "%s: button %s is cut off" % (label, b.objectName()), (p.x(), p.y(), w.width(), w.height()))
                return
    return inside


qa, A = appmod.build(scale_factor=1.0)
AV = QGuiApplication.primaryScreen().availableGeometry()
t.ok(AV.width() <= 1366 and AV.height() <= 768, "a small work area", (AV.width(), AV.height()))
print("INFO work area %dx%d" % (AV.width(), AV.height()))
A.set_theme("dark")
P = A.open_props("advanced")
fits(P, "System Properties")
for kind in ("env", "startup", "performance", "profiles"):
    D = A.open_dialog(kind, P)
    if kind == "startup":
        until(lambda: D.state is not None)
    fits(D, kind)
    if kind == "startup":
        sc = getattr(D, "body_scroll", None)
        sb = sc.verticalScrollBar() if sc is not None else None
        if D.body.minimumSizeHint().height() + D.strip.sizeHint().height() + 34 > AV.height():
            t.ok(sb is not None and sb.maximum() > 0, "Startup is taller than this work area: clamped, its body scrolls",
                 D.height())
        if sc is not None:
            sc.ensureWidgetVisible(D.status)
            spin(100)
        vp = sc.viewport() if sc is not None else D
        y = D.status.mapTo(vp, QPoint(0, 0)).y()
        t.ok(0 <= y < vp.height() and D.status.mapTo(D, QPoint(0, D.status.height())).y() <= D.height(),
             "its last line can be scrolled into view", y)
    if kind in ("env", "performance", "profiles") and D.sizeHint().height() + 34 <= AV.height():
        t.eq(D.body_scroll.verticalScrollBar().maximum() if hasattr(D, "body_scroll") else 0, 0, "%s fits as it is: full size, no scrolling" % kind)
    if kind == "env":
        for d, label in ((envdlg.EditVar(A.look, D, "user", "X", "y", set()), "Edit variable"),
                         (envdlg.Sources(A.look, D, D.session), "Where variables come from")):
            d.show()
            fits(d, label)
            d.reject()
    if kind == "performance":
        v = perf.VirtualMemory(A.look, D, D.swap)
        v.show()
        fits(v, "Virtual Memory")
        v.reject()
    D.reject()
n = props.NameChanges(A.look, P, A, sysinfo.computer())
n.show()
fits(n, "Computer Name/Domain Changes")
w = ui.Warning(A.look, n, "Computer Name/Domain Changes", "Rename this computer to example?", "x " * 80,
               points=["point " * 30] * 6, go="Rename", name="renameWarning")
w.show()
fits(w, "rename warning")
w.reject()
n.reject()
for w in QApplication.topLevelWidgets():
    if not sip.isdeleted(w):
        w.close()
spin(200)
guienv.finish(t)
rc = t.finish()
sys.stdout.flush()
os._exit(rc)
