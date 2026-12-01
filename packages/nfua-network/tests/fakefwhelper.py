#!/usr/bin/env python3
"""Stand-in nfua-firewall root helper io.github.nfuaos.Firewall1 on a test's PRIVATE bus (never the real system
bus): supports GetVpnKillSwitch and SetVpnKillSwitch, logging every call to <state>/calls.log and honoring
<state>/answer = "deny" | "dismiss" | "invalid" | "automation". Prints "ready" once it owns the name.

    python3 fakefwhelper.py <bus address> <state folder>
"""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS, OBJ, IFACE = "io.github.nfuaos.Firewall1", "/io/github/nfuaos/Firewall1", "io.github.nfuaos.Firewall1"
XML = """<node><interface name="io.github.nfuaos.Firewall1">
 <method name="GetVpnKillSwitch"><arg type="s" name="state" direction="out"/></method>
 <method name="SetVpnKillSwitch"><arg type="b" name="enabled" direction="in"/><arg type="a{sv}" name="opts" direction="in"/><arg type="s" name="state" direction="out"/></method>
</interface></node>"""
ERRORS = {
    "deny": ("NotAuthorized", "not authorized"),
    "dismiss": ("Dismissed", "the request was dismissed"),
    "invalid": ("Invalid", "invalid kill switch endpoint"),
    "automation": ("AutomationSession", "refused for an automation session"),
}

addr, state_dir = sys.argv[1], sys.argv[2]
assert os.environ.get("W") and addr.startswith("unix:path=" + os.environ["W"]), "a test's private bus only"

DEFAULT = {"active": False, "allow_lan": True, "vpn_name": "", "interfaces": [], "endpoints": []}


def read(name, default=""):
    try:
        with open(os.path.join(state_dir, name)) as f:
            return f.read().strip()
    except OSError:
        return default


def load_state():
    raw = read("state.json")
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                return d
        except ValueError:
            pass
    return dict(DEFAULT)


def save_state(st):
    with open(os.path.join(state_dir, "state.json"), "w") as f:
        json.dump(st, f)


def call(conn, sender, path, iface, method, params, inv):
    if method == "GetVpnKillSwitch":
        inv.return_value(GLib.Variant("(s)", (json.dumps(load_state()),)))
        return
    if method == "SetVpnKillSwitch":
        on, opts = params.unpack()
        with open(os.path.join(state_dir, "calls.log"), "a") as f:
            f.write("SetVpnKillSwitch %s %s\n" % (bool(on), json.dumps(opts, sort_keys=True)))
        ans = read("answer")
        if ans in ERRORS:
            inv.return_dbus_error(IFACE + ".Error." + ERRORS[ans][0], ERRORS[ans][1])
            return
        if on:
            st = {
                "active": True,
                "allow_lan": bool(opts.get("allow_lan", True)),
                "vpn_name": str(opts.get("vpn_name") or "VPN"),
                "interfaces": list(opts.get("interfaces") or ["tun+", "wg+"]),
                "endpoints": list(opts.get("endpoints") or []),
            }
        else:
            st = dict(DEFAULT)
        save_state(st)
        inv.return_value(GLib.Variant("(s)", (json.dumps(st),)))


conn = Gio.DBusConnection.new_for_address_sync(
    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
conn.register_object(OBJ, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
loop = GLib.MainLoop()
Gio.bus_own_name_on_connection(conn, BUS, Gio.BusNameOwnerFlags.NONE, lambda *a: print("ready", flush=True),
                               lambda *a: loop.quit())
loop.run()
