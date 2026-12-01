#!/usr/bin/env python3
"""cornershot.py OUT.png CLIENT [LABEL]: the four corners of a client's frame at full resolution, each
40 x 40 px enlarged 6x (nearest neighbour), side by side, LABEL above. Hidden test displays only."""
import ctypes
import ctypes.util
import os
import re
import sys

import cairo

m = re.fullmatch(r":(\d+)(\.\d+)?", os.environ.get("DISPLAY", ""))
if not m or int(m.group(1)) < 100:
    sys.exit("cornershot.py: hidden test displays :100 and up only")
x11 = ctypes.CDLL(ctypes.util.find_library("X11"))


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
x11.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)] + \
    [ctypes.POINTER(ctypes.c_int)] * 2 + [ctypes.POINTER(ctypes.c_uint)] * 4
x11.XFree.argtypes = [ctypes.c_void_p]
x11.XGetImage.restype = ctypes.POINTER(XImage)
x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                          ctypes.c_ulong, ctypes.c_int]
d = x11.XOpenDisplay(None)
root = x11.XDefaultRootWindow(d)
out, w = sys.argv[1], int(sys.argv[2], 0)
label = sys.argv[3] if len(sys.argv) > 3 else ""
while True:
    r, p, kids, n = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p(), ctypes.c_uint()
    x11.XQueryTree(d, w, ctypes.byref(r), ctypes.byref(p), ctypes.byref(kids), ctypes.byref(n))
    if kids.value:
        x11.XFree(kids)
    if p.value == root:
        break
    w = p.value
rr = ctypes.c_ulong(); gx, gy = ctypes.c_int(), ctypes.c_int(); gw, gh, bw, dp = (ctypes.c_uint() for _ in range(4))
x11.XGetGeometry(d, w, ctypes.byref(rr), ctypes.byref(gx), ctypes.byref(gy), ctypes.byref(gw), ctypes.byref(gh),
                 ctypes.byref(bw), ctypes.byref(dp))
X, Y, W, H = gx.value, gy.value, gw.value, gh.value
C, Z, PAD = 40, 6, 8
spots = [(X - 8, Y - 8), (X + W - C + 8, Y - 8), (X - 8, Y + H - C + 8), (X + W - C + 8, Y + H - C + 8)]
sheet = cairo.ImageSurface(cairo.FORMAT_RGB24, 4 * (C * Z + PAD) + PAD, C * Z + 2 * PAD + 22)
cr = cairo.Context(sheet)
cr.set_source_rgb(1, 1, 1); cr.paint()
cr.set_source_rgb(0, 0, 0); cr.select_font_face("Arial"); cr.set_font_size(16); cr.move_to(PAD, 18); cr.show_text(label)
for i, (sx, sy) in enumerate(spots):
    img = x11.XGetImage(d, root, sx, sy, C, C, 0xFFFFFFFF, 2)
    st = img.contents.bytes_per_line
    data = bytearray(ctypes.string_at(img.contents.data, st * C))
    src = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, C, C, st)
    cr.save()
    cr.translate(PAD + i * (C * Z + PAD), 22 + PAD)
    cr.scale(Z, Z)
    cr.set_source_surface(src, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.paint()
    cr.restore()
sheet.write_to_png(out)
