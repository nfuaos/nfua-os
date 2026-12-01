#!/usr/bin/env python3
"""A minimal StatusNotifierWatcher for the tests (what the Win10 taskbar's tray provides in the
real session). Writes what it sees to a JSON file:  sniwatcher.py OUT.json"""
import json
import sys

from gi.repository import Gio, GLib

OUT = sys.argv[1]
XML = """<node><interface name='org.kde.StatusNotifierWatcher'>
<method name='RegisterStatusNotifierItem'><arg type='s' direction='in'/></method>
<method name='RegisterStatusNotifierHost'><arg type='s' direction='in'/></method>
<property name='RegisteredStatusNotifierItems' type='as' access='read'/>
<property name='IsStatusNotifierHostRegistered' type='b' access='read'/>
<property name='ProtocolVersion' type='i' access='read'/>
<signal name='StatusNotifierItemRegistered'><arg type='s'/></signal>
<signal name='StatusNotifierItemUnregistered'><arg type='s'/></signal>
<signal name='StatusNotifierHostRegistered'/>
</interface></node>"""
state = {"items": [], "icons": [], "tooltip": "", "activated": 0}
items = {}


def save():
    with open(OUT + ".tmp", "w") as f:
        json.dump(state, f)
    import os
    os.replace(OUT + ".tmp", OUT)


def read_item(conn, bus, path):
    try:
        v = conn.call_sync(bus, path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)),
                           None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    except GLib.Error as e:
        state["error"] = str(e)
        save()
        return
    pix = v.get("IconPixmap") or []
    if pix:
        w, h, data = max(pix, key=lambda p: p[0])
        b = bytes(data)
        # the number of bar pixels (green, or red when the load is very high) tells how high the
        # CPU bars are (ARGB, network order)
        green = sum(1 for i in range(0, len(b), 4) if (b[i + 2] > 150 and b[i + 1] < 140) or (b[i + 1] > 200 and b[i + 2] < 120))
        state["icons"].append({"w": w, "h": h, "bytes": len(b), "green": green})
        state["icons"] = state["icons"][-40:]
    tt = v.get("ToolTip")
    state["tooltip"] = tt[2] if tt else ""
    state["title"] = v.get("Title", "")
    state["id"] = v.get("Id", "")
    state["menu"] = v.get("Menu", "")
    save()


def on_call(conn, sender, path, iface, method, params, inv):
    if method == "RegisterStatusNotifierItem":
        service = params.unpack()[0]
        bus, ipath = (sender, service) if service.startswith("/") else (service, "/StatusNotifierItem")
        items[bus] = ipath
        state["items"] = sorted(items)
        save()
        conn.signal_subscribe(bus, "org.kde.StatusNotifierItem", None, ipath, None, Gio.DBusSignalFlags.NONE,
                              lambda *a: read_item(conn, bus, ipath))
        GLib.timeout_add(100, lambda: read_item(conn, bus, ipath) and False)
        conn.emit_signal(None, "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher", "StatusNotifierItemRegistered",
                         GLib.Variant("(s)", (bus + ipath,)))
    inv.return_value(None)


def on_get(conn, sender, path, iface, prop):
    if prop == "RegisteredStatusNotifierItems":
        return GLib.Variant("as", [b + p for b, p in items.items()])
    if prop == "IsStatusNotifierHostRegistered":
        return GLib.Variant("b", True)
    return GLib.Variant("i", 0)


def on_bus(conn, name):
    conn.register_object("/StatusNotifierWatcher", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], on_call, on_get, None)


def poll():
    # "activate" file = the test asks us to click the icon
    import os
    if os.path.exists(OUT + ".activate") and items:
        os.remove(OUT + ".activate")
        conn = Gio.bus_get_sync(Gio.BusType.SESSION)
        for bus, ipath in items.items():
            conn.call_sync(bus, ipath, "org.kde.StatusNotifierItem", "Activate", GLib.Variant("(ii)", (10, 10)), None,
                           Gio.DBusCallFlags.NONE, 2000, None)
            state["activated"] += 1
        save()
    return True


def gone(conn, sender, path, iface, signal, params):
    name, old, new = params.unpack()
    if name in items and not new:
        del items[name]
        state["items"] = sorted(items)
        save()


Gio.bus_own_name(Gio.BusType.SESSION, "org.kde.StatusNotifierWatcher", Gio.BusNameOwnerFlags.NONE, on_bus, None, None)
Gio.bus_get_sync(Gio.BusType.SESSION).signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", None, None,
                                                       Gio.DBusSignalFlags.NONE, gone)
save()
GLib.timeout_add(100, poll)
GLib.MainLoop().run()
