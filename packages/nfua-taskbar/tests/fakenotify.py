#!/usr/bin/env python3
"""fakenotify.py LOG
A stand-in notification server (org.freedesktop.Notifications) on the test's private session bus:
every Notify is a JSON line in LOG ({"id", "app", "summary", "body", "actions"}). SIGUSR1 reads
LOG + ".invoke" ("<id> <action key>") and sends ActionInvoked for it, as a click on a button would."""
import json
import os
import signal
import sys

from gi.repository import Gio, GLib

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"
LOG = sys.argv[1]
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="GetServerInformation"><arg type="s" direction="out"/><arg type="s" direction="out"/>
<arg type="s" direction="out"/><arg type="s" direction="out"/></method>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
</interface></node>"""
conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
count = [0]


def method(_c, _s, _p, _i, name, params, inv):
    if name == "Notify":
        app, _r, _icon, summary, body, actions, _h, _t = params.unpack()
        count[0] += 1
        with open(LOG, "a") as f:
            f.write(json.dumps({"id": count[0], "app": app, "summary": summary, "body": body,
                                "actions": actions}) + "\n")
        inv.return_value(GLib.Variant("(u)", (count[0],)))
    elif name == "GetCapabilities":
        inv.return_value(GLib.Variant("(as)", (["actions", "body"],)))
    elif name == "GetServerInformation":
        inv.return_value(GLib.Variant("(ssss)", ("fake", "test", "1", "1.2")))
    else:
        inv.return_value(None)


def invoke():
    try:
        with open(LOG + ".invoke") as f:
            nid, key = f.read().split()
    except (OSError, ValueError):
        return True
    conn.emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                     GLib.Variant("(us)", (int(nid), key)))
    return True


conn.register_object("/org/freedesktop/Notifications", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0],
                     method, None, None)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, invoke)
Gio.bus_own_name_on_connection(conn, "org.freedesktop.Notifications", Gio.BusNameOwnerFlags.REPLACE,
                               lambda *_: print("READY", flush=True), lambda *_: print("LOST", flush=True))
GLib.MainLoop().run()
