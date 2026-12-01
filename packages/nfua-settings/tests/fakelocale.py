#!/usr/bin/env python3
"""Stand-ins on a test's PRIVATE system bus for the Time & language pages: AccountsService (language,
languages, formats of this user), systemd-timedated (time zone, NTP) and GeoClue (one fixed place).
State lives in $W/fakelocale/*.json; deny files make a service refuse like polkit / GeoClue would:
$W/accounts.deny, $W/timedate.deny, $W/geoclue.deny. Every call is logged to $NFUA_SETTINGS_CALLS.

    fakelocale.py BUS-ADDRESS           (runs until killed by its pid)
"""
import json
import os
import pwd
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

W = os.environ["W"]
D = os.path.join(W, "fakelocale")
ME = pwd.getpwuid(os.getuid()).pw_name
UPATH = "/org/freedesktop/Accounts/User%d" % os.getuid()
XML = """<node>
 <interface name="org.freedesktop.Accounts">
  <method name="FindUserByName"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.Accounts.User">
  <method name="SetLanguage"><arg type="s" direction="in"/></method>
  <method name="SetLanguages"><arg type="as" direction="in"/></method>
  <method name="SetFormatsLocale"><arg type="s" direction="in"/></method>
  <property name="Language" type="s" access="read"/>
  <property name="Languages" type="as" access="read"/>
  <property name="FormatsLocale" type="s" access="read"/>
  <property name="UserName" type="s" access="read"/>
 </interface>
 <interface name="org.freedesktop.timedate1">
  <method name="SetTimezone"><arg type="s" direction="in"/><arg type="b" direction="in"/></method>
  <method name="SetNTP"><arg type="b" direction="in"/><arg type="b" direction="in"/></method>
  <method name="SetLocalRTC"><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/></method>
  <method name="ListTimezones"><arg type="as" direction="out"/></method>
  <property name="Timezone" type="s" access="read"/>
  <property name="LocalRTC" type="b" access="read"/>
  <property name="CanNTP" type="b" access="read"/>
  <property name="NTP" type="b" access="read"/>
  <property name="NTPSynchronized" type="b" access="read"/>
 </interface>
 <interface name="org.freedesktop.locale1">
  <method name="SetLocale"><arg type="as" direction="in"/><arg type="b" direction="in"/></method>
  <property name="Locale" type="as" access="read"/>
 </interface>
 <interface name="org.freedesktop.GeoClue2.Manager">
  <method name="GetClient"><arg type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.GeoClue2.Client">
  <method name="Start"/>
  <method name="Stop"/>
  <property name="Location" type="o" access="read"/>
  <property name="DesktopId" type="s" access="readwrite"/>
  <property name="RequestedAccuracyLevel" type="u" access="readwrite"/>
  <property name="Active" type="b" access="read"/>
 </interface>
 <interface name="org.freedesktop.GeoClue2.Location">
  <property name="Latitude" type="d" access="read"/>
  <property name="Longitude" type="d" access="read"/>
  <property name="Accuracy" type="d" access="read"/>
 </interface>
</node>"""
CLIENT = "/org/freedesktop/GeoClue2/Client/1"
LOC = "/org/freedesktop/GeoClue2/Location/1"
client = {"DesktopId": "", "RequestedAccuracyLevel": 0, "Active": False}


def log(text):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("fakelocale %s\n" % text)


def load(name):
    with open(os.path.join(D, name + ".json")) as f:
        return json.load(f)


def save(name, d):
    with open(os.path.join(D, name + ".json"), "w") as f:
        json.dump(d, f)


def denied(name):
    return os.path.exists(os.path.join(W, name + ".deny"))


def call(conn, sender, path, iface, method, params, inv):
    args = params.unpack()
    log("%s %s" % (method, json.dumps(args)))
    if method == "FindUserByName":
        if args[0] != ME:
            inv.return_dbus_error("org.freedesktop.Accounts.Error.Failed", "no such user")
            return
        inv.return_value(GLib.Variant("(o)", (UPATH,)))
        return
    if iface == "org.freedesktop.Accounts.User":
        if denied("accounts"):
            inv.return_dbus_error("org.freedesktop.Accounts.Error.PermissionDenied", "Not authorized")
            return
        a = load("accounts")
        a[{"SetLanguage": "Language", "SetLanguages": "Languages", "SetFormatsLocale": "FormatsLocale"}[method]] = \
            list(args[0]) if method == "SetLanguages" else args[0]
        save("accounts", a)
        inv.return_value(None)
        return
    if iface == "org.freedesktop.timedate1":
        if method == "ListTimezones":
            inv.return_value(GLib.Variant("(as)", (["Europe/Kyiv", "Europe/Berlin", "America/New_York", "UTC",
                                                    "Asia/Tokyo"],)))
            return
        if denied("timedate"):
            inv.return_dbus_error("org.freedesktop.PolicyKit1.Error.NotAuthorized", "Authentication is required")
            return
        t = load("timedate")
        if method == "SetTimezone":
            t["Timezone"] = args[0]
        elif method == "SetLocalRTC":
            t["LocalRTC"] = bool(args[0])
        else:
            t["NTP"] = bool(args[0])
            t["NTPSynchronized"] = bool(args[0])
        save("timedate", t)
        inv.return_value(None)
        return
    if iface == "org.freedesktop.locale1":        # systemd-localed: the system locale file of the sandbox
        if denied("locale1"):
            inv.return_dbus_error("org.freedesktop.PolicyKit1.Error.NotAuthorized", "Authentication is required")
            return
        with open(LOCALE_FILE, "w") as f:
            f.write("".join("%s\n" % a for a in args[0]))
        inv.return_value(None)
        return
    if method == "GetClient":
        if denied("geoclue"):
            inv.return_dbus_error("org.freedesktop.DBus.Error.AccessDenied", "nfua-settings disallowed, no agent "
                                                                             "for UID")
            return
        inv.return_value(GLib.Variant("(o)", (CLIENT,)))
        return
    if method == "Start":
        client["Active"] = True
        inv.return_value(None)
        return
    if method == "Stop":
        client["Active"] = False
        inv.return_value(None)
        return
    inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


LOCALE_FILE = os.environ.get("NFUA_SETTINGS_ROOT", W + "/root") + "/etc/default/locale"


def prop(conn, sender, path, iface, name):
    if iface == "org.freedesktop.Accounts.User":
        a = load("accounts")
        if name == "UserName":
            return GLib.Variant("s", ME)
        if name == "Languages":
            return GLib.Variant("as", a.get("Languages", []))
        return GLib.Variant("s", a.get(name, ""))
    if iface == "org.freedesktop.timedate1":
        t = load("timedate")
        return GLib.Variant("s", t["Timezone"]) if name == "Timezone" else GLib.Variant("b", bool(t.get(name)))
    if iface == "org.freedesktop.GeoClue2.Client":
        if name == "Location":
            return GLib.Variant("o", LOC if client["Active"] and client["DesktopId"] else "/")
        if name == "RequestedAccuracyLevel":
            return GLib.Variant("u", client[name])
        return GLib.Variant("b" if name == "Active" else "s", client[name])
    if iface == "org.freedesktop.locale1":
        try:
            with open(LOCALE_FILE) as f:
                return GLib.Variant("as", [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")])
        except OSError:
            return GLib.Variant("as", [])
    if iface == "org.freedesktop.GeoClue2.Location":
        g = load("geoclue")
        return GLib.Variant("d", float(g.get(name.lower(), 0.0)))
    return None


def set_prop(conn, sender, path, iface, name, value):
    client[name] = value.unpack()
    log("SetProperty %s %s" % (name, json.dumps(client[name])))
    return True


def main(addr):
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    ifs = {i.name: i for i in node.interfaces}
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    conn.register_object("/org/freedesktop/Accounts", ifs["org.freedesktop.Accounts"], call, None, None)
    conn.register_object(UPATH, ifs["org.freedesktop.Accounts.User"], call, prop, None)
    conn.register_object("/org/freedesktop/timedate1", ifs["org.freedesktop.timedate1"], call, prop, None)
    conn.register_object("/org/freedesktop/locale1", ifs["org.freedesktop.locale1"], call, prop, None)
    conn.register_object("/org/freedesktop/GeoClue2/Manager", ifs["org.freedesktop.GeoClue2.Manager"], call, None, None)
    conn.register_object(CLIENT, ifs["org.freedesktop.GeoClue2.Client"], call, prop, set_prop)
    conn.register_object(LOC, ifs["org.freedesktop.GeoClue2.Location"], call, prop, None)
    names = ("org.freedesktop.Accounts", "org.freedesktop.timedate1", "org.freedesktop.GeoClue2", "org.freedesktop.locale1")
    got = set()

    def acquired(_c, n):
        got.add(n)
        if len(got) == len(names):
            print("ready", flush=True)
    for n in names:
        Gio.bus_own_name_on_connection(conn, n, Gio.BusNameOwnerFlags.NONE, acquired, None)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main(sys.argv[1])
