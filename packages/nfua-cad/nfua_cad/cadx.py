"""ctypes face of libnfuacadx.so (src/cadx.c): nfua-cad's own X connection.

Qt's connection draws; this one listens to XInput2 raw events (they arrive during other
clients' grabs), tries our own grabs, pings windows, maps windows to processes (XRes) and
calls XKillClient. One `X` object per thread that uses it: the input thread owns one, the UI
thread another (short calls only).
"""
import ctypes
import os
from nfua_cad import env as cadenv  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = cadenv("LIBX") or os.path.join(HERE, "build", "libnfuacadx.so")

EV_NONE, EV_KEY_DOWN, EV_KEY_UP, EV_BTN_DOWN, EV_BTN_UP, EV_MOTION, EV_PONG, EV_ACTIVE, EV_KEYMAP, EV_CORE_KEY, EV_WAKE = range(11)
EV_LOST = -1
GRAB_NAMES = {0: "ok", 1: "already grabbed", 2: "invalid time", 3: "not viewable", 4: "frozen", 15: "not tried"}

_lib = None


def lib():
    global _lib
    if _lib is None:
        L = ctypes.CDLL(LIB)
        P, UL, L_, I = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long, ctypes.c_int
        sig = {
            "cad_open": (P, [ctypes.c_char_p]), "cad_fd": (I, [P]), "cad_has_xi2": (I, [P]),
            "cad_has_res": (I, [P]), "cad_root": (UL, [P]), "cad_sync": (None, [P]),
            "cad_last_error": (UL, []), "cad_select": (I, [P, I]), "cad_set_wake": (None, [P, I]),
            "cad_next": (I, [P, I, ctypes.POINTER(L_)]),
            "cad_grab": (I, [P, UL, I, I, UL]), "cad_ungrab": (None, [P, I, I]),
            "cad_window_pid": (L_, [P, UL]), "cad_wm_pid": (L_, [P, UL]), "cad_client_of": (UL, [P, UL]),
            "cad_clients": (I, [P, ctypes.POINTER(UL), I]),
            "cad_overrides": (I, [P, UL, ctypes.POINTER(UL), I]),
            "cad_geometry": (I, [P, UL, ctypes.POINTER(L_)]),
            "cad_window_info": (I, [P, UL, ctypes.POINTER(L_)]),
            "cad_window_at": (UL, [P, I, I, ctypes.POINTER(UL), I]),
            "cad_top": (UL, [P]), "cad_raise": (None, [P, UL]),
            "cad_ping": (I, [P, UL, L_]), "cad_close": (I, [P, UL]),
            "cad_kill_client": (I, [P, UL]),
            "cad_window_text": (I, [P, UL, ctypes.c_char_p, I, ctypes.c_char_p, I]),
            "cad_active": (UL, [P]), "cad_pointer": (I, [P, ctypes.POINTER(I), ctypes.POINTER(I)]),
            "cad_keymap": (None, [P, ctypes.c_char_p]), "cad_cursor": (UL, [P, I]),
        }
        for name, (res, args) in sig.items():
            f = getattr(L, name)
            f.restype, f.argtypes = res, args
        _lib = L
    return _lib


class DisplayError(RuntimeError):
    """Cannot open the X display."""


class X:
    """One own connection to the X server."""

    def __init__(self, display=None):
        self.L = lib()
        disp = display if display is not None else os.environ.get("DISPLAY")
        if not disp:
            raise DisplayError("no display ($DISPLAY is not set)")
        self.c = self.L.cad_open(disp.encode())
        if not self.c:
            raise DisplayError("cannot open display %s" % disp)
        self._out = (ctypes.c_long * 6)()

    xi2 = property(lambda self: bool(self.L.cad_has_xi2(self.c)))
    xres = property(lambda self: bool(self.L.cad_has_res(self.c)))
    root = property(lambda self: self.L.cad_root(self.c))

    def select(self, shown=True):
        return bool(self.L.cad_select(self.c, int(shown)))

    def set_wake(self, fd):
        self.L.cad_set_wake(self.c, fd)

    def fileno(self):
        return self.L.cad_fd(self.c)

    def next(self, timeout_ms=-1):
        """(kind, [6 longs]); blocks in C with the GIL released."""
        k = self.L.cad_next(self.c, int(timeout_ms), self._out)
        return k, list(self._out)

    def sync(self):
        self.L.cad_sync(self.c)

    def grab(self, window, kbd=True, ptr=True, cursor=0):
        r = self.L.cad_grab(self.c, window, int(kbd), int(ptr), cursor)
        return r & 15, r >> 4

    def ungrab(self, kbd=True, ptr=True):
        self.L.cad_ungrab(self.c, int(kbd), int(ptr))

    def pid(self, window):
        """(pid, sure): sure = from XRes; not sure = the window's own _NET_WM_PID claim."""
        p = self.L.cad_window_pid(self.c, window)
        return (abs(p), p > 0) if p else (0, False)

    def claimed_pid(self, window):
        """The window's _NET_WM_PID (0 = none), whatever XRes says."""
        return max(0, int(self.L.cad_wm_pid(self.c, window)))

    def client_of(self, window):
        return self.L.cad_client_of(self.c, window)

    def _list(self, fn, *args, max_=1024):
        buf = (ctypes.c_ulong * max_)()
        n = fn(self.c, *args, buf, max_)
        return list(buf[:n])

    def clients(self):
        return self._list(self.L.cad_clients)

    def overrides(self, skip=0):
        return self._list(self.L.cad_overrides, skip)

    def geometry(self, window):
        out = (ctypes.c_long * 6)()
        if not self.L.cad_geometry(self.c, window, out):
            return None
        return {"x": out[0], "y": out[1], "w": out[2], "h": out[3], "override": bool(out[4]), "viewable": bool(out[5])}

    TYPES = ("normal", "dialog", "desktop", "dock", "splash", "notification", "utility", "toolbar", "other")
    STATES = {0: "withdrawn", 1: "normal", 3: "iconic", -1: "none"}

    def info(self, window):
        """{"state": normal|iconic|withdrawn|none, "type": normal|dialog|desktop|…, "viewable": bool} or None."""
        out = (ctypes.c_long * 3)()
        if not self.L.cad_window_info(self.c, window, out):
            return None
        return {"state": self.STATES.get(out[0], str(out[0])), "type": self.TYPES[min(max(out[1], 0), 8)],
                "viewable": bool(out[2])}

    def window_at(self, x, y, skip=()):
        arr = (ctypes.c_ulong * max(1, len(skip)))(*skip)
        return self.L.cad_window_at(self.c, int(x), int(y), arr, len(skip))

    def top(self):
        return self.L.cad_top(self.c)

    def raise_(self, window):
        self.L.cad_raise(self.c, window)

    def ping(self, window, token):
        return bool(self.L.cad_ping(self.c, window, token))

    def close_window(self, window):
        return bool(self.L.cad_close(self.c, window))

    def kill_client(self, window):
        return bool(self.L.cad_kill_client(self.c, window))

    def text(self, window):
        t, c = ctypes.create_string_buffer(512), ctypes.create_string_buffer(256)
        self.L.cad_window_text(self.c, window, t, 512, c, 256)
        name, _, klass = c.value.decode("utf-8", "replace").partition("\t")
        return t.value.decode("utf-8", "replace"), name, klass

    def active(self):
        return self.L.cad_active(self.c)

    def pointer(self):
        x, y = ctypes.c_int(), ctypes.c_int()
        self.L.cad_pointer(self.c, ctypes.byref(x), ctypes.byref(y))
        return x.value, y.value

    def keys_down(self):
        km = ctypes.create_string_buffer(32)
        self.L.cad_keymap(self.c, km)
        raw = km.raw
        return [k for k in range(8, 256) if raw[k >> 3] >> (k & 7) & 1]

    def cursor(self, shape):
        return self.L.cad_cursor(self.c, shape)
