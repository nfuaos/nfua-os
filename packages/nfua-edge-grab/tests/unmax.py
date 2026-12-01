#!/usr/bin/env python3
"""unmax.py WINDOW: ask the window manager to drop both maximized states (hidden displays only)."""
import ctypes
import ctypes.util
import os
import sys

if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("unmax.py: only on a hidden test display")
x = ctypes.CDLL(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XInternAtom.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]


class ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("l", ctypes.c_long * 5)]


class Event(ctypes.Union):
    _fields_ = [("xclient", ClientMessage), ("pad", ctypes.c_long * 24)]


d = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(d)
a = lambda n: x.XInternAtom(d, n.encode(), 0)                     # noqa: E731
ev = Event()
ev.xclient.type, ev.xclient.window, ev.xclient.format = 33, int(sys.argv[1], 0), 32
ev.xclient.message_type = a("_NET_WM_STATE")
ev.xclient.l[0], ev.xclient.l[1], ev.xclient.l[2], ev.xclient.l[3] = 0, a("_NET_WM_STATE_MAXIMIZED_VERT"), \
    a("_NET_WM_STATE_MAXIMIZED_HORZ"), 1
x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(Event)]
x.XSendEvent(d, root, 0, (1 << 19) | (1 << 20), ctypes.byref(ev))
x.XCloseDisplay.argtypes = [ctypes.c_void_p]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XSync(d, 0)
x.XCloseDisplay(d)
