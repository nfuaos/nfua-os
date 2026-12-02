"""X11 helpers through ctypes on the taskbar's own X connection (no extra packages).

Struts for the dock window, Show Desktop, keyboard layout (XKB group) with change events,
global key grabs (Super+1..9, volume keys) and reading text properties of other windows.
Events of this connection are read from the GLib main loop (see X.attach).
"""
import ctypes
import ctypes.util
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ubyte, c_ulong, c_void_p

_x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
_x.XOpenDisplay.restype = c_void_p
_x.XOpenDisplay.argtypes = [c_char_p]
_x.XDefaultRootWindow.restype = c_ulong
_x.XDefaultRootWindow.argtypes = [c_void_p]
_x.XInternAtom.restype = c_ulong
_x.XInternAtom.argtypes = [c_void_p, c_char_p, c_int]
_x.XChangeProperty.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_int, c_int, c_void_p, c_int]
_x.XDeleteProperty.argtypes = [c_void_p, c_ulong, c_ulong]
_x.XGetWindowProperty.argtypes = [c_void_p, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong,
                                  POINTER(c_ulong), POINTER(c_int), POINTER(c_ulong),
                                  POINTER(c_ulong), POINTER(c_void_p)]
_x.XFree.argtypes = [c_void_p]
_x.XFlush.argtypes = [c_void_p]
_x.XSync.argtypes = [c_void_p, c_int]
_x.XPending.argtypes = [c_void_p]
_x.XEventsQueued.argtypes = [c_void_p, c_int]
_x.XNextEvent.argtypes = [c_void_p, c_void_p]
_x.XConnectionNumber.argtypes = [c_void_p]
_x.XKeysymToKeycode.argtypes = [c_void_p, c_ulong]
_x.XKeysymToKeycode.restype = c_ubyte
_x.XGrabKey.argtypes = [c_void_p, c_int, c_uint, c_ulong, c_int, c_int, c_int]
_x.XUngrabKey.argtypes = [c_void_p, c_int, c_uint, c_ulong]
_x.XkbGetState.argtypes = [c_void_p, c_uint, c_void_p]
_x.XkbLockGroup.argtypes = [c_void_p, c_uint, c_uint]
_x.XkbQueryExtension.argtypes = [c_void_p, POINTER(c_int), POINTER(c_int), POINTER(c_int),
                                 POINTER(c_int), POINTER(c_int)]
_x.XkbSelectEventDetails.argtypes = [c_void_p, c_uint, c_uint, c_ulong, c_ulong]

_x.XQueryPointer.argtypes = [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_ulong), POINTER(c_int), POINTER(c_int),
                             POINTER(c_int), POINTER(c_int), POINTER(c_uint)]
_x.XGetGeometry.argtypes = [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_int), POINTER(c_int), POINTER(c_uint),
                            POINTER(c_uint), POINTER(c_uint), POINTER(c_uint)]
_x.XWarpPointer.argtypes = [c_void_p, c_ulong, c_ulong, c_int, c_int, c_uint, c_uint, c_int, c_int]
_x.XTranslateCoordinates.argtypes = [c_void_p, c_ulong, c_ulong, c_int, c_int, POINTER(c_int), POINTER(c_int),
                                     POINTER(c_ulong)]
try:                                    # pointer barriers (the hard screen edge)
    _xfixes = ctypes.CDLL(ctypes.util.find_library("Xfixes") or "libXfixes.so.3")
    _xfixes.XFixesQueryVersion.argtypes = [c_void_p, POINTER(c_int), POINTER(c_int)]
    _xfixes.XFixesCreatePointerBarrier.restype = c_ulong
    _xfixes.XFixesCreatePointerBarrier.argtypes = [c_void_p, c_ulong, c_int, c_int, c_int, c_int, c_int, c_int, c_void_p]
    _xfixes.XFixesDestroyPointerBarrier.argtypes = [c_void_p, c_ulong]
except OSError:
    _xfixes = None

_ERRFUNC = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)


_own_displays = set()
_previous_handler = None


def _on_error(dpy, ev):
    """X errors on our own connection (a key already grabbed, a window that just closed) are
    counted and ignored; errors on GTK's connection go to GTK's handler as before."""
    if dpy in _own_displays or not _previous_handler:
        X.errors += 1
        try:                            # XErrorEvent: type, display, resourceid, serial, then 3 bytes:
            raw = ctypes.string_at(ev, 35)          # error code, request code, minor code
            X.last_error = (raw[32], raw[33], raw[34])
        except Exception:
            pass
        return 0
    return _previous_handler(dpy, ev)


_error_handler = _ERRFUNC(_on_error)   # keep a reference, X calls it later
_x.XSetErrorHandler.restype = _ERRFUNC
_x.XSetErrorHandler.argtypes = [_ERRFUNC]


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("message_type", c_ulong), ("format", c_int), ("l", c_long * 5)]


class XKeyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("root", c_ulong), ("subwindow", c_ulong), ("time", c_ulong),
                ("x", c_int), ("y", c_int), ("x_root", c_int), ("y_root", c_int),
                ("state", c_uint), ("keycode", c_uint), ("same_screen", c_int)]


class XPropertyEvent(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("atom", c_ulong), ("time", c_ulong), ("state", c_int)]


class XEvent(ctypes.Union):
    _fields_ = [("type", c_int), ("xclient", XClientMessageEvent), ("xkey", XKeyEvent),
                ("xproperty", XPropertyEvent), ("pad", c_long * 24)]


_x.XSelectInput.argtypes = [c_void_p, c_ulong, c_long]
_x.XSetInputFocus.argtypes = [c_void_p, c_ulong, c_int, c_ulong]
_x.XMapWindow.argtypes = [c_void_p, c_ulong]
_x.XMapRaised.argtypes = [c_void_p, c_ulong]
PROPERTY_NOTIFY = 28
PROPERTY_CHANGE_MASK = 1 << 22


_x.XSendEvent.argtypes = [c_void_p, c_ulong, c_int, c_long, POINTER(XEvent)]

KEY_PRESS = 2
MOD_SHIFT, MOD_LOCK, MOD_CTRL, MOD_ALT, MOD_NUM, MOD_SUPER = 1, 2, 4, 8, 16, 64
XKB_USE_CORE_KBD = 0x100


class X:
    errors = 0
    last_error = None          # (error code, request code, minor code) of the newest one

    def __init__(self):
        self.d = _x.XOpenDisplay(None)
        if not self.d:
            raise RuntimeError("cannot open the X display")
        global _previous_handler
        _own_displays.add(self.d)
        prev = _x.XSetErrorHandler(_error_handler)
        if _previous_handler is None and prev and ctypes.cast(prev, c_void_p).value != \
                ctypes.cast(_error_handler, c_void_p).value:
            _previous_handler = prev
        self.root = _x.XDefaultRootWindow(self.d)
        self._atoms = {}
        self._keys = {}            # (keycode, mods) -> callback
        self.listeners = []        # callables(XEvent) for every other event (xembed.py)
        self.on_layout = None      # called when the keyboard layout (XKB group) changes
        self.property_events = 0   # PropertyNotify events read on this connection (the idle test counts them)
        self._xkb_event = None
        op, ev, er = c_int(), c_int(), c_int()
        major, minor = c_int(1), c_int(0)
        if _x.XkbQueryExtension(self.d, byref(op), byref(ev), byref(er), byref(major), byref(minor)):
            self._xkb_event = ev.value
            # XkbStateNotify = 2, XkbGroupStateMask = 1 << 4
            _x.XkbSelectEventDetails(self.d, XKB_USE_CORE_KBD, 2, 1 << 4, 1 << 4)
        _x.XFlush(self.d)

    # ---- main loop -------------------------------------------------------------------------
    def attach(self, GLib):
        """Read this connection's events from the GLib main loop."""
        GLib.io_add_watch(_x.XConnectionNumber(self.d), GLib.PRIORITY_DEFAULT,
                          GLib.IOCondition.IN, lambda *_: self.pump() or True)
        # A call that waits for an answer (XSync, XQueryPointer, XGetImage ...) also reads waiting
        # events into Xlib's queue; the socket is then empty and the watch above stays silent. Such a
        # call is always made from inside a turn of the main loop, so a source that looks at that
        # queue (no round trip) before the loop goes to sleep again never leaves a key press or a
        # dock request lying, and it never wakes the loop by itself (this was a 30 ms timer once:
        # 33 wake-ups a second on an idle desktop).
        x = self

        class Queued(GLib.Source):
            def prepare(self):
                return bool(_x.XEventsQueued(x.d, 0)), -1

            def check(self):
                return bool(_x.XEventsQueued(x.d, 0))

            def dispatch(self, _callback, _args):
                x.pump()
                return True

        self._queued = Queued()
        self._queued.attach(None)
        self.pump()

    def pump(self):
        ev = XEvent()
        while _x.XPending(self.d):
            _x.XNextEvent(self.d, byref(ev))
            if ev.type == KEY_PRESS:
                cb = self._keys.get((ev.xkey.keycode, ev.xkey.state & (1 | 4 | 8 | 64)))
                if cb:
                    try:
                        cb(ev.xkey.time)
                    except Exception:
                        import traceback
                        traceback.print_exc()
            elif self._xkb_event is not None and ev.type == self._xkb_event:
                if self.on_layout:
                    self.on_layout()
            else:
                if ev.type == PROPERTY_NOTIFY:
                    self.property_events += 1
                for cb in self.listeners:
                    try:
                        cb(ev)
                    except Exception:
                        import traceback
                        traceback.print_exc()

    # ---- properties ------------------------------------------------------------------------
    def watch_properties(self, xid):
        """Get PropertyNotify for another program's window on this connection (listeners see them).
        Every property change of that window then wakes this connection too: for the windows libwnck
        already follows use gdk_properties() instead (GDK's connection gets those events anyway)."""
        before = X.errors
        _x.XSelectInput(self.d, int(xid), PROPERTY_CHANGE_MASK)
        _x.XFlush(self.d)
        return X.errors == before

    def atom(self, name):
        a = self._atoms.get(name)
        if a is None:
            a = self._atoms[name] = _x.XInternAtom(self.d, name.encode(), 0)
        return a

    def set_cardinals(self, xid, prop, values):
        arr = (c_long * len(values))(*values)
        _x.XChangeProperty(self.d, xid, self.atom(prop), self.atom("CARDINAL"), 32, 0, arr, len(values))
        _x.XFlush(self.d)

    def delete_property(self, xid, prop):
        _x.XDeleteProperty(self.d, xid, self.atom(prop))
        _x.XFlush(self.d)

    def _get(self, xid, prop, length=4096):
        t, f, n, rest, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        r = _x.XGetWindowProperty(self.d, xid, self.atom(prop), 0, length, 0, 0,
                                  byref(t), byref(f), byref(n), byref(rest), byref(data))
        if r != 0 or not data.value:
            return None, 0, 0
        return data, f.value, n.value

    def get_text(self, xid, prop):
        """A STRING / UTF8_STRING property as text ('' if missing). NULs become newlines."""
        data, fmt, n = self._get(xid, prop)
        if not data:
            return ""
        try:
            raw = ctypes.string_at(data.value, n) if fmt == 8 else b""
        finally:
            _x.XFree(data)
        return raw.decode("utf-8", "replace").replace("\0", "\n").strip("\n")

    def get_cardinals(self, xid, prop, length=4096):
        data, fmt, n = self._get(xid, prop, length)
        if not data:
            return []
        try:
            return list(ctypes.cast(data.value, POINTER(c_long))[:n]) if fmt == 32 else []
        finally:
            _x.XFree(data)

    def _root_message(self, name, window, values):
        ev = XEvent()
        ev.xclient.type = 33                    # ClientMessage
        ev.xclient.window = window
        ev.xclient.message_type = self.atom(name)
        ev.xclient.format = 32
        for i, v in enumerate(values):
            ev.xclient.l[i] = v
        # SubstructureRedirect | SubstructureNotify
        _x.XSendEvent(self.d, self.root, 0, (1 << 20) | (1 << 19), byref(ev))
        _x.XFlush(self.d)

    # ---- dock window -----------------------------------------------------------------------
    def set_bottom_strut(self, xid, height, x0, x1):
        """Reserve `height` device px at the bottom of the screen between x0 and x1."""
        self.set_cardinals(xid, "_NET_WM_STRUT", [0, 0, 0, height])
        self.set_cardinals(xid, "_NET_WM_STRUT_PARTIAL", [0, 0, 0, height, 0, 0, 0, 0, 0, 0, x0, x1])

    # ---- pointer and window geometry (screen px) ----------------------------------------------
    def pointer(self):
        """(x, y, held buttons mask) of the mouse; mask & 0x700 = buttons 1-3."""
        r, c, rx, ry, wx, wy, m = c_ulong(), c_ulong(), c_int(), c_int(), c_int(), c_int(), c_uint()
        _x.XQueryPointer(self.d, self.root, byref(r), byref(c), byref(rx), byref(ry), byref(wx), byref(wy), byref(m))
        return rx.value, ry.value, m.value

    def warp(self, x, y):
        """Put the mouse pointer at (x, y) on the screen. Works while another program drags."""
        _x.XWarpPointer(self.d, 0, self.root, 0, 0, 0, 0, int(x), int(y))
        _x.XFlush(self.d)

    def window_rects(self, xid):
        """((x, y, w, h) of the whole window incl. its frame, (x, y, w, h) of what is visible of it,
        client height) or None if the window is gone. "Visible" leaves out the invisible shadow
        margin of windows that draw their own frame."""
        before = X.errors
        root, x, y, w, h, b, d = c_ulong(), c_int(), c_int(), c_uint(), c_uint(), c_uint(), c_uint()
        if not _x.XGetGeometry(self.d, xid, byref(root), byref(x), byref(y), byref(w), byref(h), byref(b), byref(d)):
            return None
        rx, ry, child = c_int(), c_int(), c_ulong()
        if not _x.XTranslateCoordinates(self.d, xid, self.root, 0, 0, byref(rx), byref(ry), byref(child)):
            return None
        if X.errors != before or w.value == 0:
            return None
        fe = (self.get_cardinals(xid, "_NET_FRAME_EXTENTS") + [0, 0, 0, 0])[:4]      # left right top bottom
        ge = (self.get_cardinals(xid, "_GTK_FRAME_EXTENTS") + [0, 0, 0, 0])[:4]
        outer = (rx.value - fe[0], ry.value - fe[2], w.value + fe[0] + fe[1], h.value + fe[2] + fe[3])
        visible = (outer[0] + ge[0], outer[1] + ge[2], outer[2] - ge[0] - ge[1], outer[3] - ge[2] - ge[3])
        self.last_client_width = w.value
        return outer, visible, h.value

    def move_resize(self, xid, y=None, height=None, x=None, width=None):
        """Ask the window manager to put the window's frame edge at x / y and/or give it a new client
        width / height."""
        flags, vals = 0, [0, 0, 0, 0]
        for bit, i, v in ((8, 0, x), (9, 1, y), (10, 2, width), (11, 3, height)):
            if v is not None:
                flags |= 1 << bit
                vals[i] = int(v)
        # gravity 1 = NorthWest (y is the frame's top), source 2 = pager / taskbar
        self._root_message("_NET_MOVERESIZE_WINDOW", xid, [1 | flags | (2 << 12)] + vals)

    def frame_extents(self, xid):
        """(left, right, top, bottom) the window manager's frame adds around the window."""
        v = self.get_cardinals(xid, "_NET_FRAME_EXTENTS") or []
        return tuple(int(x) for x in v[:4]) if len(v) >= 4 else (0, 0, 0, 0)

    def place_frame(self, xid, x, y, w, h):
        """Put a window's frame (title bar and borders included) at x, y, w, h screen px: north-west
        gravity (x, y = the frame's top left), the client size = the frame's minus the extents."""
        l, r, t, b = self.frame_extents(xid)
        flags = (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11)
        self._root_message("_NET_MOVERESIZE_WINDOW", xid,
                           [1 | flags | (2 << 12), int(x), int(y), max(1, int(w) - l - r), max(1, int(h) - t - b)])

    # ---- pointer barrier ---------------------------------------------------------------------
    def barriers_available(self):
        if _xfixes is None:
            return False
        major, minor = c_int(5), c_int(0)
        return bool(_xfixes.XFixesQueryVersion(self.d, byref(major), byref(minor))) and major.value >= 5

    def barrier_create(self, y, x0, x1, up=False):
        """A horizontal line the pointer cannot cross downwards (going back up is free); with up=True
        it cannot cross upwards instead. Returns an id for barrier_destroy."""
        b = _xfixes.XFixesCreatePointerBarrier(self.d, self.root, int(x0), int(y), int(x1), int(y),
                                               2 if up else 8, 0, None)
        _x.XFlush(self.d)
        return b

    def barrier_line(self, x0, y0, x1, y1, allowed):
        """A horizontal or vertical line the pointer can cross only in the `allowed` directions
        (XFixes: 1 = towards +x, 2 = +y, 4 = -x, 8 = -y)."""
        b = _xfixes.XFixesCreatePointerBarrier(self.d, self.root, int(x0), int(y0), int(x1), int(y1), allowed, 0, None)
        _x.XFlush(self.d)
        return b

    def set_strut(self, xid, edge, size, start, end, legacy_size=None):
        """Reserve `size` screen px along one edge of the screen, from start to end on that edge."""
        i = {"left": 0, "right": 1, "top": 2, "bottom": 3}[edge]
        partial = [0] * 12
        partial[i] = int(size)
        partial[4 + 2 * i], partial[5 + 2 * i] = int(start), int(end)
        self.set_cardinals(xid, "_NET_WM_STRUT_PARTIAL", partial)
        if legacy_size is False:
            self.delete_property(xid, "_NET_WM_STRUT")
        else:
            strut = [0, 0, 0, 0]
            strut[i] = int(size if legacy_size is None else legacy_size)
            self.set_cardinals(xid, "_NET_WM_STRUT", strut)

    def barrier_destroy(self, barrier):
        if barrier:
            _xfixes.XFixesDestroyPointerBarrier(self.d, barrier)
            _x.XFlush(self.d)

    # ---- show desktop ----------------------------------------------------------------------
    def showing_desktop(self):
        v = self.get_cardinals(self.root, "_NET_SHOWING_DESKTOP")
        return bool(v and v[0])

    def toggle_show_desktop(self):
        self.set_show_desktop(not self.showing_desktop())

    def set_show_desktop(self, on):
        self._root_message("_NET_SHOWING_DESKTOP", self.root, [1 if on else 0])

    def restack_above(self, xid, sibling):
        """Put a window straight above `sibling` in the stacking order (as a pager would), focus untouched."""
        self._root_message("_NET_RESTACK_WINDOW", xid, [2, sibling, 0])

    def set_focus(self, xid, time_=0):
        """Give a window of this program the keyboard (the bar's search box; a dock is never given it
        by the window manager). RevertToParent."""
        _x.XSetInputFocus(self.d, int(xid), 2, int(time_ or 0))
        _x.XFlush(self.d)

    def activate(self, xid):
        """Bring a window to the front (as a taskbar would)."""
        self._root_message("_NET_ACTIVE_WINDOW", xid, [2, 0, 0])

    def close_window(self, xid, time_=0):
        """Ask the window manager to close a window via _NET_CLOSE_WINDOW (pager source 2)."""
        self._root_message("_NET_CLOSE_WINDOW", xid, [int(time_ or 0), 2, 0])

    def window_exists(self, xid):
        """True when XID still exists as an X11 window (mapped or unmapped/withdrawn)."""
        if not xid:
            return False
        before = X.errors
        root, x, y, w, h, b, d = c_ulong(), c_int(), c_int(), c_uint(), c_uint(), c_uint(), c_uint()
        ok = bool(_x.XGetGeometry(self.d, int(xid), byref(root), byref(x), byref(y), byref(w), byref(h), byref(b), byref(d)))
        _x.XSync(self.d, 0)
        return ok and X.errors == before

    def map_and_activate(self, xid, time_=0):
        """Map and raise an unmapped/withdrawn X11 window and ask the WM to activate it."""
        if not self.window_exists(xid):
            return False
        before = X.errors
        _x.XMapWindow(self.d, int(xid))
        _x.XMapRaised(self.d, int(xid))
        _x.XFlush(self.d)
        self._root_message("_NET_ACTIVE_WINDOW", int(xid), [2, int(time_ or 0), 0])
        _x.XSync(self.d, 0)
        return X.errors == before

    # ---- keyboard layout -------------------------------------------------------------------
    def layouts(self):
        """Layout codes from the X server's keyboard rules, e.g. ['us', 'ua']."""
        parts = self.get_text(self.root, "_XKB_RULES_NAMES").split("\n")
        return [p for p in parts[2].split(",")] if len(parts) > 2 and parts[2] else []

    def layout_group(self):
        buf = ctypes.create_string_buffer(64)
        if _x.XkbGetState(self.d, XKB_USE_CORE_KBD, buf) != 0:
            return 0
        return buf.raw[0]

    def set_layout_group(self, group):
        _x.XkbLockGroup(self.d, XKB_USE_CORE_KBD, group)
        _x.XFlush(self.d)

    # ---- global keys -----------------------------------------------------------------------
    def grab_key(self, keysym, mods, callback):
        """Call callback(time) when the key is pressed anywhere. Returns False if the key
        is unknown or already taken by another program."""
        code = _x.XKeysymToKeycode(self.d, keysym)
        if not code:
            return False
        before = X.errors
        for extra in (0, MOD_LOCK, MOD_NUM, MOD_LOCK | MOD_NUM):
            _x.XGrabKey(self.d, code, mods | extra, self.root, 1, 1, 1)
        _x.XSync(self.d, 0)
        if X.errors != before:
            for extra in (0, MOD_LOCK, MOD_NUM, MOD_LOCK | MOD_NUM):
                _x.XUngrabKey(self.d, code, mods | extra, self.root)
            _x.XSync(self.d, 0)
            return False
        self._keys[(code, mods)] = callback
        return True

    def ungrab_all(self):
        for code, mods in list(self._keys):
            for extra in (0, MOD_LOCK, MOD_NUM, MOD_LOCK | MOD_NUM):
                _x.XUngrabKey(self.d, code, mods | extra, self.root)
        self._keys.clear()
        _x.XSync(self.d, 0)


# ---- PropertyNotify of the windows libwnck follows, read on GDK's own connection -------------------
# libwnck selects PropertyChangeMask on every window it tracks, on GDK's X connection (that is how it
# learns of new titles and icons). A second XSelectInput on the taskbar's own connection (watch_properties)
# made every property change of every window wake that connection as well and run Python for it, though
# the bar wants two atoms of them (XApp progress). gdk_properties() hooks GDK's global event filter
# instead: the events GDK reads anyway are looked at, nothing more is asked of the X server.
_FILTER = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p, c_void_p)


class _GdkProperties:
    def __init__(self):
        self.listeners = {}              # atom -> [callable(xid, atom)]
        self.seen = 0                    # PropertyNotify events handed on (tests, --status)
        self._func = None

    def _install(self):
        if self._func is not None:
            return True
        try:
            gdk = ctypes.CDLL(ctypes.util.find_library("gdk-3") or "libgdk-3.so.0")
            gdk.gdk_window_add_filter.argtypes = [c_void_p, _FILTER, c_void_p]
            gdk.gdk_window_add_filter.restype = None
        except (OSError, AttributeError):
            return False
        self._func = _FILTER(self._filter)          # keep a reference: GDK calls it later
        gdk.gdk_window_add_filter(None, self._func, None)
        return True

    def _filter(self, xevent, _event, _data):
        try:
            if xevent and ctypes.cast(xevent, POINTER(c_int))[0] == PROPERTY_NOTIFY:
                ev = ctypes.cast(xevent, POINTER(XPropertyEvent)).contents
                for cb in self.listeners.get(ev.atom, ()):
                    self.seen += 1
                    cb(ev.window, ev.atom)
        except Exception:
            import traceback
            traceback.print_exc()
        return 0                                    # GDK_FILTER_CONTINUE: GDK and libwnck see it as before

    def add(self, atom, cb):
        """cb(xid, atom) for every PropertyNotify of `atom` GDK's connection gets. False without GDK."""
        if not self._install():
            return False
        self.listeners.setdefault(int(atom), []).append(cb)
        return True

    def remove(self, cb):
        for cbs in self.listeners.values():
            while cb in cbs:
                cbs.remove(cb)


GDK_PROPERTIES = _GdkProperties()


def gdk_properties():
    """The PropertyNotify events of GDK's own connection (see _GdkProperties)."""
    return GDK_PROPERTIES
