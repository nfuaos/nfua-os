#!/usr/bin/env python3
# fakewins.py PREFIX COUNT [--urgent INDEX SECONDS]  — COUNT plain X windows in one process, each with
# its own WM_CLASS (PREFIX0, PREFIX1, …), opened one after the other (for the taskbar's crowd test)
import os, sys, gi
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
gi.require_version("Gtk", "3.0"); from gi.repository import Gtk, GLib
prefix, count = sys.argv[1], int(sys.argv[2])
wins = []
def more():
    i = len(wins)
    w = Gtk.Window(title="%s window %d" % (prefix, i)); w.set_wmclass("%s%d" % (prefix, i), "%s%d" % (prefix, i))
    w.set_default_size(500, 300); w.connect("destroy", Gtk.main_quit); w.show_all(); wins.append(w)
    return len(wins) < count
GLib.timeout_add(40, more)
if "--urgent" in sys.argv:
    at = sys.argv.index("--urgent")
    GLib.timeout_add_seconds(int(sys.argv[at + 2]), lambda: wins[int(sys.argv[at + 1])].set_urgency_hint(True) or False)
Gtk.main()
