#!/usr/bin/env python3
"""A stand-in logind on a PRIVATE bus (refuses the system bus).
    fake_logind.py ADDRESS SYSFS LOG
Serves org.freedesktop.login1: Manager.GetSession(id) -> /org/freedesktop/login1/session/_31,
Session.SetBrightness("backlight", name, raw) on that path and on .../session/auto: writes raw
into SYSFS/class/backlight/<name>/brightness and appends
"SetBrightness <path> <subsystem> <name> <raw>" to LOG. A file SYSFS/refuse makes every
SetBrightness fail with org.freedesktop.DBus.Error.AccessDenied (polkit said no)."""

import os
import sys

import warnings

import gi
warnings.simplefilter("ignore", DeprecationWarning)
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

ADDR, SYSFS, LOG = sys.argv[1:4]
assert "/run/user/" not in ADDR and "system_bus" not in ADDR, "private bus only"
XML = """<node>
 <interface name="org.freedesktop.login1.Manager">
  <method name="GetSession"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.login1.Session">
  <method name="SetBrightness"><arg type="s" direction="in"/><arg type="s" direction="in"/>
   <arg type="u" direction="in"/></method>
 </interface>
</node>"""
NODE = Gio.DBusNodeInfo.new_for_xml(XML)


def call(conn, sender, path, iface, method, params, inv):
    if method == "GetSession":
        inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/_31",)))
        return
    sub, name, raw = params.unpack()
    with open(LOG, "a") as f:
        f.write("SetBrightness %s %s %s %d\n" % (path, sub, name, raw))
    if os.path.exists(os.path.join(SYSFS, "refuse")):
        inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Permission denied")
        return
    d = os.path.join(SYSFS, "class", "backlight", name)
    if sub != "backlight" or "/" in name or not os.path.isdir(d):
        inv.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "No such device")
        return
    for f in ("brightness",):          # actual_brightness follows (a link)
        with open(os.path.join(d, f), "w") as fh:
            fh.write("%d\n" % raw)
    inv.return_value(None)


conn = Gio.DBusConnection.new_for_address_sync(
    ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
conn.register_object("/org/freedesktop/login1", NODE.interfaces[0], call, None, None)
for p in ("auto", "_31"):
    conn.register_object("/org/freedesktop/login1/session/" + p, NODE.interfaces[1], call, None, None)
Gio.bus_own_name_on_connection(conn, "org.freedesktop.login1", 0, None, None)
print("ready", flush=True)
GLib.MainLoop().run()
