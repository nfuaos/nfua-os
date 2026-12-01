#!/usr/bin/env python3
"""A stand-in for systemd's Manager interface on a PRIVATE test bus (never the system bus): it owns
org.freedesktop.systemd1 there and keeps the "system" scope of the sandbox's fake systemctl state
(FAKE_STATE), so `systemctl --system show` (the fake) reads what these calls changed. Every call is
logged to FAKE_LOG as ["dbus", method, args..., "interactive" | "plain"].

polkit stand-in (state["polkit"]): "ask" (default) = allowed only on a call that allows interactive
authorization (the user typed the password), else InteractiveAuthorizationRequired; "no" = AccessDenied
(the prompt closed / polkit said no); "yes" = always allowed.

    standin_systemd1.py --own-bus DIR   starts its own private dbus-daemon (a config with no service
                                        folders: nothing is ever activated) listening in DIR, prints
                                        "READY <address>"; the daemon dies with this process, and this
                                        process with its parent (PR_SET_PDEATHSIG)"""
import ctypes
import json
import os
import signal
import subprocess
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node><interface name="org.freedesktop.systemd1.Manager">
<method name="EnableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/>
<arg type="b" direction="out"/><arg type="a(sss)" direction="out"/></method>
<method name="DisableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/>
<arg type="a(sss)" direction="out"/></method>
<method name="Reload"/>
<method name="StartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="StopUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
</interface></node>"""
STATE, LOG = os.environ["FAKE_STATE"], os.environ["FAKE_LOG"]


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(s):
    with open(STATE + ".dbus.tmp", "w") as f:
        json.dump(s, f, indent=1)
    os.replace(STATE + ".dbus.tmp", STATE)


def handle(conn, sender, path, iface, method, params, inv):
    interactive = bool(inv.get_message().get_flags() & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
    args = params.unpack()
    with open(LOG, "a") as f:
        f.write(json.dumps(["dbus", method] + [list(a) if isinstance(a, (list, tuple)) else a for a in args]
                           + ["interactive" if interactive else "plain"]) + "\n")
    s = load()
    pk = s.get("polkit", "ask")
    if method != "Reload" or pk == "no":
        if pk == "no":
            return inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Access denied")
        if pk == "ask" and not interactive:
            return inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",
                                         "Interactive authentication required.")
    units = s.setdefault("system", {})
    if method in ("EnableUnitFiles", "DisableUnitFiles"):
        changes = []
        for n in args[0]:
            if n not in units:
                return inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s does not exist." % n)
            units[n]["enabled"] = method == "EnableUnitFiles"
            changes.append(("symlink" if method == "EnableUnitFiles" else "unlink", "/etc/systemd/system/" + n, ""))
        save(s)
        if method == "EnableUnitFiles":
            return inv.return_value(GLib.Variant("(ba(sss))", (True, changes)))
        return inv.return_value(GLib.Variant("(a(sss))", (changes,)))
    if method == "Reload":
        s["system_reloads"] = s.get("system_reloads", 0) + 1
        save(s)
        return inv.return_value(None)
    if method in ("StartUnit", "StopUnit"):
        n = args[0]
        if n not in units:
            return inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not found." % n)
        units[n]["active"] = method == "StartUnit"
        units[n].pop("pid", None)
        save(s)
        return inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/systemd1/job/1",)))
    return inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>nfua-startup-test-system</type><listen>unix:dir=%s</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*"/><allow receive_sender="*"/></policy>
</busconfig>"""


def die_with_parent():
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)     # PR_SET_PDEATHSIG


def own_bus(folder):
    os.makedirs(folder, exist_ok=True)
    conf = os.path.join(folder, "bus.conf")
    with open(conf, "w") as f:
        f.write(CONFIG % folder)
    p = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile", "--nosyslog",
                          "--print-address=1"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                         preexec_fn=die_with_parent)
    addr = p.stdout.readline().strip()
    if not addr:
        sys.exit("stand-in bus did not start")
    return p, addr


def main():
    die_with_parent()
    daemon = None
    if sys.argv[1] == "--own-bus":
        daemon, addr = own_bus(sys.argv[2])
    else:
        addr = sys.argv[1]
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    conn.register_object("/org/freedesktop/systemd1", node.interfaces[0], handle, None, None)
    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(conn, "org.freedesktop.systemd1", Gio.BusNameOwnerFlags.NONE,
                                   lambda *_a: print("READY " + addr, flush=True), lambda *_a: loop.quit())
    conn.connect("closed", lambda *_a: loop.quit())
    signal.signal(signal.SIGTERM, lambda *_a: loop.quit())
    GLib.timeout_add(200, lambda: True)          # lets Python see SIGTERM while the loop runs
    try:
        loop.run()
    finally:
        if daemon is not None:
            daemon.terminate()
            daemon.wait(5)


if __name__ == "__main__":
    main()
