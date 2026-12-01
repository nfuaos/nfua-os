"""A stand-in avahi-daemon (org.freedesktop.Avahi) on a test's PRIVATE bus: records what the
daemon announces (entry groups: AddService, UpdateServiceTxt, Commit, Free) and lets the test show
the daemon services "on the network" (ServiceBrowser ItemNew + ResolveService). Nothing reaches
the real avahi or the real network. Runs on the GLib default context."""
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

NAME = "org.freedesktop.Avahi"
SERVER_XML = """<node>
 <interface name="org.freedesktop.Avahi.Server">
  <method name="GetVersionString"><arg direction="out" type="s"/></method>
  <method name="EntryGroupNew"><arg direction="out" type="o"/></method>
  <method name="ServiceBrowserNew"><arg type="i"/><arg type="i"/><arg type="s"/><arg type="s"/><arg type="u"/>
   <arg direction="out" type="o"/></method>
  <method name="ResolveService"><arg type="i"/><arg type="i"/><arg type="s"/><arg type="s"/><arg type="s"/>
   <arg type="i"/><arg type="u"/>
   <arg direction="out" type="i"/><arg direction="out" type="i"/><arg direction="out" type="s"/>
   <arg direction="out" type="s"/><arg direction="out" type="s"/><arg direction="out" type="s"/>
   <arg direction="out" type="i"/><arg direction="out" type="s"/><arg direction="out" type="q"/>
   <arg direction="out" type="aay"/><arg direction="out" type="u"/></method>
 </interface>
 <interface name="org.freedesktop.Avahi.Server2">
  <method name="ServiceBrowserPrepare"><arg type="i"/><arg type="i"/><arg type="s"/><arg type="s"/><arg type="u"/>
   <arg direction="out" type="o"/></method>
 </interface>
</node>"""
GROUP_XML = """<node><interface name="org.freedesktop.Avahi.EntryGroup">
  <method name="AddService"><arg type="i"/><arg type="i"/><arg type="u"/><arg type="s"/><arg type="s"/>
   <arg type="s"/><arg type="s"/><arg type="q"/><arg type="aay"/></method>
  <method name="UpdateServiceTxt"><arg type="i"/><arg type="i"/><arg type="u"/><arg type="s"/><arg type="s"/>
   <arg type="s"/><arg type="aay"/></method>
  <method name="Commit"/><method name="Reset"/><method name="Free"/>
  <method name="GetState"><arg direction="out" type="i"/></method>
  <signal name="StateChanged"><arg type="i"/><arg type="s"/></signal>
</interface></node>"""
BROWSER_XML = """<node><interface name="org.freedesktop.Avahi.ServiceBrowser">
  <method name="Start"/><method name="Free"/>
  <signal name="ItemNew"><arg type="i"/><arg type="i"/><arg type="s"/><arg type="s"/><arg type="s"/>
   <arg type="u"/></signal>
  <signal name="ItemRemove"><arg type="i"/><arg type="i"/><arg type="s"/><arg type="s"/><arg type="s"/>
   <arg type="u"/></signal>
  <signal name="Failure"><arg type="s"/></signal>
  <signal name="AllForNow"/>
</interface></node>"""


def txt_dict(records):
    out = {}
    for r in records:
        k, _s, v = bytes(r).decode().partition("=")
        out[k] = v
    return out


class Avahi:
    def __init__(self, bus):
        self.bus = bus
        self.groups = {}              # path -> {"services": [...], "committed": bool, "freed": bool}
        self.browsers = {}            # path -> {"type": ..., "started": bool, "freed": bool}
        self.remote = {}              # name -> (address, port, txt list of bytes)
        self.calls = []
        self.n = 0
        self.owned = False
        node = Gio.DBusNodeInfo.new_for_xml(SERVER_XML)
        for iface in node.interfaces:
            bus.register_object("/", iface, self._server, None, None)
        self.gnode = Gio.DBusNodeInfo.new_for_xml(GROUP_XML)
        self.bnode = Gio.DBusNodeInfo.new_for_xml(BROWSER_XML)
        Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE,
                                       lambda *a: setattr(self, "owned", True), None)

    def _path(self, kind):
        self.n += 1
        return "/Client1/%s%d" % (kind, self.n)

    def _server(self, _bus, _sender, _path, _iface, method, params, inv):
        a = params.unpack()
        self.calls.append(method)
        if method == "GetVersionString":
            inv.return_value(GLib.Variant("(s)", ("avahi stand-in",)))
        elif method == "EntryGroupNew":
            path = self._path("EntryGroup")
            self.groups[path] = {"services": [], "committed": False, "freed": False, "txt_updates": []}
            self.bus.register_object(path, self.gnode.interfaces[0], self._group, None, None)
            inv.return_value(GLib.Variant("(o)", (path,)))
        elif method in ("ServiceBrowserNew", "ServiceBrowserPrepare"):
            path = self._path("ServiceBrowser")
            self.browsers[path] = {"type": a[2], "protocol": a[1], "started": method == "ServiceBrowserNew",
                                   "freed": False}
            self.bus.register_object(path, self.bnode.interfaces[0], self._browser, None, None)
            inv.return_value(GLib.Variant("(o)", (path,)))
        elif method == "ResolveService":
            iface, proto, name, stype, domain, aproto, _flags = a
            if name not in self.remote:
                inv.return_dbus_error("org.freedesktop.Avahi.TimeoutError", "Timeout reached")
                return
            address, port, txt = self.remote[name]
            inv.return_value(GLib.Variant("(iissssisqaayu)", (iface, proto, name, stype, domain, name + ".local",
                                                             0, address, port, txt, 0)))
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _group(self, _bus, _sender, path, _iface, method, params, inv):
        g = self.groups[path]
        a = params.unpack()
        self.calls.append("group." + method)
        if method == "AddService":
            iface, proto, flags, name, stype, domain, host, port, txt = a
            g["services"].append({"name": name, "type": stype, "port": port, "protocol": proto,
                                  "txt": txt_dict(txt)})
        elif method == "UpdateServiceTxt":
            g["txt_updates"].append(txt_dict(a[6]))
        elif method == "Commit":
            g["committed"] = True
        elif method == "Free":
            g["freed"] = True
        inv.return_value(None if method != "GetState" else GLib.Variant("(i)", (2,)))

    def _browser(self, _bus, _sender, path, _iface, method, params, inv):
        b = self.browsers[path]
        if method == "Start":
            b["started"] = True
        elif method == "Free":
            b["freed"] = True
        inv.return_value(None)

    # ---- for the test ----
    def announced(self):
        """The services of every committed, not freed entry group."""
        return [s for g in self.groups.values() if g["committed"] and not g["freed"] for s in g["services"]]

    def appear(self, name, flags=0):
        """A service shows up but does not answer a resolve yet (a sleeping phone)."""
        self.remote.pop(name, None)
        self._item_new(name, flags)

    def answer(self, name, address, port, txt):
        """From now on the service answers a resolve."""
        self.remote[name] = (address, port, [("%s=%s" % kv).encode() for kv in txt.items()])

    def _item_new(self, name, flags):
        for path, b in self.browsers.items():
            if b["started"] and not b["freed"] and b["type"] == "_kdeconnect._udp":
                self.bus.emit_signal(None, path, "org.freedesktop.Avahi.ServiceBrowser", "ItemNew",
                                     GLib.Variant("(iisssu)", (2, 0, name, "_kdeconnect._udp", "local", flags)))

    def show(self, name, address, port, txt, flags=0):
        """A service appears on the 'network': every started browser of its type gets ItemNew."""
        self.remote[name] = (address, port, [("%s=%s" % kv).encode() for kv in txt.items()])
        for path, b in self.browsers.items():
            if b["started"] and not b["freed"] and b["type"] == "_kdeconnect._udp":
                self.bus.emit_signal(None, path, "org.freedesktop.Avahi.ServiceBrowser", "ItemNew",
                                     GLib.Variant("(iisssu)", (2, 0, name, "_kdeconnect._udp", "local", flags)))
