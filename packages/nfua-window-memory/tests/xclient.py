#!/usr/bin/env python3
"""A stand-in X client for the tests (plain libX11 through ctypes, no toolkit).

    xclient.py INSTANCE [WxH+X+Y] [static]

Opens one top-level window with WM_CLASS = INSTANCE / Wmtest, _NET_WM_PID = its own pid and a
title (with "static": StaticGravity in its size hints, as browsers and mpv ask), maps it, prints its window id (decimal) on stdout and then reads one command per line on
stdin; every command answers "ok" once the X server has it:
    move X Y        XMoveWindow (a ConfigureRequest the window manager places, like a user move)
    size W H        XResizeWindow
    max | unmax     _NET_WM_STATE add / remove MAXIMIZED_VERT + MAXIMIZED_HORZ (client message)
    min             XIconifyWindow
    show            XMapRaised
    quit            destroys the window and exits (also on end of input)
Only for private test displays (:100 and up): it refuses :0 .. :99.
"""
import ctypes
import ctypes.util
import os
import re
import sys

m = re.match(r"^:(\d+)", os.environ.get("DISPLAY", ""))
if not m or int(m.group(1)) < 100:
    sys.exit("xclient.py: only on a private test display :100 and up (DISPLAY=%r)" % os.environ.get("DISPLAY"))

ct = ctypes
X = ct.CDLL(ctypes.util.find_library("X11"))
X.XOpenDisplay.restype = ct.c_void_p
X.XOpenDisplay.argtypes = [ct.c_char_p]
X.XDefaultRootWindow.restype = ct.c_ulong
X.XDefaultRootWindow.argtypes = [ct.c_void_p]
X.XCreateSimpleWindow.restype = ct.c_ulong
X.XCreateSimpleWindow.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_int, ct.c_int, ct.c_uint, ct.c_uint, ct.c_uint,
                                  ct.c_ulong, ct.c_ulong]
X.XInternAtom.restype = ct.c_ulong
X.XInternAtom.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_int]
X.XChangeProperty.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_ulong, ct.c_ulong, ct.c_int, ct.c_int, ct.c_void_p,
                              ct.c_int]
for f in ("XMapRaised", "XMoveWindow", "XResizeWindow", "XDestroyWindow", "XSync", "XIconifyWindow",
          "XSendEvent", "XStoreName", "XSetClassHint", "XSetWMNormalHints"):
    getattr(X, f).restype = ct.c_int
X.XMapRaised.argtypes = [ct.c_void_p, ct.c_ulong]
X.XMoveWindow.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_int, ct.c_int]
X.XResizeWindow.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_uint, ct.c_uint]
X.XDestroyWindow.argtypes = [ct.c_void_p, ct.c_ulong]
X.XSync.argtypes = [ct.c_void_p, ct.c_int]
X.XIconifyWindow.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_int]
X.XSendEvent.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_int, ct.c_long, ct.c_void_p]
X.XStoreName.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_char_p]


class Hint(ct.Structure):
    _fields_ = [("res_name", ct.c_char_p), ("res_class", ct.c_char_p)]


class SizeHints(ct.Structure):          # XSizeHints: only flags + x, y, width, height are used
    _fields_ = [("flags", ct.c_long), ("x", ct.c_int), ("y", ct.c_int), ("width", ct.c_int), ("height", ct.c_int),
                ("min_width", ct.c_int), ("min_height", ct.c_int), ("max_width", ct.c_int),
                ("max_height", ct.c_int), ("width_inc", ct.c_int), ("height_inc", ct.c_int),
                ("min_aspect", ct.c_int * 2), ("max_aspect", ct.c_int * 2), ("base_width", ct.c_int),
                ("base_height", ct.c_int), ("win_gravity", ct.c_int)]


X.XSetClassHint.argtypes = [ct.c_void_p, ct.c_ulong, ct.POINTER(Hint)]
X.XSetWMNormalHints.argtypes = [ct.c_void_p, ct.c_ulong, ct.POINTER(SizeHints)]
X.XSetErrorHandler(ct.CFUNCTYPE(ct.c_int, ct.c_void_p, ct.c_void_p)(lambda d, e: 0))

instance = sys.argv[1].encode()
g = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", sys.argv[2] if len(sys.argv) > 2 else "640x480+100+100")
w, h, x, y = (int(v) for v in g.groups())
dpy = X.XOpenDisplay(None)
if not dpy:
    sys.exit("xclient.py: no display")
root = X.XDefaultRootWindow(dpy)
win = X.XCreateSimpleWindow(dpy, root, x, y, w, h, 0, 0, 0xffffff)
X.XSetClassHint(dpy, win, ct.byref(Hint(instance, b"Wmtest")))
X.XStoreName(dpy, win, b"window spots test window")
static = len(sys.argv) > 3 and sys.argv[3] == "static"
X.XSetWMNormalHints(dpy, win, ct.byref(SizeHints(flags=1 | 2 | 4 | 8 | (512 if static else 0), x=x, y=y, width=w,
                                                 height=h, win_gravity=10 if static else 1)))  # US/P pos+size, PWinGravity
pid = (ct.c_long * 1)(os.getpid())
X.XChangeProperty(dpy, win, X.XInternAtom(dpy, b"_NET_WM_PID", 0), 6, 32, 0, pid, 1)       # CARDINAL
X.XMapRaised(dpy, win)
X.XSync(dpy, 0)
print(win, flush=True)

STATE = X.XInternAtom(dpy, b"_NET_WM_STATE", 0)
MAXV = X.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_VERT", 0)
MAXH = X.XInternAtom(dpy, b"_NET_WM_STATE_MAXIMIZED_HORZ", 0)


def wm_state(action):
    ev = (ct.c_long * 24)()
    ct.c_int.from_buffer(ev, 0).value = 33                    # ClientMessage
    ev[4] = win                                               # window
    ev[5] = STATE                                             # message_type
    ct.c_int.from_buffer(ev, 48).value = 32                   # format
    ev[7], ev[8], ev[9], ev[10] = action, MAXV, MAXH, 1       # data.l[0..3]
    X.XSendEvent(dpy, root, 0, (1 << 19) | (1 << 20), ev)     # SubstructureNotify | SubstructureRedirect


for line in sys.stdin:
    cmd = line.split()
    if not cmd:
        continue
    if cmd[0] == "move":
        X.XMoveWindow(dpy, win, int(cmd[1]), int(cmd[2]))
    elif cmd[0] == "size":
        X.XResizeWindow(dpy, win, int(cmd[1]), int(cmd[2]))
    elif cmd[0] == "max":
        wm_state(1)
    elif cmd[0] == "unmax":
        wm_state(0)
    elif cmd[0] == "min":
        X.XIconifyWindow(dpy, win, 0)
    elif cmd[0] == "show":
        X.XMapRaised(dpy, win)
    elif cmd[0] == "quit":
        break
    X.XSync(dpy, 0)
    print("ok", flush=True)
X.XDestroyWindow(dpy, win)
X.XSync(dpy, 0)
