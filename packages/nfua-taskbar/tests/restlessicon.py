#!/usr/bin/env python3
"""restlessicon.py LOGFILE
An old-style (XEmbed) tray icon for tests that never paints the same twice: on every Expose (nothing
else) it fills itself with the next shade. It never changes by itself, so a tray that keeps reading it is
answering its own clears. Plain Xlib through ctypes (no GTK, no cairo bridge needed). Repaints are counted
in LOGFILE (one number, rewritten)."""
import ctypes
import ctypes.util
import os
import select
import sys
import time

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
LOG = sys.argv[1]
x = ctypes.CDLL(ctypes.util.find_library("X11"))
V, L, U, I = ctypes.c_void_p, ctypes.c_long, ctypes.c_ulong, ctypes.c_int
x.XOpenDisplay.restype = V
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = U
x.XDefaultRootWindow.argtypes = [V]
x.XCreateSimpleWindow.restype = U
x.XCreateSimpleWindow.argtypes = [V, U, I, I, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, U, U]
x.XInternAtom.restype = U
x.XInternAtom.argtypes = [V, ctypes.c_char_p, I]
x.XGetSelectionOwner.restype = U
x.XGetSelectionOwner.argtypes = [V, U]
x.XSelectInput.argtypes = [V, U, L]
x.XSetWindowBackground.argtypes = [V, U, U]
x.XClearWindow.argtypes = [V, U]
x.XFlush.argtypes = [V]
x.XPending.argtypes = [V]
x.XNextEvent.argtypes = [V, V]
x.XConnectionNumber.argtypes = [V]
x.XSendEvent.argtypes = [V, U, I, L, V]
x.XChangeProperty.argtypes = [V, U, U, U, I, I, V, I]


class Ev(ctypes.Structure):
    _fields_ = [("type", I), ("serial", U), ("send_event", I), ("display", V), ("window", U),
                ("message_type", U), ("format", I), ("l", L * 5), ("pad", L * 16)]


d = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(d)
win = x.XCreateSimpleWindow(d, root, -100, -100, 24, 24, 0, 0, 0x336699)
x.XSelectInput(d, win, 1 << 15)                      # ExposureMask
name = b"restlessicon"
x.XChangeProperty(d, win, x.XInternAtom(d, b"WM_CLASS", 0), x.XInternAtom(d, b"STRING", 0), 8, 0,
                  ctypes.c_char_p(name + b"\0" + name + b"\0"), len(name) * 2 + 2)
x.XFlush(d)
n = 0


def paint():
    global n
    n += 1
    v = n * 37 % 200 + 30
    x.XSetWindowBackground(d, win, (v << 16) | ((255 - v) << 8) | 0x80)
    x.XClearWindow(d, win)
    x.XFlush(d)
    with open(LOG, "w") as f:
        f.write("%d\n" % n)


docked = False
fd = x.XConnectionNumber(d)
ev = Ev()
while True:
    if not docked:
        owner = x.XGetSelectionOwner(d, x.XInternAtom(d, b"_NET_SYSTEM_TRAY_S0", 0))
        if owner:
            m = Ev()
            m.type, m.window, m.format = 33, owner, 32
            m.message_type = x.XInternAtom(d, b"_NET_SYSTEM_TRAY_OPCODE", 0)
            m.l[0], m.l[1], m.l[2] = 0, 0, win              # SYSTEM_TRAY_REQUEST_DOCK
            x.XSendEvent(d, owner, 0, 0, ctypes.byref(m))
            x.XFlush(d)
            docked = True
    while x.XPending(d):
        x.XNextEvent(d, ctypes.byref(ev))
        if ev.type == 12:                                  # Expose
            paint()
    select.select([fd], [], [], 0.3 if not docked else 5.0)
    time.sleep(0)
