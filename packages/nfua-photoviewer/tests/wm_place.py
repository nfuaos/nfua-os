#!/usr/bin/env python3
"""The window's place under the real window manager (xfwm4): maximise -> restore keeps the normal
place, a minimized window comes back in front, a saved place restores to the same frame place, and
the place saved at close is what the next window opens at.

    tests/gui.sh wm_place            (nfua_common's hidden harness, with the window manager)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if not os.environ.get("NFUA_COMMON_HIDDEN") or os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("run this through tests/gui.sh (private screen); never on the real desktop")
ROOT = os.path.join(os.environ.get("REAL_HOME") or os.path.expanduser("~"), ".cache", "nfua-photoviewer-test")
BOX = os.path.join(os.environ["W"], "pv-place")
os.makedirs(BOX, exist_ok=True)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["QT_SCALE_FACTOR"] = "2"
os.environ.update(NFUA_PHOTOVIEWER_CONFIG=os.path.join(BOX, "config.json"),
                  NFUA_PHOTOVIEWER_SERVER=os.path.join(BOX, "v.sock"),
                  NFUA_PHOTOVIEWER_LOG=os.path.join(BOX, "error.log"))
sys.path.insert(0, os.path.dirname(HERE))

import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common import fonts, testing  # noqa: E402
from nfua_common.testing import wmcheck  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from PyQt6.QtGui import QFont  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import ui  # noqa: E402
import viewer as V  # noqa: E402

qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
qapp.setStyle("Fusion")
qapp.setPalette(V.dark_palette())
qapp.setFont(QFont(fonts.family("ui"), 9))
qapp.setStyleSheet(ui.STYLE)
app = V.App(qapp, V.load_config())
t = Checks("photoviewer place")
pic = os.path.join(ROOT, "corpus", "jpeg_basic.jpg")

w = app.open(pic)
wmcheck.spin(800)
wmcheck.maximize_restore(t, w, tracker=w.track)
wmcheck.raise_from_behind(t, w)
wmcheck.save_restore(t, w, app.new_window, tracker=w.track)

# the place saved at close is the place of the next window; a maximized close remembers the normal place
w.move(w.x() + 40, w.y() + 30)
wmcheck.spin(500)
want = [w.x(), w.y(), w.width(), w.height()]
w.showMaximized()
wmcheck.spin(800)
w.close()
wmcheck.spin(300)
cfg = json.load(open(os.environ["NFUA_PHOTOVIEWER_CONFIG"]))
t.eq(cfg.get("geometry"), want, "close while maximized saves the normal place")
t.ok(cfg.get("maximized") is True, "... and that it was maximized")
w2 = app.open(pic)
wmcheck.spin(800)
t.ok(wmcheck.qws.is_big(w2), "the next window opens maximized")
w2.close()
wmcheck.spin(300)
cfg = json.load(open(os.environ["NFUA_PHOTOVIEWER_CONFIG"]))
t.eq(cfg.get("geometry"), want, "a window that opened maximized keeps the normal place for the next save")
testing.qt_exit(t)
