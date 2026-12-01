"""Devices > Touchpad: the reader and writers (no Qt). libinput through the X input driver:

    xinput list / list-props      which pointer is a touchpad (it has "libinput Tapping Enabled") and its values
    xinput set-prop               a change at once
    xfconf pointers /<Name>/Properties/<prop with _>   the same value kept for the next login / plug-in
                                  (xfsettingsd applies it; the Mouse page does the same for mice)

    on / off                      "Device Enabled"
    tap to click                  "libinput Tapping Enabled"
    two-finger tap = right click  "libinput Tapping Button Mapping Enabled" 1, 0 (lrm) / 0, 1 (lmr)
    natural scrolling             "libinput Natural Scrolling Enabled"
    scroll speed                  "libinput Scrolling Pixel Distance" (10..50, lower = faster; shown as 1..9)
    disable while typing          "libinput Disable While Typing Enabled" (libinput's palm / typing rejection)
    off when a mouse is plugged   "libinput Send Events Mode Enabled" 0, 1 (needs "… Modes Available" x, 1)

present() reads udev's database only (no X call): the page is hidden when no touchpad exists. Every
write applies to EVERY touchpad (a laptop has one). In a test run only sandbox tools are used (mouse._tool).
"""
import glob
import os

import mouse
import store
from model import SetError

TAP, MAP, NATURAL, DIST = ("libinput Tapping Enabled", "libinput Tapping Button Mapping Enabled",
                           "libinput Natural Scrolling Enabled", "libinput Scrolling Pixel Distance")
DWT, SEND, SEND_AVAIL, ENABLED = ("libinput Disable While Typing Enabled", "libinput Send Events Mode Enabled",
                                  "libinput Send Events Modes Available", "Device Enabled")
DIST_MIN, DIST_MAX = 10, 50
SPEEDS = 9                                 # the page's slider 1 (slow) .. 9 (fast)


def present():
    """Is a touchpad plugged in? From udev's database (ID_INPUT_TOUCHPAD=1), NFUA_SETTINGS_ROOT in tests."""
    base = os.environ.get("NFUA_SETTINGS_ROOT", "") + "/run/udev/data"
    for p in glob.glob(base + "/c13:*"):
        try:
            with open(p, errors="replace") as f:
                if "E:ID_INPUT_TOUCHPAD=1" in f.read():
                    return True
        except OSError:
            pass
    return False


def touchpads():
    try:
        return [d for d in mouse.devices() if TAP in d["props"]]
    except mouse.MouseError as e:
        raise store.Missing(str(e))


def _first():
    pads = touchpads()
    if not pads:
        raise store.Missing("no touchpad is connected")
    return pads[0]


def _ints(text):
    return [int(float(x)) for x in str(text).replace(",", " ").split()]


def gate():
    """None, or why this process may not change the touchpad (full-control rule: an automation session only reads). A test
    run's tools are held to its sandbox (mouse._tool), so its process may change its stand-in."""
    import netedit
    return netedit.session_gate("the touchpad is changed", sandbox=netedit.sandboxed())


def _apply(prop, values, kind="ints"):
    why = gate()
    if why:
        raise SetError(why)
    pads = touchpads()
    if not pads:
        raise SetError("no touchpad is connected")
    try:
        for d in pads:
            if prop not in d["props"]:
                raise SetError("%s has no %s (its driver is too old)" % (d["name"], prop))
            mouse._set_prop(d, prop, values)
            xprop = "/%s/Properties/%s" % (mouse.xf_name(d["name"]), prop.replace(" ", "_"))
            if kind == "ints" and len(values) == 1:
                mouse.xf_set("pointers", xprop, "int", values[0])
            else:
                mouse.xf_set("pointers", xprop, "ints", values)
    except mouse.MouseError as e:
        raise SetError(str(e))
    store.log_change("touchpad %s" % prop, "", values, "xinput set-prop + xfconf pointers")


def _flag(prop):
    def get():
        d = _first()
        if prop not in d["props"]:
            raise store.Missing("%s has no %s" % (d["name"], prop))
        return _ints(d["props"][prop])[0] == 1
    return get


def _set_flag(prop):
    return lambda on: _apply(prop, [1 if on else 0])


enabled, set_enabled = _flag(ENABLED), _set_flag(ENABLED)
tap, set_tap = _flag(TAP), _set_flag(TAP)
natural, set_natural = _flag(NATURAL), _set_flag(NATURAL)
dwt, set_dwt = _flag(DWT), _set_flag(DWT)


def two_finger_right():
    d = _first()
    if MAP not in d["props"]:
        raise store.Missing("%s has no %s" % (d["name"], MAP))
    return _ints(d["props"][MAP])[:2] == [1, 0]


def set_two_finger_right(on):
    _apply(MAP, [1, 0] if on else [0, 1])


def scroll_speed():
    d = _first()
    if DIST not in d["props"]:
        raise store.Missing("%s has no %s (xf86-input-libinput 1.2 or newer)" % (d["name"], DIST))
    dist = _ints(d["props"][DIST])[0]
    return max(1, min(SPEEDS, SPEEDS - round((dist - DIST_MIN) * (SPEEDS - 1) / (DIST_MAX - DIST_MIN))))


def set_scroll_speed(v):
    v = int(v)
    if not 1 <= v <= SPEEDS:
        raise SetError("Scroll speed is 1 to %d." % SPEEDS)
    _apply(DIST, [DIST_MIN + round((SPEEDS - v) * (DIST_MAX - DIST_MIN) / (SPEEDS - 1))])


def off_with_mouse():
    d = _first()
    if SEND not in d["props"]:
        raise store.Missing("%s has no %s" % (d["name"], SEND))
    return _ints(d["props"][SEND])[1:2] == [1]


def off_with_mouse_ready():
    """None when the touchpad can turn itself off while a mouse is plugged in, else why not."""
    try:
        d = _first()
    except store.Missing as e:
        return str(e)
    av = d["props"].get(SEND_AVAIL)
    if av is None or _ints(av)[1:2] != [1]:
        return "this touchpad's driver cannot do that"
    return None


def set_off_with_mouse(on):
    _apply(SEND, [0, 1] if on else [0, 0])
