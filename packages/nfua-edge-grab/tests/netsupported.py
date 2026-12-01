#!/usr/bin/env python3
"""netsupported.py has|strip ATOM: look for / remove one atom in the root _NET_SUPPORTED list
(hidden test displays :100 and up only). has: prints 1 / 0."""
import ctypes
import ctypes.util
import os
import re
import sys

m = re.fullmatch(r":(\d+)(\.\d+)?", os.environ.get("DISPLAY", ""))
if not m or int(m.group(1)) < 100:
    sys.exit("netsupported.py: hidden test displays :100 and up only")
x = ctypes.CDLL(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XInternAtom.restype = ctypes.c_ulong
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
                                 ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                 ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
                                 ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                              ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(d)
sup = x.XInternAtom(d, b"_NET_SUPPORTED", 0)
want = x.XInternAtom(d, sys.argv[2].encode(), 0)
t, f, n, after, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
x.XGetWindowProperty(d, root, sup, 0, 4096, 0, 4, ctypes.byref(t), ctypes.byref(f), ctypes.byref(n),
                     ctypes.byref(after), ctypes.byref(data))
atoms = list(ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[:n.value]) if data.value else []
if sys.argv[1] == "has":
    print(1 if want in atoms else 0)
else:
    keep = [a for a in atoms if a != want]
    arr = (ctypes.c_ulong * max(1, len(keep)))(*keep)
    x.XChangeProperty(d, root, sup, 4, 32, 0, arr, len(keep))
    x.XSync(d, 0)
