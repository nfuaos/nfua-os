#!/usr/bin/env python3
"""Stand-in AccountsService + logind for the tests, on the PRIVATE bus of a hidden session only
(the tests point DBUS_SYSTEM_BUS_ADDRESS of lightdm and the greeter at it).

- org.freedesktop.Accounts: the users from $STANDIN_USERS (JSON list of {name, real_name, uid,
  home, icon, session, layouts, login_time}); every method call is recorded.
- org.freedesktop.login1: CanSuspend / CanHibernate / CanReboot / CanPowerOff answer from
  $STANDIN_CAN (JSON, default suspend=no, hibernate=na, reboot=yes, poweroff=yes);
  Suspend / Hibernate / Reboot / PowerOff only write a line. Never a real action.
- org.freedesktop.DisplayManager is NOT stood in: lightdm --test-mode owns it on the same bus.

Every call goes to $STANDIN_LOG as one line ("accounts ListCachedUsers", "login1 PowerOff (False,)").
"""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

ACCOUNTS = """<node><interface name="org.freedesktop.Accounts">
 <method name="ListCachedUsers"><arg type="ao" direction="out"/></method>
 <method name="FindUserByName"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="FindUserById"><arg type="x" direction="in"/><arg type="o" direction="out"/></method>
 <signal name="UserAdded"><arg type="o"/></signal>
 <signal name="UserDeleted"><arg type="o"/></signal>
 <property name="DaemonVersion" type="s" access="read"/>
</interface></node>"""

USER = """<node><interface name="org.freedesktop.Accounts.User">
 <method name="SetXSession"><arg type="s" direction="in"/></method>
 <method name="SetSession"><arg type="s" direction="in"/></method>
 <method name="SetSessionType"><arg type="s" direction="in"/></method>
 <method name="SetLanguage"><arg type="s" direction="in"/></method>
 <signal name="Changed"/>
 <property name="Uid" type="t" access="read"/>
 <property name="UserName" type="s" access="read"/>
 <property name="RealName" type="s" access="read"/>
 <property name="HomeDirectory" type="s" access="read"/>
 <property name="Shell" type="s" access="read"/>
 <property name="IconFile" type="s" access="read"/>
 <property name="XSession" type="s" access="read"/>
 <property name="Session" type="s" access="read"/>
 <property name="Language" type="s" access="read"/>
 <property name="XKeyboardLayouts" type="as" access="read"/>
 <property name="XHasMessages" type="b" access="read"/>
 <property name="SystemAccount" type="b" access="read"/>
 <property name="Locked" type="b" access="read"/>
 <property name="AccountType" type="i" access="read"/>
 <property name="LoginFrequency" type="t" access="read"/>
 <property name="LoginTime" type="x" access="read"/>
 <property name="BackgroundFile" type="s" access="read"/>
</interface>
<interface name="org.freedesktop.DisplayManager.AccountsService">
 <property name="BackgroundFile" type="s" access="read"/>
 <property name="HasMessages" type="b" access="read"/>
</interface></node>"""

LOGIN1 = """<node><interface name="org.freedesktop.login1.Manager">
 <method name="CanSuspend"><arg type="s" direction="out"/></method>
 <method name="CanHibernate"><arg type="s" direction="out"/></method>
 <method name="CanReboot"><arg type="s" direction="out"/></method>
 <method name="CanPowerOff"><arg type="s" direction="out"/></method>
 <method name="Suspend"><arg type="b" direction="in"/></method>
 <method name="Hibernate"><arg type="b" direction="in"/></method>
 <method name="Reboot"><arg type="b" direction="in"/></method>
 <method name="PowerOff"><arg type="b" direction="in"/></method>
</interface></node>"""


def main():
    addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS") or ""
    if not addr or "/run/dbus" in addr or "1" not in (os.environ.get("NFUA_COMMON_HIDDEN"), os.environ.get("WIN10COMMON_HIDDEN")):
        sys.exit("standins: only on a hidden session's private bus")
    logf = os.environ.get("STANDIN_LOG") or os.path.join(os.environ["W"], "standins.log")
    users = json.loads(os.environ.get("STANDIN_USERS") or "[]")
    can = {"suspend": "no", "hibernate": "na", "reboot": "yes", "poweroff": "yes"}
    can.update(json.loads(os.environ.get("STANDIN_CAN") or "{}"))
    fail = set(json.loads(os.environ.get("STANDIN_FAIL") or "[]"))     # e.g. ["PowerOff"]
    bus = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)

    def write(line):
        with open(logf, "a") as f:
            f.write(line + "\n")

    def path(u):
        return "/org/freedesktop/Accounts/User%d" % u["uid"]

    def accounts_call(_c, _sender, _path, _iface, method, params, inv):
        args = params.unpack()
        write("accounts %s %s" % (method, args))
        if method == "ListCachedUsers":
            inv.return_value(GLib.Variant("(ao)", ([path(u) for u in users],)))
        elif method == "FindUserByName":
            for u in users:
                if u["name"] == args[0]:
                    inv.return_value(GLib.Variant("(o)", (path(u),)))
                    return
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")
        elif method == "FindUserById":
            for u in users:
                if u["uid"] == args[0]:
                    inv.return_value(GLib.Variant("(o)", (path(u),)))
                    return
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")

    def accounts_get(_c, _sender, _path, _iface, prop):
        return GLib.Variant("s", "0.6.55-standin") if prop == "DaemonVersion" else None

    def user_props(u):
        return {
            "Uid": GLib.Variant("t", u["uid"]), "UserName": GLib.Variant("s", u["name"]),
            "RealName": GLib.Variant("s", u.get("real_name", "")),
            "HomeDirectory": GLib.Variant("s", u.get("home", "/nonexistent")),
            "Shell": GLib.Variant("s", "/bin/bash"), "IconFile": GLib.Variant("s", u.get("icon", "")),
            "XSession": GLib.Variant("s", u.get("session", "")), "Session": GLib.Variant("s", u.get("session", "")),
            "Language": GLib.Variant("s", ""), "XKeyboardLayouts": GLib.Variant("as", u.get("layouts", [])),
            "XHasMessages": GLib.Variant("b", False), "SystemAccount": GLib.Variant("b", False),
            "Locked": GLib.Variant("b", False), "AccountType": GLib.Variant("i", 0),
            "LoginFrequency": GLib.Variant("t", 1), "BackgroundFile": GLib.Variant("s", ""),
            "LoginTime": GLib.Variant("x", int(u.get("login_time", 0))),
            "HasMessages": GLib.Variant("b", False),
        }

    def user_call(u):
        def call(_c, _sender, _path, _iface, method, params, inv):
            write("accounts-user %s %s %s" % (u["name"], method, params.unpack()))
            inv.return_value(None)
        return call

    def user_get(u):
        def get(_c, _sender, _path, _iface, prop):
            return user_props(u).get(prop)
        return get

    def login1_call(_c, _sender, _path, _iface, method, params, inv):
        args = params.unpack()
        if method.startswith("Can"):
            key = {"CanSuspend": "suspend", "CanHibernate": "hibernate", "CanReboot": "reboot",
                   "CanPowerOff": "poweroff"}[method]
            inv.return_value(GLib.Variant("(s)", (can[key],)))
            return
        write("login1 %s %s" % (method, args))
        if method in fail:
            inv.return_dbus_error("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",
                                  "Interactive authentication required.")     # what logind says then
            return
        inv.return_value(None)

    acc = Gio.DBusNodeInfo.new_for_xml(ACCOUNTS)
    bus.register_object("/org/freedesktop/Accounts", acc.interfaces[0], accounts_call, accounts_get, None)
    uinfo = Gio.DBusNodeInfo.new_for_xml(USER)
    for u in users:
        for iface in uinfo.interfaces:
            bus.register_object(path(u), iface, user_call(u), user_get(u), None)
    lg = Gio.DBusNodeInfo.new_for_xml(LOGIN1)
    bus.register_object("/org/freedesktop/login1", lg.interfaces[0], login1_call, None, None)
    for name in ("org.freedesktop.Accounts", "org.freedesktop.login1"):
        r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (name, 4)), GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 2000,
                          None)
        if r.unpack()[0] != 1:
            sys.exit("standins: %s taken" % name)
    write("ready")
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
