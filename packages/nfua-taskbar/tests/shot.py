#!/usr/bin/env python3
# shot.py out.png [x y w h]  — grab the private display (DISPLAY must be a private Xvfb)
import os, sys
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
os.environ["QT_QPA_PLATFORM"] = "xcb"; os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
s = app.primaryScreen()
a = [int(v) for v in sys.argv[2:6]] if len(sys.argv) > 5 else [0, 0, -1, -1]
s.grabWindow(0, *a).save(sys.argv[1])
