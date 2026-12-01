#!/usr/bin/env python3
# fakebusy.py [title] [files] [names]  — things other programs do while the user touches nothing:
#   title: a window that changes its title 5 times a second (a program that shows progress)
#   files: a temp file made and removed in $XDG_RUNTIME_DIR 5 times a second
#   names: a D-Bus name taken and given back twice a second
# Not run by the test sweep on its own: a helper started by `tests/wakes.py busy` (a measurement).
import os, sys, gi
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gio
what = set(sys.argv[1:]) or {"title", "files", "names"}
n = [0]
if "title" in what:
    w = Gtk.Window(title="busy 0"); w.set_wmclass("busyapp", "busyapp"); w.set_default_size(400, 200)
    w.connect("destroy", Gtk.main_quit); w.show_all()
    def retitle():
        n[0] += 1; w.set_title("busy %d" % n[0]); return True
    GLib.timeout_add(200, retitle)
if "files" in what:
    run = os.environ["XDG_RUNTIME_DIR"]
    assert not run.startswith("/run/user/"), "private runtime folder only"
    def touch():
        p = os.path.join(run, "busy-temp-%d" % os.getpid())
        open(p, "w").close(); os.unlink(p); return True
    GLib.timeout_add(200, touch)
if "names" in what:
    own = [0]
    def flip():
        if own[0]:
            Gio.bus_unown_name(own[0]); own[0] = 0
        else:
            own[0] = Gio.bus_own_name(Gio.BusType.SESSION, "net.local.FakeBusy", 0, None, None, None)
        return True
    GLib.timeout_add(250, flip)
Gtk.main()
