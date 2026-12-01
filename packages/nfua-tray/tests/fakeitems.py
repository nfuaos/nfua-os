#!/usr/bin/env python3
"""Stand-ins on a PRIVATE session bus for the start test: a StatusNotifierWatcher, four tray
items and a taskbar that answers Status (never run on the real bus: test_start.py starts it).

    items  /fast1 /fast2   answer at once
           /big            answers at once with a 1024 x 1024 picture (4 MB)
           /slow           answers after SLOW_MS (default 3000)
Prints "ready" when everything is on the bus."""
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

assert os.environ.get("NFUA_TRAY_TEST_BUS") == os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "private bus only"
SLOW_MS = int(os.environ.get("SLOW_MS", "3000"))
APP_ID = os.environ["NFUA_TASKBAR_APP_ID"]
PROPS = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.freedesktop.DBus.Properties">
 <method name="GetAll"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
 <method name="Get"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
</interface></node>""").interfaces[0]
HOOKS = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="%s.Hooks">
 <method name="Status"><arg type="s" direction="out"/></method></interface></node>""" % APP_ID).interfaces[0]
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
me = bus.get_unique_name()
ITEMS = ["fast1", "fast2", "big", "slow"]


def picture(side, value):
    return GLib.Variant("a(iiay)", [(side, side, bytes([255, value, value, value]) * (side * side))])


def item_props(name):
    side = 1024 if name == "big" else 32
    return GLib.Variant("(a{sv})", ({
        "Id": GLib.Variant("s", name), "Title": GLib.Variant("s", name.capitalize() + " program"),
        "Status": GLib.Variant("s", "Active"), "Category": GLib.Variant("s", "ApplicationStatus"),
        "IconPixmap": picture(side, 200), "AttentionIconPixmap": picture(side, 90),
        "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [(side, side, bytes(side * side * 4))], "tip of " + name, "")),
    },))


READY = {}                              # built once, before "ready": packing 4 MB takes Python seconds


def item_call(_c, _sender, path, _iface, method, _args, inv):
    name = path.strip("/")
    if method != "GetAll":
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", "GetAll only")
    elif name == "slow":
        GLib.timeout_add(SLOW_MS, lambda: inv.return_value(READY[name]) or False)
    else:
        inv.return_value(READY[name])


def watcher_call(_c, _sender, _path, _iface, method, args, inv):
    if method == "Get" and args.unpack()[1] == "RegisteredStatusNotifierItems":
        inv.return_value(GLib.Variant("(v)", (GLib.Variant("as", ["%s/%s" % (me, n) for n in ITEMS]),)))
    else:
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownProperty", "no")


def bar_call(_c, _sender, _path, _iface, _method, _args, inv):
    inv.return_value(GLib.Variant("(s)", (json.dumps({
        "items": ["start", "tasks", "tray", "volume", "clock", "peek"], "available": ["tasks", "tray", "volume", "clock"],
        "tray": {"cfg_order": ["fast1", "fast2", "big", "slow"], "cfg_shown": ["fast1", "big"], "new_icons": "overflow"}}),)))


ACTIONS = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.gtk.Actions">
 <method name="Activate"><arg type="s" direction="in"/><arg type="av" direction="in"/><arg type="a{sv}" direction="in"/>
 </method></interface></node>""").interfaces[0]


def actions_call(_c, _sender, _path, _iface, _method, args, inv):
    """The taskbar's application actions: each one asked for is written down (ACTIONS_LOG)."""
    name, params, _extra = args.unpack()
    with open(os.environ["ACTIONS_LOG"], "a") as f:
        f.write("%s %s\n" % (name, json.dumps(params)))
    inv.return_value(None)


for n in ITEMS:
    READY[n] = item_props(n)
for n in ITEMS:
    bus.register_object("/" + n, PROPS, item_call, None, None)
bus.register_object("/StatusNotifierWatcher", PROPS, watcher_call, None, None)
bus.register_object("/" + APP_ID.replace(".", "/"), HOOKS, bar_call, None, None)
bus.register_object("/" + APP_ID.replace(".", "/"), ACTIONS, actions_call, None, None)
import signal  # noqa: E402
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))        # end at once, nothing to tidy up
GLib.timeout_add_seconds(120, lambda: os._exit(0))           # never outlive a test that died
loop = GLib.MainLoop()
left = [2]


def got(*_a):
    left[0] -= 1
    if not left[0]:
        print("ready", flush=True)


for name in ("org.kde.StatusNotifierWatcher", APP_ID):
    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, got, lambda *_: sys.exit(3))
loop.run()
