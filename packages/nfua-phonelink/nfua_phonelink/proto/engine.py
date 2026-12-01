"""The engine: devices, their links, pairing, payloads and the packet handlers. GLib main loop.

Rules:
* A device that is not paired may send pairing packets only; everything else is dropped (and a
  device that keeps sending them loses its link).
* Pairing happens only by an explicit call (the user's click): `request_pair`, `accept_pair`.
  Both screens show the same verification key while it runs; it ends after 30 s.
* Every call that changes something or sends something is refused from an automation session.

Events go to `on_event(kind, info)`: "device" (found / changed / gone: info is the snapshot),
"pair-request", "paired", "unpaired", "pair-failed", "cert-changed", "packet" (a paired device
sent a type nobody handles), "note".
"""
import logging
import os
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from .. import safety   # noqa: E402
from . import certs, identity, names   # noqa: E402
from .lan import Lan   # noqa: E402
from .link import Link   # noqa: E402
from .packet import Packet   # noqa: E402
from .payload import Download, FileSink, MemorySink, Upload   # noqa: E402

log = logging.getLogger("nfua-phonelink.engine")

UNPAIRED, REQUESTED, REQUESTED_BY_PEER, PAIRED = "unpaired", "requested", "requested-by-peer", "paired"
MAX_UNEXPECTED = 50


class NotReachable(Exception):
    pass


class Device:
    def __init__(self, dev_id):
        self.id = dev_id
        self.peer = None                  # identity.Peer of the current / last link
        self.cert = None
        self.link = None
        self.address = None
        self.state = UNPAIRED
        self.pair_timestamp = None
        self.pair_cert = None             # the certificate the verification key was made with
        self.pair_timer = None
        self.key = None
        self.unexpected = 0
        self.seen = 0

    @property
    def reachable(self):
        return self.link is not None and not self.link.closed

    @property
    def paired(self):
        return self.state == PAIRED


class PayloadIn:
    """The payload offered with a packet from a paired device. Nothing is fetched unless asked."""

    def __init__(self, engine, dev, pkt):
        self.engine, self.dev, self.pkt = engine, dev, pkt
        self.size = pkt.payload_size

    def _start(self, sink, on_done, on_progress):
        d = Download(self.dev.address, self.pkt.transfer["port"], self.size, sink,
                     self.engine.store.pinned(self.dev.id), self.engine.lan.gcert,
                     on_done=self.engine._transfer_done(on_done), on_progress=on_progress,
                     timeout=self.engine.payload_timeout)
        self.engine.transfers.add(d)
        return d.start()

    def save(self, path, on_done=None, on_progress=None):
        """Fetch into `path` (must not exist; written as `path.part` first, never overwritten)."""
        return self._start(FileSink(path), on_done, on_progress)

    def read(self, limit, on_done=None):
        """Fetch into memory (icons and other small things); more than `limit` bytes fails."""
        if self.size > limit:
            if on_done:
                on_done(None, False, "larger than %d bytes" % limit)
            return None
        sink = MemorySink(limit)

        def done(t, ok, why):
            if on_done:
                on_done(bytes(sink.data) if ok else None, ok, why)
        return self._start(sink, done, None)


class Engine:
    def __init__(self, store, *, bind="0.0.0.0", targets=None, allow_loopback=False, udp_port=names.UDP_PORT,
                 pair_timeout=names.PAIR_TIMEOUT_S, identity_timeout=names.IDENTITY_TIMEOUT_S,
                 handshake_timeout=names.HANDSHAKE_TIMEOUT_S, payload_timeout=names.PAYLOAD_ACCEPT_TIMEOUT_S,
                 announce_every=120, watch_network=True, incoming=(), outgoing=(), on_event=None, mdns=False):
        self.store = store
        self.bind = bind
        self.pair_timeout = pair_timeout
        self.payload_timeout = payload_timeout
        self.announce_every = announce_every
        self.watch_network = watch_network
        self.incoming = set(incoming) | {names.T_PING}
        self.outgoing = set(outgoing) | {names.T_PING}
        self.on_event = on_event or (lambda kind, info: None)
        self.devices = {}
        self.handlers = {names.T_PING: self._ping}
        self.transfers = set()
        self.timer = None
        self.net_handler = None
        self.net_timer = None
        self.running = False
        self.manual = []                  # addresses the user typed in (announced to, every time)
        self.mdns = None
        if mdns:
            from .mdns import Avahi
            self.mdns = Avahi(self.me, lambda: self.lan.tcp_port, self._mdns_found, on_note=self._note,
                              known=self._is_connected)
        self.lan = Lan(self.me, store, self._verified, bind=bind, targets=targets, allow_loopback=allow_loopback,
                       udp_port=udp_port, is_connected=self._is_connected, unpaired_links=self._unpaired_links,
                       on_note=self._note, identity_timeout=identity_timeout, handshake_timeout=handshake_timeout)

    # ---------------------------------------------------------------- identity
    def me(self):
        return identity.Me(self.store.device_id, self.store.name, self.incoming, self.outgoing)

    def add_handler(self, ptype, fn, incoming=True, outgoing=()):
        """fn(device, packet, payload_in_or_None) for packets of `ptype` from paired devices."""
        self.handlers[ptype] = fn
        if incoming:
            self.incoming.add(ptype)
        self.outgoing.update(outgoing)

    # ---------------------------------------------------------------- run
    def start(self):
        for dev_id, d in self.store.devices.items():
            dev = self.devices.setdefault(dev_id, Device(dev_id))
            dev.state = PAIRED
            dev.address = d.get("address")
        self.lan.start()
        self.running = True
        self.announce()
        if self.mdns is not None:
            self.mdns.start()
        if self.announce_every:
            self.timer = GLib.timeout_add_seconds(int(self.announce_every), self._tick)
        if self.watch_network:
            mon = Gio.NetworkMonitor.get_default()
            self.net_handler = (mon, mon.connect("network-changed", self._network_changed))

    def stop(self):
        self.running = False
        for src in (self.timer, self.net_timer):
            if src:
                GLib.source_remove(src)
        self.timer = self.net_timer = None
        if self.net_handler:
            self.net_handler[0].disconnect(self.net_handler[1])
            self.net_handler = None
        if self.mdns is not None:
            self.mdns.stop()
        for t in list(self.transfers):
            t.abort("stopping")
        for dev in self.devices.values():
            self._clear_pair_timer(dev)
            if dev.link:
                dev.link.close("stopping", notify=False)
                dev.link = None
        self.lan.stop()

    def announce(self):
        """Tell the network we are here (broadcast + the last address of each paired device)."""
        extra = [d.address for d in self.devices.values() if d.paired and not d.reachable and d.address]
        return self.lan.announce(extra=extra + list(self.manual))

    def _mdns_found(self, address, port, dev_id, protocol, txt):
        if self.lan.discovered(address, port, dev_id, protocol, txt.get("name", "")):
            log.info("mDNS: found %s at %s:%d, connecting", dev_id, address, port)

    def connect_address(self, address):
        """Tell one address we are here (a phone there connects back): the way when the network
        hides both broadcasts and mDNS. Returns the number of datagrams sent."""
        safety.require()
        if not identity.address_allowed(address, self.lan.allow_loopback):
            raise ValueError("not an address on the local network: %s" % address)
        return self.lan.announce(extra=[address]) and 1

    def _tick(self):
        if self.manual or any(d.paired and not d.reachable for d in self.devices.values()):
            self.announce()
        return True

    def _network_changed(self, _mon, _available):
        if self.net_timer:
            GLib.source_remove(self.net_timer)
        self.net_timer = GLib.timeout_add(1000, self._network_settled)

    def _network_settled(self):
        self.net_timer = None
        self.announce()
        return False

    # ---------------------------------------------------------------- links
    def _is_connected(self, dev_id):
        d = self.devices.get(dev_id)
        return bool(d and d.reachable)

    def _unpaired_links(self):
        return sum(1 for d in self.devices.values() if d.reachable and not d.paired)

    def _verified(self, tls, address, peer, cert, leftover):
        dev = self.devices.get(peer.id)
        if dev is None:
            dev = self.devices[peer.id] = Device(peer.id)
        if dev.reachable and certs.der(dev.cert) != certs.der(cert):
            # A second device claims a linked id with another certificate (paired ids cannot get
            # here: their certificate is pinned). Keep the first; never let it take over a pairing.
            tls.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            self._note("duplicate-id", device=peer.id, name=peer.name, address=address)
            return
        if dev.link is not None:
            dev.link.close("replaced by a new connection", notify=False)
        dev.link = Link(tls, address, peer, cert, self._packet, self._closed)
        dev.peer, dev.cert, dev.address, dev.seen = peer, cert, address, time.time()
        dev.unexpected = 0
        if self.store.is_trusted(peer.id):
            dev.state = PAIRED
            self.store.update_seen(peer, address)
        elif dev.state == PAIRED:             # forgotten while away
            dev.state = UNPAIRED
        self._emit("device", self.snapshot(dev))
        dev.link.start(leftover)

    def _closed(self, link, why):
        dev = self.devices.get(link.peer.id)
        if dev is None or dev.link is not link:
            return
        dev.link = None
        if dev.state in (REQUESTED, REQUESTED_BY_PEER):
            self._pair_failed(dev, "the device went away")
        log.info("link to %s closed: %s", dev.id, why)
        if not dev.paired:
            self.devices.pop(dev.id, None)
            self._emit("device", dict(self.snapshot(dev), gone=True))
        else:
            self._emit("device", self.snapshot(dev))

    def _packet(self, link, pkt):
        dev = self.devices.get(link.peer.id)
        if dev is None or dev.link is not link:
            return
        if pkt.type == names.T_PAIR:
            self._pair_packet(dev, pkt)
            return
        if pkt.type == names.T_IDENTITY:
            return
        if not dev.paired:
            dev.unexpected += 1
            log.info("dropped %s from unpaired %s", pkt.type, dev.id)
            if dev.unexpected > MAX_UNEXPECTED:
                link.close("an unpaired device kept sending")
            return
        handler = self.handlers.get(pkt.type)
        payload = PayloadIn(self, dev, pkt) if pkt.has_payload() else None
        if handler is None:
            self._emit("packet", {"device": dev.id, "type": pkt.type, "body": pkt.body,
                                  "payload": pkt.payload_size if payload else None})
            return
        handler(dev, pkt, payload)

    def _ping(self, dev, pkt, _payload):
        self._emit("ping", {"device": dev.id, "name": dev.peer.name if dev.peer else dev.id,
                            "message": pkt.get_str("message")})

    # ---------------------------------------------------------------- pairing
    def _pair_packet(self, dev, pkt):
        want = pkt.get_bool("pair")
        if want is None:
            return
        if not want:
            self._clear_pair_timer(dev)
            if dev.state in (REQUESTED, REQUESTED_BY_PEER):
                self._pair_failed(dev, "refused by the device" if dev.state == REQUESTED else
                                  "cancelled by the device", tell=False)
            elif dev.state == PAIRED:
                self._forget(dev, "unpaired by the device")
            return
        if dev.state == REQUESTED:
            self._paired(dev)
            return
        if dev.state == REQUESTED_BY_PEER:
            return
        ts = pkt.get_int("timestamp")
        if ts is None:
            return                            # a pairing request must carry its time
        if dev.state == PAIRED:               # the device forgot us and asks again
            self._forget(dev, "the device asked to pair again")
        if abs(ts - time.time()) > names.PAIR_CLOCK_SKEW_S:
            self._emit("pair-failed", {"device": dev.id, "name": dev.peer.name,
                                       "why": "the clocks of the two devices differ too much"})
            self._send(dev, Packet(names.T_PAIR, {"pair": False}))
            return
        dev.state = REQUESTED_BY_PEER
        dev.pair_timestamp = ts
        dev.pair_cert = dev.cert
        dev.key = certs.verification_key(self.store.cert, dev.cert, ts)
        self._start_pair_timer(dev)
        self._emit("pair-request", {"device": dev.id, "name": dev.peer.name, "type": dev.peer.type,
                                    "key": dev.key, "address": dev.address})
        self._emit("device", self.snapshot(dev))

    def request_pair(self, dev_id):
        safety.require()
        dev = self._dev(dev_id)
        if dev.state == PAIRED:
            return dev.key
        if dev.state == REQUESTED_BY_PEER:
            self.accept_pair(dev_id)
            return dev.key
        if not dev.reachable:
            raise NotReachable(dev_id)
        dev.pair_timestamp = int(time.time())
        dev.pair_cert = dev.cert
        dev.key = certs.verification_key(self.store.cert, dev.cert, dev.pair_timestamp)
        dev.state = REQUESTED
        self._start_pair_timer(dev)
        self._send(dev, Packet(names.T_PAIR, {"pair": True, "timestamp": dev.pair_timestamp}))
        self._emit("device", self.snapshot(dev))
        return dev.key

    def accept_pair(self, dev_id):
        safety.require()
        dev = self._dev(dev_id)
        if dev.state != REQUESTED_BY_PEER:
            return False
        if not dev.reachable:
            raise NotReachable(dev_id)
        if dev.pair_cert is None or certs.der(dev.pair_cert) != certs.der(dev.cert):
            self._pair_failed(dev, "the device changed during pairing")
            return False
        self._send(dev, Packet(names.T_PAIR, {"pair": True}))
        self._paired(dev)
        return True

    def reject_pair(self, dev_id):
        safety.require()
        dev = self._dev(dev_id)
        if dev.state not in (REQUESTED, REQUESTED_BY_PEER):
            return False
        self._pair_failed(dev, "cancelled here")
        return True

    def unpair(self, dev_id):
        safety.require()
        dev = self._dev(dev_id)
        if dev.state in (REQUESTED, REQUESTED_BY_PEER):
            return self.reject_pair(dev_id)
        if dev.reachable:
            self._send(dev, Packet(names.T_PAIR, {"pair": False}))
        self._forget(dev, "unpaired here")
        return True

    def _paired(self, dev):
        self._clear_pair_timer(dev)
        if dev.pair_cert is None or certs.der(dev.pair_cert) != certs.der(dev.cert):
            self._pair_failed(dev, "the device changed during pairing")
            return
        self.store.trust(dev.peer, dev.cert, dev.address)
        dev.state = PAIRED
        dev.key = None
        self._emit("paired", {"device": dev.id, "name": dev.peer.name})
        self._emit("device", self.snapshot(dev))

    def _pair_failed(self, dev, why, tell=True):
        self._clear_pair_timer(dev)
        if tell and dev.reachable:
            self._send(dev, Packet(names.T_PAIR, {"pair": False}))
        dev.state = UNPAIRED
        dev.key = None
        self._emit("pair-failed", {"device": dev.id, "name": dev.peer.name if dev.peer else dev.id, "why": why})
        self._emit("device", self.snapshot(dev))

    def _forget(self, dev, why):
        self._clear_pair_timer(dev)
        self.store.forget(dev.id)
        dev.state = UNPAIRED
        dev.key = None
        self._emit("unpaired", {"device": dev.id, "name": dev.peer.name if dev.peer else dev.id, "why": why})
        if dev.reachable:
            self._emit("device", self.snapshot(dev))
        else:
            self.devices.pop(dev.id, None)
            self._emit("device", dict(self.snapshot(dev), gone=True))

    def _start_pair_timer(self, dev):
        self._clear_pair_timer(dev)
        dev.pair_timer = GLib.timeout_add(int(self.pair_timeout * 1000), self._pair_timed_out, dev)

    def _clear_pair_timer(self, dev):
        if dev.pair_timer:
            GLib.source_remove(dev.pair_timer)
            dev.pair_timer = None

    def _pair_timed_out(self, dev):
        dev.pair_timer = None
        if dev.state in (REQUESTED, REQUESTED_BY_PEER):
            self._pair_failed(dev, "timed out")
        return False

    # ---------------------------------------------------------------- sending
    def send(self, dev_id, ptype, body=None, payload=None, on_done=None, on_progress=None):
        """Send a packet to a paired, reachable device. `payload`: a file path or bytes.
        Returns the Upload (or None without a payload)."""
        safety.require()
        dev = self._dev(dev_id)
        if not dev.paired:
            raise PermissionError("not paired")
        if not dev.reachable:
            raise NotReachable(dev_id)
        pkt = Packet(ptype, body)
        if payload is None:
            self._send(dev, pkt)
            return None
        up = Upload(self.bind, dev.address, payload, self.store.pinned(dev.id), self.lan.gcert,
                    on_done=self._transfer_done(on_done), on_progress=on_progress, timeout=self.payload_timeout)
        self.transfers.add(up)
        port = up.open()
        if not port:
            return up
        pkt.payload_size, pkt.transfer = up.size, {"port": port}
        self._send(dev, pkt)
        return up

    def ping(self, dev_id, message=None):
        return self.send(dev_id, names.T_PING, {"message": message} if message else {})

    def _send(self, dev, pkt):
        return bool(dev.link) and dev.link.send(pkt)

    def _transfer_done(self, on_done):
        def done(t, ok, why):
            self.transfers.discard(t)
            if on_done:
                on_done(t, ok, why)
        return done

    # ---------------------------------------------------------------- reading
    def _dev(self, dev_id):
        dev = self.devices.get(dev_id)
        if dev is None:
            raise KeyError(dev_id)
        return dev

    def snapshot(self, dev):
        peer = dev.peer
        stored = self.store.devices.get(dev.id, {})
        snap = {"id": dev.id, "name": peer.name if peer else stored.get("name", dev.id[:8]),
                "type": peer.type if peer else stored.get("type", "phone"),
                "state": dev.state, "paired": dev.paired, "reachable": dev.reachable,
                "address": dev.address, "protocol": peer.protocol if peer else stored.get("protocol"),
                "incoming": peer.incoming if peer else [], "outgoing": peer.outgoing if peer else [],
                "fingerprint": certs.fingerprint(dev.cert) if dev.cert else None}
        if dev.state in (REQUESTED, REQUESTED_BY_PEER):
            snap["key"] = dev.key
        return snap

    def list(self):
        return [self.snapshot(d) for d in sorted(self.devices.values(), key=lambda d: d.id)]

    def status(self):
        return {"id": self.store.device_id, "name": self.store.name, "port": self.lan.tcp_port,
                "running": self.running, "fingerprint": certs.fingerprint(self.store.cert),
                "devices": self.list(), "notes": list(self.store.notes)}

    # ---------------------------------------------------------------- events
    def _note(self, kind, **kw):
        if kind == "cert-changed":
            self._emit("cert-changed", kw)
        else:
            self._emit("note", dict(kw, kind=kind))

    def _emit(self, kind, info):
        try:
            self.on_event(kind, info)
        except Exception:
            log.exception("event handler failed for %s", kind)


def _closed_quietly(stream, res):
    try:
        stream.close_finish(res)
    except GLib.Error:
        pass


def free_name(folder, name):
    """`name` in `folder`, or `name (2)`, `name (3)` ... when taken."""
    stem, ext = os.path.splitext(name)
    cand, n = name, 1
    while os.path.lexists(os.path.join(folder, cand)) or os.path.lexists(os.path.join(folder, cand + ".part")):
        n += 1
        cand = "%s (%d)%s" % (stem, n, ext)
    return os.path.join(folder, cand)
