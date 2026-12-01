#!/usr/bin/env python3
"""X5 (Wave B2): the dialog fits a 1366x768 screen at 100 % (offscreen screen of that size, no
scaling, throwaway HOME): a size saved on a bigger screen is cut down to the work area, the
default size and what the panels need fit, every mode."""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                         # noqa: E402  (library path)
fdwire.setup()
from nfua_common import testing                      # noqa: E402
from nfua_common.testing import offscreen            # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog", scale=None)
SCREEN = os.path.join(TMP, "screen-1366x768.json")
with open(SCREEN, "w") as f:
    json.dump({"screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                            "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, f)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + SCREEN
for k in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR"):
    os.environ.pop(k, None)
from nfua_common.testing.check import Checks          # noqa: E402
from PyQt6.QtCore import QRect                        # noqa: E402
from PyQt6.QtWidgets import QApplication              # noqa: E402

t = Checks("nfua-filedialog fit")
HOME = os.path.expanduser("~")
DOCS = os.path.join(HOME, "Documents")
os.makedirs(DOCS)
app = QApplication(sys.argv[:1])
scr = app.primaryScreen()
t.eq((scr.geometry().width(), scr.geometry().height(), scr.devicePixelRatio()), (1366, 768, 1.0),
     "an offscreen 1366x768 screen at 100 %")
import chooser as CH                                  # noqa: E402
import fdcore as C                                    # noqa: E402
CH.setup(app)
CH.hand_pins = lambda pins: None
CH._spawn = lambda argv: None
WORK = QRect(0, 0, 1366, 728)                         # minus a 40 px taskbar


def inside(d, area):
    g = d.geometry()
    room = QRect(area.x(), area.y(), area.width() - CH.FRAME_ROOM[0], area.height() - CH.FRAME_ROOM[1])
    return g.width() <= room.width() and g.height() <= room.height() and area.contains(g)


CHOICES = [("enc", "Encoding", [("u", "UTF-8"), ("l", "Latin-1")], "u"), ("ro", "Open read-only", [], "false")]
FILTERS = [("Text files", [(0, "*.txt")]), ("All files", [(0, "*")])]
for kind, opts in (("open", {"filters": FILTERS, "choices": CHOICES}), ("save", {"filters": FILTERS}),
                   ("open", {"directory": True}), ("savefiles", {"files": [b"a.txt\0"]})):
    label = kind + (" folder" if opts.get("directory") else "")
    opts = dict(opts, current_folder=DOCS.encode() + b"\0")
    CH.settings().set("size", [1800, 1100])            # saved on a 4K screen at 200 %
    d = CH.Chooser(C.Request(kind, "", opts, "org.test.Fit", ""))
    getattr(d, "fit_to", lambda area: None)(WORK)    # (the old code had none: FAIL, not a crash)
    d.move(0, 0)
    t.ok(inside(d, WORK), "%s: a size saved on a bigger screen is cut to the 1366x768 work area" % label,
         (d.width(), d.height()))
    ms = d.minimumSizeHint()
    t.ok(ms.width() <= WORK.width() - CH.FRAME_ROOM[0] and ms.height() <= WORK.height() - CH.FRAME_ROOM[1],
         "%s: what the panels need fits 1366x768 at 100 %%" % label, (ms.width(), ms.height()))
    t.ok(d.width() >= ms.width() and d.height() >= ms.height(), "%s: cut no smaller than the panels need" % label,
         (d.width(), d.height(), ms.width(), ms.height()))
    d.show()
    app.processEvents()
    t.ok(d.bottom.geometry().bottom() <= d.height() and d.b_cancel.isVisible()
         and d.b_cancel.mapTo(d, d.b_cancel.rect().bottomRight()).x() <= d.width(),
         "%s: Cancel is inside the window" % label)
    d.cancel()
    app.processEvents()

CH.settings().set("size", [1800, 1100])
d = CH.Chooser(C.Request("open", "", {"current_folder": DOCS.encode() + b"\0"}, "org.test.Fit", ""))
d.place_for("")                                      # the portal's own call: the screen's work area
area = scr.availableGeometry()
t.ok(inside(d, area), "place_for: the dialog fits the screen it opens on", (d.geometry(), area))
d.cancel()
CH.settings().set("size", list(CH.DEFAULT_SIZE))
d = CH.Chooser(C.Request("open", "", {"current_folder": DOCS.encode() + b"\0"}, "org.test.Fit", ""))
d.place_for("")
t.eq((d.width(), d.height()), CH.DEFAULT_SIZE, "place_for: the default size is kept (it fits)")
d.cancel()
app.processEvents()
testing.qt_exit(t)
