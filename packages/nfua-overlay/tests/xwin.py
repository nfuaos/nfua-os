"""Stand-in game window for the tests (ctypes Xlib): a window with WM_CLASS, _NET_WM_PID = this
process, made the root's _NET_ACTIVE_WINDOW (there is no window manager in the test). Runs on
the harness's hidden screen only, until killed (by pid). Usage: xwin.py CLASS [SECONDS]
($XWIN_GEOMETRY=x,y,w,h places it, $XWIN_TITLE sets _NET_WM_NAME)"""
import ctypes
import os
import sys
import time

from ctypes import c_char_p, c_int, c_long, c_ulong, c_void_p, POINTER, Structure

if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0") or not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    sys.exit("xwin.py: hidden test screen only")
X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = c_void_p
X.XOpenDisplay.argtypes = [c_char_p]
X.XDefaultRootWindow.restype = c_ulong
X.XDefaultRootWindow.argtypes = [c_void_p]
X.XCreateSimpleWindow.restype = c_ulong
X.XCreateSimpleWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_int, c_int, c_int, c_ulong, c_ulong]
X.XInternAtom.restype = c_ulong
X.XInternAtom.argtypes = [c_void_p, c_char_p, c_int]
X.XChangeProperty.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_int, c_int, c_void_p, c_int]
X.XMapWindow.argtypes = [c_void_p, c_ulong]
X.XFlush.argtypes = [c_void_p]
X.XSetClassHint.argtypes = [c_void_p, c_ulong, c_void_p]


class ClassHint(Structure):
    _fields_ = [("res_name", c_char_p), ("res_class", c_char_p)]


cls = sys.argv[1].encode()
d = X.XOpenDisplay(None)
root = X.XDefaultRootWindow(d)
gx, gy, gw, gh = (int(v) for v in (os.environ.get("XWIN_GEOMETRY") or "0,0,320,200").split(","))   # no WM: placed as asked
w = X.XCreateSimpleWindow(d, root, gx, gy, gw, gh, 0, 0, 0x336699)
hint = ClassHint(cls, cls)
X.XSetClassHint(d, w, ctypes.byref(hint))
CARD = X.XInternAtom(d, b"CARDINAL", 0)
WIN = X.XInternAtom(d, b"WINDOW", 0)
pid = (c_long * 1)(os.getpid())
X.XChangeProperty(d, w, X.XInternAtom(d, b"_NET_WM_PID", 0), CARD, 32, 0, pid, 1)
if os.environ.get("XWIN_TITLE"):                          # _NET_WM_NAME as a game would set it
    title = os.environ["XWIN_TITLE"].encode()
    X.XChangeProperty(d, w, X.XInternAtom(d, b"_NET_WM_NAME", 0), X.XInternAtom(d, b"UTF8_STRING", 0), 8, 0,
                      title, len(title))
X.XMapWindow(d, w)
wid = (c_long * 1)(w)
X.XChangeProperty(d, root, X.XInternAtom(d, b"_NET_ACTIVE_WINDOW", 0), WIN, 32, 0, wid, 1)
X.XFlush(d)
print(hex(w), flush=True)
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 600)
