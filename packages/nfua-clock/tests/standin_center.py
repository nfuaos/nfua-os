"""Stand-in Notification Center hold service for a PRIVATE session bus (never the real one).

argv: LOG MODE   MODE = new (io.github.nfuaos.ActionCenter1) | old (net.local.ActionCenter)
Logs HoldFocusAssist / ReleaseFocusAssist with the caller's unique name, and "gone" when a caller
that still holds something leaves the bus (what the real one does: its holds go at once).
"""
import json
import os
import sys
import warnings

warnings.simplefilter("ignore", DeprecationWarning)
from gi.repository import Gio, GLib  # noqa: E402

LOG, MODE = sys.argv[1], sys.argv[2]
if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    sys.exit("standin_center: only inside the hidden harness (private bus)")
NAME, PATH = {"new": ("io.github.nfuaos.ActionCenter1", "/io/github/nfuaos/ActionCenter1"),
              "old": ("net.local.ActionCenter", "/ActionCenter")}[MODE]
XML = """<node><interface name="%s">
<method name="HoldFocusAssist"><arg type="s" direction="in"/><arg type="u" direction="out"/></method>
<method name="ReleaseFocusAssist"><arg type="u" direction="in"/></method>
</interface></node>""" % NAME
holds = {}          # cookie -> sender
state = {"next": 7}


def log(d):
    with open(LOG, "a") as f:
        f.write(json.dumps(dict(d, mode=MODE)) + "\n")


def call(conn, sender, path, iface, method, params, inv):
    p = params.unpack()
    if method == "HoldFocusAssist":
        c = state["next"]
        state["next"] += 1
        holds[c] = sender
        log({"m": "hold", "who": p[0], "cookie": c, "sender": sender})
        inv.return_value(GLib.Variant("(u)", (c,)))
    elif method == "ReleaseFocusAssist":
        ok = holds.get(p[0]) == sender
        if ok:
            holds.pop(p[0])
        log({"m": "release", "cookie": p[0], "sender": sender, "ok": ok})
        inv.return_value(None)


def owner_changed(conn, sender, path, iface, signal, params):
    name, old, new = params.unpack()
    if name.startswith(":") and not new:
        gone = [c for c, s in holds.items() if s == name]
        for c in gone:
            holds.pop(c)
            log({"m": "gone", "cookie": c, "sender": name})


conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
node = Gio.DBusNodeInfo.new_for_xml(XML)
conn.register_object(PATH, node.interfaces[0], call, None, None)
conn.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus",
                      None, Gio.DBusSignalFlags.NONE, owner_changed)
Gio.bus_own_name_on_connection(conn, NAME, Gio.BusNameOwnerFlags.NONE, lambda *_: log({"m": "ready"}), None)
GLib.MainLoop().run()
