#!/usr/bin/env python3
# nfua-harness: exempt (a stand-in keyring started by the tests on their own private bus; holds test values in memory only)
"""Stand-in Secret Service (org.freedesktop.secrets) for the agent tests, on a PRIVATE bus only; it refuses any
other. In memory, nothing written to disk: Service (OpenSession "plain", SearchItems, Unlock with an optional
prompt), the default collection (CreateItem with replace), items (GetSecret, Delete, Attributes / Label).

    fakekeyring.py BUS-ADDRESS

Test control: /io/github/nfuaos/test/FakeSecrets, io.github.nfuaos.test.FakeSecrets1.Control(s) -> s (JSON):
{"op": "items"} (labels + attributes, and the values: a test keyring holds test values only), {"op": "lock", "on": b},
{"op": "calls"}, {"op": "add", "attributes": {...}, "value": "..."}.
"""
import json
import sys
import warnings

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)
ROOT = "/org/freedesktop/secrets"
COLL = ROOT + "/collection/login"
ALIAS = ROOT + "/aliases/default"
XML = """<node>
 <interface name="org.freedesktop.Secret.Service">
  <method name="OpenSession"><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="v" direction="out"/><arg type="o" direction="out"/></method>
  <method name="SearchItems"><arg type="a{ss}" direction="in"/><arg type="ao" direction="out"/><arg type="ao" direction="out"/></method>
  <method name="Unlock"><arg type="ao" direction="in"/><arg type="ao" direction="out"/><arg type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.Secret.Collection">
  <method name="CreateItem"><arg type="a{sv}" direction="in"/><arg type="(oayays)" direction="in"/><arg type="b" direction="in"/>
   <arg type="o" direction="out"/><arg type="o" direction="out"/></method>
 </interface>
 <interface name="org.freedesktop.Secret.Item">
  <method name="GetSecret"><arg type="o" direction="in"/><arg type="(oayays)" direction="out"/></method>
  <method name="Delete"><arg type="o" direction="out"/></method>
  <property name="Attributes" type="a{ss}" access="read"/><property name="Label" type="s" access="read"/>
 </interface>
 <interface name="org.freedesktop.Secret.Prompt">
  <method name="Prompt"><arg type="s" direction="in"/></method>
  <signal name="Completed"><arg type="b"/><arg type="v"/></signal>
 </interface>
 <interface name="io.github.nfuaos.test.FakeSecrets1">
  <method name="Control"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
 </interface>
</node>"""


class Fake:
    def __init__(self, conn):
        self.conn = conn
        self.ifs = {i.name: i for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces}
        self.items = {}           # path -> {"attributes", "label", "value"}
        self.n = 0
        self.locked = False
        self.calls = []
        self.regs = {}
        for path, ifs in ((ROOT, ["org.freedesktop.Secret.Service"]), (COLL, ["org.freedesktop.Secret.Collection"]),
                          (ALIAS, ["org.freedesktop.Secret.Collection"]),
                          ("/io/github/nfuaos/test/FakeSecrets", ["io.github.nfuaos.test.FakeSecrets1"])):
            self.register(path, ifs)

    def register(self, path, ifs):
        self.regs[path] = [self.conn.register_object(path, self.ifs[i], self.call, self.get, None) for i in ifs]

    def unregister(self, path):
        for r in self.regs.pop(path, []):
            self.conn.unregister_object(r)

    def get(self, conn, sender, path, iface, name):
        it = self.items.get(path)
        if not it:
            return None
        return GLib.Variant("a{ss}", it["attributes"]) if name == "Attributes" else GLib.Variant("s", it["label"])

    def add(self, attrs, label, value, replace=True):
        if replace:
            for p, it in list(self.items.items()):
                if it["attributes"] == attrs:
                    it.update(label=label, value=value)
                    return p
        self.n += 1
        p = "%s/%d" % (COLL, self.n)
        self.items[p] = {"attributes": dict(attrs), "label": label, "value": value}
        self.register(p, ["org.freedesktop.Secret.Item"])
        return p

    def call(self, conn, sender, path, iface, method, params, inv):
        self.calls.append("%s %s" % (method, path.rsplit("/", 1)[-1]))
        if method == "OpenSession":
            alg = params.unpack()[0]
            if alg != "plain":
                return inv.return_dbus_error("org.freedesktop.DBus.Error.NotSupported", "only plain here")
            return inv.return_value(GLib.Variant("(vo)", (GLib.Variant("s", ""), ROOT + "/session/1")))
        if method == "SearchItems":
            want = params.unpack()[0]
            hits = [p for p, it in self.items.items() if all(it["attributes"].get(k) == v for k, v in want.items())]
            return inv.return_value(GLib.Variant("(aoao)", ([] if self.locked else hits, hits if self.locked else [])))
        if method == "Unlock":
            if not self.locked:
                return inv.return_value(GLib.Variant("(aoo)", (params.unpack()[0], "/")))
            self.register(ROOT + "/prompt/1", ["org.freedesktop.Secret.Prompt"])
            return inv.return_value(GLib.Variant("(aoo)", ([], ROOT + "/prompt/1")))
        if method == "Prompt":
            self.locked = False
            inv.return_value(None)
            conn.emit_signal(None, path, "org.freedesktop.Secret.Prompt", "Completed",
                             GLib.Variant("(bv)", (False, GLib.Variant("ao", list(self.items)))))
            return
        if method == "CreateItem":
            props, secret, replace = params.get_child_value(0), params.get_child_value(1), params.get_child_value(2).get_boolean()
            pd = {k: v for k, v in props.unpack().items()}
            attrs = pd.get("org.freedesktop.Secret.Item.Attributes", {})
            label = pd.get("org.freedesktop.Secret.Item.Label", "")
            value = bytes(secret.get_child_value(2).get_data_as_bytes().get_data() or b"").decode("utf-8")
            return inv.return_value(GLib.Variant("(oo)", (self.add(attrs, label, value, replace), "/")))
        if method == "GetSecret":
            it = self.items.get(path)
            if not it:
                return inv.return_dbus_error("org.freedesktop.Secret.Error.NoSuchObject", "gone")
            return inv.return_value(GLib.Variant("((oayays))", ((ROOT + "/session/1", b"", it["value"].encode("utf-8"),
                                                                  "text/plain"),)))
        if method == "Delete":
            self.items.pop(path, None)
            self.unregister(path)
            return inv.return_value(GLib.Variant("(o)", ("/",)))
        if method == "Control":
            req = json.loads(params.unpack()[0])
            op = req.get("op")
            if op == "items":
                out = [dict(it) for it in self.items.values()]
            elif op == "lock":
                self.locked = bool(req.get("on"))
                out = self.locked
            elif op == "calls":
                out = self.calls
            elif op == "add":
                out = self.add(req["attributes"], req.get("label", "test"), req["value"])
            else:
                out = {"error": "unknown op"}
            return inv.return_value(GLib.Variant("(s)", (json.dumps(out),)))
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


def main(addr):
    if not addr.startswith("unix:path=") or "/run/user/" in addr:
        sys.exit("fakekeyring: refusing a bus that is not a test's private one: %s" % addr)
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    Fake(conn)
    loop = GLib.MainLoop()
    Gio.bus_own_name_on_connection(conn, "org.freedesktop.secrets", Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                   lambda *a: print("ready", flush=True), lambda *a: loop.quit())
    loop.run()


if __name__ == "__main__":
    main(sys.argv[1])
