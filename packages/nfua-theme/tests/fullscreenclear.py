#!/usr/bin/env python3
"""fullscreenclear.py: verify zero-compositor fullscreen/borderless transitions leave no
shifted desktop/taskbar pixels ("double taskbar / frame shift" glitch) on hidden display :100+.

Modes:
  --backdrop         Paint a bright colored/striped desktop + fake taskbar on the root window.
  --check-black WID  Verify the entire screen (3840x2160) is pure #000000 and WID kept NorthWestGravity.
  --strip-mwm WID    Strip _MOTIF_WM_HINTS decorations on WID (full-monitor borderless transition).
"""
import ctypes
import ctypes.util
import json
import os
import re
import sys
from PIL import Image

m = re.fullmatch(r":(\d+)(\.\d+)?", os.environ.get("DISPLAY", ""))
if not m or int(m.group(1)) < 100:
    sys.exit("fullscreenclear.py: hidden test displays :100 and up only")

x11 = ctypes.CDLL(ctypes.util.find_library("X11"))

NorthWestGravity = 1


class XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("border_width", ctypes.c_int), ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
        ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
    ]


class XGCValues(ctypes.Structure):
    _fields_ = [
        ("function", ctypes.c_int), ("plane_mask", ctypes.c_ulong),
        ("foreground", ctypes.c_ulong), ("background", ctypes.c_ulong),
        ("pad", ctypes.c_char * 128),
    ]


x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
x11.XDefaultRootWindow.restype = ctypes.c_ulong
x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x11.XDefaultDepth.argtypes = [ctypes.c_void_p, ctypes.c_int]
x11.XCreatePixmap.restype = ctypes.c_ulong
x11.XCreatePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x11.XCreateGC.restype = ctypes.c_void_p
x11.XCreateGC.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(XGCValues)]
x11.XFreeGC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
x11.XSetForeground.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
x11.XFillRectangle.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
x11.XSetWindowBackgroundPixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
x11.XClearWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
x11.XGetImage.restype = ctypes.POINTER(XImage)
x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                          ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
x11.XDestroyImage.argtypes = [ctypes.POINTER(XImage)]
x11.XInternAtom.restype = ctypes.c_ulong
x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x11.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]

d = x11.XOpenDisplay(None)
scr = x11.XDefaultScreen(d)
root = x11.XDefaultRootWindow(d)


def set_backdrop():
    rwa = XWindowAttributes()
    x11.XGetWindowAttributes(d, root, ctypes.byref(rwa))
    w, h = rwa.width, rwa.height
    depth = x11.XDefaultDepth(d, scr)
    pm = x11.XCreatePixmap(d, root, w, h, depth)
    gcv = XGCValues()
    gc = x11.XCreateGC(d, pm, 0, ctypes.byref(gcv))
    colors = [0x1E90FF, 0xFFAA00, 0x00CC66, 0xCC3333]
    stripe_h = 40
    for y in range(0, h - 80, stripe_h):
        x11.XSetForeground(d, gc, colors[(y // stripe_h) % len(colors)])
        x11.XFillRectangle(d, pm, gc, 0, y, w, min(stripe_h, h - 80 - y))
    # Bright magenta simulated taskbar band at the bottom 80 px
    x11.XSetForeground(d, gc, 0xFF00FF)
    x11.XFillRectangle(d, pm, gc, 0, h - 80, w, 80)
    x11.XSetWindowBackgroundPixmap(d, root, pm)
    x11.XClearWindow(d, root)
    x11.XFreeGC(d, gc)
    x11.XFreePixmap(d, pm)
    x11.XSync(d, False)


def check_black(wid):
    rwa = XWindowAttributes()
    x11.XGetWindowAttributes(d, root, ctypes.byref(rwa))
    w, h = rwa.width, rwa.height

    cwa = XWindowAttributes()
    x11.XGetWindowAttributes(d, wid, ctypes.byref(cwa))

    xi = x11.XGetImage(d, root, 0, 0, w, h, 0xFFFFFFFF, 2)
    raw = ctypes.string_at(xi.contents.data, xi.contents.bytes_per_line * h)
    bpl = xi.contents.bytes_per_line
    x11.XDestroyImage(xi)

    im = Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", bpl, 1)
    ext = im.getextrema()
    nonblack = any(hi != 0 for _lo, hi in ext)
    sample = None
    bbox = im.getbbox()
    if bbox:
        px = im.getpixel((bbox[0], bbox[1]))
        sample = {"x": bbox[0], "y": bbox[1], "rgb": list(px), "bbox": list(bbox)}
    out = {
        "all_black": not nonblack,
        "bit_gravity": cwa.bit_gravity,
        "expected_bit_gravity": NorthWestGravity,
        "nonblack": sample,
        "extrema": [list(p) for p in ext],
        "client_size": [cwa.width, cwa.height],
    }
    print(json.dumps(out))
    return 0 if (not nonblack and cwa.bit_gravity == NorthWestGravity) else 1


def strip_mwm(wid):
    atom = x11.XInternAtom(d, b"_MOTIF_WM_HINTS", 0)
    # MotifWmHints: flags=2 (MWM_HINTS_DECORATIONS), functions=0, decorations=0, input_mode=0, status=0
    hints = (ctypes.c_ulong * 5)(2, 0, 0, 0, 0)
    x11.XChangeProperty(d, wid, atom, atom, 32, 0, ctypes.byref(hints), 5)
    x11.XSync(d, False)


def main():
    cmd = sys.argv[1]
    if cmd == "--backdrop":
        set_backdrop()
        return 0
    if cmd == "--check-black":
        return check_black(int(sys.argv[2], 0))
    if cmd == "--strip-mwm":
        strip_mwm(int(sys.argv[2], 0))
        return 0
    sys.exit("unknown command: " + cmd)


if __name__ == "__main__":
    sys.exit(main())
