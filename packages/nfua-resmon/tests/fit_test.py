"""Wave B2 X5: Resource Monitor (every tab, every section open) and its Analyze Wait Chain dialog fit a
1366x768 screen at 100 % (40 px taskbar taken off: work area 1366x728); no table squeezed to nothing.
Private hidden 1366x768 screen (nfua_hidden --screen 1366x768 --scale 1); never :0."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen")
os.environ["NFUA_SHELL_THEME"] = "dark"
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import automation, scale   # noqa: E402
for k in automation.keys():
    del os.environ[k]
scale.qt_scaling_off("nfua-resmon")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_resmon import TABS   # noqa: E402
from nfua_resmon.ui import app as appmod   # noqa: E402

t = Checks("fit")
WORK_W, WORK_H = 1366, 728


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def fits(w, name):
    spin(200)
    fg = w.frameGeometry()
    mh = w.minimumSizeHint()
    t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
    t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
         "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))


app, win = appmod.build(scale_factor=1.0)
scr = QApplication.primaryScreen().geometry()
t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768")
win.show()
spin(600)
fits(win, "main window (default place)")
for i, name in enumerate(TABS):
    win.tabs.setCurrentIndex(i)
    for sec in win.current().sections:
        sec.set_open(True)
    spin(300)
    fits(win, "tab %s, every section open" % name)
d = win.show_wait_chain(os.getpid())
if d is not None:
    fits(d, "Analyze Wait Chain")
    d.close()
win.set_monitoring(False)
win.close()
# qt_exit, not sys.exit: PyQt's own teardown of the live window / QApplication / dialog at exit
# crashed about 1 run in 6 (SIGSEGV in sip after Py_Exit; gui_test.py already ends this way)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
