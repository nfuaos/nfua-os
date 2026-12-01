#!/usr/bin/env python3
"""Screenshots of every part of the UI, offscreen at 200 % (for looking at, not asserting).
NOT A TEST: a screenshot tool, not run by any suite.

    tests/visual_offscreen.py [out_dir]"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.expanduser("~/.cache/nfua-photoviewer-test")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "visual")
os.makedirs(OUT, exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("NFUA_SHELL_THEME", "dark")
os.environ.setdefault("QT_SCALE_FACTOR", "2")
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)   # XFCE sets a bare "2" that would stack on top (4x)
os.environ.pop("DISPLAY", None)
os.environ["NFUA_PHOTOVIEWER_CONFIG"] = os.path.join(OUT, "config.json")
os.environ["NFUA_PHOTOVIEWER_SERVER"] = os.path.join(OUT, "viewer.sock")
sys.path.insert(0, os.path.dirname(HERE))

import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common import fonts  # noqa: E402
from PyQt6.QtCore import QPoint, qInstallMessageHandler
from PyQt6.QtGui import QFont, QImageReader
from PyQt6.QtWidgets import QApplication, QDialog, QMenu

import decode as D
import viewer as V

app = QApplication(["visual"])
app.setStyle("Fusion")
app.setPalette(V.dark_palette())
app.setFont(QFont(fonts.family("ui"), 9))
app.setStyleSheet(V.ui.STYLE)
qInstallMessageHandler(D.qt_message)
QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
cfg = V.load_config()
cfg["geometry"] = [0, 0, 1100, 720]
cfg["resident"] = False
A = V.App(app, cfg)
C = os.path.join(ROOT, "corpus")
shots = []


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.003)


def save(widget, name):
    p = os.path.join(OUT, name)
    widget.grab().save(p)
    shots.append(p)


def menu_exec(self, *a, **k):
    self.adjustSize()
    save(self, f"menu-{len(shots):02d}.png")
    for act in self.actions():
        if act.menu() is not None and act.text() == "Open with":
            act.menu().adjustSize()
            save(act.menu(), "menu-open-with.png")


QMenu.exec = menu_exec
QDialog.exec = lambda self: (self.adjustSize(), save(self, "properties.png"))

w = A.open(os.path.join(C, "jpeg_exif_thumb_big.jpg"))
pump(0.8)
save(w, "window.png")
w.context_menu(QPoint(100, 100))
w.file_menu(w.top.file_btn)
w.canvas.set_zoom(1.0)
pump(0.6)
save(w, "zoomed-100.png")
w.zoom_menu()
w.show_zoom_popup()
pump(0.1)
save(w.zoom_popup, "zoom-popup.png")
w.zoom_popup.close()
w.properties()
w.open_path(os.path.join(C, "raw_full_preview.dng"))
pump(0.5)
w.properties()
os.replace(os.path.join(OUT, "properties.png"), os.path.join(OUT, "properties-raw.png"))
w.open_path(os.path.join(C, "jpeg_truncated.jpg"))
pump(0.5)
save(w, "partial.png")
w.open_path(os.path.join(C, "garbage.png"))
pump(0.5)
save(w, "damaged.png")
w.open_path(os.path.join(C, "webp_lossless_alpha.webp"))
pump(0.5)
w.canvas.set_zoom(3)
pump(0.3)
save(w, "transparent-zoom.png")
w.open_path(os.path.join(C, "jpeg_exif_thumb_big.jpg"))
pump(0.4)
w.enter_full()
w.resize(1600, 900)
pump(0.3)
w.on_activity()
pump(0.2)
save(w, "fullscreen.png")
w.leave_full()
w.leave_full()
w.cfg["info_panel"] = False
w.toggle_panel("info_panel")
w.cfg["filmstrip"] = False
w.toggle_panel("filmstrip")
w.resize(1500, 900)
w.open_path(os.path.join(C, "jpeg_gps.jpg"))
pump(1.5)
save(w, "panels.png")
w.open_path(os.path.join(C, "video_clip.mp4"))
pump(1.5)
save(w, "video.png")
w.cfg["info_panel"] = w.cfg["filmstrip"] = False
print("\n".join(shots))
os._exit(0)
