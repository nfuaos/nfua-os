#!/usr/bin/env python3
"""A stand-in file manager for the tests: owns org.freedesktop.FileManager1 on the test's private
session bus and notes every ShowItems call (one JSON line per call) in the file given.

    fakefilemanager.py LOG [answer|fail]
      answer   ShowItems returns normally (a file manager that showed the file)
      fail     ShowItems returns a D-Bus error (a file manager that could not)
Prints "ready" once the name is owned. Never started on the real session bus (tests/all.sh runs every
suite under its own dbus-run-session)."""
import json
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

LOG = sys.argv[1]
MODE = sys.argv[2] if len(sys.argv) > 2 else "answer"
XML = """<node><interface name="org.freedesktop.FileManager1">
  <method name="ShowItems"><arg type="as" name="uris" direction="in"/><arg type="s" name="startup_id" direction="in"/></method>
  <method name="ShowFolders"><arg type="as" name="uris" direction="in"/><arg type="s" name="startup_id" direction="in"/></method>
</interface></node>"""


def call(conn, sender, path, iface, method, params, inv):
    with open(LOG, "a") as f:
        f.write(json.dumps({"method": method, "args": params.unpack()[0], "mode": MODE}) + "\n")
    if MODE == "fail":
        inv.return_dbus_error("org.freedesktop.DBus.Error.Failed", "the stand-in file manager refuses")
    else:
        inv.return_value(None)


def acquired(conn, name):
    print("ready", flush=True)


def lost(conn, name):
    loop.quit()


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
bus.register_object("/org/freedesktop/FileManager1", info, call, None, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.FileManager1", Gio.BusNameOwnerFlags.NONE, acquired, lost)
loop = GLib.MainLoop()
GLib.timeout_add_seconds(300, loop.quit)          # ends by itself at the latest after 5 minutes
loop.run()
