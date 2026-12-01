"""The X11 calls Computer Management needs for hosting other apps' windows (ctypes on libX11;
no python3-xlib on this PC): input focus, moving / sizing the hosted window, atoms.

One own connection to $DISPLAY, opened on first use. Everything here works on the host's own
windows or on the hosted app's main window, which lives inside the host's slot."""

import ctypes
import ctypes.util
import os

_x = None
_dpy = None


def _lib():
    global _x
    if _x is None:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        x.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XMoveResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_uint, ctypes.c_uint]
        x.XSetErrorHandler.restype = ctypes.c_void_p
        x.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        _x = x
    return _x


_HANDLER_T = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


@_HANDLER_T
def _ignore_errors(_d, _e):        # BadWindow after a hosted app went away: not fatal
    return 0


def available():
    return bool(os.environ.get("DISPLAY")) and os.environ.get("QT_QPA_PLATFORM", "xcb") in ("", "xcb")


def dpy():
    global _dpy
    if _dpy is None:
        x = _lib()
        _dpy = x.XOpenDisplay(os.environ.get("DISPLAY", "").encode() or None)
        if not _dpy:
            raise RuntimeError("cannot open the X display")
        x.XSetErrorHandler(ctypes.cast(_ignore_errors, ctypes.c_void_p))
    return _dpy


def focus():
    w, r = ctypes.c_ulong(), ctypes.c_int()
    _lib().XGetInputFocus(dpy(), ctypes.byref(w), ctypes.byref(r))
    return w.value


def set_focus(wid):
    if wid:
        _lib().XSetInputFocus(dpy(), wid, 2, 0)          # RevertToParent, CurrentTime
        _lib().XFlush(dpy())


def move_resize(wid, x, y, w, h):
    if wid:
        _lib().XMoveResizeWindow(dpy(), wid, int(x), int(y), max(1, int(w)), max(1, int(h)))
        _lib().XFlush(dpy())


def atom(name):
    return _lib().XInternAtom(dpy(), name.encode(), 0)
