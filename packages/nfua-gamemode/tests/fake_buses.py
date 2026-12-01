#!/usr/bin/env python3
"""Stand-ins for the tests: logind (on a private bus given as argv[1], playing the system bus)
and the Xfce session manager (on the harness's private session bus). Test-only methods on
io.github.nfuaos.GameModeTest drive them:

    Lock(b)            logind: LockedHint of the session + PropertiesChanged (+ Lock signal)
    Prepare(s, b)      logind: emit PrepareForShutdown / PrepareForSleep
    Inhibitors() -> u  logind: delay inhibitors still held by a client
    SetState(u)        session manager: emit StateChanged(old, new)
    Holds() -> as      Notification Center stand-in: the focus assist holds (gone with their caller)

Prints READY when both names are owned. Never runs against a real bus: refuses when argv[1] is
not a unix:path address under the test's own folder.
"""
import os
import select
import sys

from gi.repository import Gio, GLib

SYS_ADDR = sys.argv[1]
if not SYS_ADDR.startswith("unix:path=" + os.environ.get("W", "/nonexistent")):
    sys.exit("fake_buses: refusing a bus outside the test folder: %s" % SYS_ADDR)

LOGIN_XML = """<node>
 <interface name="org.freedesktop.login1.Manager">
  <method name="GetUser"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
  <method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/>
   <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="h" direction="out"/></method>
  <signal name="PrepareForShutdown"><arg type="b"/></signal>
  <signal name="PrepareForSleep"><arg type="b"/></signal>
 </interface>
 <interface name="io.github.nfuaos.GameModeTest">
  <method name="Lock"><arg type="b" direction="in"/></method>
  <method name="Prepare"><arg type="s" direction="in"/><arg type="b" direction="in"/></method>
  <method name="Inhibitors"><arg type="u" direction="out"/></method>
 </interface>
</node>"""
USER_XML = """<node><interface name="org.freedesktop.login1.User">
 <property name="Display" type="(so)" access="read"/></interface></node>"""
SESSION_XML = """<node><interface name="org.freedesktop.login1.Session">
 <property name="LockedHint" type="b" access="read"/><signal name="Lock"/></interface></node>"""
NC_XML = """<node>
 <interface name="io.github.nfuaos.ActionCenter1">
  <method name="HoldFocusAssist"><arg type="s" direction="in"/><arg type="u" direction="out"/></method>
  <method name="ReleaseFocusAssist"><arg type="u" direction="in"/></method>
 </interface>
 <interface name="io.github.nfuaos.GameModeTest"><method name="Holds"><arg type="as" direction="out"/></method></interface>
</node>"""
NC_PATH = "/io/github/nfuaos/ActionCenter1"
HOLDS = {}                       # cookie -> (sender, who)


def nc_call(conn, sender, _path, _iface, method, params, inv):
    if method == "HoldFocusAssist":
        cookie = len(HOLDS) + 1 + max(HOLDS or [0])
        HOLDS[cookie] = (sender, params.unpack()[0])
        inv.return_value(GLib.Variant("(u)", (cookie,)))
    elif method == "ReleaseFocusAssist":
        HOLDS.pop(params.unpack()[0], None)
        inv.return_value(None)
    elif method == "Holds":
        inv.return_value(GLib.Variant("(as)", ([w for _s, w in HOLDS.values()],)))


def name_gone(_c, _s, _p, _i, _n, params, _u):
    name, _old, new = params.unpack()
    if not new:
        for k in [k for k, (snd, _w) in HOLDS.items() if snd == name]:
            HOLDS.pop(k)


XFSM_XML = """<node>
 <interface name="org.xfce.Session.Manager"><signal name="StateChanged"><arg type="u"/><arg type="u"/></signal></interface>
 <interface name="io.github.nfuaos.GameModeTest"><method name="SetState"><arg type="u" direction="in"/></method></interface>
</node>"""

LOGIN_PATH = "/org/freedesktop/login1"
USER_PATH = "/org/freedesktop/login1/user/_%d" % os.getuid()
SESSION_PATH = "/org/freedesktop/login1/session/c9"
STATE = {"locked": False, "xfsm": 1, "held": []}


def held_count():
    alive = []
    for r in STATE["held"]:
        rd, _w, _x = select.select([r], [], [], 0)
        if rd and os.read(r, 1) == b"":
            os.close(r)
            continue
        alive.append(r)
    STATE["held"] = alive
    return len(alive)


def login_call(conn, _sender, _path, iface, method, params, inv):
    if method == "GetUser":
        inv.return_value(GLib.Variant("(o)", (USER_PATH,)))
    elif method == "Inhibit":
        r, w = os.pipe()
        STATE["held"].append(r)
        inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), Gio.UnixFDList.new_from_array([w]))
    elif method == "Lock":
        STATE["locked"] = params.unpack()[0]
        conn.emit_signal(None, SESSION_PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.login1.Session",
                                                     {"LockedHint": GLib.Variant("b", STATE["locked"])}, [])))
        inv.return_value(None)
    elif method == "Prepare":
        name, on = params.unpack()
        conn.emit_signal(None, LOGIN_PATH, "org.freedesktop.login1.Manager", name, GLib.Variant("(b)", (on,)))
        inv.return_value(None)
    elif method == "Inhibitors":
        inv.return_value(GLib.Variant("(u)", (held_count(),)))


def get_prop(_c, _s, path, _iface, name):
    if name == "Display":
        return GLib.Variant("(so)", ("c9", SESSION_PATH))
    if name == "LockedHint":
        return GLib.Variant("b", STATE["locked"])
    return None


def xfsm_call(conn, _sender, _path, _iface, method, params, inv):
    new = params.unpack()[0]
    old, STATE["xfsm"] = STATE["xfsm"], new
    conn.emit_signal(None, "/org/xfce/SessionManager", "org.xfce.Session.Manager", "StateChanged",
                     GLib.Variant("(uu)", (old, new)))
    inv.return_value(None)


owned = {"n": 0}


def got(_c, _n):
    owned["n"] += 1
    if owned["n"] == 3:
        print("READY", flush=True)


sysbus = Gio.DBusConnection.new_for_address_sync(
    SYS_ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
for iface in Gio.DBusNodeInfo.new_for_xml(LOGIN_XML).interfaces:
    sysbus.register_object(LOGIN_PATH, iface, login_call, None, None)
sysbus.register_object(USER_PATH, Gio.DBusNodeInfo.new_for_xml(USER_XML).interfaces[0], None, get_prop, None)
sysbus.register_object(SESSION_PATH, Gio.DBusNodeInfo.new_for_xml(SESSION_XML).interfaces[0], None, get_prop, None)
Gio.bus_own_name_on_connection(sysbus, "org.freedesktop.login1", Gio.BusNameOwnerFlags.NONE, got, None)

sess = Gio.bus_get_sync(Gio.BusType.SESSION, None)
for iface in Gio.DBusNodeInfo.new_for_xml(XFSM_XML).interfaces:
    sess.register_object("/org/xfce/SessionManager", iface, xfsm_call, None, None)
Gio.bus_own_name_on_connection(sess, "org.xfce.SessionManager", Gio.BusNameOwnerFlags.NONE, got, None)
for iface in Gio.DBusNodeInfo.new_for_xml(NC_XML).interfaces:
    sess.register_object(NC_PATH, iface, nc_call, None, None)
sess.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus",
                      None, Gio.DBusSignalFlags.NONE, name_gone, None)
Gio.bus_own_name_on_connection(sess, "io.github.nfuaos.ActionCenter1", Gio.BusNameOwnerFlags.NONE, got, None)
GLib.MainLoop().run()
