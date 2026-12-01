#!/usr/bin/python3
"""0.2.37: the text height of a GTK 3 label on the hidden screen, in device px (one number on stdout).
Run by test_hidden.sh with and without GDK_DPI_SCALE at --scale 1.5."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

label = Gtk.Label(label="MMMMMMMMMM")
w, h = label.get_layout().get_pixel_size()
print("%d %d" % (w, h))
