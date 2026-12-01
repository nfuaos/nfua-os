#!/usr/bin/env python3
"""Stand-in for AccountsService on a test's PRIVATE system bus: org.freedesktop.Accounts with FindUserByName
and one user object whose AutomaticLogin / SetAutomaticLogin work like accounts-daemon with LightDM: they read
and write [Seat:*] autologin-user in $NFUA_SETTINGS_LIGHTDM_DIR/lightdm.conf (a throwaway folder), never the
conf.d files. $W/accounts.deny = polkit says no. Every call is logged to $NFUA_SETTINGS_CALLS.

    fakeaccounts.py BUS-ADDRESS           (runs until killed by its pid)
"""
import configparser
import os
import pwd
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node>
 <interface name="org.freedesktop.Accounts">
  <method name="FindUserByName"><arg name="name" type="s" direction="in"/><arg name="user" type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.Accounts.User">
  <method name="SetAutomaticLogin"><arg name="enabled" type="b" direction="in"/></method>
  <property name="AutomaticLogin" type="b" access="read"/>
  <property name="UserName" type="s" access="read"/>
 </interface>
</node>"""
ME = pwd.getpwuid(os.getuid()).pw_name
UPATH = "/org/freedesktop/Accounts/User%d" % os.getuid()
CONF = os.path.join(os.environ["NFUA_SETTINGS_LIGHTDM_DIR"], "lightdm.conf")


def log(text):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("accounts %s\n" % text)


def read_auto():
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read(CONF)
    return cp.has_section("Seat:*") and cp.get("Seat:*", "autologin-user", fallback="") == ME


def write_auto(on):
    with open(CONF) as f:
        lines = f.read().splitlines()
    out, seat, done = [], False, False
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):
            if seat and on and not done:
                out.append("autologin-user=%s" % ME)
                done = True
            seat = s == "[Seat:*]"
        if seat and s.startswith("autologin-user="):
            if on and not done:
                out.append("autologin-user=%s" % ME)
                done = True
            continue
        out.append(ln)
    if on and not done:
        if not any(x.strip() == "[Seat:*]" for x in out):
            out.append("[Seat:*]")
        out.append("autologin-user=%s" % ME)
    with open(CONF, "w") as f:
        f.write("\n".join(out) + "\n")


def call(conn, sender, path, iface, method, params, inv):
    log("%s %s" % (method, params.unpack()))
    if method == "FindUserByName":
        if params.unpack()[0] != ME:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")
            return
        inv.return_value(GLib.Variant("(o)", (UPATH,)))
    elif method == "SetAutomaticLogin":
        if os.path.exists(os.path.join(os.environ["W"], "accounts.deny")):
            inv.return_dbus_error("org.freedesktop.Accounts.Error.PermissionDenied", "Not authorized")
            return
        write_auto(params.unpack()[0])
        inv.return_value(None)


def prop(conn, sender, path, iface, name):
    if name == "AutomaticLogin":
        return GLib.Variant("b", read_auto())
    return GLib.Variant("s", ME)


def main(addr):
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    conn.register_object("/org/freedesktop/Accounts", node.interfaces[0], call, None, None)
    conn.register_object(UPATH, node.interfaces[1], call, prop, None)
    Gio.bus_own_name_on_connection(conn, "org.freedesktop.Accounts", Gio.BusNameOwnerFlags.NONE, None, None)
    print("ready", flush=True)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main(sys.argv[1])
