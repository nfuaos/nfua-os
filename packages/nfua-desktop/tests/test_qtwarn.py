"""No freeze from Qt warnings in threads (2026-11-20, found in Photo Viewer): the Desktop installs no
Python Qt message handler (Qt would call it on the warning thread, which then needs the GIL while the
GUI thread may hold it inside a Qt call waiting for that thread).  Checks: no qInstallMessageHandler in
the Desktop's or the Explorer's own code, and a stress run: decode threads warning on purpose while
the GUI thread draws tinted svgs, under a watchdog (a freeze ends the test with a traceback, exit 1).
Offscreen.        python3 tests/test_qtwarn.py"""
import faulthandler, os, re, sys, threading, time
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: F401
wire.setup()
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


EXPLORER = wire.env("EXPLORER") or os.path.join(os.path.dirname(ROOT), "nfua-explorer")
hits = []
for base in (ROOT, EXPLORER):
    for f in sorted(os.listdir(base)):
        if f.endswith(".py"):
            for i, line in enumerate(open(os.path.join(base, f), encoding="utf-8"), 1):
                if re.search(r"qInstallMessageHandler\(\s*[A-Za-z_]", line) and "None" not in line \
                        and "prev" not in line:
                    hits.append("%s:%d" % (f, i))
check("no Python Qt message handler in the Desktop's or the Explorer's own code", not hits, hits)

from PyQt6.QtCore import QSize, qInstallMessageHandler
from PyQt6.QtGui import QImage, QImageReader
from PyQt6.QtWidgets import QApplication
app = QApplication([])
prev = qInstallMessageHandler(None)
check("nothing installed one here either", prev is None)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32"><g fill="none" stroke="#0078d7" stroke-width="1.65"><rect x="3.2" y="6.2" width="25.6" height="16.4"/></g></svg>'
BAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64            # a broken PNG: Qt warns while reading it
import tempfile
TMP = tempfile.mkdtemp(prefix="w10d-qtwarn-", dir=os.path.expanduser("~/.cache"))
BADF, SVGF = os.path.join(TMP, "broken.png"), os.path.join(TMP, "glyph.svg")
open(BADF, "wb").write(BAD)
open(SVGF, "wb").write(SVG)
# Pictures are read from files, as the Desktop / Explorer read thumbnails (a QIODevice made in Python
# would make the C++ reader call back into Python for its virtuals: a test artifact, not the app).
stop = threading.Event()
warned = [0]


def worker():
    while not stop.is_set():
        QImage(BADF)
        QImageReader(BADF).read()
        warned[0] += 1


QImage(BADF)                       # the image plugins load on the GUI thread first, as in the real app
QImageReader(SVGF).read()
faulthandler.dump_traceback_later(int(os.environ.get("QTWARN_WATCHDOG", "60")), exit=True)      # a freeze: tracebacks of every thread, exit 1
threads = [threading.Thread(target=worker, daemon=True) for _ in range(4)]
for t in threads:
    t.start()
drawn, end = 0, time.time() + 6
while time.time() < end:
    rd = QImageReader(SVGF)
    rd.setScaledSize(QSize(64, 64))
    if not rd.read().isNull():
        drawn += 1
    app.processEvents()
stop.set()
for t in threads:
    t.join(10)
faulthandler.cancel_dump_traceback_later()
import shutil
shutil.rmtree(TMP, ignore_errors=True)
check("6 s of warning decode threads while the GUI thread draws svgs: no freeze", drawn > 50 and warned[0] > 50
      and not any(t.is_alive() for t in threads), (drawn, warned[0]))
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
from nfua_common import testing  # noqa: E402
testing.qt_exit(1 if fails else 0)
