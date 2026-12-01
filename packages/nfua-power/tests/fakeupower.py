#!/usr/bin/env python3
"""Stand-in UPower for the tests: owns org.freedesktop.UPower on the PRIVATE bus of the hidden
session (the tests point DBUS_SYSTEM_BUS_ADDRESS at it). The manager object (LidIsPresent,
LidIsClosed, OnBattery) and the DisplayDevice (IsPresent, Type, Percentage, State, TimeToEmpty).
The tests change them with the test-only method io.github.nfuaos.Test.Set(s which, a{sv} values)
(which = "manager" / "display"); every change sends PropertiesChanged as UPower does.

    fakeupower.py [--laptop] [--on-battery] [--percent N]     default: a desktop (no lid, no battery)"""

import argparse
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

UP = "org.freedesktop.UPower"
XML = """<node>
<interface name="org.freedesktop.UPower">
 <method name="GetDisplayDevice"><arg type="o" direction="out"/></method>
 <property name="DaemonVersion" type="s" access="read"/>
 <property name="LidIsPresent" type="b" access="read"/>
 <property name="LidIsClosed" type="b" access="read"/>
 <property name="OnBattery" type="b" access="read"/>
</interface>
<interface name="io.github.nfuaos.Test">
 <method name="Set"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/></method>
</interface></node>"""
DEV_XML = """<node><interface name="org.freedesktop.UPower.Device">
 <property name="IsPresent" type="b" access="read"/>
 <property name="Type" type="u" access="read"/>
 <property name="Percentage" type="d" access="read"/>
 <property name="State" type="u" access="read"/>
 <property name="TimeToEmpty" type="x" access="read"/>
 <property name="TimeToFull" type="x" access="read"/>
 <property name="WarningLevel" type="u" access="read"/>
</interface></node>"""
SIG = {"DaemonVersion": "s", "LidIsPresent": "b", "LidIsClosed": "b", "OnBattery": "b", "IsPresent": "b",
       "Type": "u", "Percentage": "d", "State": "u", "TimeToEmpty": "x", "TimeToFull": "x", "WarningLevel": "u"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--laptop", action="store_true")
    ap.add_argument("--on-battery", action="store_true")
    ap.add_argument("--percent", type=float, default=80.0)
    a = ap.parse_args()
    addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
    if not addr or "/run/dbus" in addr or os.environ.get("NFUA_COMMON_HIDDEN") != "1":
        sys.exit("fakeupower: only on a hidden session's private bus")
    logf = os.path.join(os.environ["W"], "upower.log")
    bus = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    state = {
        "manager": {"DaemonVersion": "1.91.1-stand-in", "LidIsPresent": a.laptop, "LidIsClosed": False,
                    "OnBattery": a.laptop and a.on_battery},
        "display": {"IsPresent": a.laptop, "Type": 2 if a.laptop else 0, "Percentage": a.percent if a.laptop else 0.0,
                    "State": (2 if a.on_battery else 1) if a.laptop else 0, "TimeToEmpty": 7800 if a.on_battery else 0,
                    "TimeToFull": 0, "WarningLevel": (2 if a.on_battery else 1) if a.laptop else 0},
    }
    paths = {"manager": ("/org/freedesktop/UPower", UP),
             "display": ("/org/freedesktop/UPower/devices/DisplayDevice", UP + ".Device")}

    def write(line):
        with open(logf, "a") as f:
            f.write(line + "\n")

    def changed(which, keys):
        path, iface = paths[which]
        bus.emit_signal(None, path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                        GLib.Variant("(sa{sv}as)", (iface, {k: GLib.Variant(SIG[k], state[which][k]) for k in keys}, [])))

    def call(_c, _sender, path, iface, method, params, inv):
        if method == "GetDisplayDevice":
            inv.return_value(GLib.Variant("(o)", (paths["display"][0],)))
            return
        if method == "Set":
            which, values = params.unpack()
            for k, v in values.items():
                state[which][k] = v
            write("set %s %s" % (which, sorted(values.items())))
            changed(which, list(values))
            inv.return_value(None)
            return
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def getter(which):
        return lambda _c, _s, _p, _i, name: GLib.Variant(SIG[name], state[which][name])

    node, dev = Gio.DBusNodeInfo.new_for_xml(XML), Gio.DBusNodeInfo.new_for_xml(DEV_XML)
    for iface in node.interfaces:
        bus.register_object(paths["manager"][0], iface, call, getter("manager"), None)
    bus.register_object(paths["display"][0], dev.interfaces[0], call, getter("display"), None)
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                      GLib.Variant("(su)", (UP, 4)), GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 2000, None)
    if r.unpack()[0] != 1:
        sys.exit("fakeupower: name taken")
    write("ready")
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
