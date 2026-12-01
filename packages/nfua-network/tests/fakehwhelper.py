#!/usr/bin/env python3
"""A stand-in of the hardware setup's root helper io.github.nfuaos.HwSetup1 on a test's PRIVATE bus (never the
real system bus): GetInfo returns the JSON in <state>/info.json, SetRegdomain logs "SetRegdomain <code>" to
<state>/calls.log and answers like the real helper; <state>/answer = "deny" | "dismiss" | "invalid" | "automation"
makes it answer with that error instead. Prints "ready" once it owns the name.

    python3 fakehwhelper.py <bus address> <state folder>
"""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS, OBJ, IFACE = "io.github.nfuaos.HwSetup1", "/io/github/nfuaos/HwSetup1", "io.github.nfuaos.HwSetup1"
XML = """<node><interface name="io.github.nfuaos.HwSetup1">
 <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
 <method name="SetRegdomain"><arg type="s" name="country" direction="in"/><arg type="s" name="result" direction="out"/></method>
</interface></node>"""
ERRORS = {"deny": ("NotAuthorized", "not authorized"), "dismiss": ("Dismissed", "the request was dismissed"),
          "invalid": ("Invalid", "XX is not a country this computer's Wi-Fi rules know"),
          "automation": ("AutomationSession", "refused for an automation session")}

addr, state = sys.argv[1], sys.argv[2]
assert os.environ.get("W") and addr.startswith("unix:path=" + os.environ["W"]), "a test's private bus only"


def read(name, default=""):
    try:
        with open(os.path.join(state, name)) as f:
            return f.read().strip()
    except OSError:
        return default


def call(conn, sender, path, iface, method, params, inv):
    if method == "GetInfo":
        inv.return_value(GLib.Variant("(s)", (read("info.json", "{}"),)))
        return
    code = params.unpack()[0]
    with open(os.path.join(state, "calls.log"), "a") as f:
        f.write("SetRegdomain %s\n" % code)
    ans = read("answer")
    if ans in ERRORS:
        inv.return_dbus_error(IFACE + ".Error." + ERRORS[ans][0], ERRORS[ans][1])
        return
    info = json.loads(read("info.json", "{}"))
    res = {"applied": code, "previous": info.get("configured"), "file": "/etc/modprobe.d/nfua-regdom.conf",
           "applied_now": True, "detail": "applied now"}
    info["configured"] = code
    with open(os.path.join(state, "info.json"), "w") as f:
        json.dump(info, f)
    inv.return_value(GLib.Variant("(s)", (json.dumps(res),)))


conn = Gio.DBusConnection.new_for_address_sync(addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                                               Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
conn.register_object(OBJ, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
loop = GLib.MainLoop()
Gio.bus_own_name_on_connection(conn, BUS, Gio.BusNameOwnerFlags.NONE, lambda *a: print("ready", flush=True),
                               lambda *a: loop.quit())
loop.run()
