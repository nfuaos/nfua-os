#!/usr/bin/env python3
"""Lock-order stress: decode threads that warn on purpose (truncated / broken pictures read through
QImageReader, with the viewer's own Qt message handler installed) while the GUI thread keeps
painting tinted slot glyphs of ever new sizes (cache misses).  A watchdog kills the run with all
thread stacks when it hangs (the 2026-11-20 freeze: Qt image-plugin lock vs the GIL).

    tests/stress_gate.py [seconds]"""

import faulthandler
import os
import random
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import _isolate  # noqa: E402,F401
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
sys.path.insert(0, PROJ)
SECS = float(sys.argv[1]) if len(sys.argv) > 1 else 20
faulthandler.dump_traceback_later(SECS + 60, exit=True)      # watchdog: stacks, then exit 1

from PyQt6.QtCore import qInstallMessageHandler  # noqa: E402
from PyQt6.QtGui import QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import decode as D  # noqa: E402
import ui  # noqa: E402

app = QApplication([])
qInstallMessageHandler(D.qt_message)
tmp = os.path.join(_isolate.ROOT, "stress-gate")
os.makedirs(tmp, exist_ok=True)
good = QImage(300, 200, QImage.Format.Format_RGB32)
good.fill(0x336699)
files = []
for i in range(6):
    p = os.path.join(tmp, f"b{i}.jpg")
    good.save(p, "JPEG")
    data = open(p, "rb").read()
    open(p, "wb").write(data[:len(data) // 2 - i * 7])        # cut short: libjpeg warns
    files.append(p)

pool = D.Pool(threads=3)


def job(path):
    def fn():
        with D._Collect() as msgs:
            for _ in range(20):
                D.QImageReader(path).read()
        return len(msgs)
    return fn


class J:
    cancelled = False
    started = False
    result = error = None
    prio = 0

    def __init__(self, fn):
        self.fn = fn

    def __lt__(self, o):
        return self.seq < o.seq


slots = ["photoviewer.picture", "symbol.warning", "symbol.zoom-in", "symbol.zoom-out"]
rnd = random.Random(3)
img = QImage(200, 200, QImage.Format.Format_ARGB32)
end = time.time() + SECS
paints = skipped = jobs = 0
while time.time() < end:
    while pool.pending() < 6:
        pool.submit(J(job(rnd.choice(files))))
        jobs += 1
    p = QPainter(img)
    for _ in range(10):
        ok = ui.draw_glyph(p, rnd.choice(slots), 50, 50, rnd.randint(8, 64), rnd.choice(["#ffffff", "#123456", "#abcdef"]))
        paints += 1
        skipped += 0 if ok else 1
    p.end()
    app.processEvents()
pool.stop()
print(f"stress_gate: {jobs} decode jobs, {paints} glyph draws ({skipped} skipped for the gate), no hang")
