#!/usr/bin/python3
"""0.2.18: tinted slot pictures drawn on the GUI thread while decode threads read damaged pictures
with a Python Qt message handler installed (Photo Viewer's fuzz froze here: the GUI thread's
QImageReader(svg) and a decode thread's warning met on Qt's image-plugin lock and the GIL).
Run under nfua_offscreen in its own process: a watchdog dumps every thread and exits 3 when the
run takes longer than it may. Args: [seconds] [threads]."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import faulthandler
import os
import sys
import tempfile
import threading
import time

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 6
faulthandler.dump_traceback_later(int(SECONDS + 40), exit=True)     # a hang: every thread's stack, exit

from PyQt6.QtCore import QBuffer, QIODevice, qInstallMessageHandler  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage, QImageReader, QPainter  # noqa: E402

app = QGuiApplication(sys.argv[:1])
from nfua_common import assets  # noqa: E402
from nfua_common.qt import assets as qa  # noqa: E402

msgs = [0]


def handler(mode, ctx, msg):                        # Python, needs the GIL (as Photo Viewer's does)
    msgs[0] += 1


qInstallMessageHandler(handler)
base = tempfile.mkdtemp(prefix="stress-slots-", dir=os.environ.get("XDG_CACHE_HOME") or None)
img = QImage(400, 300, QImage.Format.Format_RGB32)
img.fill(0xff336699)
files = []
for fmt in ("TIFF", "PNG", "JPG", "BMP"):
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(b, fmt)
    data = bytes(b.data())
    for cut in (2, 3):
        p = os.path.join(base, "cut%d.%s" % (cut, fmt.lower()))
        with open(p, "wb") as f:
            f.write(data[:len(data) // cut])
        files.append(p)
stop = [False]
decodes = [0]


def decode():
    i = 0
    while not stop[0]:
        im = QImageReader(files[i % len(files)]).read()   # by path: every plugin is asked
        if not im.isNull():
            ob = QBuffer()
            ob.open(QIODevice.OpenModeFlag.WriteOnly)
            im.save(ob, "PNG")
        i += 1
        decodes[0] += 1


threads = [threading.Thread(target=decode, daemon=True) for _ in range(THREADS)]
for t in threads:
    t.start()
slots = [s for s in assets.shared().order if assets.shared().slots[s]["tint"]]
canvas = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
t0, n = time.time(), 0
while time.time() - t0 < SECONDS:
    qa._slot_cache.clear()
    qa._file_cache.clear()                           # render every time: the worst case
    p = QPainter(canvas)
    s = slots[n % len(slots)]
    qa.draw_slot(p, s, 16, 16, 8 + n % 25, "#%06x" % (n * 2654435761 % 0xffffff), ratio=1.0 + (n % 5) * 0.25)
    p.end()
    qa.pixmap(assets.resolve(s, 16), 16, colour="#ffffff", ratio=2.0)
    n += 1
stop[0] = True
for t in threads:
    t.join(10)
faulthandler.cancel_dump_traceback_later()
print("PASS %d slot pictures drawn on the GUI thread while %d threads decoded %d damaged pictures "
      "(%d Qt messages to a Python handler) in %.0f s: no freeze" % (n, THREADS, decodes[0], msgs[0], SECONDS))
print("stress: 1 passed, 0 failed", flush=True)
import shutil  # noqa: E402
if os.path.realpath(base).startswith(os.path.realpath(os.environ.get("XDG_CACHE_HOME") or "/nonexistent") + os.sep):
    shutil.rmtree(base, ignore_errors=True)
os._exit(0)
