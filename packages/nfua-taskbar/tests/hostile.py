#!/usr/bin/env python3
"""hostile.py LOGFILE — a badly behaved tray program for tests/stress.py: wrong D-Bus types, absurd
icon sizes, markup in texts, a peer that never answers, a huge deeply nested menu, hundreds of
registrations, signal floods. Lives ~14 s, then quits without unregistering.
Not run by the test sweep on its own: a helper started by tests/stress.py."""
import os
import sys

import gi
from gi.repository import Gio, GLib

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
SNI = "org.kde.StatusNotifierItem"
XML = """<node><interface name="org.kde.StatusNotifierItem">
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewToolTip"/><signal name="NewStatus"><arg type="s"/></signal>
</interface>
<interface name="org.freedesktop.DBus.Properties">
<method name="GetAll"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
<method name="Get"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
</interface>
<interface name="com.canonical.dbusmenu">
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>"""
V = GLib.Variant
big = bytes(2000 * 2000 * 4)
PROPS = {
    "/h/liar": {"Id": V("s", "liar"), "IconPixmap": V("a(iiay)", [(100000, 100000, b"abcd"), (-5, 7, b""), (0, 0, b"x")]),
                "Status": V("s", "Active"), "Menu": V("o", "/h/liar")},
    "/h/huge": {"Id": V("s", "huge"), "IconPixmap": V("a(iiay)", [(2000, 2000, big)]), "Status": V("s", "NeedsAttention"),
                "ToolTip": V("(sa(iiay)ss)", ("<b>bold</b> & <span size='99999'>x</span>", [], "</markup><a href='x'>&&&", "<"))},
    "/h/types": {"Id": V("i", 7), "Title": V("as", ["a"]), "Status": V("a{sv}", {}), "IconName": V("d", 1.5),
                 "ToolTip": V("s", "plain"), "Menu": V("s", "not a path"), "ItemIsMenu": V("s", "yes"),
                 "IconThemePath": V("s", "/proc/self/root/../../etc")},
    "/h/long": {"Id": V("s", "L" * 60000), "Title": V("s", "T‮\u0007" * 30000), "IconName": V("s", "../../../../etc/passwd"),
                "IconThemePath": V("s", "x" * 5000), "Status": V("s", "Passive")},
    "/h/mute": None,                                   # never answers
    "/h/empty": {},
}


def deep(depth, width):
    node = V("(ia{sv}av)", (depth, {"label": V("s", "<i>leaf</i> %d" % depth), "icon-data": V("ay", b"notapng" * 100)}, []))
    for d in range(depth):
        kids = [V("v", node)] + [V("v", V("(ia{sv}av)", (1000 + i, {"label": V("s", "item_%d" % i), "type": V("i", 3),
                                                                     "enabled": V("s", "maybe"), "children-display": V("s", "submenu")}, [])))
                                 for i in range(width if d == depth - 1 else 2)]
        node = V("(ia{sv}av)", (d, {"label": V("s", "level %d" % d), "children-display": V("s", "submenu")}, kids))
    return node


def call(conn, sender, path, iface, method, params, inv):
    props = PROPS.get(path, {})
    if props is None:
        return                                          # leave the caller waiting
    if method == "GetAll":
        inv.return_value(V("(a{sv})", (props,)))
    elif method == "Get":
        name = params.unpack()[1]
        if name in props:
            inv.return_value(V("(v)", (props[name],)))
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "<b>no</b> such property")
    elif method == "GetLayout":
        inv.return_value(V("(u(ia{sv}av))", (1, deep(60, 3000).unpack() if False else _layout())))
    elif method == "AboutToShow":
        inv.return_value(V("(b)", (True,)))
    else:
        with open(sys.argv[1], "a") as f:
            f.write("%s %s\n" % (path, method))
        inv.return_value(None)


_cached = []


def _layout():
    if not _cached:
        _cached.append(deep(60, 3000))
    n = _cached[0]
    return (n.get_child_value(0).get_int32(), n.get_child_value(1).unpack() and
            {k: n.get_child_value(1).lookup_value(k, None) for k in n.get_child_value(1).keys()},
            [n.get_child_value(2).get_child_value(i) for i in range(n.get_child_value(2).n_children())])


conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
info = Gio.DBusNodeInfo.new_for_xml(XML)
for path in PROPS:
    for iface in info.interfaces:
        conn.register_object(path, iface, call, None, None)


def reg(what):
    conn.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
              "RegisterStatusNotifierItem", V("(s)", (what,)), None, Gio.DBusCallFlags.NONE, 2000, None, None)


for path in PROPS:
    reg(path)
for junk in ("", "/", ":1.99999/Nope", "org.nonexistent.Tray", "/h/does/not/exist", "x" * 100000, "a b c", "/\u0001", "//", "/h/liar"):
    reg(junk)
for i in range(300):
    reg("/h/ghost%d" % i)


def flood():
    for path in ("/h/liar", "/h/huge", "/h/types"):
        for _ in range(400):
            conn.emit_signal(None, path, SNI, "NewIcon", None)
            conn.emit_signal(None, path, SNI, "NewStatus", V("(s)", ("<u>NeedsAttention",)))
    return False


GLib.timeout_add(1500, flood)
GLib.timeout_add(6000, flood)
loop = GLib.MainLoop()
GLib.timeout_add(14000, loop.quit)
loop.run()
os._exit(0)
