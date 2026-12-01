#!/usr/bin/env python3
"""Stand-in logind for tests (lockwatch.py), on a PRIVATE bus only:  fakelogind.py ADDRESS
Owns org.freedesktop.login1 there; Manager.GetSession(id) -> /org/freedesktop/login1/session/<id>,
Manager.GetSessionByPID(pid) -> .../session/bypid. Reads commands on stdin and answers "ok" per line:
  sleep true|false     Manager.PrepareForSleep(b) on /org/freedesktop/login1
  lock PATH            Session.Lock on PATH
Never the system bus: refuses an address under /run/dbus."""
import sys
import threading

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

ADDR = sys.argv[1]
if not ADDR.startswith("unix:path=") or "/run/dbus/" in ADDR:
    sys.exit("private test bus only")
XML = """<node><interface name="org.freedesktop.login1.Manager">
  <method name="GetSession"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  <method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
  <method name="CanRebootToFirmwareSetup"><arg type="s" direction="out"/></method>
  <signal name="PrepareForSleep"><arg type="b"/></signal></interface></node>"""
conn = Gio.DBusConnection.new_for_address_sync(
    ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

CAN_FW = ["no"]


def call(_c, _s, _p, _i, method, params, inv):
    if method == "GetSession":
        inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/" + params.unpack()[0],)))
    elif method == "CanRebootToFirmwareSetup":
        inv.return_value(GLib.Variant("(s)", (CAN_FW[0],)))
    else:
        inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/bypid",)))


conn.register_object("/org/freedesktop/login1", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
               GLib.Variant("(su)", ("org.freedesktop.login1", 4)), None, 0, 3000, None)
loop = GLib.MainLoop()


def emit(line):
    w = line.split()
    if w[:1] == ["sleep"]:
        conn.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                         GLib.Variant("(b)", (w[1] == "true",)))
    elif w[:1] == ["lock"]:
        conn.emit_signal(None, w[1], "org.freedesktop.login1.Session", "Lock", None)
    elif w[:1] == ["fw"]:
        CAN_FW[0] = w[1] if len(w) > 1 else "yes"
    conn.flush_sync(None)
    print("ok", flush=True)
    return False


def read():
    for line in sys.stdin:
        GLib.idle_add(emit, line)
    GLib.idle_add(loop.quit)


threading.Thread(target=read, daemon=True).start()
print("ready", flush=True)
loop.run()
