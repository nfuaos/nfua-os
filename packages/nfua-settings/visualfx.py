"""Visual effects (Performance Options feel): xfwm4's compositor, window transparency and window
contents while moving / resizing. No Qt here.

Every value is xfwm4's own xfconf key, read and written with xfconf-query (display.tool fences it
to the sandbox in tests). Nothing is written unless the user clicks; the compositor stays as the
user left it (this PC: OFF). The Max beauty preset writes the same keys.

    /general/use_compositing   bool   Use the desktop compositor (display.compositor / compositor_set)
    /general/move_opacity      int    Transparency of a window while it is moved   (opacity 100 = solid)
    /general/resize_opacity    int    … while it is resized
    /general/inactive_opacity  int    … of inactive windows
    /general/frame_opacity     int    … of window frames ("Glass window frames": 85 on / 100 off;
                                      xfwm4 4.20 has no per-pixel alpha in frame images)
    /general/box_move          bool   true = only an outline while moving (Show contents = off)
    /general/box_resize        bool   true = only an outline while resizing

The page shows TRANSPARENCY in percent (0 = solid … 80 = mostly see-through); xfwm4 stores OPACITY
(100 = solid … 20). The opacity never goes under 20, so a window cannot vanish.
"""
import display
import store
from model import SetError

CHANNEL = "xfwm4"
OPACITY = {"move": "/general/move_opacity", "resize": "/general/resize_opacity",
           "inactive": "/general/inactive_opacity", "frame": "/general/frame_opacity"}
BOX = {"move": "/general/box_move", "resize": "/general/box_resize"}
MAX_TRANSPARENCY = 80


def _get(prop):
    v = display._xfconf(CHANNEL, prop)
    if v is None:
        raise store.Missing("xfconf has no %s %s" % (CHANNEL, prop))
    return v


def _set(prop, kind, value):
    try:
        rc, out, err = display._run("xfconf-query", ["-c", CHANNEL, "-p", prop, "-n", "-t", kind, "-s", value])
    except store.Missing as e:
        raise SetError(str(e))
    if rc != 0:
        raise SetError((err or out).strip() or "xfconf-query refused the change")


def transparency(which):
    """Transparency in percent (0 = solid) of OPACITY[which]."""
    v = _get(OPACITY[which])
    try:
        return max(0, min(100, 100 - int(v)))
    except ValueError:
        raise store.Missing("xfwm4 %s is not a number: %s" % (OPACITY[which], v))


def set_transparency(which, pct):
    pct = int(pct)
    if not 0 <= pct <= MAX_TRANSPARENCY:
        raise SetError("Transparency is 0 to %d %%." % MAX_TRANSPARENCY)
    old = _get(OPACITY[which])
    _set(OPACITY[which], "int", str(100 - pct))
    store.log_change("xfwm4 %s" % OPACITY[which], old, 100 - pct, "xfconf-query")


def contents(which):
    """Show window contents while moving / resizing (= box_* is false)."""
    return _get(BOX[which]) != "true"


def set_contents(which, on):
    old = _get(BOX[which])
    _set(BOX[which], "bool", "false" if on else "true")
    store.log_change("xfwm4 %s" % BOX[which], old, "false" if on else "true", "xfconf-query")


GLASS_OPACITY = 85            # frames 15 % see-through while the compositor runs (Max beauty leaves frames solid since 2026-11-20)


def glass():
    """Glass window frames = the frames are see-through at all (frame_opacity under 100). xfwm4 4.20 has no
    per-pixel alpha in frame images; its frame_opacity is the glass look, and solid again without the compositor."""
    return transparency("frame") > 0


def set_glass(on):
    old = _get(OPACITY["frame"])
    new = GLASS_OPACITY if on else 100
    if (int(old) < 100) == bool(on):
        return                                   # already so: an own slider value stays
    _set(OPACITY["frame"], "int", str(new))
    store.log_change("xfwm4 %s (glass frames)" % OPACITY["frame"], old, new, "xfconf-query")
