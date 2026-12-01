#!/usr/bin/python3
"""Real Qt windows for nfua-cad's tests (hidden screens only): normal, minimized, hidden after
show, desktop type, dock type, splash. Prints READY <name>=0x<id> ... and then runs its loop."""
import os, sys
D = os.environ.get("DISPLAY", "")
assert D.startswith(":") and int(D[1:].split(".")[0]) >= 100, "hidden screens only"
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(sys.argv[:1])
if os.environ.get("QTWINS_TRACE"):
    from PyQt6.QtCore import QAbstractNativeEventFilter
    import ctypes
    class F(QAbstractNativeEventFilter):
        def nativeEventFilter(self, kind, msg):
            ev = ctypes.cast(int(msg), ctypes.POINTER(ctypes.c_uint8 * 32)).contents
            if ev[0] & 0x7f == 33:
                d = bytes(ev)
                print("CLIENTMSG fmt=%d win=0x%x type=%d d0=%d d1=%d d2=0x%x" % (d[1], int.from_bytes(d[4:8], "little"),
                      int.from_bytes(d[8:12], "little"), int.from_bytes(d[12:16], "little"),
                      int.from_bytes(d[16:20], "little"), int.from_bytes(d[20:24], "little")), flush=True)
            return False, 0
    _f = F(); app.installNativeEventFilter(_f)
wins = {}

def mk(name, flags=Qt.WindowType.Window, attr=None, geo=(100, 100, 400, 300)):
    w = QWidget(None, flags)
    w.setWindowTitle("Qt %s" % name)
    if attr is not None:
        w.setAttribute(attr)
    w.setGeometry(*geo)
    wins[name] = w
    return w

mk("normal").show()
m = mk("minimized"); m.show()
h = mk("hidden"); h.show()
SW, SH = app.primaryScreen().geometry().width(), app.primaryScreen().geometry().height()   # 3840x2160 here
d = mk("desktop", Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint, Qt.WidgetAttribute.WA_X11NetWmWindowTypeDesktop,
       (0, 0, SW, SH)); d.show(); d.lower()
k = mk("dock", Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint, Qt.WidgetAttribute.WA_X11NetWmWindowTypeDock,
       (0, SH - 80, SW, 80)); k.show()

def later():
    m.showMinimized()
    h.hide()
    print("READY " + " ".join("%s=0x%x" % (n, int(w.winId())) for n, w in wins.items()), flush=True)
QTimer.singleShot(800, later)
app.exec()
