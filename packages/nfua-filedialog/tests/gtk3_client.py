#!/usr/bin/env python3
"""Test client: a GTK3 app's FileChooserNative (GTK_USE_PORTAL=1 decides the route). argv: FOLDER"""
import json, os, sys, time
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
MARKS = os.environ.get("NFUA_FILEDIALOG_MARKS")
win = Gtk.Window(title="gtk3 client")
win.show()
d = Gtk.FileChooserNative.new("Open (GTK3)", win, Gtk.FileChooserAction.OPEN, None, None)
d.set_current_folder(sys.argv[1])
if MARKS:
    with open(MARKS, "a") as f:
        f.write(json.dumps({"ev": "ask", "who": "gtk3", "t": time.monotonic()}) + "\n")
r = d.run()
print("RESULT", int(r), d.get_uri(), flush=True)
