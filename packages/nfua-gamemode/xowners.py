"""Who owns the clipboard: pids of the X clients owning CLIPBOARD / PRIMARY (ctypes, no toolkit).

A frozen clipboard owner makes every paste wait (the requester asks the owner for the data and
the owner never answers), also inside the game's chat. Game Mode therefore never freezes them.
The owner window's client pid comes from the X-Resource extension (works for hidden selection
windows that carry no _NET_WM_PID); without it, the window's _NET_WM_PID.
"""

import ctypes
import ctypes.util
import os

SELECTIONS = ("CLIPBOARD", "PRIMARY")


class _Spec(ctypes.Structure):
    _fields_ = [("client", ctypes.c_ulong), ("mask", ctypes.c_uint)]


class _Value(ctypes.Structure):
    _fields_ = [("spec", _Spec), ("length", ctypes.c_long), ("value", ctypes.c_void_p)]


_LIBS = {}


def _libs():
    if "x" not in _LIBS:
        try:
            x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x.XInternAtom.restype = ctypes.c_ulong
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XGetSelectionOwner.restype = ctypes.c_ulong
            x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            _LIBS["x"] = x
        except OSError:
            _LIBS["x"] = None
        try:
            r = ctypes.CDLL(ctypes.util.find_library("XRes") or "libXRes.so.1")
            r.XResQueryClientIds.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(_Spec),
                                             ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.POINTER(_Value))]
            r.XResGetClientPid.restype = ctypes.c_int
            r.XResGetClientPid.argtypes = [ctypes.POINTER(_Value)]
            r.XResClientIdsDestroy.argtypes = [ctypes.c_long, ctypes.POINTER(_Value)]
            _LIBS["res"] = r
        except (OSError, AttributeError):
            _LIBS["res"] = None
    return _LIBS["x"], _LIBS["res"]


def _pid_of(dpy, res, win):
    if res is None:
        return None
    spec = _Spec(win, 2)                       # XRES_CLIENT_ID_PID_MASK
    n = ctypes.c_long(0)
    vals = ctypes.POINTER(_Value)()
    try:
        if res.XResQueryClientIds(dpy, 1, ctypes.byref(spec), ctypes.byref(n), ctypes.byref(vals)) != 0:
            return None
        pid = None
        for i in range(n.value):
            p = res.XResGetClientPid(ctypes.byref(vals[i]))
            if p > 0:
                pid = p
        res.XResClientIdsDestroy(n, vals)
        return pid
    except Exception:                          # noqa: BLE001
        return None


def owner_pids(display=None):
    """{pid: [selection names]} of the clipboard owners on DISPLAY (default $DISPLAY)."""
    display = display if display is not None else os.environ.get("DISPLAY", "")
    if not display:
        return {}
    x, res = _libs()
    if x is None:
        return {}
    dpy = x.XOpenDisplay(display.encode())
    if not dpy:
        return {}
    out = {}
    try:
        for name in SELECTIONS:
            win = x.XGetSelectionOwner(dpy, x.XInternAtom(dpy, name.encode(), 0))
            if win:
                pid = _pid_of(dpy, res, win)
                if pid:
                    out.setdefault(pid, []).append(name)
    finally:
        x.XCloseDisplay(dpy)
    return out
