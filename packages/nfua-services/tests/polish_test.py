"""Wave B2 polish on a private hidden 1366x768 screen at 100 % (nfua_hidden --screen 1366x768
--scale 1), fed by the two stand-in managers (tests/fixture.py): the window on its first open and
its dialogs fit the work area, title bar included (X5); a service's name with "&" stays text in the
Actions pane (X3); fonts only by role (X2). Never touches :0 or a real manager."""

import os
import re
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = os.environ["W"]
ENV, PROCS = fixture.start(os.path.join(W, "fake"))
os.environ.update(ENV)
os.environ["NFUA_SERVICES_DIALOGS"] = "show"

from nfua_common import scale   # noqa: E402
import wire   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402

t = Checks("polish")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


qa, win = app.build(scale_factor=1.0)
win.load_now()
win.show()
widgets.wait_painted(win, 5.0)
avail = QApplication.primaryScreen().availableGeometry()
t.ok(avail.width() <= 1366 and avail.height() <= 768, "work area is the small screen", (avail.width(), avail.height()))


def fits(w, what):
    spin(1200)                       # the window manager frames it, then the fit runs (up to 1 s after show)
    fg = w.frameGeometry()
    t.ok(fg.width() <= avail.width() and fg.height() <= avail.height() and avail.contains(fg),
         "X5 %s fits 1366x768 at 100 %%" % what, (fg.x(), fg.y(), fg.width(), fg.height()))


fits(win, "Services (first open, default 1280 x 720)")
s = win.scan.services[0] if win.scan.services else None
t.ok(s is not None, "the stand-in managers list services")
if s is not None:
    p = win.properties(s)
    fits(p, "Properties")
    for i in range(p.tabs.count()):
        p.tabs.setCurrentIndex(i)
        spin(80)
        fits(p, "Properties tab %s" % p.tabs.tabText(i))
    p.reject()
    m = dialogs.Message(win.look, win, "Services", "A long question about a service. " * 30,
                        buttons=(("yes", "&Yes"), ("no", "&No")), icon="warning", name="dangerWarning",
                        default="no", head="Changing this service can stop the session.")
    win._open(m)
    fits(m, "red warning")
    m.reject()
    ab = win.about()
    fits(ab, "About")
    ab_txt = " ".join(lbl.text() for lbl in ab.findChildren(app.QLabel))
    t.ok(ab.objectName() == "nfuaAboutDialog" and "F5" in ab_txt,
         "About uses shared AboutDialog with shortcuts", ab_txt)
    ab.reject()

# ---- X3: a service's own name with "&"
win.pane.set_sections([("Disk & Volume Service", [("properties", "Properties", "properties", True)])])
heads = [b.text() for b in win.pane.findChildren(QPushButton) if b.objectName() == "sectionHead"]
t.ok(any(h.endswith("Disk && Volume Service") for h in heads), "X3 Actions pane: a service's name keeps its &", heads)

# ---- X2: fonts by role only
src = "".join(open(os.path.join(HERE, f)).read() for f in os.listdir(HERE) if f.endswith(".py"))
t.ok(not re.search(r'QFont\(\s*"', src), "X2 no QFont(\"<family>\") literal")
t.ok(("Ari" + "al") not in src, "X2 no fixed UI font family name in the code")

win.close()
fixture.stop(PROCS)
from nfua_common.testing import qt_exit   # noqa: E402
qt_exit(t)
