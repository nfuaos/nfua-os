#!/usr/bin/env python3
"""Stand-in for fprintd (net.reactivated.Fprint) on a test's PRIVATE system bus: the Manager (GetDevices,
GetDefaultDevice) and one reader with Claim / Release / ListEnrolledFingers / EnrollStart / EnrollStop /
DeleteEnrolledFinger / DeleteEnrolledFingers2, the EnrollStatus signal and the name / num-enroll-stages / scan-type
properties, behaving like fprintd 1.94 (a claim belongs to the caller's connection; ListEnrolledFingers with nothing
enrolled answers NoEnrolledPrints). Started by the bus (activation: $DBUS_STARTER_ADDRESS) or with the address as its
argument. State in $W/fprint.json:
    {"readers": 0|1, "stages": 3, "interval": ms between stages, "fingers": [...], "deny": bool (polkit says no to
     enrolling / deleting), "result": the last enroll result (default enroll-completed), "old": bool (no
     DeleteEnrolledFinger, as before fprintd 1.92)}
Every call goes to $NFUA_SETTINGS_CALLS ("fprint Method args"); each start appends its pid to $W/fprint-started.
"""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

W = os.environ["W"]
STATE = os.path.join(W, "fprint.json")
NAME = "net.reactivated.Fprint"
DEV = "/net/reactivated/Fprint/Device/0"
ERR = "net.reactivated.Fprint.Error."
XML_M = """<node><interface name="net.reactivated.Fprint.Manager">
 <method name="GetDevices"><arg type="ao" direction="out"/></method>
 <method name="GetDefaultDevice"><arg type="o" direction="out"/></method>
</interface></node>"""
XML_D = """<node><interface name="net.reactivated.Fprint.Device">
 <method name="Claim"><arg type="s" direction="in"/></method>
 <method name="Release"/>
 <method name="ListEnrolledFingers"><arg type="s" direction="in"/><arg type="as" direction="out"/></method>
 <method name="EnrollStart"><arg type="s" direction="in"/></method>
 <method name="EnrollStop"/>
 <method name="DeleteEnrolledFinger"><arg type="s" direction="in"/></method>
 <method name="DeleteEnrolledFingers2"/>
 <signal name="EnrollStatus"><arg type="s"/><arg type="b"/></signal>
 <property name="name" type="s" access="read"/>
 <property name="num-enroll-stages" type="i" access="read"/>
 <property name="scan-type" type="s" access="read"/>
</interface></node>"""


def state():
    try:
        with open(STATE) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("readers", 1)
    s.setdefault("stages", 3)
    s.setdefault("interval", 80)
    s.setdefault("fingers", [])
    return s


def save(s):
    with open(STATE, "w") as f:
        json.dump(s, f)


def log(text):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("fprint %s\n" % text)


class Reader:
    def __init__(self, conn):
        self.conn = conn
        self.owner = None
        self.enrolling = None
        self.timer = None

    def method(self, conn, sender, path, iface, method, params, inv):
        args = params.unpack()
        log(("%s %s" % (method, " ".join(str(a) for a in args))).strip())
        s = state()
        if iface == "net.reactivated.Fprint.Manager":
            if method == "GetDevices":
                return inv.return_value(GLib.Variant("(ao)", ([DEV] if s["readers"] else [],)))
            if not s["readers"]:
                return inv.return_dbus_error(ERR + "NoSuchDevice", "No devices available")
            return inv.return_value(GLib.Variant("(o)", (DEV,)))
        if method == "ListEnrolledFingers":
            if not s["fingers"]:
                return inv.return_dbus_error(ERR + "NoEnrolledPrints", "Failed to discover prints")
            return inv.return_value(GLib.Variant("(as)", (s["fingers"],)))
        if method == "Claim":
            if self.owner and self.owner != sender:
                return inv.return_dbus_error(ERR + "AlreadyInUse", "Device was already claimed")
            self.owner = sender
            return inv.return_value(None)
        if self.owner != sender:
            return inv.return_dbus_error(ERR + "ClaimDevice", "Device was not claimed before use")
        if method == "Release":
            self.owner = None
            return inv.return_value(None)
        if method in ("EnrollStart", "DeleteEnrolledFinger", "DeleteEnrolledFingers2") and s.get("deny"):
            return inv.return_dbus_error(ERR + "PermissionDenied", "Not Authorized: net.reactivated.fprint.device.enroll")
        if method == "EnrollStart":
            self.enrolling, self.left = args[0], s["stages"]
            self.timer = GLib.timeout_add(s["interval"], self.tick)
            return inv.return_value(None)
        if method == "EnrollStop":
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None
            self.enrolling = None
            return inv.return_value(None)
        if method == "DeleteEnrolledFinger":
            if s.get("old"):
                return inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", "No such method")
            s["fingers"] = [f for f in s["fingers"] if f != args[0]]
            save(s)
            return inv.return_value(None)
        if method == "DeleteEnrolledFingers2":
            s["fingers"] = []
            save(s)
            return inv.return_value(None)
        return inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def tick(self):
        self.left -= 1
        s = state()
        if self.left > 0:
            self.emit("enroll-stage-passed", False)
            return True
        result = s.get("result", "enroll-completed")
        if result == "enroll-completed" and self.enrolling not in s["fingers"]:
            s["fingers"].append(self.enrolling)
            save(s)
        self.timer = None
        self.emit(result, True)
        return False

    def emit(self, result, done):
        log("EnrollStatus %s %s" % (result, done))
        self.conn.emit_signal(None, DEV, "net.reactivated.Fprint.Device", "EnrollStatus",
                              GLib.Variant("(sb)", (result, done)))

    def prop(self, conn, sender, path, iface, name):
        s = state()
        return {"name": GLib.Variant("s", "Stand-in reader"), "num-enroll-stages": GLib.Variant("i", s["stages"]),
                "scan-type": GLib.Variant("s", "press")}.get(name)


def main():
    addr = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DBUS_STARTER_ADDRESS", "")
    if not addr or W not in addr:
        print("refused: not the test's private bus", file=sys.stderr)
        return 2
    with open(os.path.join(W, "fprint-started"), "a") as f:
        f.write("%d\n" % os.getpid())
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    r = Reader(conn)
    conn.register_object("/net/reactivated/Fprint/Manager", Gio.DBusNodeInfo.new_for_xml(XML_M).interfaces[0],
                         r.method, None, None)
    conn.register_object(DEV, Gio.DBusNodeInfo.new_for_xml(XML_D).interfaces[0], r.method, r.prop, None)
    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(conn, NAME, Gio.BusNameOwnerFlags.NONE,
                                   lambda *_: print("READY", flush=True), lambda *_: loop.quit())
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
