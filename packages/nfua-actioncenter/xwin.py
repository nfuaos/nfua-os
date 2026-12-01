"""Small X11 helpers through ctypes: the active window, the managed windows (topmost
first) with their pid and WM_CLASS, and asking the window manager (xfwm4) to activate one (as a pager does, so
focus-stealing prevention lets it through).  Used to bring an app forward when one of its
notifications is clicked."""

import ctypes
import ctypes.util

_x11 = None
_dpy = None
_atoms = {}


class _XClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                ("data", ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _XClientMessage), ("pad", ctypes.c_long * 24)]


_ERRH = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_IGNORE = _ERRH(lambda d, e: 0)


def _open():
    global _x11, _dpy
    if _dpy:
        return _dpy
    _x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    _x11.XOpenDisplay.restype = ctypes.c_void_p
    _x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    _x11.XDefaultRootWindow.restype = ctypes.c_ulong
    _x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    _x11.XInternAtom.restype = ctypes.c_ulong
    _x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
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
    _dpy = _x11.XOpenDisplay(None)
    if not _dpy:
        raise OSError("cannot open X display")
    _x11.XSetErrorHandler(ctypes.cast(_IGNORE, ctypes.c_void_p))   # windows may vanish any time
    return _dpy


def _atom(name):
    a = _atoms.get(name)
    if a is None:
        a = _atoms[name] = _x11.XInternAtom(_open(), name.encode(), 0)
    return a


def _prop(win, name, typ, longs=4096):
    d = _open()
    t, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after, prop = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    ok = _x11.XGetWindowProperty(d, win, _atom(name), 0, longs, 0, typ, ctypes.byref(t),
                                 ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(after), ctypes.byref(prop))
    if ok != 0 or not prop.value:
        return None, 0, 0
    return prop, n.value, fmt.value


def _cardinals(win, name, typ):
    prop, n, fmt = _prop(win, name, typ)
    if prop is None:
        return []
    try:
        if fmt != 32:
            return []
        arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
        return [arr[i] for i in range(n)]
    finally:
        _x11.XFree(prop)


def root():
    d = _open()
    return _x11.XDefaultRootWindow(d)


def active_window():
    v = _cardinals(root(), "_NET_ACTIVE_WINDOW", 33)          # XA_WINDOW
    return v[0] if v else 0


def windows():
    """Managed windows, topmost first."""
    return list(reversed(_cardinals(root(), "_NET_CLIENT_LIST_STACKING", 33)))


def pid(win):
    v = _cardinals(win, "_NET_WM_PID", 6)                     # XA_CARDINAL
    return v[0] if v else 0


def wm_class(win):
    prop, n, fmt = _prop(win, "WM_CLASS", 31, 256)            # XA_STRING
    if prop is None:
        return ("", "")
    try:
        raw = ctypes.string_at(prop, n)
    finally:
        _x11.XFree(prop)
    parts = raw.decode("utf-8", "replace").split("\0")
    return (parts[0] if parts else "", parts[1] if len(parts) > 1 else "")


def _norm(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def find_app_window(app_pid=0, names=()):
    """Topmost window of the app: same pid first, then WM_CLASS matching one of `names`
    (desktop entry, its last part, the app name)."""
    wins = windows()
    if app_pid:
        for w in wins:
            if pid(w) == app_pid:
                return w
    keys = [k for k in {_norm(n) for n in names if n} if len(k) >= 3]
    if not keys:
        return 0
    for w in wins:
        inst, cls = wm_class(w)
        for c in (_norm(inst), _norm(cls)):
            if c and any(k == c or k in c or c in k for k in keys):
                return w
    return 0


def is_fullscreen(win):
    """True when `win` has _NET_WM_STATE_FULLSCREEN (a game or video in full screen)."""
    if not win:
        return False
    return _atom("_NET_WM_STATE_FULLSCREEN") in _cardinals(win, "_NET_WM_STATE", 4)   # XA_ATOM


def set_fullscreen(win, on):
    """Ask the window manager to put `win` in / out of full screen (used by tests)."""
    d = _open()
    ev = _XEvent()
    ev.xclient.type = 33
    ev.xclient.send_event = 1
    ev.xclient.window = win
    ev.xclient.message_type = _atom("_NET_WM_STATE")
    ev.xclient.format = 32
    ev.xclient.data[0] = 1 if on else 0
    ev.xclient.data[1] = _atom("_NET_WM_STATE_FULLSCREEN")
    ev.xclient.data[3] = 2
    r = root()
    _x11.XSendEvent(d, r, 0, (1 << 19) | (1 << 20), ctypes.byref(ev))
    _x11.XFlush(d)


def keyboard_grab_free():
    """True when nobody holds an active keyboard grab (tests: grab and release at once)."""
    d = _open()
    _x11.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_ulong]
    _x11.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    r = _x11.XGrabKeyboard(d, root(), 0, 1, 1, 0)   # GrabModeAsync, CurrentTime
    if r == 0:
        _x11.XUngrabKeyboard(d, 0)
    _x11.XSync(d, 0)
    return r == 0


class _XModifierKeymap(ctypes.Structure):
    _fields_ = [("max_keypermod", ctypes.c_int), ("modifiermap", ctypes.POINTER(ctypes.c_ubyte))]


def replay_key(keycode, state=0):
    """Press `keycode` again through XTest (the panel just let go of the keyboard) with the
    modifiers of the original press (`state`, X mask: Shift 1, Control 4, Mod1/Alt 8,
    Mod4/Super 64), so the global shortcut's passive grab fires as if nothing had been in
    between.  Modifiers the user still holds are left alone; ones already let go (a quick
    tap) are pressed for the replay and released after it.  A key still held is released
    and pressed anew (X ignores a press of a key that is down) and the user's own release
    ends it; a key already up gets press + release.  Nothing is
    ever left stuck.  Returns True when the key was still held."""
    d = _open()
    xtst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
    xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    _x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    _x11.XGetModifierMapping.restype = ctypes.POINTER(_XModifierKeymap)
    _x11.XGetModifierMapping.argtypes = [ctypes.c_void_p]
    _x11.XFreeModifiermap.argtypes = [ctypes.POINTER(_XModifierKeymap)]
    _x11.XSync(d, 0)
    keys = ctypes.create_string_buffer(32)
    _x11.XQueryKeymap(d, keys)

    def down(code):
        return bool(keys.raw[code // 8] & (1 << (code % 8)))

    fake_mods = []
    mm = _x11.XGetModifierMapping(d)
    try:
        per = mm.contents.max_keypermod
        for bit in (0, 2, 3, 6):                       # Shift, Control, Mod1, Mod4
            if not state & (1 << bit):
                continue
            codes = [mm.contents.modifiermap[bit * per + i] for i in range(per)]
            codes = [c for c in codes if c]
            if codes and not any(down(c) for c in codes):
                fake_mods.append(codes[0])
    finally:
        _x11.XFreeModifiermap(mm)
    held = down(keycode)
    for c in fake_mods:
        xtst.XTestFakeKeyEvent(d, c, 1, 0)
    if held:                                  # a press of a key that is down is ignored:
        xtst.XTestFakeKeyEvent(d, keycode, 0, 0)   # release, then press anew
    xtst.XTestFakeKeyEvent(d, keycode, 1, 0)
    if not held:
        xtst.XTestFakeKeyEvent(d, keycode, 0, 0)
    for c in reversed(fake_mods):
        xtst.XTestFakeKeyEvent(d, c, 0, 0)
    _x11.XSync(d, 0)
    return held


class _XRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short),
                ("w", ctypes.c_ushort), ("h", ctypes.c_ushort)]


_xext = None


def round_rects(w, h, r):
    """Rows (x, y, width, 1) of a w x h rectangle with corner radius r, all in pixels: a
    pixel belongs to the shape when its centre is inside the corner circle."""
    r = max(0, min(int(r), w // 2, h // 2))
    out = []
    for i in range(r):
        dy = r - (i + 0.5)
        inset = int(r - (r * r - dy * dy) ** 0.5 + 0.5)
        out.append((inset, i, w - 2 * inset, 1))
        out.append((inset, h - 1 - i, w - 2 * inset, 1))
    if h > 2 * r:
        out.append((0, r, w, h - 2 * r))
    return out


def round_shape(win, w, h, r):
    """Cut window `win` to a rounded rectangle in DEVICE pixels (X Shape extension).  Qt's
    own setMask works in logical pixels, which at 200 % gives 2-pixel stair steps."""
    global _xext
    dpy = _open()
    if _xext is None:
        _xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
        _xext.XShapeCombineRectangles.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(_XRect), ctypes.c_int, ctypes.c_int, ctypes.c_int]
    rows = round_rects(int(w), int(h), int(r))
    arr = (_XRect * len(rows))(*[_XRect(*t) for t in rows])
    _xext.XShapeCombineRectangles(dpy, int(win), 0, 0, 0, arr, len(rows), 0, 0)   # ShapeBounding, ShapeSet
    _x11.XFlush(dpy)
    return len(rows)


class _XPropertyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("atom", ctypes.c_ulong), ("time", ctypes.c_ulong), ("state", ctypes.c_int)]


class _XAnyEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xproperty", _XPropertyEvent), ("pad", ctypes.c_long * 24)]


class ActiveWindowWatcher:
    """Watches root PropertyNotify for _NET_ACTIVE_WINDOW changes using QSocketNotifier."""

    def __init__(self, on_change):
        self._cb = on_change
        self._x = None
        self._dpy = None
        self._fd = -1
        self._notifier = None
        self._atom_active = 0
        self._dead = False
        self._io_cb = None
        try:
            from nfua_common import x11 as common_x11
            if not common_x11.platform_is_x11():
                return
        except Exception:
            import os
            if not os.environ.get("DISPLAY"):
                return
        try:
            from PyQt6.QtCore import QSocketNotifier
            x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x.XInternAtom.restype = ctypes.c_ulong
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
            x.XConnectionNumber.restype = ctypes.c_int
            x.XConnectionNumber.argtypes = [ctypes.c_void_p]
            x.XPending.restype = ctypes.c_int
            x.XPending.argtypes = [ctypes.c_void_p]
            x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XAnyEvent)]
            x.XFlush.argtypes = [ctypes.c_void_p]
            x.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x.XSetErrorHandler.restype = ctypes.c_void_p
            x.XSetErrorHandler.argtypes = [ctypes.c_void_p]
            x.XSetErrorHandler(ctypes.cast(_IGNORE, ctypes.c_void_p))
            dpy = x.XOpenDisplay(None)
            if not dpy:
                return
            self._x = x
            self._dpy = dpy
            if hasattr(x, "XSetIOErrorExitHandler"):
                ioh = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
                self._io_cb = ioh(self._on_io_error)
                x.XSetIOErrorExitHandler.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
                x.XSetIOErrorExitHandler(dpy, ctypes.cast(self._io_cb, ctypes.c_void_p), None)
            root_win = x.XDefaultRootWindow(dpy)
            self._atom_active = x.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
            x.XSelectInput(dpy, root_win, 1 << 22)  # PropertyChangeMask
            x.XFlush(dpy)
            if self._dead:
                self.close()
                return
            self._fd = x.XConnectionNumber(dpy)
            self._notifier = QSocketNotifier(self._fd, QSocketNotifier.Type.Read)
            self._notifier.activated.connect(self._drain)
        except Exception:
            self.close()

    def _on_io_error(self, _dpy, _data):
        self._dead = True
        self._dpy = None

    def _drain(self):
        if self._dead or not self._dpy or not self._x or self._fd < 0:
            self.close()
            return
        try:
            import select
            p = select.poll()
            p.register(self._fd, select.POLLIN | select.POLLERR | select.POLLHUP | select.POLLNVAL)
            ready = p.poll(0)
            if ready and (ready[0][1] & (select.POLLERR | select.POLLHUP | select.POLLNVAL)):
                self.close()
                return
            ev = _XAnyEvent()
            changed = False
            while self._dpy and not self._dead and self._x.XPending(self._dpy) > 0:
                self._x.XNextEvent(self._dpy, ctypes.byref(ev))
                if ev.type == 28 and ev.xproperty.atom == self._atom_active:  # PropertyNotify = 28
                    changed = True
            if self._dead or not self._dpy:
                self.close()
                return
            if changed:
                self._cb()
        except Exception:
            self.close()

    def close(self):
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        if self._dpy and self._x and not self._dead:
            try:
                self._x.XCloseDisplay(self._dpy)
            except Exception:
                pass
        self._dpy = None
        self._x = None
        self._fd = -1
