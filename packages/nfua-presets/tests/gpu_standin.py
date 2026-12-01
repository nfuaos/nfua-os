"""A stand-in for the Settings app's GPU helper io.github.nfuaos.Gpu1 on a private bus of the
test's own (never the system bus): GetInfo / SetPowerLimit, calls written to TOP/gpu-calls.log.

    python3 gpu_standin.py ADDRESS TOP [refuse]"""
import json
import os
import sys

from gi.repository import Gio, GLib

ADDR, TOP = sys.argv[1], sys.argv[2]
REFUSE = len(sys.argv) > 3
XML = """<node><interface name="io.github.nfuaos.Gpu1">
<method name="GetInfo"><arg type="s" direction="out"/></method>
<method name="SetPowerLimit"><arg type="u" direction="in"/><arg type="s" direction="out"/></method>
</interface></node>"""
state = {"current": 240.0}


def log(*a):
    with open(os.path.join(TOP, "gpu-calls.log"), "a") as f:
        f.write(json.dumps(a) + "\n")


def call(conn, sender, path, iface, method, params, inv):
    if method == "GetInfo":
        inv.return_value(GLib.Variant("(s)", (json.dumps({"version": "test", "limits": {
            "current": state["current"], "default": 285.0, "min": 100.0, "max": 285.0}}),)))
        return
    w = params.unpack()[0]
    log(method, w)
    if REFUSE:
        inv.return_dbus_error("io.github.nfuaos.Gpu1.Error.Dismissed", "the password prompt was closed")
        return
    prev, state["current"] = state["current"], float(w)
    inv.return_value(GLib.Variant("(s)", (json.dumps({"applied": w, "previous": prev, "persisted": True}),)))


conn = Gio.DBusConnection.new_for_address_sync(
    ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
conn.set_exit_on_close(True)
conn.register_object("/io/github/nfuaos/Gpu1", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
               GLib.Variant("(su)", ("io.github.nfuaos.Gpu1", 4)), None, 0, 3000, None)
open(os.path.join(TOP, "gpu-ready"), "w").close()
GLib.MainLoop().run()
