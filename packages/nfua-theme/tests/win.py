#!/usr/bin/env python3
"""Test window: win.py TITLE X Y W H [icon-name] — plain white GTK window (server-side frame)."""
import sys, gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib
import signal
t, x, y, w, h = sys.argv[1], *map(int, sys.argv[2:6])
win = Gtk.Window(title=t)
win.set_icon_name(sys.argv[6] if len(sys.argv) > 6 else 'folder')
import os
if os.environ.get('NODECOR'): win.set_decorated(False)
win.set_default_size(w, h); win.move(x, y)
win.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(1, 1, 1, 1))
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (win.maximize(), True)[1])
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (win.unmaximize(), True)[1])
win.connect('destroy', Gtk.main_quit); win.show_all(); Gtk.main()
