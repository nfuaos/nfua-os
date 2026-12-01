"""mDNS (DNS-SD) through the running avahi-daemon, over D-Bus: no package, no own socket.

* Announce: one service of the phone app's type, named by our device id, on our TCP port, with
  the TXT fields the phone apps read (id, name, type, protocol). The iOS app finds PCs ONLY this
  way (iOS drops broadcasts), then sends its identity as a UDP datagram to that address and port:
  our UDP listener takes it like any announcement.
* Browse: services of that type found on the LAN are resolved (IPv4) and handed to `on_found`
  (address, port, device id, protocol), which opens TCP to them as after a UDP announcement.

Every call is asynchronous; a missing or failing avahi only means no mDNS (UDP still works).
Inside a test harness the bus is the stand-in named by $NFUA_PHONELINK_AVAHI_BUS, or none at all:
a test never announces anything on the real network.
"""
import logging
import os

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from .. import safety   # noqa: E402
from . import names   # noqa: E402

log = logging.getLogger("nfua-phonelink.mdns")
AVAHI = "org.freedesktop.Avahi"
SERVER = "org.freedesktop.Avahi.Server"
SERVER2 = "org.freedesktop.Avahi.Server2"
GROUP = "org.freedesktop.Avahi.EntryGroup"
BROWSER = "org.freedesktop.Avahi.ServiceBrowser"
IF_UNSPEC, PROTO_INET = -1, 0
LOOKUP_RESULT_LOCAL = 8
GROUP_COLLISION, GROUP_FAILURE = 3, 4
TIMEOUT_MS = 5000
# A phone that sleeps answers no resolve (avahi: TimeoutError): try again later, quietly.
RETRY_S = (5, 15, 45, 120)


def retry_delays():
    """The back-off; a test harness may shorten it ($NFUA_PHONELINK_MDNS_RETRY = "0.5,1")."""
    if safety.in_harness() and os.environ.get("NFUA_PHONELINK_MDNS_RETRY"):
        try:
            return tuple(float(x) for x in os.environ["NFUA_PHONELINK_MDNS_RETRY"].split(",") if x)
        except ValueError:
            pass
    return RETRY_S


def bus_address():
    """None = the system bus (normal use). Inside a test harness: the stand-in's address, or ""
    when there is none (mDNS stays off)."""
    if safety.in_harness():
        return os.environ.get("NFUA_PHONELINK_AVAHI_BUS", "")
    return None


def txt_records(me):
    fields = (("id", me.id), ("name", me.name), ("type", me.type), ("protocol", str(names.PROTOCOL_VERSION)))
    return [("%s=%s" % kv).encode("utf-8") for kv in fields]


def parse_txt(records):
    out = {}
    for r in records or []:
        try:
            raw = bytes(r).decode("utf-8")
        except (UnicodeDecodeError, TypeError, ValueError):
            continue
        k, sep, v = raw.partition("=")
        if sep and k and len(raw) <= 300:
            out.setdefault(k.lower(), v)
    return out


class Avahi:
    def __init__(self, me, port, on_found, bus=None, on_note=lambda kind, **kw: None, known=lambda dev_id: False):
        self.me = me                      # callable -> identity.Me
        self.port = port                  # callable -> our TCP port
        self.on_found = on_found          # (address, port, device_id, protocol, txt)
        self.on_note = on_note
        self.bus = bus
        self.group = None
        self.browser = None
        self.early = []                   # browser signals that came before we knew the path
        self.sub = None
        self.gsub = None
        self.running = False
        self.cancel = Gio.Cancellable()
        self.known = known                # callable(dev_id) -> True when that device is linked already
        self.retries = {}                 # (iface, proto, name) -> GLib source of the next resolve
        self.delays = retry_delays()

    # ---- start / stop ----
    def start(self):
        addr = bus_address() if self.bus is None else None
        if self.bus is None:
            if addr == "":
                log.info("mDNS off (test harness without a stand-in avahi)")
                return False
            try:
                self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None) if addr is None else \
                    Gio.DBusConnection.new_for_address_sync(
                        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            except GLib.Error as e:
                log.warning("mDNS off: no bus (%s)", e.message)
                return False
        self.bus.set_exit_on_close(False)
        self.running = True
        self.sub = self.bus.signal_subscribe(AVAHI, BROWSER, None, None, None, Gio.DBusSignalFlags.NONE,
                                             self._browser_signal, None)
        self._call("/", SERVER, "EntryGroupNew", None, "(o)", self._group_made)
        self._call("/", SERVER2, "ServiceBrowserPrepare",
                   GLib.Variant("(iissu)", (IF_UNSPEC, PROTO_INET, names.MDNS_SERVICE, "", 0)), "(o)",
                   self._browser_made, on_err=self._prepare_failed)
        return True

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.cancel.cancel()
        for src in self.retries.values():
            GLib.source_remove(src)
        self.retries.clear()
        for path, iface in ((self.group, GROUP), (self.browser, BROWSER)):
            if path:
                try:
                    self.bus.call_sync(AVAHI, path, iface, "Free", None, None, Gio.DBusCallFlags.NONE, 1000, None)
                except GLib.Error:
                    pass
        self.group = self.browser = None
        for s in (self.sub, self.gsub):
            if s:
                self.bus.signal_unsubscribe(s)
        self.sub = self.gsub = None

    # ---- D-Bus helper ----
    def _call(self, path, iface, method, params, out, done=None, on_err=None):
        def finish(bus, res, _d):
            try:
                value = bus.call_finish(res).unpack()
            except GLib.Error as e:
                if not self.running:
                    return
                if on_err:
                    on_err(e)
                else:
                    log.warning("avahi %s: %s", method, e.message)
                    self.on_note("mdns-error", method=method, error=e.message)
                return
            if done and self.running:
                done(value)
        self.bus.call(AVAHI, path, iface, method, params, GLib.VariantType(out) if out else None,
                      Gio.DBusCallFlags.NONE, TIMEOUT_MS, self.cancel, finish, None)

    # ---- announcing ----
    def _group_made(self, value):
        self.group = value[0]
        self.gsub = self.bus.signal_subscribe(AVAHI, GROUP, "StateChanged", self.group, None,
                                              Gio.DBusSignalFlags.NONE, self._group_state, None)
        self._add_service()

    def _add_service(self):
        me = self.me()
        params = GLib.Variant("(iiussssqaay)", (IF_UNSPEC, PROTO_INET, 0, me.id, names.MDNS_SERVICE, "", "",
                                                int(self.port()), txt_records(me)))
        self._call(self.group, GROUP, "AddService", params, None,
                   lambda _v: self._call(self.group, GROUP, "Commit", None, None,
                                         lambda _w: log.info("mDNS: announcing %s on port %d", me.id, self.port())))

    def update(self):
        """Our name changed: new TXT fields for the announced service."""
        if not self.running or not self.group:
            return
        me = self.me()
        self._call(self.group, GROUP, "UpdateServiceTxt",
                   GLib.Variant("(iiusssaay)", (IF_UNSPEC, PROTO_INET, 0, me.id, names.MDNS_SERVICE, "",
                                                txt_records(me))), None)

    def _group_state(self, _bus, _sender, _path, _iface, _sig, params, _d):
        state, err = params.unpack()
        if state in (GROUP_COLLISION, GROUP_FAILURE):
            log.warning("mDNS announcement %s: %s", "collision" if state == GROUP_COLLISION else "failure", err)
            self.on_note("mdns-error", method="announce", error=err or str(state))

    # ---- browsing ----
    def _prepare_failed(self, e):
        # avahi before 0.8 has no ServiceBrowserPrepare: the older call (signals may race; the
        # early-signal buffer below catches them anyway)
        self._call("/", SERVER, "ServiceBrowserNew",
                   GLib.Variant("(iissu)", (IF_UNSPEC, PROTO_INET, names.MDNS_SERVICE, "", 0)), "(o)",
                   lambda v: self._browser_made(v, start=False))

    def _browser_made(self, value, start=True):
        self.browser = value[0]
        early, self.early = self.early, []
        for sig, params in early:
            self._browser_event(sig, params)
        if start:
            self._call(self.browser, BROWSER, "Start", None, None)

    def _browser_signal(self, _bus, _sender, path, _iface, sig, params, _d):
        if self.browser is None:
            if len(self.early) < 200:
                self.early.append((sig, params))
            return
        if path == self.browser:
            self._browser_event(sig, params)

    def _browser_event(self, sig, params):
        if sig == "Failure":
            log.warning("mDNS browsing failed: %s", params.unpack()[0])
            return
        if sig == "ItemRemove":
            iface, proto, name, _stype, _domain, _flags = params.unpack()
            self._drop_retry((iface, proto, name))
            return
        if sig != "ItemNew":
            return
        iface, proto, name, stype, domain, flags = params.unpack()
        if name == self.me().id or flags & LOOKUP_RESULT_LOCAL or stype != names.MDNS_SERVICE:
            return
        key = (iface, proto, name)
        self._drop_retry(key)
        self._resolve(key, stype, domain, 0)

    def _resolve(self, key, stype, domain, attempt):
        iface, proto, name = key
        self._call("/", SERVER, "ResolveService",
                   GLib.Variant("(iisssiu)", (iface, proto, name, stype, domain, PROTO_INET, 0)),
                   "(iissssisqaayu)", self._resolved,
                   on_err=lambda e: self._resolve_failed(key, stype, domain, attempt, e))

    def _resolve_failed(self, key, stype, domain, attempt, err):
        name = key[2]
        if attempt >= len(self.delays) or self.known(name):
            log.debug("mDNS: %s not resolved (%s); not trying again", name, err.message)
            return
        log.debug("mDNS: %s not resolved yet (%s); again in %ss", name, err.message, self.delays[attempt])

        def again():
            self.retries.pop(key, None)
            if self.running and not self.known(name):
                self._resolve(key, stype, domain, attempt + 1)
            return False
        self._drop_retry(key)
        self.retries[key] = GLib.timeout_add(int(self.delays[attempt] * 1000), again)

    def _drop_retry(self, key):
        src = self.retries.pop(key, None)
        if src:
            GLib.source_remove(src)

    def _resolved(self, value):
        _iface, _proto, name, _stype, _domain, _host, _aproto, address, port, txt, _flags = value
        info = parse_txt(txt)
        dev_id = info.get("id") or name
        if dev_id != name:
            return                        # the TXT id must be the service name, as the apps make it
        try:
            protocol = int(info.get("protocol", "0"))
        except ValueError:
            protocol = 0
        self.on_found(address, int(port), dev_id, protocol, info)
