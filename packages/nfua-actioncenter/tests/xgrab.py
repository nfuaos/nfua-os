"""Test helper: a passive key grab on the root window, exactly how kglobalaccel and Xfce's
shortcut daemon bind global shortcuts.  `HotkeyProbe(keysym).fired()` says whether the key
reached it (i.e. no active keyboard grab swallowed it)."""
import ctypes
import ctypes.util

_x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
_x.XOpenDisplay.restype = ctypes.c_void_p
_x.XOpenDisplay.argtypes = [ctypes.c_char_p]
_x.XDefaultRootWindow.restype = ctypes.c_ulong
_x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
_x.XKeysymToKeycode.restype = ctypes.c_ubyte
_x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_x.XStringToKeysym.restype = ctypes.c_ulong
_x.XStringToKeysym.argtypes = [ctypes.c_char_p]
_x.XGrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
                        ctypes.c_int, ctypes.c_int]
_x.XPending.argtypes = [ctypes.c_void_p]
_x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]


class HotkeyProbe:
    def __init__(self, keysym="F9", mods=1 << 15):
        """mods: X modifier mask the shortcut needs (default AnyModifier; 4 = Control)."""
        self.d = _x.XOpenDisplay(None)
        self.code = _x.XKeysymToKeycode(self.d, _x.XStringToKeysym(keysym.encode()))
        # require `mods`, ignore Alt / NumLock / CapsLock (xdotool's ctrl arrives as Control+Alt on Xvfb)
        for extra in ((0,) if mods == 1 << 15 else (0, 2, 8, 10, 16, 18, 24, 26)):
            _x.XGrabKey(self.d, self.code, mods | extra, _x.XDefaultRootWindow(self.d), 0, 1, 1)
        _x.XSync(self.d, 0)
        self.count = 0

    def poll(self):
        buf = ctypes.create_string_buffer(192)
        while _x.XPending(self.d):
            _x.XNextEvent(self.d, buf)
            if ctypes.cast(buf, ctypes.POINTER(ctypes.c_int))[0] == 2:     # KeyPress
                self.count += 1
        return self.count


_x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]


def key_down(probe):
    keys = ctypes.create_string_buffer(32)
    _x.XQueryKeymap(probe.d, keys)
    return bool(keys.raw[probe.code // 8] & (1 << (probe.code % 8)))
