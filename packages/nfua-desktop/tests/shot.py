#!/usr/bin/env python3
# shot.py out.png [x y w h]  -- picture of the private display (never :0); x y w h in screen pixels
import os, sys
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
a = [int(v) for v in sys.argv[2:6]] if len(sys.argv) > 5 else [0, 0, -1, -1]
app.primaryScreen().grabWindow(0, *a).save(sys.argv[1])
