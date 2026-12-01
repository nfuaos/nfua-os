"""Small X11 calls through ctypes + libX11 (no python-xlib, no toolkit): bring a window to the
front past xfwm4's focus-stealing prevention, and a few property reads.

    from nfua_common import x11
    x11.activate(int(widget.winId()))            # Qt: after show(); GTK: window.get_xid()

`activate` sends _NET_ACTIVE_WINDOW with source indication 2 ("from a pager"), which xfwm4
honours where a plain raise()/activateWindow() from a background process is refused. It
switches to the window's workspace first, as a taskbar click does.

Each call opens and closes its own display connection (about 1 ms), so it is safe from any
thread and never shares the toolkit's connection.

Which display: the one the caller names, else `$DISPLAY`, but NEVER `$DISPLAY` when the
process is not an X program: with `QT_QPA_PLATFORM=offscreen` (or any platform that is not
xcb, also a QGuiApplication started with `-platform offscreen`) the calls are no-ops. An
offscreen test started from a shell that exports `DISPLAY=:0` once sent a request with window
id 1 to the real screen this way (2026-11-15). `NFUA_COMMON_DEBUG=1` prints one line when a
call is skipped for this reason.

Waiting for the display at a start (0.2.38): `wait_for_display()`, `require_display(app)` and the
gate `start_gate()` that `instance.lock()` calls (see the section near the end and the README):
a resident started while X is slow or restarting waits briefly and exits 75 when the display
never answers, instead of Qt's SIGABRT + core dump. 0.2.40: "answers" means the server accepted
this process's Xauthority cookie (full connection setup on every try), no `$DISPLAY` is a 75 too,
and the failures in a row are bounded (exit 0 after `$NFUA_<APP>_DISPLAY_TRIES` + 2).

Model: nfua-alttab/windows.py `activate` (workspace switch, then source 2), the three ctypes
copies in nfua-taskbar/xutil.py, nfua-actioncenter/xwin.py, nfua-clipboard/xutil.py.
"""

import ctypes
import ctypes.util
import os
import select
import threading
from nfua_common import legacy

ALL_DESKTOPS = 0xFFFFFFFF
MIN_CLIENT_XID = 0x200000                  # X client windows start here; 1, 2, 3 are offscreen "ids"
_SUBSTRUCTURE = (1 << 20) | (1 << 19)      # SubstructureRedirectMask | SubstructureNotifyMask
_IS_VIEWABLE = 2
_lib = None
_xrr_lib = None
_xrr_checked = False
_own_displays = set()
_previous_handler = None
_x_err_lock = threading.Lock()
_wins_lock = threading.Lock()
_wins_cache = {}


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                ("data", ctypes.c_long * 5)]


class _Event(ctypes.Union):
    _fields_ = [("client", _ClientMessage), ("pad", ctypes.c_long * 24)]


class _WindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("width", ctypes.c_int), ("height", ctypes.c_int), ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int), ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int), ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong), ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_ulong), ("primary", ctypes.c_int), ("automatic", ctypes.c_int),
        ("noutput", ctypes.c_int), ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("mwidth", ctypes.c_int), ("mheight", ctypes.c_int), ("outputs", ctypes.c_void_p),
    ]


_ERRFUNC = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def _on_x_error(dpy, ev):
    if dpy in _own_displays or not _previous_handler:
        return 0
    return _previous_handler(dpy, ev)


_error_handler = _ERRFUNC(_on_x_error)


def _x():
    global _lib
    if _lib is None:
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultScreen.restype = ctypes.c_int
        lib.XDefaultScreen.argtypes = [ctypes.c_void_p]
        lib.XDisplayWidth.restype = ctypes.c_int
        lib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XDisplayHeight.restype = ctypes.c_int
        lib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XConnectionNumber.restype = ctypes.c_int
        lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                   ctypes.POINTER(_Event)]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
            ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
        lib.XGetWindowAttributes.restype = ctypes.c_int
        lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_WindowAttributes)]
        lib.XTranslateCoordinates.restype = ctypes.c_int
        lib.XTranslateCoordinates.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
        ]
        lib.XSetErrorHandler.restype = _ERRFUNC
        lib.XSetErrorHandler.argtypes = [_ERRFUNC]
        _lib = lib
    return _lib


def _xrr():
    global _xrr_lib, _xrr_checked
    if not _xrr_checked:
        _xrr_checked = True
        try:
            lib = ctypes.CDLL(ctypes.util.find_library("Xrandr") or "libXrandr.so.2")
            lib.XRRQueryExtension.restype = ctypes.c_int
            lib.XRRQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
            lib.XRRQueryVersion.restype = ctypes.c_int
            lib.XRRQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
            lib.XRRGetMonitors.restype = ctypes.POINTER(_MonitorInfo)
            lib.XRRGetMonitors.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
            lib.XRRFreeMonitors.restype = None
            lib.XRRFreeMonitors.argtypes = [ctypes.POINTER(_MonitorInfo)]
            _xrr_lib = lib
        except (OSError, AttributeError):
            _xrr_lib = None
    return _xrr_lib


def _register_own_display(dpy):
    global _previous_handler
    if not dpy:
        return
    with _x_err_lock:
        _own_displays.add(dpy)
        prev = _x().XSetErrorHandler(_error_handler)
        if _previous_handler is None and prev:
            prev_addr = ctypes.cast(prev, ctypes.c_void_p).value
            ours_addr = ctypes.cast(_error_handler, ctypes.c_void_p).value
            if prev_addr != ours_addr:
                _previous_handler = prev


def _debug(text):
    if legacy.getenv("NFUA_COMMON_DEBUG"):
        import sys
        print("nfua_common.x11: " + text, file=sys.stderr, flush=True)


def platform_is_x11():
    """False when this process is not an X program: `$QT_QPA_PLATFORM` names something other
    than xcb (offscreen, minimal, wayland), or a Qt application object exists on another
    platform. A process with no Qt platform set at all (GTK, plain Python) counts as X."""
    plugins = [p.split(":")[0].strip() for p in os.environ.get("QT_QPA_PLATFORM", "").split(";") if p.strip()]
    if plugins and "xcb" not in plugins:
        return False
    import sys
    gui = sys.modules.get("PyQt6.QtGui")
    if gui is not None:
        try:
            if gui.QGuiApplication.instance() is not None and gui.QGuiApplication.platformName() != "xcb":
                return False
        except (AttributeError, RuntimeError):
            pass
    return True


def default_display():
    """`$DISPLAY` for an X program, "" otherwise (see the module text)."""
    name = os.environ.get("DISPLAY", "")
    if name and not platform_is_x11():
        _debug("no display opened: this process is not on the xcb platform (DISPLAY=%s left alone)" % name)
        return ""
    return name


def _read_cardinals(dpy, window, atom_id):
    if not dpy or not window or not atom_id:
        return []
    x = _x()
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, left = ctypes.c_ulong(), ctypes.c_ulong()
    data = ctypes.POINTER(ctypes.c_ubyte)()
    rc = x.XGetWindowProperty(dpy, window, atom_id, 0, 4096, 0, 0, ctypes.byref(typ),
                              ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
    if rc != 0 or not data:
        return []
    try:
        if fmt.value != 32:
            return []
        arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
        return [arr[i] & 0xFFFFFFFF for i in range(n.value)]
    finally:
        x.XFree(data)


def _read_text_bytes(dpy, window, atom_id):
    if not dpy or not window or not atom_id:
        return b""
    x = _x()
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, left = ctypes.c_ulong(), ctypes.c_ulong()
    data = ctypes.POINTER(ctypes.c_ubyte)()
    rc = x.XGetWindowProperty(dpy, window, atom_id, 0, 4096, 0, 0, ctypes.byref(typ),
                              ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
    if rc != 0 or not data:
        return b""
    try:
        if fmt.value != 8:
            return b""
        return bytes(data[i] for i in range(n.value))
    finally:
        x.XFree(data)


class Display:
    """A short-lived connection: `with x11.Display() as d: ...`. `d.ok` is False when the
    display cannot be opened (no DISPLAY, offscreen tests): every call is then a no-op.
    Without a name it is `default_display()`: never `$DISPLAY` from an offscreen process."""

    def __init__(self, name=None):
        self.name = name if name is not None else default_display()
        self.d = None
        self.root = 0

    def __enter__(self):
        if self.name:
            try:
                self.d = _x().XOpenDisplay(self.name.encode())
            except OSError:
                self.d = None
        if self.d:
            self.root = _x().XDefaultRootWindow(self.d)
        return self

    def __exit__(self, *exc):
        if self.d:
            _x().XCloseDisplay(self.d)
            self.d = None

    @property
    def ok(self):
        return bool(self.d)

    def atom(self, name):
        return _x().XInternAtom(self.d, name.encode(), 0)

    def cardinals(self, window, prop):
        """A CARDINAL / WINDOW / ATOM list property as Python ints ([] when unset)."""
        if not self.d:
            return []
        return _read_cardinals(self.d, window, self.atom(prop))

    def text(self, window, prop):
        """A text property (_NET_WM_NAME, WM_NAME, WM_CLASS) as str ('' when unset)."""
        if not self.d:
            return ""
        raw = _read_text_bytes(self.d, window, self.atom(prop))
        return raw.decode("utf-8", "replace").rstrip("\0") if raw else ""

    def root_message(self, name, window, values):
        """A client message to the root window (how EWMH requests are made)."""
        if not self.d:
            return False
        ev = _Event()
        ev.client.type = 33                        # ClientMessage
        ev.client.send_event = 1
        ev.client.display = self.d
        ev.client.window = window
        ev.client.message_type = self.atom(name)
        ev.client.format = 32
        for i, v in enumerate(list(values)[:5]):
            ev.client.data[i] = v
        _x().XSendEvent(self.d, self.root, 0, _SUBSTRUCTURE, ctypes.byref(ev))
        _x().XFlush(self.d)
        return True


class XWins:
    """Persistent thread-safe X11 + RandR query connection (cached atoms, zero subprocesses)."""

    def __init__(self, display=None):
        self.name = display if display is not None else default_display()
        self.d = None
        self.root = 0
        self.fd = -1
        self._atoms = {}
        self._lock = threading.RLock()
        self._randr15 = False
        self.open()

    def open(self):
        with self._lock:
            if self.d:
                return True
            if not self.name:
                return False
            try:
                dpy = _x().XOpenDisplay(self.name.encode())
            except OSError:
                dpy = None
            if not dpy:
                return False
            _register_own_display(dpy)
            self.d = dpy
            self.root = _x().XDefaultRootWindow(dpy)
            self.fd = _x().XConnectionNumber(dpy)
            self._atoms.clear()
            self._randr15 = False
            xrr = _xrr()
            if xrr is not None:
                ev, er = ctypes.c_int(), ctypes.c_int()
                if xrr.XRRQueryExtension(dpy, ctypes.byref(ev), ctypes.byref(er)):
                    ma, mi = ctypes.c_int(), ctypes.c_int()
                    if xrr.XRRQueryVersion(dpy, ctypes.byref(ma), ctypes.byref(mi)):
                        self._randr15 = (ma.value, mi.value) >= (1, 5)
            return True

    def is_connected(self):
        with self._lock:
            if not self.d:
                return False
            if self.fd >= 0:
                try:
                    p = select.poll()
                    p.register(self.fd, select.POLLERR | select.POLLHUP | select.POLLNVAL)
                    if p.poll(0):
                        with _x_err_lock:
                            _own_displays.discard(self.d)
                        self.d = None
                        self.root = 0
                        self.fd = -1
                        self._atoms.clear()
                        return False
                except OSError:
                    pass
            return True

    @property
    def ok(self):
        return self.is_connected()

    def close(self):
        with self._lock:
            dpy = self.d
            if not dpy:
                return
            alive = True
            if self.fd >= 0:
                try:
                    p = select.poll()
                    p.register(self.fd, select.POLLERR | select.POLLHUP | select.POLLNVAL)
                    if p.poll(0):
                        alive = False
                except OSError:
                    pass
            self.d = None
            self.root = 0
            self.fd = -1
            self._atoms.clear()
            with _x_err_lock:
                _own_displays.discard(dpy)
            if alive:
                try:
                    _x().XCloseDisplay(dpy)
                except OSError:
                    pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def atom(self, name):
        with self._lock:
            if not self.is_connected():
                return 0
            a = self._atoms.get(name)
            if a is None:
                a = _x().XInternAtom(self.d, name.encode(), 0)
                self._atoms[name] = a
            return a

    def cardinals(self, window, prop):
        with self._lock:
            if not self.is_connected():
                return []
            return _read_cardinals(self.d, window, self.atom(prop))

    def text(self, window, prop):
        with self._lock:
            if not self.is_connected():
                return ""
            raw = _read_text_bytes(self.d, window, self.atom(prop))
            return raw.decode("utf-8", "replace").rstrip("\0") if raw else ""

    def wm_class(self, window):
        """Return (res_name, res_class) from WM_CLASS."""
        with self._lock:
            if not self.is_connected():
                return "", ""
            raw = _read_text_bytes(self.d, window, self.atom("WM_CLASS"))
            if not raw:
                return "", ""
            parts = [p.decode("utf-8", "replace") for p in raw.split(b"\0") if p]
            if len(parts) >= 2:
                return parts[0], parts[1]
            if len(parts) == 1:
                return parts[0], ""
            return "", ""

    def active_window(self):
        with self._lock:
            if not self.is_connected():
                return 0
            v = _read_cardinals(self.d, self.root, self.atom("_NET_ACTIVE_WINDOW"))
            return v[0] if v else 0

    def window_geometry(self, window):
        """Return (root_x, root_y, width, height, viewable) or None."""
        with self._lock:
            if not self.is_connected() or not window:
                return None
            x = _x()
            attr = _WindowAttributes()
            if not x.XGetWindowAttributes(self.d, window, ctypes.byref(attr)):
                return None
            rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
            if not x.XTranslateCoordinates(self.d, window, self.root, 0, 0,
                                           ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child)):
                return None
            return (rx.value, ry.value, attr.width, attr.height, attr.map_state == _IS_VIEWABLE)

    def monitors(self):
        """Return [(x, y, width, height), ...] via RandR 1.5, falling back to screen size."""
        with self._lock:
            if not self.is_connected():
                return []
            xrr = _xrr()
            if self._randr15 and xrr is not None:
                n = ctypes.c_int()
                m = xrr.XRRGetMonitors(self.d, self.root, 1, ctypes.byref(n))
                if m:
                    try:
                        out = [
                            (m[i].x, m[i].y, m[i].width, m[i].height)
                            for i in range(n.value)
                            if m[i].width > 0 and m[i].height > 0
                        ]
                        if out:
                            return out
                    finally:
                        xrr.XRRFreeMonitors(m)
            x = _x()
            scr = x.XDefaultScreen(self.d)
            w = x.XDisplayWidth(self.d, scr)
            h = x.XDisplayHeight(self.d, scr)
            return [(0, 0, w, h)] if w > 0 and h > 0 else []


def cached_wins(display=None):
    """Return a cached persistent XWins connection for DISPLAY (or default_display())."""
    name = default_display() if display is None else display
    if not name:
        return None
    with _wins_lock:
        xw = _wins_cache.get(name)
        if xw is not None and xw.is_connected():
            return xw
        xw = XWins(name)
        if xw.ok:
            _wins_cache[name] = xw
        else:
            _wins_cache.pop(name, None)
        return xw


def close_cached_wins(display=None):
    """Close cached persistent XWins connection(s)."""
    with _wins_lock:
        if display is None:
            items = list(_wins_cache.values())
            _wins_cache.clear()
        else:
            xw = _wins_cache.pop(display, None)
            items = [xw] if xw is not None else []
    for xw in items:
        xw.close()


def activate(xid, time=0, switch_workspace=True, display=None):
    """Bring window `xid` to the front and give it the keyboard. False when there is no X
    display (offscreen), and for an id that cannot be an X client window (an offscreen
    `winId()` is 1, 2, 3...: sent to a real display that is a BadWindow error)."""
    if not xid or xid < MIN_CLIENT_XID:
        if xid:
            _debug("activate(%#x): not an X window id, nothing sent" % xid)
        return False
    with Display(display) as d:
        if not d.ok:
            return False
        if switch_workspace:
            desk = d.cardinals(xid, "_NET_WM_DESKTOP")
            cur = d.cardinals(d.root, "_NET_CURRENT_DESKTOP")
            if desk and cur and desk[0] != ALL_DESKTOPS and desk[0] != cur[0]:
                d.root_message("_NET_CURRENT_DESKTOP", d.root, [desk[0], time])
        ok = d.root_message("_NET_ACTIVE_WINDOW", xid, [2, time, 0])      # 2 = from a pager
        _x().XSync(d.d, 0)
        return ok


def active_window(display=None):
    with Display(display) as d:
        v = d.cardinals(d.root, "_NET_ACTIVE_WINDOW") if d.ok else []
        return v[0] if v else 0


def compositor_running(display=None, screen=0):
    """True when a compositing manager owns `_NET_WM_CM_S<screen>` (xfwm4's compositor, picom)."""
    with Display(display) as d:
        if not d.ok:
            return False
        x = _x()
        x.XGetSelectionOwner.restype = ctypes.c_ulong
        x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        return bool(x.XGetSelectionOwner(d.d, d.atom("_NET_WM_CM_S%d" % screen)))


def wm_running(display=None):
    """True when an EWMH window manager owns the screen."""
    with Display(display) as d:
        return bool(d.ok and d.cardinals(d.root, "_NET_SUPPORTING_WM_CHECK"))


# ---------------------------------------------------------------------------------------------
# Waiting for the display at a start (0.2.38)
#
# Qt's xcb platform ends a program with SIGABRT ("could not connect to display") and a core dump
# when the X server is not there yet or is restarting. A resident started at that moment (sign-in,
# a crash relaunch, systemd's Restart=) now waits briefly for the display and, when it never
# answers, exits with EX_TEMPFAIL (75): a clear line, no SIGABRT, no core, and systemd's Restart=
# tries again. The probe is the X11 connection setup over the server's socket, with a timeout on
# every step (no libX11: XOpenDisplay can block for ever on a server that accepts but does not
# answer, and it prints a line per failed try). Nothing of Qt or GTK is imported.

EX_TEMPFAIL = 75                           # sysexits.h: "try again later"
WAIT_ENV = "NFUA_DISPLAY_WAIT"             # seconds the start path waits (default 8); 0 = off
DEFAULT_WAIT = 8.0
FIRST_TEST_DISPLAY = 100                   # inside a harness only :100 and up (and socket paths) are tried
_COOKIE = b"MIT-MAGIC-COOKIE-1"
_FAMILY_INET, _FAMILY_INET6, _FAMILY_LOCAL, _FAMILY_WILD = 0, 6, 256, 65535
_GUI_MODULES = ("PyQt6.QtGui", "PyQt6.QtWidgets", "gi.repository.Gtk", "gi.repository.Gdk")
_WINDOW_MODULES = ("PyQt6.QtWidgets", "gi.repository.Gtk")   # a window toolkit (QtGui alone: images, colours)
last_problem = ""                          # why the last wait_for_display() gave up ("" after a success)


def _say(text):
    import sys
    print("nfua_common.x11: " + text, file=sys.stderr, flush=True)


def parse_display(name):
    """`[host]:N[.S]`, `unix:N`, or a socket path (`/path/sock`, `/path/sock:N`) ->
    (host, number, path); host "" = this machine. None when NAME is not a display name."""
    name = (name or "").strip()
    if not name:
        return None
    if name.startswith("/"):
        if os.path.exists(name):
            return "", 0, name
        base, _sep, rest = name.rpartition(":")
        num = rest.split(".")[0]
        if base and num.isdigit():
            return "", int(num), base
        return "", 0, name
    host, sep, rest = name.rpartition(":")
    if not sep:
        return None
    if host.endswith(":"):                 # DECnet "host::N": not served here
        return None
    num = rest.split(".")[0]
    if not num.isdigit():
        return None
    if host == "unix":
        host = ""
    return host, int(num), ""


def _cookie(host, number, path=None):
    """(name, data) of the Xauthority entry for the display, as libXau picks it (the first entry
    in file order whose family / address / number fit); (b"", b"") when there is none."""
    import socket
    path = path or os.environ.get("XAUTHORITY") or os.path.join(os.path.expanduser("~"), ".Xauthority")
    try:
        with open(path, "rb") as f:
            blob = f.read(1 << 20)
    except OSError:
        return b"", b""
    me = socket.gethostname().encode()
    local = host in ("", "localhost", socket.gethostname())
    addrs = set()
    if not local:
        try:
            for fam, *_x, sa in socket.getaddrinfo(host, None):
                addrs.add(socket.inet_pton(fam, sa[0]))
        except (OSError, ValueError):
            pass
    want = str(number).encode()
    i = 0
    while i + 2 <= len(blob):
        fam = int.from_bytes(blob[i:i + 2], "big")
        i += 2
        parts = []
        for _n in range(4):
            if i + 2 > len(blob):
                return b"", b""
            ln = int.from_bytes(blob[i:i + 2], "big")
            parts.append(blob[i + 2:i + 2 + ln])
            i += 2 + ln
        addr, num, aname, data = parts
        if num and num != want:
            continue
        if fam == _FAMILY_WILD or (fam == _FAMILY_LOCAL and local and addr == me) or \
           (fam in (_FAMILY_INET, _FAMILY_INET6) and addr in addrs):
            return (aname, data) if aname == _COOKIE else (b"", b"")
    return b"", b""


def _connect(host, number, path, timeout):
    import socket
    if path:
        targets = [(socket.AF_UNIX, path)]
    elif host:
        targets = [(socket.AF_INET6 if ":" in host else socket.AF_INET, (host, 6000 + number))]
    else:                                  # libxcb's order on Linux: the abstract socket, then the file
        targets = [(socket.AF_UNIX, "\0/tmp/.X11-unix/X%d" % number),
                   (socket.AF_UNIX, "/tmp/.X11-unix/X%d" % number)]
    err = None
    for fam, addr in targets:
        s = socket.socket(fam, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        s.settimeout(timeout)
        try:
            s.connect(addr)
            return s
        except OSError as e:
            err = e
            s.close()
    raise err or OSError("no socket")


def _pad(b):
    return b + b"\0" * (-len(b) % 4)


def probe(display=None, timeout=1.0, setup=True):
    """One try at the X11 connection setup: (True, "") when the server accepted us, else
    (False, why). DISPLAY None = `default_display()`. Inside a test harness a display below
    :100 is never tried (the real screens and the login screen's ones). SETUP=False only
    connects to the server's socket and sends nothing (no X client is made): it cannot tell a
    server that would refuse us from one that serves us, so `wait_for_display` never uses it
    since 0.2.40 (kept for callers that only ask "is a server there")."""
    import socket
    import struct
    name = default_display() if display is None else display
    where = parse_display(name)
    if where is None:
        return False, ("no DISPLAY" if not name else "cannot read DISPLAY %r" % name)
    host, number, path = where
    if legacy.getenv("NFUA_HARNESS") and not path and number < FIRST_TEST_DISPLAY:
        return False, "a test never connects to %s (only :%d and up)" % (name, FIRST_TEST_DISPLAY)
    try:
        s = _connect(host, number, path, timeout)
    except OSError as e:
        return False, "cannot connect (%s)" % (e.strerror or e)
    if not setup:
        s.close()
        return True, ""
    try:
        aname, data = _cookie(host, number)
        req = struct.pack("<BxHHHHxx", 0x6C, 11, 0, len(aname), len(data)) + _pad(aname) + _pad(data)
        s.sendall(req)
        head = b""
        while len(head) < 8:
            chunk = s.recv(8 - len(head))
            if not chunk:
                return False, "the server closed the connection"
            head += chunk
        if head[0] == 1:
            return True, ""
        if head[0] == 2:
            return False, "the server asks for more authentication"
        reason = b""
        try:
            reason = s.recv(head[1])
        except OSError:
            pass
        return False, "refused: %s" % (reason.decode("latin-1", "replace").strip() or "no reason given")
    except socket.timeout:
        return False, "no answer within %.2g s" % timeout
    except OSError as e:
        return False, "connection broke (%s)" % (e.strerror or e)
    finally:
        s.close()


_FATAL = ("no DISPLAY", "cannot read DISPLAY", "a test never connects")


def wait_for_display(display=None, timeout=DEFAULT_WAIT, interval=0.25):
    """Try to open the X display until the server accepts US or TIMEOUT seconds run out (one try
    when it answers at once: well under a millisecond on a running session). True when it answered.
    DISPLAY None = `$DISPLAY` of an X program (`default_display()`; inside a test harness that is
    the harness's private screen, and :0 to :99 are never tried). The retries are logged once:
    one line when the first try fails, one at the end; `last_problem` keeps why it gave up.

    Every try is the full X11 connection setup with this process's Xauthority cookie
    (`$XAUTHORITY`, else ~/.Xauthority), so True always means "the server serves this user":
    at a relog or a user switch the socket of :N may belong to the login screen's or another
    user's server, which takes the connection and then refuses the setup ("Authorization
    required"; Qt's xcb then ends the program with SIGABRT). 0.2.38 only connected to the socket
    on the first try (no X client) to spare a closed client's ~40 ms; that delay is the X server's
    reset after its LAST client closed (measured on Xvfb: 34 ms with no other client, 0.07 ms
    with one other client connected or with -noreset), so on a running session (the window
    manager is a client) a full setup costs ~0.06 ms and the app's own connection right after it
    is not slowed. 0.2.40: every try is the full setup."""
    import time
    global last_problem
    name = default_display() if display is None else display
    start = time.monotonic()
    end = start + max(0.0, float(timeout))
    tries = 0
    first = ""
    while True:
        tries += 1
        left = end - time.monotonic()
        ok, why = probe(name, timeout=max(0.05, min(1.0, left)), setup=True)
        if ok:
            last_problem = ""
            if tries > 1:
                _say("display %s answered after %.1f s (%d tries)" % (name, time.monotonic() - start, tries))
            return True
        if why.startswith(_FATAL):
            last_problem = why
            return False
        if not first:
            first = why
            if left > 0:
                _say("display %s does not answer (%s); trying again for up to %g s" % (name, why, timeout))
        left = end - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(max(0.01, interval), left))
    last_problem = why
    if tries > 1:
        _say("display %s still does not answer after %.1f s (%d tries): %s" %
             (name, time.monotonic() - start, tries, why))
    return False


def wait_seconds(default=DEFAULT_WAIT):
    """The start path's wait from `$NFUA_DISPLAY_WAIT` (seconds; 0 = off), else DEFAULT."""
    v = legacy.getenv(WAIT_ENV)
    if v in (None, ""):
        return float(default)
    try:
        return max(0.0, float(v))
    except ValueError:
        return float(default)


def _qt_app_exists():
    import sys
    gui = sys.modules.get("PyQt6.QtGui")
    try:
        return gui is not None and gui.QGuiApplication.instance() is not None
    except (AttributeError, RuntimeError):
        return False


# Bounded retries (0.2.40). A resident in a systemd unit with Restart=on-failure (RestartSec=1)
# that meets a display it can never use (the session ended; a relog left the unit on the login
# screen's server) exited 75 every ~9 s for ever: systemd's start limit (5 in 10 s) is never
# reached. Every failed wait is now counted per app in the runtime folder, for the same restarter
# only (`restarter()`: the parent + the cgroup); a success clears it.
# The (TRIES + 2)th failed wait in a row ends the program with exit 0 and one line (Restart=
# on-failure leaves an exit 0 alone). The apps' own loops (the taskbar's and the desktop's
# launchers, the Ctrl+Alt+Del screen's run_resident, the Event Viewer's and Restore's re-exec)
# read the same NFUA_<APP>_DISPLAY_TRIES and give up at the (TRIES + 1)th, so they always decide
# first and keep their own lines and exit codes; the library's limit is the backstop for a plain
# restarter. TRIES 0 = no counting: exit 75 every time (for an outside restarter; the apps' rule).
DEFAULT_TRIES = 5                          # the apps' default (taskbar, desktop, cad, eventviewer, restore, C xwait.h)
DEFAULT_PAUSE = 2.0                        # their pause between starts; used here only for in-process retries
STALE_AFTER = 300.0                        # a failure older than this (s) does not count as "in a row"
FAILS_DIR = ("nfua", "display-wait")       # <runtime>/nfua/display-wait/<app>.fails


def _app_key(app):
    import sys
    return app or os.path.basename(sys.argv[0] or "") or "python3"


def _env_number(name, default, kind, environ=None):
    e = os.environ if environ is None else environ
    try:
        v = kind(e.get(name, ""))
    except (TypeError, ValueError):
        return default
    return v if v >= 0 else default


def retry_settings(app, tries=None, pause=None, environ=None):
    """(tries, pause) of APP's display start: TRIES (further failed waits allowed) from the
    argument, else `$NFUA_<APP>_DISPLAY_TRIES`, else 5; PAUSE from the argument, else
    `$NFUA_<APP>_DISPLAY_PAUSE`, else 2 s. The variable names are the apps' own
    (`instance.env_name(app, "DISPLAY_TRIES")`: nfua-taskbar -> NFUA_TASKBAR_DISPLAY_TRIES)."""
    from nfua_common import instance
    key = _app_key(app)
    if tries is None:
        tries = _env_number(instance.env_name(key, "DISPLAY_TRIES"), DEFAULT_TRIES, int, environ)
    if pause is None:
        pause = _env_number(instance.env_name(key, "DISPLAY_PAUSE"), DEFAULT_PAUSE, float, environ)
    return max(0, int(tries)), max(0.0, float(pause))


def fails_path(app, environ=None):
    """The consecutive-failure file of APP (`$XDG_RUNTIME_DIR/nfua/display-wait/<app>.fails`), or
    None without a runtime folder (then nothing is counted: exit 75 as in 0.2.38)."""
    e = os.environ if environ is None else environ
    run = e.get("XDG_RUNTIME_DIR")
    if not run or not os.path.isdir(run):
        return None
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in _app_key(app)).lstrip(".") or "app"
    return os.path.join(run, *FAILS_DIR, safe + ".fails")


def restarter():
    """Who starts this process again: its parent (pid + start time) and its control group (a
    systemd unit keeps its cgroup across Restart=, a launcher loop or a re-exec keeps the parent).
    Failures only count "in a row" for the same restarter: a new launcher run, another unit or a
    start by hand begins a fresh count. "?" parts when /proc cannot be read."""
    ppid = os.getppid()
    try:
        with open("/proc/%d/stat" % ppid, encoding="ascii", errors="replace") as f:
            started = f.read().rpartition(")")[2].split()[19]
    except (OSError, IndexError):
        started = "?"
    try:
        with open("/proc/self/cgroup", encoding="ascii", errors="replace") as f:
            cg = [ln.strip().rpartition(":")[2] for ln in f if ln.startswith("0::")]
        group = cg[0] if cg and cg[0] else "?"
    except OSError:
        group = "?"
    return "".join(c for c in "%d.%s@%s" % (ppid, started, group) if c.isprintable() and c != " ")[:300]


def failures(app, environ=None, now=None, chain=None):
    """Failed waits of APP in a row so far (0 when none, the file is unreadable, the last one is
    older than STALE_AFTER, or it was counted for another restarter than CHAIN, default this
    process's `restarter()`)."""
    import time
    p = fails_path(app, environ)
    if not p:
        return 0
    try:
        with open(p, encoding="ascii", errors="replace") as f:
            parts = f.read(800).split()
        n, when = int(parts[0]), float(parts[1])
        stored = parts[3] if len(parts) > 3 else ""
    except (OSError, ValueError, IndexError):
        return 0
    now = time.time() if now is None else now
    chain = restarter() if chain is None else chain
    return n if n > 0 and -5 <= now - when <= STALE_AFTER and stored == chain else 0     # -5: the 1 ms rounding, clock steps


def _count_failure(app, display):
    """Add one failed wait; the new count in a row (0 when it cannot be counted)."""
    import time
    p = fails_path(app)
    if not p:
        return 0
    chain = restarter()
    n = failures(app, chain=chain) + 1
    try:
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        tmp = "%s.%d.tmp" % (p, os.getpid())
        with open(tmp, "w", encoding="ascii") as f:
            f.write("%d %.3f %s %s\n" % (n, time.time(),
                                         "".join(c for c in (display or "-") if c.isprintable() and c != " ")[:200] or "-",
                                         chain))
        os.replace(tmp, p)
    except OSError:
        return 0
    return n


def clear_failures(app):
    """Forget APP's failed waits (after a success, and after giving up). Never raises."""
    p = fails_path(app)
    if p:
        try:
            os.unlink(p)
        except OSError:
            pass


def require_display(app="", timeout=None, display=None, interval=0.25, tries=None, pause=None):
    """For a program about to build its QApplication or load GTK: wait for the display
    (`wait_for_display`, TIMEOUT default `$NFUA_DISPLAY_WAIT` or 8 s; the X server must ACCEPT
    this process, 0.2.40) and, when it never does, print one clear line and exit with EX_TEMPFAIL
    (75) instead of Qt's SIGABRT + core dump, so systemd's Restart= (or a launcher loop) tries
    again. True at once when there is nothing to wait for: not an X program
    (QT_QPA_PLATFORM=offscreen ...), a Qt application already exists, or `$NFUA_DISPLAY_WAIT` is 0.

    Bounded (0.2.40): failed waits are counted per app in a row (`fails_path`), a success clears
    the count; the (TRIES + 2)th failure in a row ends with exit 0 and a give-up line, so a
    restarter does not run the wait for ever (TRIES: `retry_settings`, `$NFUA_<APP>_DISPLAY_TRIES`,
    default 5; 0 = never count, always 75). PAUSE (None = off, the default): retry in this process
    after PAUSE seconds instead of exiting 75, at most TRIES times, then exit 0 (the Ctrl+Alt+Del
    screen's rule); for a program that nothing starts again. The caller's locks stay held."""
    import sys
    import time
    if not platform_is_x11() or _qt_app_exists():
        return True
    secs = wait_seconds() if timeout is None else max(0.0, float(timeout))
    if secs <= 0 and timeout is None:          # $NFUA_DISPLAY_WAIT=0: switched off
        return True
    name = display if display is not None else os.environ.get("DISPLAY", "")
    who = _app_key(app)
    in_process = pause is not None
    tries, pause = retry_settings(who, tries, pause)
    here = 0
    while True:
        if wait_for_display(name, timeout=secs, interval=interval):
            clear_failures(who)
            return True
        shown = name or "(DISPLAY not set)"
        n = _count_failure(who, name) if tries > 0 else 0
        here += 1
        if tries > 0 and (n > tries + 1 or (in_process and here > tries)):
            clear_failures(who)
            print("%s: no X display %s after %d tries in a row (%s); giving up: exit 0, so it is not "
                  "started again in a loop (start it by hand once the display is back)" %
                  (who, shown, max(n, here), last_problem or "unknown"), file=sys.stderr, flush=True)
            raise SystemExit(0)
        if in_process and tries > 0 and not last_problem.startswith(_FATAL):
            print("%s: no X display %s after %g s (%s); try %d of %d in %g s" %
                  (who, shown, secs, last_problem or "unknown", here + 1, tries + 1, pause),
                  file=sys.stderr, flush=True)
            time.sleep(pause)
            continue
        print("%s: no X display %s after %g s (%s); exit %d so it can be started again" %
              (who, shown, secs, last_problem or "unknown", EX_TEMPFAIL),
              file=sys.stderr, flush=True)
        raise SystemExit(EX_TEMPFAIL)


class _GuiImportGate:
    """A one-shot import hook: the first import of Qt's GUI part or GTK in a process that took a
    resident lock waits for the display first (`require_display`). Takes itself out before it
    acts and never changes what is imported. Without `$DISPLAY` (0.2.40) it waits for the first
    window toolkit import (Qt Widgets, GTK) and ends the program there with exit 75 (Qt's xcb
    would abort): a process that only uses Qt's image / colour classes stays untouched."""

    def __init__(self, app):
        self.app = app

    def find_spec(self, name, path=None, target=None):
        if name in _GUI_MODULES:
            if os.environ.get("DISPLAY"):
                self.remove()
                require_display(self.app)
            elif name in _WINDOW_MODULES:
                self.remove()
                if _x11_without_display():
                    require_display(self.app)
        return None

    def remove(self):
        import sys
        try:
            sys.meta_path.remove(self)
        except ValueError:
            pass


def gui_loaded(modules=_GUI_MODULES):
    import sys
    return any(m in sys.modules for m in modules)


def _x11_without_display():
    """True for an X program with no `$DISPLAY` at all (and no Wayland display it could use):
    its first window would end it with SIGABRT, so the gate ends it with exit 75 first."""
    return not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY") and platform_is_x11()


def start_gate(app="", force=False):
    """The library's resident start path (called by `instance.lock()` once the lock is taken):
    a process that holds a resident lock and is about to build its GUI waits for the display.
    - Qt's GUI part / GTK already imported, no QApplication yet: `require_display(app)` now.
    - Not imported yet (apps that lock first for a fast start): at the first such import.
    - Headless lock holders (they never import Qt's GUI part or GTK) are not touched.
    - `$DISPLAY` not set (0.2.40; before: nothing happened, and Qt aborted): at the first window
      toolkit import (Qt Widgets, GTK; now when one is already loaded) the program ends with the
      one line + exit 75 (counted like a failed wait). Not with a `$WAYLAND_DISPLAY`.
    Nothing happens for a non-X platform or with `$NFUA_DISPLAY_WAIT=0`.
    FORCE (lock(display=True)): wait now, also without a GUI module loaded."""
    import sys
    if wait_seconds() <= 0 or not platform_is_x11() or _qt_app_exists():
        return
    if not os.environ.get("DISPLAY") and not force:
        if os.environ.get("WAYLAND_DISPLAY"):
            return
        if gui_loaded(_WINDOW_MODULES):
            require_display(app)
            return
    elif force or gui_loaded():
        require_display(app)
        return
    if not any(isinstance(f, _GuiImportGate) for f in sys.meta_path):
        sys.meta_path.insert(0, _GuiImportGate(app))
