#!/usr/bin/env python3
"""iconwin.py CLASS SIZE...  a window with no launcher whose own icons (_NET_WM_ICON) come in the
given sizes: the 32 px one a red / clear checkerboard of single pixels (a blown-up copy would blur
it), every bigger one solid blue. For the taskbar's window-icon tests."""
import os
import sys

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, GLib, Gtk   # noqa: E402

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
cls, sizes = sys.argv[1], [int(s) for s in sys.argv[2:]]
GLib.set_prgname(cls)


def picture(n):
    data = bytearray()
    for y in range(n):
        for x in range(n):
            if n == 32:
                data += bytes((230, 30, 30, 255)) if (x + y) % 2 == 0 else bytes((0, 0, 0, 0))
            else:
                data += bytes((30, 60, 230, 255))
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(data)), GdkPixbuf.Colorspace.RGB, True, 8, n, n, n * 4)


w = Gtk.Window(title=cls + " icons")
w.set_wmclass(cls.lower(), cls)
w.set_icon_list([picture(n) for n in sizes])
w.set_default_size(400, 300)
w.connect("destroy", Gtk.main_quit)
w.show_all()
Gtk.main()
