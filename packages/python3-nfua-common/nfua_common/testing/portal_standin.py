#!/usr/bin/python3
"""A stand-in org.freedesktop.portal.Desktop with FileChooser (OpenFile / SaveFile) for
tests/hidden_filedialog.py (0.1.28) and nfua_common.testing.fdcheck (0.2.17), on the hidden session's PRIVATE bus only.

Each call is written as one JSON line to $PORTAL_LOG (method, parent, title, options) and
answered with a Request.Response on the handle path, after $PORTAL_DELAY seconds, from the
next line of $PORTAL_SCRIPT: {"code": 0, "uris": [...], "filter": "Name", "choices": [[id, v]]}.
$PORTAL_MODE=refuse answers every call with an error (a broken portal); $PORTAL_MODE=die takes the
call, then leaves the bus after $PORTAL_DELAY seconds without an answer (a portal that crashes
while its dialog is open, 0.2.41); $PORTAL_MODE=hang takes the call and never answers.
"""
# nfua-harness: exempt (a stand-in service on the test's private bus; writes only its $PORTAL_LOG)
import json
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

XML = """<node><interface name="org.freedesktop.portal.FileChooser">
<method name="OpenFile"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<method name="SaveFile"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<property name="version" type="u" access="read"/>
</interface></node>"""
LOG = os.environ.get("PORTAL_LOG", "")         # the run's settings, read in main() (0.2.17: importable)
SCRIPT, DELAY, REFUSE, MODE = [], 0.2, False, ""
node = loop = None
n = [0]


def plain(v):
    if isinstance(v, bytes):
        return v.rstrip(b"\0").decode("utf-8", "replace")
    if isinstance(v, (list, tuple)):
        if v and all(isinstance(x, int) for x in v) and not isinstance(v, tuple):
            return bytes(v).rstrip(b"\0").decode("utf-8", "replace")
        return [plain(x) for x in v]
    return v


def on_call(conn, sender, path, iface, method, params, inv):
    if REFUSE:
        inv.return_dbus_error("org.freedesktop.DBus.Error.Failed", "stand-in refuses")
        return
    parent, title, opts = params.unpack()
    token = opts.get("handle_token", "t%d" % n[0])
    handle = "/org/freedesktop/portal/desktop/request/%s/%s" % (sender[1:].replace(".", "_"), token)
    with open(LOG, "a") as f:
        f.write(json.dumps({"method": method, "parent": parent, "title": title, "sender": sender,
                            "options": {k: plain(v) for k, v in opts.items()}}) + "\n")
    inv.return_value(GLib.Variant("(o)", (handle,)))
    if MODE == "die":
        def die():
            conn.flush_sync(None)
            os._exit(0)                                  # the name leaves the bus with the process
        GLib.timeout_add(int(DELAY * 1000), die)
        return
    if MODE == "hang":
        return
    answer = SCRIPT[n[0]] if n[0] < len(SCRIPT) else {"code": 1}
    n[0] += 1

    def respond():
        res = {}
        if answer.get("uris") is not None:
            res["uris"] = GLib.Variant("as", answer["uris"])
        if answer.get("filter"):
            res["current_filter"] = GLib.Variant("(sa(us))", (answer["filter"], [(0, "*")]))
        if answer.get("choices"):
            res["choices"] = GLib.Variant("a(ss)", [tuple(c) for c in answer["choices"]])
        conn.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response",
                         GLib.Variant("(ua{sv})", (int(answer.get("code", 0)), res)))
        return False
    GLib.timeout_add(int(DELAY * 1000), respond)


def on_get(conn, sender, path, iface, prop):
    return GLib.Variant("u", 4)


def on_bus(conn, name):
    conn.register_object("/org/freedesktop/portal/desktop", node.interfaces[0], on_call, on_get, None)


def on_name(conn, name):
    print("READY", flush=True)


def main():
    global LOG, SCRIPT, DELAY, REFUSE, MODE, node, loop
    bus_addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    if not bus_addr or "/run/user/" in bus_addr:
        sys.exit("portal_standin: refusing the real session bus")
    LOG = os.environ["PORTAL_LOG"]
    SCRIPT = [json.loads(l) for l in open(os.environ["PORTAL_SCRIPT"]) if l.strip()] if os.environ.get("PORTAL_SCRIPT") else []
    DELAY = float(os.environ.get("PORTAL_DELAY", "0.2"))
    MODE = os.environ.get("PORTAL_MODE", "")
    REFUSE = MODE == "refuse"
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    loop = GLib.MainLoop()
    Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE,
                     on_bus, on_name, lambda *a: loop.quit())
    GLib.timeout_add_seconds(120, loop.quit)
    loop.run()


if __name__ == "__main__":
    main()
