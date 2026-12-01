#!/usr/bin/env python3
"""dragsrc.py FILE — a small window you can drag FILE out of (text/uri-list), for the drop tests.
Writes the screen position of its drag handle to $W/dragsrc-pos."""
import os
import sys

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk   # noqa: E402

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
path = sys.argv[1]
w = Gtk.Window(title="drag source", type=Gtk.WindowType.POPUP)
w.set_default_size(120, 120)
b = Gtk.EventBox()
b.add(Gtk.Label(label="drag me"))
b.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [], Gdk.DragAction.COPY | Gdk.DragAction.LINK)
b.drag_source_add_uri_targets()
b.connect("drag-data-get", lambda _w, _c, data, _i, _t: data.set_uris([Gio.File.new_for_path(path).get_uri()]))
w.add(b)
w.move(900, 150)
w.show_all()


def report():
    s = w.get_scale_factor()
    with open(os.path.join(os.environ["W"], "dragsrc-pos"), "w") as f:
        f.write("%d %d" % ((900 + 60) * s, (150 + 60) * s))
    return False


GLib.timeout_add(300, report)
Gtk.main()
