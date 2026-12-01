"""Stand-in for the firewall app's hook on a PRIVATE bus: io.github.nfuaos.Firewall1 with SetFileSharing(b)
and GetFileSharing() -> b. State and answers in DIR/firewall.json {"allowed": bool, "answer": "yes" |
"NotAuthorized" | "Dismissed" | "AutomationSession" | "Invalid" | "Failed"}; every call appended to
DIR/firewall-calls.jsonl.

    python3 tests/fake_firewall.py --bus ADDRESS --work DIR"""

import argparse
import json
import os
import sys
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

XML = """<node><interface name="io.github.nfuaos.Firewall1">
  <method name="SetFileSharing"><arg type="b" direction="in" name="on"/></method>
  <method name="GetFileSharing"><arg type="b" direction="out" name="allowed"/></method>
</interface></node>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    if "system_bus_socket" in a.bus or a.bus.startswith("unix:path=/run/dbus"):
        print("refused: that is the system bus", file=sys.stderr)
        return 2
    state = os.path.join(a.work, "firewall.json")
    log = os.path.join(a.work, "firewall-calls.jsonl")

    def read():
        try:
            return json.load(open(state))
        except (OSError, ValueError):
            return {"allowed": False, "answer": "yes"}

    def call(conn, sender, path, iface, method, params, inv):
        st = read()
        with open(log, "a") as f:
            f.write(json.dumps({"method": method, "args": list(params.unpack()), "t": time.time()}) + "\n")
        if method == "GetFileSharing":
            if st.get("get_answer", "yes") != "yes":
                inv.return_dbus_error("io.github.nfuaos.Firewall1.Error." + st["get_answer"], "cannot read ufw")
                return
            inv.return_value(GLib.Variant("(b)", (bool(st.get("allowed")),)))
            return
        ans = st.get("answer", "yes")
        if ans != "yes":
            inv.return_dbus_error("io.github.nfuaos.Firewall1.Error." + ans,
                                  "ufw: could not load the rules" if ans == "Failed" else ans)
            return
        st["allowed"] = bool(params.unpack()[0])
        json.dump(st, open(state, "w"))
        inv.return_value(None)

    conn = Gio.DBusConnection.new_for_address_sync(
        a.bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    conn.register_object("/io/github/nfuaos/Firewall1", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call,
                         None, None)
    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(conn, "io.github.nfuaos.Firewall1", Gio.BusNameOwnerFlags.NONE, None,
                                   lambda *_: loop.quit())
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
