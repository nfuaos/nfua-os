"""On-demand X11 XKB state watcher for live keyboard layout pill and Caps Lock warning.

Activated only while the authentication dialog is open and closed cleanly when dismissed (0% idle CPU).
"""
import ctypes
import ctypes.util
import os
import subprocess
from PyQt6.QtCore import QObject, QSocketNotifier, pyqtSignal
from PyQt6.QtGui import QGuiApplication

XKB_USE_CORE_KBD = 0x100
LOCK_MASK = 1 << 1
XKB_STATE_NOTIFY = 2
XKB_MODIFIER_LOCK_MASK = 1 << 3
XKB_GROUP_LOCK_MASK = 1 << 7

_LAYOUT_LABELS = {
    "us": "EN",
    "gb": "EN",
    "ua": "UA",
    "ru": "RU",
    "de": "DE",
    "fr": "FR",
    "es": "ES",
    "pl": "PL",
    "it": "IT",
    "pt": "PT",
    "jp": "JP",
    "kr": "KR",
    "cn": "CN",
}


class _XkbState(ctypes.Structure):
    _fields_ = [
        ("group", ctypes.c_ubyte),
        ("locked_group", ctypes.c_ubyte),
        ("base_group", ctypes.c_ushort),
        ("latched_group", ctypes.c_ushort),
        ("mods", ctypes.c_ubyte),
        ("base_mods", ctypes.c_ubyte),
        ("latched_mods", ctypes.c_ubyte),
        ("locked_mods", ctypes.c_ubyte),
        ("compat_state", ctypes.c_ubyte),
        ("grab_mods", ctypes.c_ubyte),
        ("compat_grab_mods", ctypes.c_ubyte),
        ("lookup_mods", ctypes.c_ubyte),
        ("compat_lookup_mods", ctypes.c_ubyte),
        ("ptr_buttons", ctypes.c_ushort),
    ]


_xlib = None


def _load_x11():
    global _xlib
    if _xlib is not None:
        return _xlib
    path = ctypes.util.find_library("X11") or "libX11.so.6"
    try:
        lib = ctypes.cdll.LoadLibrary(path)
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
        lib.XPending.argtypes = [ctypes.c_void_p]
        lib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
        lib.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        lib.XkbSelectEventDetails.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        _xlib = lib
    except OSError:
        _xlib = False
    return _xlib


def query_layouts(display=None):
    """Return configured XKB layout codes (e.g. ['us', 'ua']) via setxkbmap -query."""
    env = dict(os.environ, DISPLAY=display) if display else None
    try:
        out = subprocess.run(
            ["setxkbmap", "-query"],
            capture_output=True,
            text=True,
            timeout=1.5,
            env=env,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ["us"]
    for line in out.splitlines():
        if line.startswith("layout:"):
            codes = [c.strip().lower() for c in line.split(":", 1)[1].split(",") if c.strip()]
            if codes:
                return codes
    return ["us"]


def short_label(code):
    c = (code or "us").strip().lower()
    return _LAYOUT_LABELS.get(c, c[:3].upper() or "EN")


class KbdWatcher(QObject):
    """Watches XKB layout group + Caps Lock while active; safe fallback off X11."""

    changed = pyqtSignal(str, bool, bool)  # (layout_label, caps_on, can_cycle)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dpy = None
        self._notifier = None
        self._layouts = ["us"]
        self._group = 0
        self._caps = False
        self._x = None
        self._start()

    def _start(self):
        if QGuiApplication.platformName() != "xcb":
            return
        x = _load_x11()
        if not x:
            return
        dname = os.environ.get("DISPLAY")
        if not dname:
            return
        dpy = x.XOpenDisplay(dname.encode())
        if not dpy:
            return
        self._x = x
        self._dpy = dpy
        self._layouts = query_layouts(dname)
        keep = XKB_GROUP_LOCK_MASK | XKB_MODIFIER_LOCK_MASK
        x.XkbSelectEventDetails(dpy, XKB_USE_CORE_KBD, XKB_STATE_NOTIFY, keep, keep)
        x.XFlush(dpy)
        self._notifier = QSocketNotifier(x.XConnectionNumber(dpy), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._on_x_events)
        self.refresh(emit=False)

    def _on_x_events(self, *_args):
        if not self._dpy or not self._x:
            return
        ev = (ctypes.c_long * 24)()
        while self._x.XPending(self._dpy) > 0:
            self._x.XNextEvent(self._dpy, ev)
        self.refresh(emit=True)

    def refresh(self, emit=True):
        """Read current (layout_label, caps_on, can_cycle)."""
        if self._dpy and self._x:
            st = _XkbState()
            self._x.XkbGetState(self._dpy, XKB_USE_CORE_KBD, ctypes.byref(st))
            group = int(st.group)
            caps = bool(st.locked_mods & LOCK_MASK)
        else:
            group = 0
            caps = self._caps
        self._group = group
        self._caps = caps
        if emit:
            self.changed.emit(self.layout_label(), self._caps, self.can_cycle())
        return self.layout_label(), self._caps, self.can_cycle()

    def set_caps_fallback(self, caps_on):
        """Update Caps state on non-xcb platforms (e.g. offscreen tests)."""
        if self._dpy:
            return
        caps_on = bool(caps_on)
        if caps_on != self._caps:
            self._caps = caps_on
            self.changed.emit(self.layout_label(), self._caps, self.can_cycle())

    def layout_label(self):
        if not self._layouts:
            return "EN"
        idx = self._group % len(self._layouts)
        return short_label(self._layouts[idx])

    def caps_on(self):
        return self._caps

    def can_cycle(self):
        return len(self._layouts) > 1 and bool(self._dpy)

    def cycle_layout(self):
        if not self.can_cycle():
            return
        nxt = (self._group + 1) % len(self._layouts)
        self._x.XkbLockGroup(self._dpy, XKB_USE_CORE_KBD, nxt)
        self._x.XFlush(self._dpy)
        self.refresh(emit=True)

    def close(self):
        if self._notifier is not None:
            try:
                self._notifier.setEnabled(False)
                self._notifier.deleteLater()
            except RuntimeError:
                pass
            self._notifier = None
        if self._dpy and self._x:
            try:
                self._x.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None
