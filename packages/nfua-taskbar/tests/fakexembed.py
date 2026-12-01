#!/usr/bin/env python3
"""fakexembed.py NAME ICON_NAME|/PICTURE/FILE LOGFILE [PROGRAM_NAME]
An old-style tray application for tests: a GTK StatusIcon, which docks through the XEmbed
system tray protocol (no StatusNotifier). Clicks are appended to LOGFILE."""
import os
import sys
import warnings

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk   # noqa: E402

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
warnings.simplefilter("ignore")
name, icon_name, logfile = sys.argv[1:4]
if len(sys.argv) > 4:            # program name: GTK uses it as the tray window's title
    from gi.repository import GLib
    GLib.set_prgname(sys.argv[4])


def note(text):
    with open(logfile, "a") as f:
        f.write("%s %s\n" % (name, text))


icon = (Gtk.StatusIcon.new_from_file(icon_name) if os.path.isabs(icon_name)    # a picture file (icon size test)
        else Gtk.StatusIcon.new_from_icon_name(icon_name))
icon.set_name(name)
icon.set_title(name + " title")
import signal  # noqa: E402
from gi.repository import GLib as _GLib  # noqa: E402
# SIGUSR1: paint another picture (the tray has to notice by itself)
_GLib.unix_signal_add(_GLib.PRIORITY_DEFAULT, signal.SIGUSR1,
                      lambda: icon.set_from_icon_name("dialog-error") or note("repainted") or True)
icon.connect("activate", lambda *_: note("activate"))
icon.connect("popup-menu", lambda _i, button, _t: note("menu %d" % button))
icon.connect("scroll-event", lambda _i, ev: note("scroll") or False)
icon.connect("button-press-event", lambda _i, ev: note("press %d at %d,%d" % (ev.button, ev.x_root, ev.y_root)) or False)
icon.connect("notify::embedded", lambda *_: note("embedded %s" % icon.is_embedded()))
Gtk.main()
