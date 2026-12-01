"""Zero-config printers: what Avahi (DNS-SD / mDNS) hears announced as IPP printers, without the
print service running. Read-only, through Avahi's D-Bus API on the system bus (sysbus: a stand-in
bus in tests, refused inside a test harness without one).

    browse(timeout)  [{"id", "name", "model", "location", "host", "address", "port", "rp", "uuid",
                       "secure", "usb", "uri", "adminurl"}]

A printer that announces both `_ipps._tcp` and `_ipp._tcp` (and on IPv4 + IPv6) is ONE entry.
USB printers shared by ipp-usb are announced on the loopback interface: they come back with
`usb: True` and an `ipp://localhost:PORT/RP` address; network printers get CUPS' own
`dnssd://NAME._ipp._tcp.local/?uuid=UUID` address (CUPS finds the printer again even when its
IP address changes). Both are what a driverless (`everywhere`) queue is made from.

    Watcher(on_found)  a live browser on the GLib main loop (the `--watch` mode): calls
                       on_found(entry) for each printer that appears.
"""

import threading
import time
from urllib.parse import quote

from gi.repository import Gio, GLib

from nfua_devices import sysbus

DEST = "org.freedesktop.Avahi"
SERVER = "org.freedesktop.Avahi.Server"
SERVER2 = "org.freedesktop.Avahi.Server2"
BROWSER = "org.freedesktop.Avahi.ServiceBrowser"
TYPES = ("_ipps._tcp", "_ipp._tcp")
IF_UNSPEC, PROTO_UNSPEC, PROTO_INET = -1, -1, 0
LOOPBACK = ("127.", "::1")


class Unavailable(Exception):
    pass


def _txt(aay):
    out = {}
    for item in aay or []:
        try:
            s = bytes(item).decode("utf-8", "replace")
        except (TypeError, ValueError):
            continue
        k, _eq, v = s.partition("=")
        if k:
            out[k.lower()] = v
    return out


def entry(name, stype, host, address, port, txt, iface_loopback=False):
    """One printer from a resolved service."""
    t = _txt(txt) if not isinstance(txt, dict) else txt
    rp = t.get("rp", "ipp/print").strip("/")
    usb = iface_loopback or address.startswith(LOOPBACK)
    secure = stype.startswith("_ipps")
    uuid = t.get("uuid", "").lower()
    if usb:
        uri = "ipp://localhost:%d/%s" % (port, rp)
    else:
        uri = "dnssd://%s.%s.local/%s" % (quote(name, safe=""), stype, "?uuid=" + uuid if uuid else "")
    return {"id": uuid or name.lower(), "name": name, "model": t.get("ty", "") or t.get("product", "").strip("()"),
            "location": t.get("note", ""), "host": host.rstrip("."), "address": address, "port": port,
            "rp": rp, "uuid": uuid, "secure": secure, "usb": usb, "uri": uri, "type": stype,
            "adminurl": t.get("adminurl", ""), "color": t.get("color", "") == "T"}


def merge(found):
    """One entry per printer: by UUID, else by name; ipps wins over ipp."""
    out = {}
    for e in found:
        k = e["uuid"] or e["name"].lower()
        old = out.get(k)
        if old is None or (e["secure"] and not old["secure"] and not old["usb"]):
            if old is not None and not e["address"]:
                e["address"] = old["address"]
            out[k] = e
    return sorted(out.values(), key=lambda e: e["name"].lower())


class _Browse:
    """Browse + resolve on a private GLib main context (safe in a worker thread)."""

    def __init__(self, conn, ctx):
        self.conn, self.ctx = conn, ctx
        self.items = {}           # (name, type) -> (iface, proto, domain)
        self.paths = {}           # browser path -> type
        self.done = set()
        self.subs = []

    def signal(self, _c, _sender, path, _iface, name, params):
        if path not in self.paths:
            return
        if name == "ItemNew":
            iface, proto, sname, stype, domain, _flags = params.unpack()
            self.items.setdefault((sname, stype), (iface, proto, domain))
        elif name in ("AllForNow", "Failure"):
            self.done.add(path)

    def run(self, timeout):
        sid = self.conn.signal_subscribe(DEST, BROWSER, None, None, None, Gio.DBusSignalFlags.NONE, self.signal)
        self.subs.append(sid)
        try:
            for t in TYPES:
                path = self._browser(t)
                if path:
                    self.paths[path] = t
                    self._call(path, BROWSER, "Start", None, None)
            end = time.monotonic() + timeout
            while time.monotonic() < end and len(self.done) < len(self.paths):
                self.ctx.iteration(False) or time.sleep(0.02)
            for p in self.paths:
                try:
                    self._call(p, BROWSER, "Free", None, None)
                except GLib.Error:
                    pass
        finally:
            for s in self.subs:
                self.conn.signal_unsubscribe(s)
        return self.items

    def _call(self, path, iface, method, args, reply, timeout=5000):
        return self.conn.call_sync(DEST, path, iface, method, args,
                                   GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, timeout, None)

    def _browser(self, stype):
        try:
            return self._call("/", SERVER2, "ServiceBrowserPrepare",
                              GLib.Variant("(iissu)", (IF_UNSPEC, PROTO_UNSPEC, stype, "local", 0)), "(o)")[0]
        except GLib.Error:
            return None


def available():
    try:
        return sysbus.has_owner(DEST)
    except sysbus.BusRefused:
        return False


def resolve(conn, iface, proto, name, stype, domain):
    v = conn.call_sync(DEST, "/", SERVER, "ResolveService",
                       GLib.Variant("(iisssiu)", (iface, proto, name, stype, domain, PROTO_INET, 0)),
                       GLib.VariantType("(iissssisqaayu)"), Gio.DBusCallFlags.NONE, 5000, None)
    _i, _p, name, stype, _d, host, _ap, address, port, txt, _f = v.unpack()
    return entry(name, stype, host, address, port, txt)


def browse(timeout=3.0):
    """Every IPP printer announced right now (a few seconds). Raises Unavailable."""
    try:
        conn = sysbus.connection()
    except sysbus.BusRefused as e:
        raise Unavailable(str(e))
    if not available():
        raise Unavailable("the zero-config service (Avahi) does not run")
    ctx = GLib.MainContext.new()
    ctx.push_thread_default()
    try:
        items = _Browse(conn, ctx).run(timeout)
    finally:
        ctx.pop_thread_default()
    found = []
    for (name, stype), (iface, proto, domain) in items.items():
        try:
            found.append(resolve(conn, iface, proto, name, stype, domain))
        except GLib.Error:
            continue
    return merge(found)


_cache = {"t": 0.0, "list": None, "why": ""}
_lock = threading.Lock()


def state(timeout=3.0, max_age=0.0):
    """{"ok", "why", "printers"}: browse() wrapped for the page (never raises)."""
    with _lock:
        if max_age and _cache["list"] is not None and time.monotonic() - _cache["t"] < max_age:
            return {"ok": True, "why": "", "printers": list(_cache["list"])}
    try:
        lst = browse(timeout)
    except (Unavailable, sysbus.BusError) as e:
        return {"ok": False, "why": str(e), "printers": []}
    with _lock:
        _cache.update(t=time.monotonic(), list=lst)
    return {"ok": True, "why": "", "printers": lst}


class Watcher:
    """Live browsing on the default GLib main context: on_found(entry) once per printer as it
    appears (the `--watch` mode). Keeps going while Avahi restarts (NameOwnerChanged)."""

    def __init__(self, on_found):
        self.on_found = on_found
        self.conn = sysbus.connection()
        self.paths = set()
        self.known = set()
        self.conn.signal_subscribe(DEST, BROWSER, "ItemNew", None, None, Gio.DBusSignalFlags.NONE, self._item)
        self.conn.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                   "/org/freedesktop/DBus", DEST, Gio.DBusSignalFlags.NONE, self._owner)
        self.start()

    def start(self):
        self.paths.clear()
        for t in TYPES:
            try:
                p = self.conn.call_sync(DEST, "/", SERVER2, "ServiceBrowserPrepare",
                                        GLib.Variant("(iissu)", (IF_UNSPEC, PROTO_UNSPEC, t, "local", 0)),
                                        GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 5000, None)[0]
                self.paths.add(p)
                self.conn.call_sync(DEST, p, BROWSER, "Start", None, None, Gio.DBusCallFlags.NONE, 5000, None)
            except GLib.Error:
                continue
        return bool(self.paths)

    def _owner(self, _c, _s, _p, _i, _n, params):
        _name, _old, new = params.unpack()
        if new:
            GLib.timeout_add(500, lambda: (self.start(), False)[1])

    def _item(self, _c, _sender, path, _iface, _name, params):
        if path not in self.paths:
            return
        iface, proto, sname, stype, domain, _flags = params.unpack()
        key = (sname, stype)
        if key in self.known:
            return
        self.known.add(key)
        try:
            e = resolve(self.conn, iface, proto, sname, stype, domain)
        except GLib.Error:
            self.known.discard(key)
            return
        self.on_found(e)
