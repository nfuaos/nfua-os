"""Which window is in front, without polling: a thread on its own X connection waits for the
root window's _NET_ACTIVE_WINDOW to change (PropertyNotify) and calls back. Zero work while
nothing changes. Falls back to nothing (the engine then checks on its 2 s tick)."""
import ctypes
import threading

_X = None


def _lib():
    global _X
    if _X is None:
        x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        _X = x
    return _X


class _PropertyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("atom", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("state", ctypes.c_int)]


class FocusWatch:
    PROPERTY_NOTIFY = 28
    PROPERTY_CHANGE_MASK = 1 << 22

    def __init__(self, display, on_change):
        self.display, self.on_change = display, on_change
        self.thread = None
        self.ok = False

    def start(self):
        try:
            x = _lib()
            self.d = x.XOpenDisplay(self.display.encode() if self.display else None)
        except OSError:
            return False
        if not self.d:
            return False
        self.root = x.XDefaultRootWindow(self.d)
        self.atom = x.XInternAtom(self.d, b"_NET_ACTIVE_WINDOW", 0)
        x.XSelectInput(self.d, self.root, self.PROPERTY_CHANGE_MASK)
        self.ok = True
        self.thread = threading.Thread(target=self._run, name="focus-watch", daemon=True)
        self.thread.start()
        return True

    def _run(self):
        x = _lib()
        buf = ctypes.create_string_buffer(192)          # XEvent is 192 bytes on 64-bit
        while True:
            x.XNextEvent(self.d, buf)
            ev = _PropertyEvent.from_buffer(buf)
            if ev.type == self.PROPERTY_NOTIFY and ev.atom == self.atom:
                try:
                    self.on_change()
                except Exception:                        # noqa: BLE001
                    pass


