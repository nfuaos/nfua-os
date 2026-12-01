#!/usr/bin/env python3
"""Stand-in for systemd-localed (org.freedesktop.locale1) on a PRIVATE bus only.

It owns org.freedesktop.locale1 on the bus in $DBUS_SESSION_BUS_ADDRESS (the test harness's private
bus, which the tests also give Welcome as its system bus) and answers SetX11Keyboard(ssssbb).
Every call is appended to $NFUA_WELCOME_STANDIN_STATE/calls.log as {"prog": "locale1", "args":
[layout, model, variant, options, convert, interactive], "allow_interactive": <the message's
ALLOW_INTERACTIVE_AUTHORIZATION flag>}. The answer comes from locale1-mode in the state folder:
    ok         success (the default)
    denied     org.freedesktop.DBus.Error.AccessDenied "Access denied" (what systemd says when
               polkit says no, also when the password dialog was closed)
    noagent    org.freedesktop.DBus.Error.InteractiveAuthorizationRequired (interactive
               authentication was not allowed by the caller)
Refuses to start on a bus under /run (never the real system bus). Prints "ready" on stdout."""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

STATE = os.environ.get("NFUA_WELCOME_STANDIN_STATE")
BUS = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
if not STATE or not os.path.isdir(STATE):
    sys.exit("locale1 stand-in: no $NFUA_WELCOME_STANDIN_STATE")
if not BUS or "/run/dbus" in BUS or "/var/run/dbus" in BUS or "/run/user/" in BUS:
    sys.exit("locale1 stand-in: only on a private bus (%s)" % BUS)

XML = """<node><interface name="org.freedesktop.locale1">
<method name="SetX11Keyboard"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="in"/>
<arg type="b" direction="in"/></method></interface></node>"""
INTERACTIVE = int(Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)


def mode():
    try:
        with open(os.path.join(STATE, "locale1-mode")) as f:
            return f.read().strip() or "ok"
    except OSError:
        return "ok"


def call(conn, sender, path, iface, method, params, inv):
    flags = int(inv.get_message().get_flags())
    with open(os.path.join(STATE, "calls.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"prog": "locale1", "args": list(params.unpack()),
                            "allow_interactive": bool(flags & INTERACTIVE), "claude": False}) + "\n")
    m = mode()
    if m == "denied":
        inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "Access denied")
    elif m == "noagent":
        inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",
                              "Access denied as the requested operation requires interactive authentication. "
                              "However, interactive authentication has not been enabled by the calling program.")
    else:
        inv.return_value(None)


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
bus.register_object("/org/freedesktop/locale1", info, call, None, None)
loop = GLib.MainLoop()


def acquired(*_a):
    print("ready", flush=True)


Gio.bus_own_name_on_connection(bus, "org.freedesktop.locale1", Gio.BusNameOwnerFlags.NONE, acquired,
                               lambda *_a: loop.quit())
loop.run()
