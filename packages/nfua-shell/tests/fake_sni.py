#!/usr/bin/python3
"""A minimal StatusNotifierItem (tray icon) for the whole-shell test: registers with whoever
owns org.kde.StatusNotifierWatcher on the session bus and stays until killed.
    fake_sni.py <id> <title>
"""
import sys

from gi.repository import Gio, GLib

ITEM_ID, TITLE = sys.argv[1], sys.argv[2]
XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <signal name="NewIcon"/><signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""
PROPS = {"Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", ITEM_ID),
         "Title": GLib.Variant("s", TITLE), "Status": GLib.Variant("s", "Active"),
         "IconName": GLib.Variant("s", "dialog-information"), "ItemIsMenu": GLib.Variant("b", False),
         "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], TITLE, ""))}


def call(conn, sender, path, iface, method, params, invocation):
    print("call %s" % method, flush=True)
    invocation.return_value(None)


def get(conn, sender, path, iface, prop):
    return PROPS.get(prop)


bus = Gio.bus_get_sync(Gio.BusType.SESSION)
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
bus.register_object("/StatusNotifierItem", info, call, get, None)
bus.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
              "RegisterStatusNotifierItem", GLib.Variant("(s)", (bus.get_unique_name(),)), None,
              Gio.DBusCallFlags.NONE, 5000, None)
print("registered %s" % bus.get_unique_name(), flush=True)
GLib.MainLoop().run()
