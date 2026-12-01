#!/usr/bin/env python3
"""A taskbar stand-in for the hidden test screen (never :0): a dock window along the bottom edge
with a _NET_WM_STRUT(_PARTIAL) of HEIGHT screen px, what win10taskbar sets, so xfwm4 shrinks the
work area (_NET_WORKAREA) and Qt's availableGeometry follows.  Plain Xlib, no Qt, no real taskbar.
Runs until it gets SIGTERM.   strutbar.py [HEIGHT=96]"""
import ctypes
import ctypes.util
import os
import signal
import sys
import time

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
H = int(sys.argv[1]) if len(sys.argv) > 1 else 96
x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultScreen.argtypes = [ctypes.c_void_p]
x.XRootWindow.restype = ctypes.c_ulong
x.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XDisplayWidth.argtypes = x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XCreateSimpleWindow.restype = ctypes.c_ulong
x.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                                  ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
x.XInternAtom.restype = ctypes.c_ulong
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                              ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
x.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XFlush.argtypes = [ctypes.c_void_p]
d = x.XOpenDisplay(None)
assert d, "no display"
scr = x.XDefaultScreen(d)
root = x.XRootWindow(d, scr)
sw, shh = x.XDisplayWidth(d, scr), x.XDisplayHeight(d, scr)
win = x.XCreateSimpleWindow(d, root, 0, shh - H, sw, H, 0, 0, 0x202020)


def atom(n):
    return x.XInternAtom(d, n.encode(), 0)


def prop(name, vals, typ="CARDINAL"):
    arr = (ctypes.c_long * len(vals))(*vals)
    x.XChangeProperty(d, win, atom(name), atom(typ), 32, 0, arr, len(vals))


prop("_NET_WM_WINDOW_TYPE", [atom("_NET_WM_WINDOW_TYPE_DOCK")], "ATOM")
prop("_NET_WM_STRUT", [0, 0, 0, H])
prop("_NET_WM_STRUT_PARTIAL", [0, 0, 0, H, 0, 0, 0, 0, 0, 0, 0, sw - 1])
x.XMapWindow(d, win)
x.XFlush(d)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    time.sleep(1)
