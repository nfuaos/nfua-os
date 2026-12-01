#!/usr/bin/env python3
"""A stand-in taskbar for the tests: a dock window with a strut on one screen edge.
  edgedock.py EDGE [THICKNESS]   EDGE = bottom | top | left | right; thickness default 92 for
  bottom / top and 124 for left / right (the real taskbar at 200 %). Prints "ready" once the
  strut is set; quits when its stdin pipe closes, or (stdin not a pipe) on SIGTERM. Hidden test
  displays only."""
import os
import stat
import subprocess
import sys

if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("edgedock.py: only on a hidden test display")

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

EDGE = sys.argv[1] if len(sys.argv) > 1 else "bottom"
T = int(sys.argv[2]) if len(sys.argv) > 2 else (92 if EDGE in ("bottom", "top") else 124)
m0 = Gdk.Display.get_default().get_monitor(0)
SC = m0.get_scale_factor()                 # GTK's window scale (2 in the test sessions): sizes are logical
SW, SH = m0.get_geometry().width * SC, m0.get_geometry().height * SC      # device px from here on
RECT = {"bottom": (0, SH - T, SW, T), "top": (0, 0, SW, T),
        "left": (0, 0, T, SH), "right": (SW - T, 0, T, SH)}[EDGE]
# _NET_WM_STRUT_PARTIAL: left, right, top, bottom, left_start_y, left_end_y, right_start_y,
# right_end_y, top_start_x, top_end_x, bottom_start_x, bottom_end_x
STRUT = {"left": (T, 0, 0, 0, 0, SH - 1, 0, 0, 0, 0, 0, 0),
         "right": (0, T, 0, 0, 0, 0, 0, SH - 1, 0, 0, 0, 0),
         "top": (0, 0, T, 0, 0, 0, 0, 0, 0, SW - 1, 0, 0),
         "bottom": (0, 0, 0, T, 0, 0, 0, 0, 0, 0, 0, SW - 1)}[EDGE]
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
if stat.S_ISFIFO(os.fstat(0).st_mode):
    GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, lambda *a: Gtk.main_quit())
Gtk.main()
