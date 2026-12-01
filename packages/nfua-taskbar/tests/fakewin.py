#!/usr/bin/env python3
# fakewin.py CLASS TITLE [--urgent N]  — plain X window with a given WM_CLASS (for taskbar tests)
import os, sys, gi
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
gi.require_version("Gtk", "3.0"); from gi.repository import Gtk, GLib
cls, title = sys.argv[1], sys.argv[2]
GLib.set_prgname(cls)
w = Gtk.Window(title=title); w.set_wmclass(cls, cls); w.set_default_size(600, 400)
if "--csd" in sys.argv:                 # no window-manager frame, moves itself like Chrome without system borders
    w.set_decorated(False)
    ev = Gtk.EventBox(); w.add(ev); ev.add(Gtk.Label(label=title))
    ev.connect("button-press-event", lambda _w, e: e.button == 1 and w.begin_move_drag(1, int(e.x_root), int(e.y_root), e.time))
if "--fullscreen" in sys.argv:          # solid red, covers everything
    from gi.repository import Gdk
    w.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(200 / 255, 30 / 255, 30 / 255, 1)); w.fullscreen()
w.connect("destroy", Gtk.main_quit); w.show_all()
if "--urgent" in sys.argv:
    GLib.timeout_add_seconds(int(sys.argv[sys.argv.index("--urgent") + 1]), lambda: w.set_urgency_hint(True) or False)
Gtk.main()
