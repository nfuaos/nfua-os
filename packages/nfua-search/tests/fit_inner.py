#!/usr/bin/env python3
"""X5 (Wave B2): every Search window fits a 1366 x 768 screen at 100 %: the Search settings window (its
first size and its smallest size inside the work area; the content scrolls), the normal flyout and the
box-mode panel (P1) at a taskbar box near the bottom left.  Runs inside nfua_hidden --no-wm --screen
1366x768 --scale 1 against a throwaway sandbox; no searchd (offline), nothing is started (dry run).

    python3 tests/fit_inner.py
"""
import json
import os
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check   # noqa: E402

check = Check()
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "refusing to run on the real display"
TMP = tempfile.mkdtemp(prefix="nfua-search-fit.", dir=os.environ.get("W") or None)
for d in ("cfg", "cache", "data", "run"):
    os.makedirs(os.path.join(TMP, d))
with open(os.path.join(TMP, "cfg", "config.json"), "w") as f:
    json.dump({"locations": [], "nightly": ""}, f)
os.environ.update(NFUA_SEARCH_CONFIG_DIR=TMP + "/cfg", NFUA_SEARCH_CACHE_DIR=TMP + "/cache",
                  NFUA_SEARCH_DATA_DIR=TMP + "/data", NFUA_SEARCH_RUNTIME_DIR=TMP + "/run", NFUA_SEARCH_DRYRUN="1",
                  NFUA_SEARCH_SOCKET=TMP + "/run/none.sock", NFUA_SEARCH_FENCE=TMP,
                  NFUA_TASKBAR_GEOMETRY_FILE=TMP + "/none.json", QT_QPA_PLATFORMTHEME="generic")
os.environ.pop("QT_SCALE_FACTOR", None)

from PyQt6.QtWidgets import QApplication   # noqa: E402
app = QApplication(sys.argv[:1])
scr = app.primaryScreen()
g, a = scr.geometry(), scr.availableGeometry()
check((g.width(), g.height()) == (1366, 768) and abs(scr.devicePixelRatio() - 1) < 1e-6,
      "a 1366 x 768 screen at 100 %", (g, scr.devicePixelRatio()))


def pump(secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


def inside(r, area):
    return r.left() >= area.left() and r.top() >= area.top() and r.right() <= area.right() and r.bottom() <= area.bottom()


check.section("Search settings window")
import settings   # noqa: E402
w = settings.Settings()
w.move(a.topLeft())
w.show()
pump(0.6)
fg = w.frameGeometry()
check(inside(fg, a), "its first size fits the work area (%d x %d in %d x %d)" % (fg.width(), fg.height(), a.width(), a.height()),
      (fg, a))
ms = w.minimumSizeHint()
check(ms.width() <= a.width() and ms.height() <= a.height(), "its smallest size fits too (%d x %d)" % (ms.width(), ms.height()))
w.resize(a.width(), a.height())
pump(0.3)
check(w.width() <= a.width() and w.height() <= a.height(), "resized to the whole work area: nothing forces it larger",
      (w.width(), w.height()))
w.close()

check.section("flyout and box-mode panel")
import flyout   # noqa: E402
f = flyout.Flyout()
f.open()
pump(0.5)
check(inside(f.frameGeometry(), g), "the normal flyout is on the screen (%s, %s layout)" % (f.geometry(), f.mode),
      f.geometry())
f.close()
rect = (48, 768 - 36, 300, 32)                    # a taskbar box near the bottom left (root px = logical here)
f.open_box(rect)
pump(0.5)
fr = f.frameGeometry()
check(inside(fr, g) and fr.bottom() + 1 <= rect[1], "the box panel is on the screen, above the box (%s)" % fr, fr)
check(f.mode == "compact", "1366 x 768 picks the Compact layout for it too", f.mode)
f.end_box()
pump(0.2)
check(not f.isVisible() and f.box is None, "box mode ends")

import shutil   # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
import libpath  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.qt_exit(check.done(), app=app)
