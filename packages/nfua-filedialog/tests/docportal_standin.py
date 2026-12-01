#!/usr/bin/env python3
"""Stand-in for org.freedesktop.portal.Documents on the PRIVATE test bus.

xdg-desktop-portal 1.21 refuses to start without a document portal ("Starting portals failed:
No document portal"); the real one mounts a FUSE folder. This stand-in answers GetMountPoint with
a plain folder and logs every other call, so a test can prove the FileChooser never needs it
for host (unsandboxed) apps. argv: MOUNT_DIR LOG"""
import json, os, sys, time
import dbus, dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
MOUNT, LOG = sys.argv[1], sys.argv[2]
os.makedirs(MOUNT, exist_ok=True)
IF = "org.freedesktop.portal.Documents"
def note(name, *args):
    with open(LOG, "a") as f:
        f.write(json.dumps({"call": name, "args": [str(a) for a in args], "t": time.monotonic()}) + "\n")
class Docs(dbus.service.Object):
    @dbus.service.method(IF, in_signature="", out_signature="ay")
    def GetMountPoint(self):
        note("GetMountPoint")
        return dbus.ByteArray(MOUNT.encode() + b"\0")
    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        note("Get", iface, prop)
        return dbus.UInt32(5)
    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        note("GetAll", iface)
        return {"version": dbus.UInt32(5)}
    # anything else: logged and refused
    def _message_cb(self, conn, msg):
        if msg.get_member() not in ("GetMountPoint", "Get", "GetAll", "Introspect"):
            note(msg.get_member(), *msg.get_args_list())
        return super()._message_cb(conn, msg)
DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
Docs(bus, "/org/freedesktop/portal/documents")
name = dbus.service.BusName(IF, bus, do_not_queue=True)
note("started")
GLib.MainLoop().run()
