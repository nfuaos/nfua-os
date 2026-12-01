"""Stand-in logind for fmproxy's session test, on the PRIVATE session bus of the hidden test
session (never the system bus).  Owns org.freedesktop.login1 there with one session,
/org/freedesktop/login1/session/t1, that every pid belongs to.  The test drives it with
    gdbus call --session --dest org.freedesktop.login1 --object-path /test --method test.Control.SetState closing
    ... --method test.Control.Remove
    python3 tests/login1_standin.py [active|closing]      (first state; ends with its bus)"""
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

PATH = "/org/freedesktop/login1/session/t1"
XML = """<node>
<interface name="org.freedesktop.login1.Manager">
 <method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
 <signal name="SessionRemoved"><arg type="s"/><arg type="o"/></signal>
</interface>
<interface name="org.freedesktop.login1.Session"><property name="State" type="s" access="read"/></interface>
<interface name="test.Control">
 <method name="SetState"><arg type="s" direction="in"/></method>
 <method name="Remove"/>
</interface></node>"""
state = [sys.argv[1] if len(sys.argv) > 1 else "active"]
removed = [False]
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
node = Gio.DBusNodeInfo.new_for_xml(XML)
manager, session, control = node.interfaces


def call(conn, sender, path, iface, method, params, inv):
    if method == "GetSessionByPID":
        if removed[0]:
            inv.return_dbus_error("org.freedesktop.login1.NoSessionForPID", "PID does not belong to any known session")
        else:
            inv.return_value(GLib.Variant("(o)", (PATH,)))
    elif method == "SetState":
        state[0] = params.unpack()[0]
        conn.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.login1.Session",
                                                     {"State": GLib.Variant("s", state[0])}, [])))
        inv.return_value(None)
    elif method == "Remove":
        removed[0] = True
        conn.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "SessionRemoved",
                         GLib.Variant("(so)", ("t1", PATH)))
        inv.return_value(None)


def get(conn, sender, path, iface, prop):
    return GLib.Variant("s", state[0])


bus.register_object("/org/freedesktop/login1", manager, call, None, None)
bus.register_object(PATH, session, None, get, None)
bus.register_object("/test", control, call, None, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.login1", Gio.BusNameOwnerFlags.NONE, None, None)
GLib.MainLoop().run()
