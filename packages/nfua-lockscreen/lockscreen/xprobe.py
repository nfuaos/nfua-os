"""Is the keyboard / pointer grab really held? (the daemon's check that a lock took)

X has no call that names a grab's owner, but a grab attempt tells: AlreadyGrabbed (or Frozen) = some
client holds it. The daemon asks only after xsecurelock's "locked" marker exists, so when the lock
is up the attempt never succeeds; when it does succeed (nobody holds the grab: the marker lies, the
lock is not effective) the probe lets go in the same round trip.
"""
import ctypes
import ctypes.util

GRAB_SUCCESS, ALREADY_GRABBED, GRAB_FROZEN = 0, 1, 4
GRAB_MODE_ASYNC = 1
CURRENT_TIME = 0


class Probe:
    def __init__(self, display=None):
        self.d = None
        try:
            x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
        except OSError:
            return
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_ulong]
        x.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        x.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.x = x
        self.d = x.XOpenDisplay(display.encode() if display else None)
        if self.d:
            self.root = x.XDefaultRootWindow(self.d)

    def held(self):
        """(keyboard held by another client, pointer held by another client), or None without X."""
        if not self.d:
            return None
        x, d = self.x, self.d
        k = x.XGrabKeyboard(d, self.root, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, CURRENT_TIME)
        if k == GRAB_SUCCESS:
            x.XUngrabKeyboard(d, CURRENT_TIME)
        p = x.XGrabPointer(d, self.root, 0, 0, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0, 0, CURRENT_TIME)
        if p == GRAB_SUCCESS:
            x.XUngrabPointer(d, CURRENT_TIME)
        x.XSync(d, 0)
        return k in (ALREADY_GRABBED, GRAB_FROZEN), p in (ALREADY_GRABBED, GRAB_FROZEN)
