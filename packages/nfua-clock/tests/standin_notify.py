"""Stand-in notification server for a PRIVATE session bus (never the real one).

Logs every call as one JSON line to argv[1]. Test methods on the same interface:
  Invoke(u id, s action)  -> emits ActionInvoked(id, action)
  UserClose(u id)         -> emits NotificationClosed(id, 2)
"""
import json
import os
import sys

import warnings
warnings.simplefilter("ignore", DeprecationWarning)
from gi.repository import Gio, GLib  # noqa: E402

LOG = sys.argv[1]
addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
if not addr or not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    sys.exit("standin_notify: only inside the hidden harness (private bus)")

XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="GetServerInformation"><arg type="s" direction="out"/><arg type="s" direction="out"/>
<arg type="s" direction="out"/><arg type="s" direction="out"/></method>
<method name="Invoke"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
<method name="UserClose"><arg type="u" direction="in"/></method>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
</interface></node>"""
PATH = "/org/freedesktop/Notifications"
IFACE = "org.freedesktop.Notifications"
state = {"next": 1}


def log(d):
    with open(LOG, "a") as f:
        f.write(json.dumps(d) + "\n")


def emit(conn, name, args):
    conn.emit_signal(None, PATH, IFACE, name, args)


def call(conn, sender, path, iface, method, params, inv):
    p = params.unpack()
    if method == "Notify":
        app, rep, icon, summary, body, actions, hints, timeout = p
        nid = rep or state["next"]
        if not rep:
            state["next"] += 1
        log({"m": "Notify", "id": nid, "app": app, "replaces": rep, "summary": summary, "body": body,
             "actions": list(actions), "hints": {k: (v if isinstance(v, (str, int, bool)) else str(v))
                                                 for k, v in hints.items()}})
        inv.return_value(GLib.Variant("(u)", (nid,)))
    elif method == "CloseNotification":
        log({"m": "Close", "id": p[0]})
        inv.return_value(None)
        emit(conn, "NotificationClosed", GLib.Variant("(uu)", (p[0], 3)))
    elif method == "GetCapabilities":
        inv.return_value(GLib.Variant("(as)", (["actions", "body", "persistence"],)))
    elif method == "GetServerInformation":
        inv.return_value(GLib.Variant("(ssss)", ("standin", "test", "1", "1.2")))
    elif method == "Invoke":
        log({"m": "Invoke", "id": p[0], "action": p[1]})
        inv.return_value(None)
        emit(conn, "ActionInvoked", GLib.Variant("(us)", (p[0], p[1])))
    elif method == "UserClose":
        log({"m": "UserClose", "id": p[0]})
        inv.return_value(None)
        emit(conn, "NotificationClosed", GLib.Variant("(uu)", (p[0], 2)))


def acquired(conn, name):
    log({"m": "ready"})


conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
conn.set_exit_on_close(True)
node = Gio.DBusNodeInfo.new_for_xml(XML)
conn.register_object(PATH, node.interfaces[0], call, None, None)
Gio.bus_own_name_on_connection(conn, IFACE, Gio.BusNameOwnerFlags.NONE, acquired, None)
GLib.MainLoop().run()
