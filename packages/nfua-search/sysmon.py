"""Is the PC busy?  Background indexing waits while a full-screen window (game, video) is in
front or while the whole CPU is busy.  Reading only; no window is ever touched."""
import ctypes
import ctypes.util
import os
import time


def _load_gameactive():
    try:
        import libpath  # noqa: F401
        from nfua_common import gameactive
        return gameactive
    except Exception:
        return None


_gameactive = _load_gameactive()


class CpuMeter:
    """Share of all CPU time that was not idle since the previous call (0..100)."""

    def __init__(self):
        self.prev = self._read()

    @staticmethod
    def _read():
        try:
            with open("/proc/stat") as f:
                parts = f.readline().split()[1:]
            vals = [int(x) for x in parts]
            idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            return sum(vals[:8]), idle
        except (OSError, ValueError, IndexError):
            return 0, 0

    def percent(self):
        total, idle = self._read()
        pt, pi = self.prev
        self.prev = (total, idle)
        dt = total - pt
        if dt <= 0:
            return 0.0
        return max(0.0, min(100.0, 100.0 * (dt - (idle - pi)) / dt))


class Fullscreen:
    """True while the active X11 window is full screen.  Survives the X server going away."""

    def __init__(self):
        self.x = None
        self.dpy = None
        self.atoms = {}
        self.dead_until = 0
        self._errh = None
        self._ioh = None

    def _open(self):
        if self.dpy:
            return True
        if time.monotonic() < self.dead_until or not os.environ.get("DISPLAY"):
            return False
        try:
            if self.x is None:
                x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
                x.XOpenDisplay.restype = ctypes.c_void_p
                x.XOpenDisplay.argtypes = [ctypes.c_char_p]
                x.XDefaultRootWindow.restype = ctypes.c_ulong
                x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
                x.XInternAtom.restype = ctypes.c_ulong
                x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
                x.XGetWindowProperty.argtypes = [
                    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                    ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
                x.XFree.argtypes = [ctypes.c_void_p]
                x.XCloseDisplay.argtypes = [ctypes.c_void_p]
                x.XSetErrorHandler.restype = ctypes.c_void_p
                x.XSetErrorHandler.argtypes = [ctypes.c_void_p]
                errh = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
                self._errh = errh(lambda d, e: 0)                 # windows vanish at any time
                x.XSetErrorHandler(ctypes.cast(self._errh, ctypes.c_void_p))
                if hasattr(x, "XSetIOErrorExitHandler"):          # X server gone: do not exit()
                    ioh = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)
                    self._ioh = ioh(self._io_error)
                    x.XSetIOErrorExitHandler.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
                self.x = x
            self.dpy = self.x.XOpenDisplay(None)
            if not self.dpy:
                self.dead_until = time.monotonic() + 30
                return False
            if self._ioh is not None:
                self.x.XSetIOErrorExitHandler(self.dpy, ctypes.cast(self._ioh, ctypes.c_void_p), None)
            self.atoms = {}
            return True
        except OSError:
            self.dead_until = time.monotonic() + 300
            return False

    def _io_error(self, _dpy, _data):
        self.dpy = None
        self.dead_until = time.monotonic() + 30

    def _atom(self, name):
        a = self.atoms.get(name)
        if a is None:
            a = self.atoms[name] = self.x.XInternAtom(self.dpy, name.encode(), 0)
        return a

    def _longs(self, win, name, typ):
        t, fmt = ctypes.c_ulong(), ctypes.c_int()
        n, after, prop = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        ok = self.x.XGetWindowProperty(self.dpy, win, self._atom(name), 0, 64, 0, typ, ctypes.byref(t),
                                       ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(after), ctypes.byref(prop))
        if not self.dpy or ok != 0 or not prop.value:
            return []
        try:
            if fmt.value != 32:
                return []
            arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
            return [arr[i] for i in range(n.value)]
        finally:
            self.x.XFree(prop)

    def active(self):
        if _gameactive is not None:
            return _gameactive.is_game_in_front()
        if not self._open():
            return False
        try:
            root = self.x.XDefaultRootWindow(self.dpy)
            win = self._longs(root, "_NET_ACTIVE_WINDOW", 33)
            if not self.dpy or not win or not win[0]:
                return False
            state = self._longs(win[0], "_NET_WM_STATE", 4)
            return bool(self.dpy) and self._atom("_NET_WM_STATE_FULLSCREEN") in state
        except Exception:
            return False


def mounts():
    """{mount point: (fstype, source)} of what is mounted right now (the top mount of each point)."""
    out = {}
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                parts = line.split(" ")
                try:
                    dash = parts.index("-")
                    mp = parts[4].replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")
                    out[mp] = (parts[dash + 1], parts[dash + 2].replace("\\040", " "))
                except (ValueError, IndexError):
                    continue
    except OSError:
        pass
    return out


def fstab_sources():
    """{mount point: (fstype, source)} from /etc/fstab (to learn a share's server before touching it)."""
    out = {}
    try:
        with open("/etc/fstab", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                p = line.split()
                if len(p) >= 3:
                    out[p[1].replace("\\040", " ")] = (p[2], p[0].replace("\\040", " "))
    except OSError:
        pass
    return out
