#!/usr/bin/env python3
"""corners.py CLIENT R [--top] [--pixels BG]: the bottom (--top: top) corners of a client's xfwm4 frame (hidden test displays :100 and up).
Prints one JSON line:
  shape   "round"  = the frame's bounding XShape cuts exactly the quarter-circle outside pixels of radius R
                     (the theme's hard-pixel rule: pixel centre farther than R from the arc centre), both
                     bottom corners, nothing more there;
          "square" = nothing cut in either bottom R x R corner square;  else "mismatch" (+ "bad" list).
  pixels  (only with --pixels BG): every cut pixel shows BG (the root colour), the first kept pixel of each
          cut row is not the client colour (the border ring), the client colour shows inside the arc.
  frame   x y w h of the frame.
"""
import ctypes
import ctypes.util
import json
import os
import re
import sys

m = re.fullmatch(r":(\d+)(\.\d+)?", os.environ.get("DISPLAY", ""))
if not m or int(m.group(1)) < 100:
    sys.exit("corners.py: hidden test displays :100 and up only")
x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
xext = ctypes.CDLL(ctypes.util.find_library("Xext"))


class XRectangle(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short), ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]


class XWindowAttributes(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("pad", ctypes.c_char * 256)]


class XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XDefaultRootWindow.restype = ctypes.c_ulong
x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                           ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)]
x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
x11.XFree.argtypes = [ctypes.c_void_p]
x11.XGetImage.restype = ctypes.POINTER(XImage)
x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                          ctypes.c_ulong, ctypes.c_int]
xext.XShapeGetRectangles.restype = ctypes.POINTER(XRectangle)
xext.XShapeGetRectangles.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                     ctypes.POINTER(ctypes.c_int)]
d = x11.XOpenDisplay(None)
root = x11.XDefaultRootWindow(d)


def frame_of(w):
    while True:
        r, p, kids, n = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p(), ctypes.c_uint()
        if not x11.XQueryTree(d, w, ctypes.byref(r), ctypes.byref(p), ctypes.byref(kids), ctypes.byref(n)):
            return None
        if kids.value:
            x11.XFree(kids)
        if p.value == root:
            return w
        w = p.value


def cut_cols(r):
    """per row up from the bottom edge: how many pixels from the side are outside the arc"""
    out = []
    for y in range(r):
        dy = r - (y + 0.5)
        c = 0
        for x in range(r):
            dx = r - (x + 0.5)
            if dx * dx + dy * dy > r * r:
                c = x + 1
        out.append(c)
    return out


def main():
    client, r = int(sys.argv[1], 0), int(sys.argv[2])
    bg = sys.argv[sys.argv.index("--pixels") + 1].lower() if "--pixels" in sys.argv else None
    f = frame_of(client)
    wa = XWindowAttributes()
    x11.XGetWindowAttributes(d, f, ctypes.byref(wa))
    W, H = wa.width, wa.height
    n, order = ctypes.c_int(), ctypes.c_int()
    rp = xext.XShapeGetRectangles(d, f, 0, ctypes.byref(n), ctypes.byref(order))
    rects = [(rp[i].x, rp[i].y, rp[i].width, rp[i].height) for i in range(n.value)]
    if rp:
        x11.XFree(rp)

    def kept(px, py):
        return any(x <= px < x + w and y <= py < y + h for x, y, w, h in rects)

    rr = r if r > 0 else 16
    cuts = cut_cols(rr)
    top = "--top" in sys.argv          # the two TOP corners instead (row 0 = the frame's top row)
    row = (lambda y: y) if top else (lambda y: H - 1 - y)
    cut_bl = {(x, row(y)) for y in range(rr) for x in range(rr) if not kept(x, row(y))}
    cut_br = {(W - 1 - x, row(y)) for y in range(rr) for x in range(rr) if not kept(W - 1 - x, row(y))}
    want_bl = {(x, row(y)) for y in range(rr) for x in range(cuts[y])}
    want_br = {(W - 1 - x, row(y)) for y in range(rr) for x in range(cuts[y])}
    if not cut_bl and not cut_br:
        shape = "square"
    elif r > 0 and cut_bl == want_bl and cut_br == want_br:
        shape = "round"
    else:
        shape = "mismatch"
    res = {"shape": shape, "frame": [wa.x, wa.y, W, H], "cut": [len(cut_bl), len(cut_br)],
           "want": [len(want_bl), len(want_br)]}
    if shape == "mismatch":
        res["bad"] = sorted((cut_bl ^ want_bl) | (cut_br ^ want_br))[:12]
    if bg and r > 0 and not top:
        img = x11.XGetImage(d, root, wa.x, wa.y, W, H, 0xFFFFFFFF, 2)
        st = img.contents.bytes_per_line
        data = ctypes.string_at(img.contents.data, st * H)

        def pix(px, py):
            i = py * st + px * 4
            return "#%02x%02x%02x" % (data[i + 2], data[i + 1], data[i])
        client_c = pix(W // 2, H - 1 - rr * 2)
        errs = []
        for y in range(rr):
            for side in (0, 1):
                py = H - 1 - y
                for x in range(cuts[y]):
                    px = x if side == 0 else W - 1 - x
                    if shape == "round" and pix(px, py) != bg:
                        errs.append(("cut-not-bg", px, py, pix(px, py)))
                if shape == "round" and cuts[y] < rr:
                    px = cuts[y] if side == 0 else W - 1 - cuts[y]
                    if pix(px, py) in (bg, client_c):
                        errs.append(("ring-missing", px, py, pix(px, py)))
        inner = pix(rr, H - 1 - rr) if H > 2 * rr else client_c
        res["pixels"] = {"client": client_c, "inside_arc": inner, "errors": len(errs), "first": errs[:5]}
    if "--px" in sys.argv:              # --px X Y: one screen pixel, frame coordinates (negative = from the right / bottom)
        i = sys.argv.index("--px")
        px_, py_ = int(sys.argv[i + 1]), int(sys.argv[i + 2])
        px_, py_ = (W + px_ if px_ < 0 else px_), (H + py_ if py_ < 0 else py_)
        img = x11.XGetImage(d, root, wa.x + px_, wa.y + py_, 1, 1, 0xFFFFFFFF, 2)
        b = ctypes.string_at(img.contents.data, 4)
        res["px"] = "#%02x%02x%02x" % (b[2], b[1], b[0])
    print(json.dumps(res))


main()
