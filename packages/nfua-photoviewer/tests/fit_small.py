#!/usr/bin/env python3
"""A 1366 x 768 screen at 100 %, offscreen (run by test_viewer.py's small_screen test in its own
process: the screen is fixed when Qt starts; alone it isolates itself like every suite):
  - a first window fits the work area;
  - a second window cascaded from one near the bottom-right corner stays inside the screen;
  - the Properties dialog of a picture with many camera rows fits the screen (its rows scroll).
Prints "ok  ..." / "FAIL ..." lines and "N passed, M failed"."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
ROOT = _isolate.ROOT
BOX = os.path.join(_isolate.BOX, "fit-small")
os.makedirs(BOX, exist_ok=True)
SCREEN = os.path.join(BOX, "screen.json")
with open(SCREEN, "w") as f:
    json.dump({"screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                            "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, f)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + SCREEN
for k in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR", "DISPLAY"):
    os.environ.pop(k, None)
os.environ["XDG_DATA_HOME"] = os.path.join(BOX, "xdg-data")
os.environ["XDG_CACHE_HOME"] = os.path.join(BOX, "xdg-cache")
os.environ["XDG_CONFIG_HOME"] = os.path.join(BOX, "xdg-config")
os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
os.environ.setdefault("NFUA_SHELL_THEME", "dark")
os.environ["NFUA_PHOTOVIEWER_CONFIG"] = os.path.join(BOX, "config.json")
os.environ["NFUA_PHOTOVIEWER_SERVER"] = os.path.join(BOX, "viewer.sock")
os.environ["NFUA_PHOTOVIEWER_LOG"] = os.path.join(BOX, "error.log")
sys.path.insert(0, os.path.dirname(HERE))

import time  # noqa: E402

from PyQt6.QtWidgets import QApplication  # noqa: E402

import meta  # noqa: E402
import viewer as V  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "   [%s]" % (detail,) if detail and not ok else ""), flush=True)


def pump(sec=0.1):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.003)


app = QApplication(["fit-small"])
area = app.primaryScreen().availableGeometry()
check("the stand-in screen is 1366 x 768 at 100 %", (area.width(), area.height()) == (1366, 768)
      and app.primaryScreen().devicePixelRatio() == 1.0, (area, app.primaryScreen().devicePixelRatio()))
cfg = V.load_config()
cfg["resident"] = False
APP = V.App(app, cfg)
pic = os.path.join(ROOT, "sort", "img1.jpg")
w1 = APP.open(pic)
pump(0.3)
check("a first window fits the work area", area.contains(w1.frameGeometry()), w1.frameGeometry())
# a window near the bottom-right corner, then a second one: the cascade step stays inside the screen
w1.move(area.right() - w1.width() - 5, area.bottom() - w1.height() - 5)
pump(0.1)
APP.cfg["geometry"] = [w1.x(), w1.y(), w1.width(), w1.height()]
w2 = APP.open(pic)                                # every open is a window of its own, cascaded from the last one
pump(0.3)
check("a second window cascaded from one in the corner stays inside the screen", area.contains(w2.frameGeometry()),
      (w2.frameGeometry(), area))
# the Properties dialog of a picture with forty camera rows
real = meta.describe_camera
meta.describe_camera = lambda info: [("Camera tag %d" % i, "value %d of a long camera text" % i) for i in range(40)]
try:
    d = V.PropertiesDialog(w1, pic, None)
finally:
    meta.describe_camera = real
d.show()
pump(0.3)
g = d.frameGeometry()
check("Properties with 40 camera rows fits the 1366 x 768 screen (%d px tall)" % g.height(), g.height() <= area.height(),
      g)
sa = getattr(d, "rows_area", None)
check("... its rows scroll (every row can be reached)", sa is not None and sa.verticalScrollBar().maximum() > 0,
      sa and sa.verticalScrollBar().maximum())
d.close()
for w in list(APP.windows):
    w.close()
pump(0.1)
print("\n%d passed, %d failed" % (passed, failed), flush=True)
APP.store.pool.stop()
os._exit(1 if failed else 0)
