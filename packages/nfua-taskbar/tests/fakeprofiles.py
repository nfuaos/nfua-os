#!/usr/bin/env python3
"""fakeprofiles.py ADDRESS NAME LOG PROFILE[,PROFILE...] ACTIVE [REFUSED[,REFUSED...]]
A stand-in power mode daemon for the battery flyout tests, on a PRIVATE bus (ADDRESS, a dbus-daemon of the
test): never the system bus. NAME is "upower" (org.freedesktop.UPower.PowerProfiles, the newer name) or
"hadess" (net.hadess.PowerProfiles, the older one); both have the same interface. Profiles = the list
offered, ACTIVE the one in force. Setting ActiveProfile to an offered profile switches it (a line
"set <profile>" in LOG) and sends PropertiesChanged; any other value, and the offered profiles named in
REFUSED (as a daemon whose policy says no), are refused (a line "refused <profile>")."""
import sys
import warnings

from gi.repository import Gio, GLib

ADDR, WHICH, LOG, PROFILES, ACTIVE = sys.argv[1:6]
REFUSED = set((sys.argv[6] if len(sys.argv) > 6 else "").split(","))
assert ADDR.startswith("unix:path=") and "/run/dbus/" not in ADDR, "a private test bus only"
NAME, PATH = {"upower": ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
              "hadess": ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles")}[WHICH]
XML = """<node><interface name="%s">
 <property name="ActiveProfile" type="s" access="readwrite"/>
 <property name="Profiles" type="aa{sv}" access="read"/>
 <property name="PerformanceDegraded" type="s" access="read"/>
 <property name="Version" type="s" access="read"/>
</interface></node>""" % NAME
state = {"active": ACTIVE, "offered": [p for p in PROFILES.split(",") if p]}


def note(text):
    with open(LOG, "a") as f:
        f.write(text + "\n")


def profiles():
    return GLib.Variant("aa{sv}", [{"Profile": GLib.Variant("s", p), "Driver": GLib.Variant("s", "stand-in")}
                                   for p in state["offered"]])


def get(_conn, _sender, _path, _iface, prop):
    note("get %s" % prop)
    return {"ActiveProfile": GLib.Variant("s", state["active"]), "Profiles": profiles(),
            "PerformanceDegraded": GLib.Variant("s", ""), "Version": GLib.Variant("s", "stand-in")}.get(prop)


def set_(conn, _sender, _path, _iface, prop, value):
    if prop != "ActiveProfile":
        return False
    want = value.unpack()
    if want not in state["offered"] or want in REFUSED:
        note("refused %s" % want)
        return False                     # GDBus answers the caller with an error
    state["active"] = want
    note("set %s" % want)
    conn.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                     GLib.Variant("(sa{sv}as)", (NAME, {"ActiveProfile": GLib.Variant("s", want)}, [])))
    return True


conn = Gio.DBusConnection.new_for_address_sync(
    ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
warnings.simplefilter("ignore", DeprecationWarning)
conn.register_object(PATH, info, None, get, set_)
loop = GLib.MainLoop()


def owned(*_a):
    note("ready %s" % NAME)


Gio.bus_own_name_on_connection(conn, NAME, Gio.BusNameOwnerFlags.NONE, owned, lambda *_a: loop.quit())
loop.run()
