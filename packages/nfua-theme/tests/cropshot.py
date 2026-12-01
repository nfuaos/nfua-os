#!/usr/bin/env python3
"""cropshot.py X Y W H ZOOM OUT.png: a piece of the hidden test screen, enlarged (nearest neighbour)."""
import ctypes, ctypes.util, os, sys, cairo
if int((os.environ.get("DISPLAY") or ":0")[1:].split(".")[0]) < 100:
    sys.exit("cropshot.py: hidden test displays :100 and up only")
x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
class XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int), ("format", ctypes.c_int), ("data", ctypes.c_void_p),
                ("byte_order", ctypes.c_int), ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]
x11.XOpenDisplay.restype = ctypes.c_void_p; x11.XDefaultRootWindow.restype = ctypes.c_ulong; x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x11.XGetImage.restype = ctypes.POINTER(XImage)
x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
x, y, w, h, z = map(int, sys.argv[1:6]); out = sys.argv[6]
d = x11.XOpenDisplay(None); img = x11.XGetImage(d, x11.XDefaultRootWindow(d), x, y, w, h, 0xFFFFFFFF, 2)
st = img.contents.bytes_per_line; data = bytearray(ctypes.string_at(img.contents.data, st * h))
src = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, w, h, st)
o = cairo.ImageSurface(cairo.FORMAT_RGB24, w * z, h * z); c = cairo.Context(o); c.scale(z, z); c.set_source_surface(src, 0, 0)
c.get_source().set_filter(cairo.FILTER_NEAREST); c.paint(); o.write_to_png(out)
