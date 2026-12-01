#!/usr/bin/env python3
"""A stand-in for a hardware key's normal owner (the Xfce shortcut that runs nfua-osd, a media player):
passive grabs of the named keys on the root window of the HIDDEN test screen; every press is written to
FILE as "press KEYSYM".   keyowner.py FILE KEYSYM...   Never :0."""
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
x.XStringToKeysym.restype = ctypes.c_ulong
x.XStringToKeysym.argtypes = [ctypes.c_char_p]
x.XKeysymToKeycode.restype = ctypes.c_ubyte
x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int]
x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(d)
names = {}
for name in sys.argv[2:]:
    code = x.XKeysymToKeycode(d, x.XStringToKeysym(name.encode()))
    if code:
        names[code] = name
        x.XGrabKey(d, code, 1 << 15, root, 0, 1, 1)          # AnyModifier, async
x.XSync(d, 0)
with open(sys.argv[1], "a") as f:
    f.write("ready %s\n" % " ".join(sorted(names.values())))
ev = (ctypes.c_long * 24)()
while True:
    x.XNextEvent(d, ev)
    raw = bytes(ev)
    etype = int.from_bytes(raw[0:4], "little")
    if etype == 2:                                            # KeyPress: keycode at offset 84 (XKeyEvent)
        code = int.from_bytes(raw[84:88], "little")
        with open(sys.argv[1], "a") as f:
            f.write("press %s\n" % names.get(code, code))
