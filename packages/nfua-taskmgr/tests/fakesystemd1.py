#!/usr/bin/env python3
"""A stand-in for the system manager's D-Bus API (org.freedesktop.systemd1.Manager) for the Services
tab tests. It takes the name on the bus given in $FAKE_SYSTEMD_BUS (the test's private session bus,
never the real system bus), keeps its units in the same JSON file as tests/fakesystemctl.py
($FAKE_UNITS, scope "system", so the listing shows what it did) and logs every call, with whether the
caller allowed interactive authorization, to $FAKE_UNITS.dbus.log. Nothing real is ever touched.

Per unit (JSON): "refuse": true = AccessDenied whatever the flag (polkit said no / dialog dismissed);
"auth": "interactive" = refused with InteractiveAuthorizationRequired unless the call allows
interactive authorization; "result": "failed" = the job ends with that result (the unit fails)."""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node><interface name="org.freedesktop.systemd1.Manager">
<method name="StartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="StopUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="RestartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="Subscribe"/>
<signal name="JobRemoved"><arg type="u"/><arg type="o"/><arg type="s"/><arg type="s"/></signal>
</interface></node>"""
PATH = "/org/freedesktop/systemd1"
IFACE = "org.freedesktop.systemd1.Manager"

state_f = os.environ["FAKE_UNITS"]
address = os.environ["FAKE_SYSTEMD_BUS"]
ready = sys.argv[1] if len(sys.argv) > 1 else None
next_job = [100]


def log(entry):
    with open(state_f + ".dbus.log", "a") as f:
        f.write(json.dumps(entry) + "\n")


def call(conn, sender, path, iface, method, params, inv):
    flags = inv.get_message().get_flags()
    interactive = bool(flags & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
    args = list(params.unpack())
    log({"method": method, "args": args, "interactive": interactive})
    if method == "Subscribe":
        inv.return_value(None)
        return
    name = args[0]
    st = json.load(open(state_f))
    units = st["system"]
    u = units.get(name)
    if u is None:
        inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", f"Unit {name} not found.")
        return
    if u.get("refuse"):
        inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Access denied")
        return
    if u.get("auth") == "interactive" and not interactive:
        inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",
                              "Interactive authentication required.")
        return
    result = u.get("result", "done")
    if result != "done":
        u.update(active="failed", sub="failed", pid=0)
    elif method == "StopUnit":
        u.update(active="inactive", sub="dead", pid=0)
    else:
        u.update(active="active", sub="running", pid=4242)
        u["starts"] = u.get("starts", 0) + 1
    json.dump(st, open(state_f, "w"))
    next_job[0] += 1
    jid = next_job[0]
    job = f"/org/freedesktop/systemd1/job/{jid}"
    inv.return_value(GLib.Variant("(o)", (job,)))

    def removed():
        conn.emit_signal(None, PATH, IFACE, "JobRemoved", GLib.Variant("(uoss)", (jid, job, name, result)))
        return False
    GLib.timeout_add(150, removed)


def main():
    conn = Gio.DBusConnection.new_for_address_sync(
        address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
    conn.register_object(PATH, info, call, None, None)
    loop = GLib.MainLoop()

    def acquired(*_):
        if ready:
            open(ready, "w").close()

    Gio.bus_own_name_on_connection(conn, "org.freedesktop.systemd1", Gio.BusNameOwnerFlags.NONE, acquired, lambda *_: loop.quit())
    loop.run()


if __name__ == "__main__":
    main()
