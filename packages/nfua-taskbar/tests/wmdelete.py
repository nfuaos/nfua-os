#!/usr/bin/env python3
"""wmdelete.py XID: ask a window to close the way the window manager does on Alt+F4 or the X
button (WM_DELETE_WINDOW message). Private test displays only."""
import ctypes
import os
import sys

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
x = ctypes.CDLL("libX11.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XInternAtom.restype = ctypes.c_ulong
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]


class ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("l", ctypes.c_long * 5), ("pad", ctypes.c_long * 8)]


d = x.XOpenDisplay(None)
ev = ClientMessage()
ev.type, ev.window, ev.format = 33, int(sys.argv[1], 0), 32
ev.message_type = x.XInternAtom(d, b"WM_PROTOCOLS", 0)
ev.l[0] = x.XInternAtom(d, b"WM_DELETE_WINDOW", 0)
x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
x.XSendEvent(d, ev.window, 0, 0, ctypes.byref(ev))
x.XFlush(ctypes.c_void_p(d))
x.XCloseDisplay(ctypes.c_void_p(d))
