#!/usr/bin/env python3
"""shot.py out.png — screenshot of the whole test display ($DISPLAY; refuses :0)."""
import os, sys, gi
if os.environ.get('DISPLAY', ':0').split('.')[0] == ':0':
    sys.exit('refusing to screenshot :0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk
r = Gdk.get_default_root_window()
Gdk.pixbuf_get_from_window(r, 0, 0, r.get_width(), r.get_height()).savev(sys.argv[1], 'png', [], [])
