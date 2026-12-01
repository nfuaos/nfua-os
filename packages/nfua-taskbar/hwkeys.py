"""Hardware keys while a flyout holds the keyboard.

An open flyout (widgets.Flyout) takes the X keyboard and pointer, so Esc and a click elsewhere close it.
While it holds them every key comes to the taskbar, and the laptop's brightness / volume / media keys
would end there: their normal handlers (Xfce shortcuts running nfua-osd, nfua-power's brightness keys,
a media player, the taskbar's own volume keys) never saw them. Now:

  * a key the taskbar itself holds (volume.media_keys: its passive grab on the root window) runs that
    handler at once, and the flyout stays open (the volume slider follows the change);
  * any other hardware key closes the flyout, which lets the keyboard go, and the same key is pressed
    again through XTest as soon as the real key is up: the X server then hands it to whoever normally
    gets it, exactly as if no flyout had been open. The taskbar never needs to know who that is.

    is_hardware(keyval)      True for the keys below (by keysym name)
    pass_on(flyout, event)   what Flyout's key handler calls for such a key; returns "own" | "replay"

The keys: XF86MonBrightnessUp / Down, XF86KbdBrightnessUp / Down, XF86KbdLightOnOff, every XF86Audio* key
(volume, mute, mic mute, play / pause / next / previous / stop ...), XF86RFKill, XF86WLAN, XF86Bluetooth,
XF86TouchpadToggle / On / Off.
"""
import ctypes
import ctypes.util

import gi
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib   # noqa: E402

# by keysym (GTK 3 does not know every name: XF86RFKill comes as "0x1008ffb5"), plus every XF86Audio* key
KEYSYMS = {0x1008FF02: "XF86MonBrightnessUp", 0x1008FF03: "XF86MonBrightnessDown",
           0x1008FF04: "XF86KbdLightOnOff", 0x1008FF05: "XF86KbdBrightnessUp", 0x1008FF06: "XF86KbdBrightnessDown",
           0x1008FF94: "XF86Bluetooth", 0x1008FF95: "XF86WLAN", 0x1008FFB5: "XF86RFKill",
           0x1008FFA9: "XF86TouchpadToggle", 0x1008FFB0: "XF86TouchpadOn", 0x1008FFB1: "XF86TouchpadOff"}
MOD_LOCK, MOD_NUM = 2, 16            # left out when matching the taskbar's own grabs (it grabs all four forms)
WAIT_MS, STEP_MS = 1500, 10          # how long the replay waits for the real key to come up
replayed = []                        # (keycode, how) of every key handed on (tests)


def is_hardware(keyval):
    if keyval in KEYSYMS:
        return True
    name = Gdk.keyval_name(keyval) or ""          # GTK 3 names them without "XF86" (AudioRaiseVolume)
    return 0x1008ff00 <= keyval <= 0x1008ffff and name.startswith(("XF86Audio", "Audio"))


def _own_handler(flyout, code, state):
    """The taskbar's own callback for this key (xutil.X.grab_key on the bar's X connection), or None."""
    bar = getattr(getattr(flyout, "owner", None), "bar", None)
    x = getattr(bar, "x", None)
    keys = getattr(x, "_keys", None)
    if not keys:
        return None
    return keys.get((code, state & 0xff & ~(MOD_LOCK | MOD_NUM)))


def pass_on(flyout, event):
    code = event.hardware_keycode
    cb = _own_handler(flyout, code, int(event.state))
    if cb is not None:
        replayed.append((code, "own"))
        cb(event.time)
        return "own"
    display = flyout.get_display()
    flyout.close()                       # lets the keyboard and pointer go
    display.sync()                       # ... and the X server has done so before the key comes again
    _replay(code)
    return "replay"


# ------------------------------------------------------------------ XTest on a connection of our own
_lib = {}


def _x():
    if "x" not in _lib:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        x.XFlush.argtypes = [ctypes.c_void_p]
        try:
            xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
            xt.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        except OSError:
            xt = None
        _lib.update(x=x, xt=xt, d=None)
    if _lib["d"] is None and _lib["xt"] is not None:
        _lib["d"] = _lib["x"].XOpenDisplay(None) or None
    return _lib["x"], _lib["xt"], _lib["d"]


def _down(x, d, code):
    keys = ctypes.create_string_buffer(32)
    x.XQueryKeymap(d, keys)
    return bool(keys.raw[code // 8] & (1 << (code % 8)))


def _replay(code):
    """Press and release `code` through XTest once the real key is up (a press while it is still
    down would only count as a repeat and start nobody's grab)."""
    x, xt, d = _x()
    if d is None:
        print("nfua-taskbar: hardware key %d not handed on (no XTest)" % code, flush=True)
        return
    waited = [0]

    def go():
        if _down(x, d, code) and waited[0] < WAIT_MS:
            waited[0] += STEP_MS
            return True
        xt.XTestFakeKeyEvent(d, code, 1, 0)
        xt.XTestFakeKeyEvent(d, code, 0, 0)
        x.XFlush(d)
        replayed.append((code, "replay"))
        return False
    if go():
        GLib.timeout_add(STEP_MS, go)
