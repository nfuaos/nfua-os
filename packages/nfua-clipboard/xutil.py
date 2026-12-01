"""Small X11 helpers through ctypes (no extra processes): which window is active, waiting
until keys are physically released, giving focus back and sending the paste keys (XTest).

Keys are sent as the keyboard's own key codes (Control_L + the key that carries 'v' in the
first layout), exactly like a real Ctrl+V, so the paste also works while the Ukrainian
layout is active.
"""

import ctypes
import ctypes.util
import os
import time

_x11 = _xtst = None
_dpy = None


class _XClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                ("data", ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _XClientMessage), ("pad", ctypes.c_long * 24)]


def _open():
    global _x11, _xtst, _dpy
    if _dpy:
        return _dpy
    _x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    _xtst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
    _x11.XOpenDisplay.restype = ctypes.c_void_p
    _x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    _x11.XDefaultRootWindow.restype = ctypes.c_ulong
    _x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    _x11.XInternAtom.restype = ctypes.c_ulong
    _x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    _x11.XKeysymToKeycode.restype = ctypes.c_ubyte
    _x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    _x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    _x11.XGetWindowProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
        ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
    _x11.XFree.argtypes = [ctypes.c_void_p]
    _x11.XSetErrorHandler.restype = ctypes.c_void_p
    _x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
    _x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                ctypes.POINTER(_XEvent)]
    _x11.XFlush.argtypes = [ctypes.c_void_p]
    _x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _x11.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong),
                                    ctypes.POINTER(ctypes.c_int)]
    _xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    _dpy = _x11.XOpenDisplay(None)
    if not _dpy:
        raise OSError("cannot open X display")
    return _dpy


def available():
    try:
        _open()
        return True
    except OSError:
        return False


def keycode(keysym):
    return _x11.XKeysymToKeycode(_open(), keysym)


# keysyms
XK_Shift_L, XK_Shift_R, XK_Control_L, XK_Control_R = 0xffe1, 0xffe2, 0xffe3, 0xffe4
XK_Alt_L, XK_Alt_R, XK_Super_L, XK_Super_R = 0xffe9, 0xffea, 0xffeb, 0xffec
XK_ISO_Level3_Shift, XK_Return, XK_KP_Enter, XK_v, XK_Insert = 0xfe03, 0xff0d, 0xff8d, 0x076, 0xff63

# released before the paste is sent: Meta/Alt/Shift held while Ctrl+V goes out would turn it
# into another shortcut (Meta+Ctrl+V, Ctrl+Shift+V ...), a held Enter would repeat
RELEASE_FIRST = (XK_Super_L, XK_Super_R, XK_Alt_L, XK_Alt_R, XK_ISO_Level3_Shift,
                 XK_Shift_L, XK_Shift_R, XK_Return, XK_KP_Enter, XK_v,
                 XK_Insert)   # Insert opens the flyout too; held + Ctrl+V = Ctrl+Insert = Copy


def held(keysyms=RELEASE_FIRST):
    """The keysyms of `keysyms` whose keys are physically down right now."""
    d = _open()
    keys = ctypes.create_string_buffer(32)
    _x11.XQueryKeymap(d, keys)
    out = []
    for ks in keysyms:
        kc = keycode(ks)
        if kc and keys.raw[kc // 8] & (1 << (kc % 8)):
            out.append(ks)
    return out


def _atom(name):
    return _x11.XInternAtom(_open(), name.encode(), 0)


def active_window():
    d = _open()
    root = _x11.XDefaultRootWindow(d)
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after, prop = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    ok = _x11.XGetWindowProperty(d, root, _atom("_NET_ACTIVE_WINDOW"), 0, 1, 0, 33,  # XA_WINDOW
                                 ctypes.byref(typ), ctypes.byref(fmt), ctypes.byref(n),
                                 ctypes.byref(after), ctypes.byref(prop))
    win = 0
    if ok == 0 and prop.value:
        if n.value:
            win = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
        _x11.XFree(prop)
    return win


def window_rect(win):
    """(x, y, w, h) of a window on the root, device pixels, or None."""
    if not win:
        return None
    d = _open()
    root = ctypes.c_ulong()
    xx, yy = ctypes.c_int(), ctypes.c_int()
    w, h, bw, depth = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    _x11.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                  ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    _x11.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                           ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong)]
    old = _x11.XSetErrorHandler(_IGNORE)       # the window may be gone already
    try:
        if not _x11.XGetGeometry(d, win, ctypes.byref(root), ctypes.byref(xx), ctypes.byref(yy),
                                 ctypes.byref(w), ctypes.byref(h), ctypes.byref(bw), ctypes.byref(depth)):
            return None
        rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        if not _x11.XTranslateCoordinates(d, win, root.value, 0, 0, ctypes.byref(rx), ctypes.byref(ry),
                                          ctypes.byref(child)):
            return None
        _x11.XSync(d, 0)
        return rx.value, ry.value, w.value, h.value
    finally:
        _x11.XSetErrorHandler(old)


_ERRH = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_IGNORE = _ERRH(lambda d, e: 0)


def focus_window():
    d = _open()
    w, rev = ctypes.c_ulong(), ctypes.c_int()
    _x11.XGetInputFocus(d, ctypes.byref(w), ctypes.byref(rev))
    return w.value


def activate(win):
    """Ask the window manager to activate `win` (as a pager would, so it is honoured)."""
    if not win:
        return
    d = _open()
    root = _x11.XDefaultRootWindow(d)
    ev = _XEvent()
    ev.xclient.type = 33                      # ClientMessage
    ev.xclient.send_event = 1
    ev.xclient.window = win
    ev.xclient.message_type = _atom("_NET_ACTIVE_WINDOW")
    ev.xclient.format = 32
    ev.xclient.data[0] = 2                    # source: pager
    ev.xclient.data[1] = 0                    # CurrentTime
    mask = (1 << 19) | (1 << 20)              # SubstructureRedirect | SubstructureNotify
    _x11.XSendEvent(d, root, 0, mask, ctypes.byref(ev))
    _x11.XFlush(d)


def _in_agent_session():
    import wire  # noqa: F401
    from nfua_common import automation
    return automation.in_environ()


def blocked():
    """Agent-session shells must never type into the user's real desktop (same rule as
    ~/.local/bin/xdotool).  The real daemon is started without those markers."""
    if not _in_agent_session() or os.environ.get("XDOTOOL_REAL_INPUT") == "1":
        return False
    disp = os.environ.get("DISPLAY", "")
    return disp in ("", ":0") or disp.startswith((":0.", "unix:0", "localhost:0"))


def send_paste(shift_insert=False):
    """Ctrl+V (or Shift+Insert) as real key presses.  False when blocked."""
    if blocked():
        try:
            with open(os.path.expanduser("~/.cache/xdotool-guard.log"), "a") as f:
                f.write(time.strftime("%F %T") + f" nfua-clipboard blocked paste pid={os.getpid()}\n")
        except OSError:
            pass
        return False
    d = _open()
    mod = keycode(XK_Shift_L if shift_insert else XK_Control_L)
    key = keycode(XK_Insert if shift_insert else XK_v)
    for kc, down in ((mod, 1), (key, 1), (key, 0), (mod, 0)):
        _xtst.XTestFakeKeyEvent(d, kc, down, 0)
        _x11.XSync(d, 0)
    return True


def window_type(win):
    """First _NET_WM_WINDOW_TYPE atom name of a window ('' when unknown)."""
    if not win:
        return ""
    d = _open()
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after, prop = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    old = _x11.XSetErrorHandler(_IGNORE)
    try:
        ok = _x11.XGetWindowProperty(d, win, _atom("_NET_WM_WINDOW_TYPE"), 0, 1, 0, 4,  # XA_ATOM
                                     ctypes.byref(typ), ctypes.byref(fmt), ctypes.byref(n),
                                     ctypes.byref(after), ctypes.byref(prop))
        _x11.XSync(d, 0)
    finally:
        _x11.XSetErrorHandler(old)
    name = ""
    if ok == 0 and prop.value:
        if n.value:
            a = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
            _x11.XGetAtomName.restype = ctypes.c_void_p
            _x11.XGetAtomName.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            p = _x11.XGetAtomName(d, a)
            if p:
                name = ctypes.string_at(p).decode()
                _x11.XFree(p)
        _x11.XFree(prop)
    return name


def selection_owner(name="CLIPBOARD"):
    """The window that owns an X selection right now (0 = nobody), straight from the server."""
    d = _open()
    _x11.XGetSelectionOwner.restype = ctypes.c_ulong
    _x11.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    return _x11.XGetSelectionOwner(d, _atom(name))


class _XSelectionClear(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("selection", ctypes.c_ulong), ("time", ctypes.c_ulong)]


def nudge_selection_clear(win, name="CLIPBOARD"):
    """Send `win` (our own clipboard window) a SelectionClear with the latest possible time.
    Qt then asks the server who really owns the selection and drops its cached ownership
    when that is someone else; the selection itself is not touched."""
    if not win:
        return
    d = _open()
    ev = _XEvent()
    sc = ctypes.cast(ctypes.byref(ev), ctypes.POINTER(_XSelectionClear)).contents
    sc.type = 29                                # SelectionClear
    sc.send_event = 1
    sc.window = win
    sc.selection = _atom(name)
    sc.time = 0xFFFFFFFF
    old = _x11.XSetErrorHandler(_IGNORE)
    try:
        _x11.XSendEvent(d, win, 0, 0, ctypes.byref(ev))
        _x11.XSync(d, 0)
    finally:
        _x11.XSetErrorHandler(old)


def bump_time(win):
    """Change a dummy property on our own window: the PropertyNotify it produces carries
    the server's current time, which Qt adopts as its timestamp for the next request."""
    if not win:
        return
    d = _open()
    _x11.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    old = _x11.XSetErrorHandler(_IGNORE)
    try:
        _x11.XChangeProperty(d, win, _atom("_NFUA_CLIPBOARD_TIME"), 31, 8, 0, b"", 0)   # XA_STRING
        _x11.XSync(d, 0)
    finally:
        _x11.XSetErrorHandler(old)


def window_class(win):
    """WM_CLASS of a window as a lower-case list [instance, class]; [] when unknown.
    The window may close between "which window is active" and this read: the BadWindow error
    then goes to _IGNORE (Xlib's default handler would print it and exit the whole daemon)."""
    if not win:
        return []
    d = _open()
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after, prop = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    old = _x11.XSetErrorHandler(_IGNORE)
    try:
        ok = _x11.XGetWindowProperty(d, win, _atom("WM_CLASS"), 0, 64, 0, 31,  # XA_STRING
                                     ctypes.byref(typ), ctypes.byref(fmt), ctypes.byref(n),
                                     ctypes.byref(after), ctypes.byref(prop))
        _x11.XSync(d, 0)
    finally:
        _x11.XSetErrorHandler(old)
    out = []
    if prop.value:
        if ok == 0:
            raw = ctypes.string_at(prop.value, n.value)
            out = [p.decode("latin-1").lower() for p in raw.split(b"\0") if p]
        _x11.XFree(prop)
    return out
