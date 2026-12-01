"""Small X11 reads for the lock-screen UI (ctypes, own Display connection).

While xsecurelock holds the pointer and keyboard grab, our window gets no input events. These
calls still work during the grab: XQueryPointer (pointer position + buttons), XkbGetState
(layout group, Caps Lock), XkbLockGroup (Ctrl+Tab / click on ENG). Nothing here grabs anything.

What tells the picture WHEN to read them (2026-11-27; it used to ask every 8 ms for the whole lock):
`watch_input()` selects XInput 2 raw motion / button events on the root window (since XI 2.1 the
server sends raw events to every root selector, whatever grab another client holds) and XKB state
events for the layout group and the locked modifiers (Caps Lock). `fileno()` is the connection for
a QSocketNotifier, `drain()` reads what came, `queued()` says whether a reply read events into
Xlib's queue that the socket will not signal again.
"""
import ctypes
import ctypes.util
import subprocess

_x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
_x.XOpenDisplay.restype = ctypes.c_void_p
_x.XOpenDisplay.argtypes = [ctypes.c_char_p]
_x.XDefaultRootWindow.restype = ctypes.c_ulong
_x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
_x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
_x.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_x.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
_x.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
_x.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
_x.XFlush.argtypes = [ctypes.c_void_p]
_x.XCloseDisplay.argtypes = [ctypes.c_void_p]
_x.XConnectionNumber.argtypes = [ctypes.c_void_p]
_x.XPending.argtypes = [ctypes.c_void_p]
_x.XEventsQueued.argtypes = [ctypes.c_void_p, ctypes.c_int]
_x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_x.XQueryExtension.argtypes = [ctypes.c_void_p, ctypes.c_char_p] + [ctypes.POINTER(ctypes.c_int)] * 3
_x.XkbSelectEventDetails.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong,
                                     ctypes.c_ulong]
try:
    _xi = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Xi") or "libXi.so.6")
    _xi.XIQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    _xi.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int]
except OSError:
    _xi = None
XKB_USE_CORE_KBD = 0x100
LOCK_MASK = 1 << 1
XKB_STATE_NOTIFY = 2
XKB_MODIFIER_LOCK_MASK, XKB_GROUP_LOCK_MASK = 1 << 3, 1 << 7
GENERIC_EVENT = 35
XI_ALL_MASTER_DEVICES = 1
XI_RAW_BUTTON_PRESS, XI_RAW_BUTTON_RELEASE, XI_RAW_MOTION = 15, 16, 17
QUEUED_ALREADY = 0


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class XkbState(ctypes.Structure):
    _fields_ = [("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte),
                ("base_group", ctypes.c_ushort), ("latched_group", ctypes.c_ushort),
                ("mods", ctypes.c_ubyte), ("base_mods", ctypes.c_ubyte),
                ("latched_mods", ctypes.c_ubyte), ("locked_mods", ctypes.c_ubyte),
                ("compat_state", ctypes.c_ubyte), ("grab_mods", ctypes.c_ubyte),
                ("compat_grab_mods", ctypes.c_ubyte), ("lookup_mods", ctypes.c_ubyte),
                ("compat_lookup_mods", ctypes.c_ubyte), ("ptr_buttons", ctypes.c_ushort)]


class X:
    def __init__(self, display=None):
        self.d = _x.XOpenDisplay(display.encode() if display else None)
        if not self.d:
            raise OSError("cannot open display")
        self.root = _x.XDefaultRootWindow(self.d)

    def close(self):
        if self.d:
            _x.XCloseDisplay(self.d)
            self.d = None

    def geometry(self, win):
        """(x, y, w, h) of a window in root coordinates."""
        root, x, y = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_int()
        w, h, bw, depth = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        if not _x.XGetGeometry(self.d, win, ctypes.byref(root), ctypes.byref(x), ctypes.byref(y),
                               ctypes.byref(w), ctypes.byref(h), ctypes.byref(bw), ctypes.byref(depth)):
            raise OSError("no such window")
        rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        _x.XTranslateCoordinates(self.d, win, self.root, 0, 0, ctypes.byref(rx), ctypes.byref(ry),
                                 ctypes.byref(child))
        return rx.value, ry.value, w.value, h.value

    def pointer(self):
        """(root_x, root_y, button mask) — works while another client holds the grab."""
        r, c = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        _x.XQueryPointer(self.d, self.root, ctypes.byref(r), ctypes.byref(c), ctypes.byref(rx),
                         ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
        return rx.value, ry.value, mask.value

    def kbd(self):
        """(layout group, Caps Lock on)."""
        st = XkbState()
        _x.XkbGetState(self.d, XKB_USE_CORE_KBD, ctypes.byref(st))
        return st.group, bool(st.locked_mods & LOCK_MASK)

    def lock_group(self, group):
        _x.XkbLockGroup(self.d, XKB_USE_CORE_KBD, group)
        _x.XFlush(self.d)

    # -- events instead of polling
    def fileno(self):
        return _x.XConnectionNumber(self.d)

    def watch_input(self, raw=True):
        """XKB state events (layout group, locked modifiers) always; XI2 raw pointer events when the
        server has XInput 2.2 (raw=False: not asked, for the fallback test). True = raw events come."""
        keep = XKB_GROUP_LOCK_MASK | XKB_MODIFIER_LOCK_MASK
        _x.XkbSelectEventDetails(self.d, XKB_USE_CORE_KBD, XKB_STATE_NOTIFY, keep, keep)
        ok = False
        if raw and _xi is not None:
            op, ev, err = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            major, minor = ctypes.c_int(2), ctypes.c_int(2)
            if _x.XQueryExtension(self.d, b"XInputExtension", ctypes.byref(op), ctypes.byref(ev),
                                  ctypes.byref(err)) and \
                    _xi.XIQueryVersion(self.d, ctypes.byref(major), ctypes.byref(minor)) == 0 and \
                    (major.value, minor.value) >= (2, 1):
                bits = (ctypes.c_ubyte * 3)()
                for e in (XI_RAW_BUTTON_PRESS, XI_RAW_BUTTON_RELEASE, XI_RAW_MOTION):
                    bits[e >> 3] |= 1 << (e & 7)
                m = XIEventMask(XI_ALL_MASTER_DEVICES, len(bits), ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)))
                ok = _xi.XISelectEvents(self.d, self.root, ctypes.byref(m), 1) == 0
        _x.XFlush(self.d)
        return ok

    def drain(self):
        """Read every event waiting: (pointer events, other events = XKB state)."""
        ev = (ctypes.c_long * 24)()                      # sizeof(XEvent)
        p = k = 0
        while _x.XPending(self.d) > 0:
            _x.XNextEvent(self.d, ev)                    # a cookie's data is freed by the next call
            if ctypes.c_int.from_buffer(ev).value == GENERIC_EVENT:
                p += 1
            else:
                k += 1
        return p, k

    def queued(self):
        return _x.XEventsQueued(self.d, QUEUED_ALREADY) > 0


def layouts(display=None):
    """['us', 'ua'] from `setxkbmap -query` (the session's layouts, in group order)."""
    env = None
    if display:
        import os
        env = dict(os.environ, DISPLAY=display)
    try:
        out = subprocess.run(["setxkbmap", "-query"], capture_output=True, text=True, timeout=2,
                             env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return ["us"]
    for line in out.splitlines():
        if line.startswith("layout:"):
            return [x.strip() for x in line.split(":", 1)[1].split(",") if x.strip()] or ["us"]
    return ["us"]
