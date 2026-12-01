#!/usr/bin/env python3
"""The window on a small screen (1366 x 768 at 100 %), offscreen: a first open is centred and fits
the screen (nothing cut off, no corner glue); a moved window comes back where it was; the choice
list of a field near the bottom edge opens above it, inside the screen. Run by test_look.py (its
own process: the screen size is fixed when Qt starts). Prints "ok  ..." / "FAIL ..." lines and
"N passed, M failed"."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common"))
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-tray", scale=None)
SCREEN = os.path.join(TMP, "screen.json")
with open(SCREEN, "w") as f:
    json.dump({"screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                            "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, f)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + SCREEN
for k in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR"):
    os.environ.pop(k, None)
os.environ["NFUA_SHELL_THEME"] = "dark"

from PyQt6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as tray  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "   [%s]" % (detail,) if detail and not ok else ""), flush=True)


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def fake_collect(*_a):
    st = {"live": True, "backend": "nfua-taskbar", "hideNew": True, "shown": [], "hidden": [],
          "extra": ["bar:volume"], "kind": "xfce", "known": []}
    sysi = [{"id": "bar:%d" % i, "title": "Part %d" % i, "sub": "", "icon": "audio-volume-high", "system": True,
             "running": True, "active": True, "choice": "show"} for i in range(6)]
    return st, [], sysi


tray.collect = fake_collect
qapp = QApplication(sys.argv[:1])
area = qapp.primaryScreen().availableGeometry()
check("the stand-in screen is 1366 x 768 at 100 %", (area.width(), area.height()) == (1366, 768)
      and qapp.primaryScreen().devicePixelRatio() == 1.0, (area, qapp.primaryScreen().devicePixelRatio()))
w = tray.Window(load=False)
w.show()
spin(200)
g = w.frameGeometry()
check("first open: the whole window fits the 1366 x 768 work area", area.contains(g), g)
check("first open: centred on the screen, not glued to an edge or a corner",
      abs(g.center().x() - area.center().x()) <= 1 and abs(g.center().y() - area.center().y()) <= 1, (g, area))
w.move(40, 30)
spin(50)
w.close()
spin(50)
w2 = tray.Window(load=False)
w2.show()
spin(200)
check("opened again: back at the place it was moved to", (w2.x(), w2.y()) == (40, 30), (w2.x(), w2.y()))
# a choice field near the bottom edge: the list opens above it, inside the screen
w2.move(40, area.bottom() - w2.height() + 1)
spin(50)
sl = w2.sys_list
sa = w2.findChild(tray.QScrollArea)
sa.ensureWidgetVisible(sl, 0, 0)
sa.verticalScrollBar().setValue(sa.verticalScrollBar().maximum())
spin(50)
last = len(sl.items) - 1
cr = sl._combo(last)
pos = QPointF(cr.center())
glob = QPointF(sl.mapToGlobal(cr.center()))
sl.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, glob, Qt.MouseButton.LeftButton,
                                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
spin(50)
pop = sl.popup
field_top = sl.mapToGlobal(cr.topLeft()).y()
check("a choice list near the bottom edge stays inside the screen",
      pop is not None and area.contains(pop.frameGeometry()), (pop and pop.frameGeometry(), area))
check("... opened above its field (no room below)", pop is not None and pop.geometry().bottom() < field_top,
      (pop and pop.geometry(), field_top))
if pop is not None:
    pop.close()
w2.close()
print("\n%d passed, %d failed" % (passed, failed), flush=True)
os._exit(1 if failed else 0)
