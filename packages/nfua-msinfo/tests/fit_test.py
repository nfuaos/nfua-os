"""Wave B2 X5: the window and the About box fit a 1366x768 screen at 100 % (40 px taskbar taken off:
work area 1366x728), nothing cut off, also with a place saved on a big screen. Runs on a private
hidden 1366x768 screen (nfua_hidden --screen 1366x768) with the stand-in machine; never :0."""

import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = os.environ["W"]
ROOT = fixture.build(os.path.join(W, "root-fit"))
os.environ["NFUA_MSINFO_ROOT"] = ROOT
os.environ["NFUA_MSINFO_ENV_FILE"] = os.path.join(ROOT, "env.txt")
os.environ["NFUA_SHELL_THEME"] = "dark"

from nfua_common import scale, testing   # noqa: E402
scale.qt_scaling_off("nfua-msinfo")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402

t = Checks("fit")
WORK_W, WORK_H = 1366, 728


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def fits(w, name):
    w.show()
    widgets.wait_painted(w, 5.0)
    spin(120)
    fg = w.frameGeometry()
    mh = w.minimumSizeHint()
    t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
    t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
         "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))


def main():
    qa, win = app.build(scale_factor=1.0)
    scr = QApplication.primaryScreen().geometry()
    t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768")
    fits(win, "main window")
    for p in (("System Summary", "Software Environment", "Environment Variables"),
              ("System Summary", "Components", "Display")):
        win.show_page(p)
        fits(win, "main window, page %s" % p[-1])
    seen_about = []

    def check_about():
        w = QApplication.activeModalWidget()
        if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
            fits(w, "About System Information")
            seen_about.append(w.windowTitle())
            w.accept()
            return
        QTimer.singleShot(40, check_about)

    QTimer.singleShot(40, check_about)
    win.about()
    t.eq(seen_about, ["About System Information"], "About System Information shown and fits")
    win.close()


t.section(main, "the fit checks ran to the end")
testing.qt_exit(t)
