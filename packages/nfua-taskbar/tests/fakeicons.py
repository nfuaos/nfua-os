#!/usr/bin/env python3
"""fakeicons.py SPEC.json
Tray applications for the icon size tests: one StatusNotifierItem per entry of SPEC (a JSON
list), all from this one connection (each under its own object path). Every picture is a solid
square edge to edge, its colour telling which source size it came from (colour_of), so a
screenshot shows both the drawn size and the source that was used.
An entry: {"id", "name": IconName, "theme": IconThemePath, "pixmap": [[w, h], ...],
a pixmap may be [w, h, margin] (a transparent margin of that many px round the square) or
{"w", "h", "file"} (raw network-order ARGB bytes from a file: a picture cut from a screenshot),
"status", "att_name", "att_pixmap": [[w, h], ...], "overlay": OverlayIconName,
"next": {another entry's picture keys}: shown after SIGUSR1 (with NewIcon)}."""
import json
import os
import signal
import sys

from gi.repository import Gio, GLib

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="IconThemePath" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="AttentionIconName" type="s" access="read"/>
<property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
<property name="OverlayIconName" type="s" access="read"/>
<property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewAttentionIcon"/><signal name="NewOverlayIcon"/>
<signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""


def colour_of(w):
    """The colour of a source picture w px wide (also used by the PNG / SVG files of the test)."""
    table = {16: (255, 0, 0), 17: (255, 128, 0), 22: (255, 255, 0), 24: (128, 255, 0), 32: (0, 200, 0),
             33: (0, 255, 255), 40: (0, 128, 255), 48: (0, 0, 255), 50: (128, 0, 255), 64: (255, 0, 255),
             256: (255, 255, 255), 512: (160, 160, 160)}
    return table.get(w, (200, 100, 50))


def pixmaps(sizes):
    """a(iiay) of solid squares (with an optional transparent margin) or raw ARGB files,
    network-order ARGB (built from bytes: fast also for 256 px)."""
    out = []
    for p in sizes:
        if isinstance(p, dict):
            w, h = p["w"], p["h"]
            with open(p["file"], "rb") as f:
                raw = f.read()
        else:
            w, h = p[0], p[1]
            m = p[2] if len(p) > 2 else 0
            r, g, b = colour_of(w)
            on, off = bytes((255, r, g, b)), bytes(4)
            row = lambda y: off * w if y < m or y >= h - m else off * m + on * (w - 2 * m) + off * m  # noqa: E731
            raw = b"".join(row(y) for y in range(h))
        data = GLib.Variant.new_from_bytes(GLib.VariantType("ay"), GLib.Bytes.new(raw), True)
        out.append(GLib.Variant.new_tuple(GLib.Variant("i", w), GLib.Variant("i", h), data))
    return GLib.Variant.new_array(GLib.VariantType("(iiay)"), out)


def main():
    with open(sys.argv[1]) as f:
        spec = json.load(f)
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    iface = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
    items = {}

    def getter(entry):
        def get(_c, _s, _p, _i, prop):
            e = entry
            if prop in ("IconPixmap", "AttentionIconPixmap"):
                return pixmaps(e.get("pixmap" if prop == "IconPixmap" else "att_pixmap", []))
            return {
                "Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", e["id"]),
                "Title": GLib.Variant("s", "Size " + e["id"]), "Status": GLib.Variant("s", e.get("status", "Active")),
                "IconName": GLib.Variant("s", e.get("name", "")), "IconThemePath": GLib.Variant("s", e.get("theme", "")),
                "AttentionIconName": GLib.Variant("s", e.get("att_name", "")),
                "OverlayIconName": GLib.Variant("s", e.get("overlay", "")),
                "OverlayIconPixmap": GLib.Variant("a(iiay)", []),
                "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], e["id"], "")),
                "ItemIsMenu": GLib.Variant("b", False), "Menu": GLib.Variant("o", "/NO_DBUSMENU"),
            }[prop]
        return get

    for n, entry in enumerate(spec):
        path = "/Item%d" % n
        entry = dict(entry)
        items[path] = entry
        conn.register_object(path, iface, lambda *a: a[-1].return_value(None), getter(entry), None)

    def register(*_a):
        for path in items:
            conn.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                      "RegisterStatusNotifierItem", GLib.Variant("(s)", (path,)), None, 0, 3000, None, None)

    def change():
        for path, entry in items.items():
            if "next" in entry:
                for k in ("name", "theme", "pixmap", "status", "att_name", "att_pixmap"):
                    entry.pop(k, None)
                entry.update(entry.pop("next"))
                conn.emit_signal(None, path, "org.kde.StatusNotifierItem", "NewIcon", None)
        return True

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, change)
    Gio.bus_watch_name_on_connection(conn, "org.kde.StatusNotifierWatcher", 0, register, None)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
