#!/usr/bin/env python3
"""fakesni.py ID ICON_NAME [LOGFILE] [--pixmap] [--status Passive|Active|NeedsAttention]
A tray application for tests: one StatusNotifierItem with a two-entry D-Bus menu.
Clicks and menu choices are appended to LOGFILE."""
import os
import sys

import gi
from gi.repository import Gio, GLib

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
ident, icon = sys.argv[1], sys.argv[2]
logfile = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else None
status = sys.argv[sys.argv.index("--status") + 1] if "--status" in sys.argv else "Active"

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="IconThemePath" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""
MENU_XML = """<node><interface name="com.canonical.dbusmenu">
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>"""


def note(text):
    if logfile:
        with open(logfile, "a") as f:
            f.write("%s %s\n" % (ident, text))


def pixmap():
    """48x48 solid magenta square with a white border, network-order ARGB."""
    w = h = 48
    px = bytearray()
    for y in range(h):
        for x in range(w):
            edge = x < 4 or y < 4 or x >= w - 4 or y >= h - 4
            px += bytes((255, 255, 255, 255)) if edge else bytes((255, 255, 0, 255))
    return [(w, h, bytes(px))]


def sni_call(conn, sender, path, iface, method, params, inv):
    note("%s %s" % (method, params.unpack()))
    inv.return_value(None)


def sni_get(conn, sender, path, iface, prop):
    use_pix = "--pixmap" in sys.argv
    return {
        "Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", ident),
        "Title": GLib.Variant("s", "Fake " + ident), "Status": GLib.Variant("s", status),
        "IconName": GLib.Variant("s", "" if use_pix else icon), "IconThemePath": GLib.Variant("s", ""),
        "IconPixmap": GLib.Variant("a(iiay)", pixmap() if use_pix else []),
        "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], "Fake " + ident, "tooltip body")),
        "ItemIsMenu": GLib.Variant("b", False), "Menu": GLib.Variant("o", "/MenuBar"),
    }[prop]


def menu_call(conn, sender, path, iface, method, params, inv):
    if method == "GetLayout":
        def item(i, label, **extra):
            props = {"label": GLib.Variant("s", label)}
            props.update({k.replace("_", "-"): v for k, v in extra.items()})
            return GLib.Variant("(ia{sv}av)", (i, props, []))
        kids = [item(1, "Open " + ident), GLib.Variant("(ia{sv}av)", (2, {"type": GLib.Variant("s", "separator")}, [])),
                item(3, "Check me", toggle_type=GLib.Variant("s", "checkmark"), toggle_state=GLib.Variant("i", 1)),
                item(4, "Quit")]
        inv.return_value(GLib.Variant("(u(ia{sv}av))", (1, (0, {}, kids))))
    elif method == "Event":
        i, kind, _data, _t = params.unpack()
        note("menu %s %d" % (kind, i))
        inv.return_value(None)
        if i == 4 and kind == "clicked":
            loop.quit()
    else:
        inv.return_value(GLib.Variant("(b)", (False,)))


conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
conn.register_object("/StatusNotifierItem", Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0], sni_call, sni_get, None)
conn.register_object("/MenuBar", Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0], menu_call, None, None)
name = "org.kde.StatusNotifierItem-%d-1" % os.getpid()


def register(*_a):
    conn.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
              "RegisterStatusNotifierItem", GLib.Variant("(s)", (name,)), None, 0, 3000, None, None)


Gio.bus_own_name_on_connection(conn, name, 0, register, None)
# register again whenever a watcher (re)appears, like real tray apps do
Gio.bus_watch_name_on_connection(conn, "org.kde.StatusNotifierWatcher", 0, register, None)
loop = GLib.MainLoop()
loop.run()
