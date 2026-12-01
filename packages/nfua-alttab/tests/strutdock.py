#!/usr/bin/env python3
"""A dock with a strut along one screen edge (the stand-in taskbar of the tests).
  strutdock.py [THICKNESS] [EDGE]   default 92, bottom (the real taskbar at 200 %);
  EDGE = bottom | top | left | right. Prints "ready"; quits when stdin closes."""
import subprocess
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

H = int(sys.argv[1]) if len(sys.argv) > 1 else 92
EDGE = sys.argv[2] if len(sys.argv) > 2 else "bottom"
m0 = Gdk.Display.get_default().get_monitor(0)
SC = m0.get_scale_factor()                 # GTK's window scale (2 in the test sessions): sizes are logical
W, SH = m0.get_geometry().width * SC, m0.get_geometry().height * SC       # device px from here on
RECT = {"bottom": (0, SH - H, W, H), "top": (0, 0, W, H), "left": (0, 0, H, SH), "right": (W - H, 0, H, SH)}[EDGE]
# _NET_WM_STRUT_PARTIAL: left right top bottom, left_start_y left_end_y, right_start_y right_end_y,
# top_start_x top_end_x, bottom_start_x bottom_end_x
STRUT = {"bottom": (0, 0, 0, H, 0, 0, 0, 0, 0, 0, 0, W - 1), "top": (0, 0, H, 0, 0, 0, 0, 0, 0, W - 1, 0, 0),
         "left": (H, 0, 0, 0, 0, SH - 1, 0, 0, 0, 0, 0, 0), "right": (0, H, 0, 0, 0, 0, 0, SH - 1, 0, 0, 0, 0)}[EDGE]
w = Gtk.Window()
w.set_type_hint(Gdk.WindowTypeHint.DOCK)
w.set_decorated(False)
w.set_default_size(RECT[2] // SC, RECT[3] // SC)
w.move(RECT[0] // SC, RECT[1] // SC)


def ready():
    gw = w.get_window()
    gw.move_resize(*(v // SC for v in RECT))
    subprocess.run(["xprop", "-id", str(gw.get_xid()), "-f", "_NET_WM_STRUT_PARTIAL", "32c",
                    "-set", "_NET_WM_STRUT_PARTIAL", ",".join(str(v) for v in STRUT)])
    print("ready", flush=True)
    return False


w.show_all()
GLib.timeout_add(200, ready)
GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, lambda *a: Gtk.main_quit())
Gtk.main()
