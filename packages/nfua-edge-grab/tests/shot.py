#!/usr/bin/env python3
"""shot.py OUT.png: the whole hidden test screen at half size (XGetImage + cairo). Never :0."""
import ctypes
import ctypes.util
import os
import sys

import cairo

if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("shot.py: only on a hidden test display")
x = ctypes.CDLL(ctypes.util.find_library("X11"))


class XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int),
                ("depth", ctypes.c_int), ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int)]


x.XOpenDisplay.restype = ctypes.c_void_p
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XDefaultScreen.argtypes = [ctypes.c_void_p]
x.XDisplayWidth.argtypes = x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XGetImage.restype = ctypes.POINTER(XImage)
x.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                        ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
d = x.XOpenDisplay(None)
scr = x.XDefaultScreen(d)
w, h = x.XDisplayWidth(d, scr), x.XDisplayHeight(d, scr)
img = x.XGetImage(d, x.XDefaultRootWindow(d), 0, 0, w, h, 0xFFFFFFFF, 2)
stride = img.contents.bytes_per_line
data = bytearray(ctypes.string_at(img.contents.data, stride * h))
src = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, w, h, stride)
out = cairo.ImageSurface(cairo.FORMAT_RGB24, w // 2, h // 2)
cr = cairo.Context(out)
cr.scale(0.5, 0.5)
cr.set_source_surface(src, 0, 0)
cr.paint()
out.write_to_png(sys.argv[1])
