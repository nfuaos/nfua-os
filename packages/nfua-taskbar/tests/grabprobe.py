#!/usr/bin/env python3
"""What a lock screen meets: try to grab the keyboard and the pointer on the HIDDEN test screen, print
"keyboard N pointer N" (0 = GrabSuccess, 1 = AlreadyGrabbed), let go at once. Never :0."""
import ctypes
import ctypes.util
import os
import sys

if os.environ.get("DISPLAY") in (None, "", ":0", ":0.0") or os.environ.get("DISPLAY") != os.environ.get("NFUA_HIDDEN_DISPLAY"):
    sys.exit("hidden test screen only")
x = ctypes.CDLL(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                           ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
x.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(d)
k = x.XGrabKeyboard(d, root, 0, 1, 1, 0)
p = x.XGrabPointer(d, root, 0, 0, 1, 1, 0, 0, 0)
x.XUngrabKeyboard(d, 0)
x.XUngrabPointer(d, 0)
x.XSync(d, 0)
print("keyboard %d pointer %d" % (k, p))
