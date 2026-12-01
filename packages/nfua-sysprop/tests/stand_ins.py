"""Stand-ins for the services the window talks to besides its own helper (tests only):
hostnamed (pretty hostname), timedated (the hardware clock mode, DIR/timedate.json) and systemd's
managers (the two backup units) on the private test buses. Never the system or session bus.

    python3 tests/stand_ins.py --bus ADDRESS --user-bus ADDRESS --work DIR

polkit verdicts come from DIR/polkit.json (keys "set-machine-info", "set-local-rtc", "manage-units"); every call is
appended to DIR/stand-in-calls.jsonl; unit properties can be changed in DIR/units.json."""

import argparse
import json
import os
import sys
import threading
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

USEC = 1000000
NOW = int(time.time())
HOSTNAMED_XML = """<node><interface name="org.freedesktop.hostname1">
 <property name="Hostname" type="s" access="read"/><property name="StaticHostname" type="s" access="read"/>
 <property name="PrettyHostname" type="s" access="read"/><property name="Chassis" type="s" access="read"/>
 <method name="SetPrettyHostname"><arg type="s" direction="in"/><arg type="b" direction="in"/></method>
</interface></node>"""
TIMEDATED_XML = """<node><interface name="org.freedesktop.timedate1">
 <property name="Timezone" type="s" access="read"/><property name="LocalRTC" type="b" access="read"/>
 <property name="CanNTP" type="b" access="read"/><property name="NTP" type="b" access="read"/>
 <property name="NTPSynchronized" type="b" access="read"/>
 <method name="SetLocalRTC"><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/></method>
</interface></node>"""
MANAGER_XML = """<node><interface name="org.freedesktop.systemd1.Manager">
 <method name="GetUnit"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="LoadUnit"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="StartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="StopUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="EnableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="out"/><arg type="a(sss)" direction="out"/></method>
 <method name="DisableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="a(sss)" direction="out"/></method>
 <method name="Reload"/>
</interface></node>"""
UNIT_XML = """<node>
<interface name="org.freedesktop.systemd1.Unit">
 <property name="Id" type="s" access="read"/><property name="Description" type="s" access="read"/>
 <property name="LoadState" type="s" access="read"/><property name="ActiveState" type="s" access="read"/>
 <property name="SubState" type="s" access="read"/><property name="UnitFileState" type="s" access="read"/>
</interface>
<interface name="org.freedesktop.systemd1.Timer">
 <property name="NextElapseUSecRealtime" type="t" access="read"/><property name="LastTriggerUSec" type="t" access="read"/>
 <property name="Unit" type="s" access="read"/>
</interface>
<interface name="org.freedesktop.systemd1.Service">
 <property name="Result" type="s" access="read"/><property name="ExecMainStartTimestamp" type="t" access="read"/>
 <property name="ExecMainExitTimestamp" type="t" access="read"/><property name="ExecMainStatus" type="i" access="read"/>
</interface>
</node>"""
TYPES = {"NextElapseUSecRealtime": "t", "LastTriggerUSec": "t", "ExecMainStartTimestamp": "t",
         "ExecMainExitTimestamp": "t", "ExecMainStatus": "i"}


def default_units():
    return {
        "system": {
            "nightly-backup.timer": {"Description": "Nightly snapshot to the backup drive", "LoadState": "loaded",
                                            "ActiveState": "active", "SubState": "waiting", "UnitFileState": "enabled",
                                            "NextElapseUSecRealtime": (NOW + 13 * 3600) * USEC,
                                            "LastTriggerUSec": (NOW - 11 * 3600) * USEC,
                                            "Unit": "nightly-backup.service"},
            "nightly-backup.service": {"Description": "Nightly snapshot to the backup drive",
                                              "LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead",
                                              "UnitFileState": "static", "Result": "success",
                                              "ExecMainStartTimestamp": (NOW - 11 * 3600) * USEC,
                                              "ExecMainExitTimestamp": (NOW - 11 * 3600 + 7) * USEC, "ExecMainStatus": 0},
        },
        "user": {
            "cloud-backup.timer": {"Description": "Daily encrypted cloud backup", "LoadState": "loaded",
                                    "ActiveState": "active", "SubState": "waiting", "UnitFileState": "enabled",
                                    "NextElapseUSecRealtime": (NOW + 15 * 3600) * USEC,
                                    "LastTriggerUSec": (NOW - 9 * 3600) * USEC, "Unit": "cloud-backup.service"},
            "cloud-backup.service": {"Description": "Daily encrypted cloud backup", "LoadState": "loaded",
                                      "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "static",
                                      "Result": "success", "ExecMainStartTimestamp": (NOW - 9 * 3600) * USEC,
                                      "ExecMainExitTimestamp": (NOW - 9 * 3600 + 380) * USEC, "ExecMainStatus": 0},
        },
    }


class World:
    def __init__(self, work):
        self.work = work
        self.lock = threading.Lock()
        self.units_lock = threading.Lock()
        path = os.path.join(work, "units.json")
        if not os.path.exists(path):
            with open(path, "w") as f:
                json.dump(default_units(), f, indent=1)
        self.units_path = path

    def units(self):
        with open(self.units_path) as f:
            return json.load(f)

    def save(self, u):
        with open(self.units_path, "w") as f:
            json.dump(u, f, indent=1)

    def verdict(self, word):
        try:
            with open(os.path.join(self.work, "polkit.json")) as f:
                return json.load(f).get(word, "yes")
        except (OSError, ValueError):
            return "yes"

    def record(self, **kw):
        kw["t"] = time.time()
        with self.lock, open(os.path.join(self.work, "stand-in-calls.jsonl"), "a") as f:
            f.write(json.dumps(kw) + "\n")


def unit_path(name):
    return "/org/freedesktop/systemd1/unit/" + "".join(c if c.isalnum() else "_%02x" % ord(c) for c in name)


def serve_systemd(conn, world, which):
    unit_info = Gio.DBusNodeInfo.new_for_xml(UNIT_XML)
    names = {}

    def prop(unit, iface, prop_name):
        u = world.units()[which].get(unit, {})
        if prop_name == "Id":
            return GLib.Variant("s", unit)
        t = TYPES.get(prop_name, "s")
        v = u.get(prop_name, 0 if t in "ti" else "")
        return GLib.Variant(t, v)

    def register(unit):
        if unit in names:
            return names[unit]
        p = unit_path(unit)
        for iface in unit_info.interfaces:
            conn.register_object(p, iface, None,
                                 lambda c, s, path, i, n, u=unit: prop(u, i, n), None)
        names[unit] = p
        return p

    def finish_run(unit):
        time.sleep(0.6)
        with world.units_lock:
            u = world.units()
            u[which][unit].update({"ActiveState": "inactive", "SubState": "dead", "Result": "success",
                                   "ExecMainExitTimestamp": int(time.time() * USEC), "ExecMainStatus": 0})
            world.save(u)

    def call(c, sender, path, iface, method, params, inv):
        a = params.unpack()
        if method in ("GetUnit", "LoadUnit"):
            if a[0] not in world.units()[which]:
                inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not loaded." % a[0])
                return
            inv.return_value(GLib.Variant("(o)", (register(a[0]),)))
            return
        if method == "StartUnit":
            unit, mode = a
            flags = inv.get_message().get_flags()
            interactive = bool(flags & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
            verdict = world.verdict("manage-units") if which == "system" else "yes"
            world.record(service="systemd-" + which, method="StartUnit", unit=unit, mode=mode,
                         interactive=interactive, verdict=verdict)
            if verdict != "yes":
                inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired" if verdict == "no"
                                      else "org.freedesktop.DBus.Error.AccessDenied", "Access denied")
                return
            with world.units_lock:
                u = world.units()
                if unit not in u[which]:
                    inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not found." % unit)
                    return
                if unit.endswith(".timer") or unit.startswith(("nightly-", "cloud-")):
                    u[which][unit].update({"ActiveState": "activating", "SubState": "start",
                                           "ExecMainStartTimestamp": int(time.time() * USEC)})
                    world.save(u)
                    threading.Thread(target=finish_run, args=(unit,), daemon=True).start()
                else:
                    u[which][unit].update({"ActiveState": "active", "SubState": "running",
                                           "ExecMainStartTimestamp": int(time.time() * USEC)})
                    world.save(u)
            inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/systemd1/job/%d" % int(time.time() * 1000 % 100000),)))
            return
        if method == "StopUnit":
            unit, mode = a
            flags = inv.get_message().get_flags()
            interactive = bool(flags & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
            verdict = world.verdict("manage-units") if which == "system" else "yes"
            world.record(service="systemd-" + which, method="StopUnit", unit=unit, mode=mode,
                         interactive=interactive, verdict=verdict)
            if verdict != "yes":
                inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired" if verdict == "no"
                                      else "org.freedesktop.DBus.Error.AccessDenied", "Access denied")
                return
            with world.units_lock:
                u = world.units()
                if unit not in u[which]:
                    inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not found." % unit)
                    return
                u[which][unit].update({"ActiveState": "inactive", "SubState": "dead",
                                       "ExecMainExitTimestamp": int(time.time() * USEC)})
                world.save(u)
            inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/systemd1/job/%d" % int(time.time() * 1000 % 100000),)))
            return
        if method == "EnableUnitFiles":
            files, runtime, force = a
            world.record(service="systemd-" + which, method="EnableUnitFiles", files=list(files),
                         runtime=bool(runtime), force=bool(force))
            with world.units_lock:
                u = world.units()
                for unit in files:
                    if unit in u[which]:
                        u[which][unit]["UnitFileState"] = "enabled"
                world.save(u)
            inv.return_value(GLib.Variant("(ba(sss))", (True, [])))
            return
        if method == "DisableUnitFiles":
            files, runtime = a
            world.record(service="systemd-" + which, method="DisableUnitFiles", files=list(files),
                         runtime=bool(runtime))
            with world.units_lock:
                u = world.units()
                for unit in files:
                    if unit in u[which]:
                        u[which][unit]["UnitFileState"] = "disabled"
                world.save(u)
            inv.return_value(GLib.Variant("(a(sss))", ([],)))
            return
        if method == "Reload":
            world.record(service="systemd-" + which, method="Reload")
            inv.return_value(None)
            return
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
    conn.register_object("/org/freedesktop/systemd1", Gio.DBusNodeInfo.new_for_xml(MANAGER_XML).interfaces[0],
                         call, None, None)


def serve_hostnamed(conn, world):
    def pretty():
        try:
            with open(os.path.join(world.work, "pretty-hostname")) as f:
                return f.read()
        except OSError:
            return ""

    def get(c, s, path, iface, name):
        if name == "PrettyHostname":
            return GLib.Variant("s", pretty())
        if name == "Chassis":
            return GLib.Variant("s", "desktop")
        return GLib.Variant("s", "example-pc")

    def call(c, sender, path, iface, method, params, inv):
        a = params.unpack()
        if method == "SetPrettyHostname":
            verdict = world.verdict("set-machine-info")
            world.record(service="hostnamed", method=method, value=a[0], interactive=a[1], verdict=verdict)
            if verdict != "yes":
                inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Access denied")
                return
            with open(os.path.join(world.work, "pretty-hostname"), "w") as f:
                f.write(a[0])
            inv.return_value(None)
            return
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
    conn.register_object("/org/freedesktop/hostname1", Gio.DBusNodeInfo.new_for_xml(HOSTNAMED_XML).interfaces[0],
                         call, get, None)


def serve_timedated(conn, world):
    path = os.path.join(world.work, "timedate.json")

    def state():
        st = {"Timezone": "Europe/Example", "LocalRTC": True, "CanNTP": True, "NTP": True, "NTPSynchronized": True}
        try:
            with open(path) as f:
                st.update(json.load(f))
        except (OSError, ValueError):
            pass
        return st

    def get(c, s, p, iface, name):
        v = state()[name]
        return GLib.Variant("s" if name == "Timezone" else "b", v)

    def call(c, sender, p, iface, method, params, inv):
        a = params.unpack()
        if method == "SetLocalRTC":
            verdict = world.verdict("set-local-rtc")
            world.record(service="timedated", method=method, local_rtc=a[0], fix_system=a[1], interactive=a[2],
                         verdict=verdict)
            if verdict != "yes":
                inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Access denied")
                return
            st = state()
            st["LocalRTC"] = bool(a[0])
            with open(path, "w") as f:
                json.dump(st, f)
            inv.return_value(None)
            return
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)
    conn.register_object("/org/freedesktop/timedate1", Gio.DBusNodeInfo.new_for_xml(TIMEDATED_XML).interfaces[0],
                         call, get, None)


def connect(address):
    if address.startswith("unix:path=/run/") or "system_bus_socket" in address:
        raise SystemExit("refused: a real bus")
    return Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--user-bus", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    world = World(a.work)
    sysconn = connect(a.bus)
    userconn = connect(a.user_bus)
    serve_hostnamed(sysconn, world)
    serve_timedated(sysconn, world)
    serve_systemd(sysconn, world, "system")
    serve_systemd(userconn, world, "user")
    owned = []

    def got(*_):
        owned.append(1)
        if len(owned) == 4:
            print("READY %d" % os.getpid(), flush=True)
    for conn, name in ((sysconn, "org.freedesktop.hostname1"), (sysconn, "org.freedesktop.timedate1"),
                       (sysconn, "org.freedesktop.systemd1"),
                       (userconn, "org.freedesktop.systemd1")):
        Gio.bus_own_name_on_connection(conn, name, Gio.BusNameOwnerFlags.NONE, got, None)
    GLib.MainLoop().run()


if __name__ == "__main__":
    sys.exit(main())
