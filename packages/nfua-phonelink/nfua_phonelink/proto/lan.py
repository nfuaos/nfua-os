"""Finding phones on the local network and opening verified TLS links to them.

Discovery: our identity goes out as a UDP datagram to port 1716 (broadcast, plus the last known
address of every paired phone); a phone that hears it opens TCP to us, and we do the same when we
hear a phone. The side that opened TCP sends its identity in plain text first, then TLS starts
with the roles turned round (TCP client = TLS server). Inside TLS both sides send their identity
again; only that one is trusted, and it must match the first one and the certificate's name.

A paired phone's certificate is pinned: any other certificate under its id is refused during the
handshake. A phone that is not paired gets a link too, but the engine passes nothing but pairing
packets from it.
"""
import errno
import fcntl
import logging
import socket
import struct
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from . import certs, identity, names   # noqa: E402
from .link import Writer, peer_der, tls_der   # noqa: E402
from .packet import BadPacket, Packet   # noqa: E402

log = logging.getLogger("nfua-phonelink.lan")

SIOCGIFFLAGS, SIOCGIFBRDADDR = 0x8913, 0x8919
IFF_UP, IFF_BROADCAST, IFF_LOOPBACK = 0x1, 0x2, 0x8


def broadcast_addresses():
    """255.255.255.255 plus the broadcast address of every IPv4 interface that is up."""
    out = ["255.255.255.255"]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _idx, name in socket.if_nameindex():
            ifr = struct.pack("16sh14x", name.encode()[:15], 0)
            try:
                flags = struct.unpack("16sh14x", fcntl.ioctl(s, SIOCGIFFLAGS, ifr))[1]
                if not flags & IFF_UP or not flags & IFF_BROADCAST or flags & IFF_LOOPBACK:
                    continue
                res = fcntl.ioctl(s, SIOCGIFBRDADDR, struct.pack("16s16x", name.encode()[:15]))
                addr = socket.inet_ntoa(res[20:24])
            except OSError:
                continue
            if addr not in out and addr != "0.0.0.0":
                out.append(addr)
    finally:
        s.close()
    return out


class RateLimit:
    def __init__(self, gap=names.RATE_LIMIT_S, size=1024):
        self.gap, self.size, self.last = gap, size, {}

    def hit(self, key):
        now = time.monotonic()
        if len(self.last) > self.size:
            self.last = {k: v for k, v in self.last.items() if v + self.gap > now}
            if len(self.last) > self.size:
                return True
        t = self.last.get(key)
        if t is not None and t + self.gap > now:
            return True
        self.last[key] = now
        return False


class Handshake:
    """One connection on its way to a verified link."""

    def __init__(self, lan, conn, address, outgoing):
        self.lan = lan
        self.conn = conn
        self.address = address
        self.outgoing = outgoing          # True: we opened TCP (we are the TLS server)
        self.cancel = Gio.Cancellable()
        self.timer = None
        self.tls = None
        self.peer = None                  # identity before TLS
        self.buf = b""
        self.cert = None
        self.done = False
        self.mismatch = False

    def deadline(self, seconds):
        self.clear_timer()
        self.timer = GLib.timeout_add(int(seconds * 1000), self._timeout)

    def clear_timer(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None

    def _timeout(self):
        self.timer = None
        self.fail("timed out")
        return False

    def fail(self, why):
        if self.done:
            return
        self.done = True
        self.clear_timer()
        self.cancel.cancel()
        log.info("handshake with %s failed: %s", self.address, why)
        stream = self.tls if self.tls is not None else self.conn
        if stream is not None:
            stream.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
        self.lan._handshake_over(self, why)

    def finish(self, peer, cert, leftover):
        self.done = True
        self.clear_timer()
        self.lan._handshake_over(self, None)
        self.lan.on_verified(self.tls, self.address, peer, cert, leftover)


class Lan:
    def __init__(self, me, store, on_verified, *, bind="0.0.0.0", targets=None, allow_loopback=False,
                 udp_port=names.UDP_PORT, is_connected=lambda dev_id: False,
                 unpaired_links=lambda: 0, on_note=lambda kind, **kw: None,
                 identity_timeout=names.IDENTITY_TIMEOUT_S, handshake_timeout=names.HANDSHAKE_TIMEOUT_S):
        self.me = me                      # callable -> identity.Me
        self.store = store
        self.on_verified = on_verified    # (tls, address, peer, cert, leftover)
        self.bind = bind
        self.targets = targets            # None = broadcast addresses; a list for tests
        self.allow_loopback = allow_loopback
        self.udp_port = udp_port
        self.is_connected = is_connected
        self.unpaired_links = unpaired_links
        self.on_note = on_note
        self.identity_timeout = identity_timeout
        self.handshake_timeout = handshake_timeout
        self.udp = None
        self.udp_watch = None
        self.service = None
        self.tcp_port = 0
        self.pending = set()
        self.by_ip = RateLimit()
        self.by_id = RateLimit()
        self.gcert = None
        self.running = False

    # ---- start / stop ----
    def start(self):
        self.gcert = Gio.TlsCertificate.new_from_pem((self.store.cert_pem + self.store.key_pem).decode(), -1)
        self.service = Gio.SocketService.new()
        for port in range(names.TCP_MIN, names.TCP_MAX + 1):
            try:
                self.service.add_address(Gio.InetSocketAddress.new_from_string(self.bind, port),
                                         Gio.SocketType.STREAM, Gio.SocketProtocol.TCP, None)
            except GLib.Error:
                continue
            self.tcp_port = port
            break
        if not self.tcp_port:
            self.on_note("no-port")
            raise OSError(errno.EADDRINUSE, "no free TCP port in %d-%d" % (names.TCP_MIN, names.TCP_MAX))
        self.service.connect("incoming", self._incoming)
        self.service.start()
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            self.udp.bind((self.bind, self.udp_port))
            self.udp.setblocking(False)
            self.udp_watch = GLib.io_add_watch(self.udp.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self._udp_in)
        except OSError as e:
            # Another program holds the port: we can still announce ourselves, not hear others.
            self.on_note("udp-busy", error=str(e))
            self.udp.close()
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.udp.bind((self.bind, 0))
            self.udp.setblocking(False)
        self.running = True
        self.announce()

    def stop(self):
        self.running = False
        for h in list(self.pending):
            h.fail("stopping")
        if self.udp_watch:
            GLib.source_remove(self.udp_watch)
            self.udp_watch = None
        if self.udp:
            self.udp.close()
            self.udp = None
        if self.service:
            self.service.stop()
            self.service.close()
            self.service = None

    # ---- announcing ourselves ----
    def announce(self, extra=()):
        """Send our identity to every target (broadcast or the test list) and to `extra`."""
        if not self.running or not self.udp:
            return 0
        data = self.me().udp_identity(self.tcp_port).to_bytes()
        dests = list(self.targets) if self.targets is not None else broadcast_addresses()
        for a in extra:
            if a and a not in dests:
                dests.append(a)
        sent = 0
        for addr in dests:
            try:
                self.udp.sendto(data, (addr, self.udp_port))
                sent += 1
            except OSError as e:
                log.debug("announce to %s: %s", addr, e)
        return sent

    # ---- someone announced themselves: we open TCP ----
    def _udp_in(self, _fd, _cond):
        for _ in range(64):
            try:
                data, (addr, _port) = self.udp.recvfrom(names.MAX_IDENTITY + 1)
            except BlockingIOError:
                break
            except OSError as e:
                log.debug("udp: %s", e)
                break
            self._datagram(data, addr)
        return True

    def _datagram(self, data, addr):
        if len(data) > names.MAX_IDENTITY or not identity.address_allowed(addr, self.allow_loopback):
            return
        if self.by_ip.hit(addr):
            return
        try:
            peer = identity.Peer.from_packet(Packet.parse(data, names.MAX_IDENTITY), need_name=False)
        except (BadPacket, identity.BadIdentity):
            return
        self._dial(addr, peer.tcp_port, peer)

    def discovered(self, addr, port, dev_id, protocol, name=""):
        """A device found by mDNS: the same checks as an announcement, then TCP to it.
        Returns True when a connection was started."""
        if not self.running or not identity.address_allowed(addr, self.allow_loopback):
            return False
        if not identity.valid_id(dev_id):
            return False
        peer = identity.Peer()
        peer.id, peer.name, peer.type, peer.protocol = dev_id, identity.filter_name(name), "phone", protocol
        peer.incoming = peer.outgoing = []
        peer.tcp_port, peer.target_id, peer.target_protocol = port, None, None
        if self.by_ip.hit(addr):
            return False
        return self._dial(addr, port, peer)

    def _dial(self, addr, port, peer):
        if peer.id == self.store.device_id:
            return False
        if peer.protocol < names.PROTOCOL_VERSION:
            self.on_note("old-protocol", device=peer.id, name=peer.name, protocol=peer.protocol)
            return False
        if port is None or not names.TCP_MIN <= port <= names.TCP_MAX:
            return False
        if self.by_id.hit(peer.id) or self.is_connected(peer.id) or self._downgrade(peer):
            return False
        if not self.store.is_trusted(peer.id) and self.unpaired_links() + len(self.pending) >= names.MAX_UNPAIRED:
            return False
        self.connect_to(addr, port, peer)
        return True

    def connect_to(self, addr, port, peer):
        client = Gio.SocketClient.new()
        client.set_enable_proxy(False)
        client.set_timeout(int(self.identity_timeout))
        h = Handshake(self, None, addr, outgoing=True)
        h.peer = peer
        self.pending.add(h)
        h.deadline(self.handshake_timeout)
        client.connect_async(Gio.InetSocketAddress.new_from_string(addr, port), h.cancel,
                             self._connected, h)

    def _connected(self, client, res, h):
        try:
            h.conn = client.connect_finish(res)
        except GLib.Error as e:
            h.fail("connect: %s" % e.message)
            if self.running and self.udp:
                try:                      # let them connect to us instead
                    self.udp.sendto(self.me().udp_identity(self.tcp_port).to_bytes(), (h.address, self.udp_port))
                except OSError:
                    pass
            return
        if h.done:
            h.conn.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            return
        # The connect timeout would stay on the socket and end an idle link: links have none.
        h.conn.get_socket().set_timeout(0)
        _keepalive(h.conn)
        data = self.me().connection_identity(h.peer.id, h.peer.protocol).to_bytes()
        Writer(h.conn.get_output_stream(), data, h.cancel, lambda err: self._sent_identity(err, h))

    def _sent_identity(self, err, h):
        if err is not None:
            h.fail("send identity: %s" % err.message)
            return
        if h.done:
            return
        tls = Gio.TlsServerConnection.new(h.conn, self.gcert)
        tls.props.authentication_mode = Gio.TlsAuthenticationMode.REQUIRED
        self._start_tls(h, tls)

    # ---- someone opened TCP to us ----
    def _incoming(self, _service, conn, _source):
        try:
            addr = conn.get_remote_address().get_address().to_string()
        except GLib.Error:
            conn.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            return True
        if not identity.address_allowed(addr, self.allow_loopback) or self.by_ip.hit(addr) or \
                len(self.pending) >= names.MAX_UNPAIRED * 2:
            conn.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            return True
        _keepalive(conn)
        h = Handshake(self, conn, addr, outgoing=False)
        self.pending.add(h)
        h.deadline(self.identity_timeout)
        self._read_plain(h)
        return True

    def _read_plain(self, h):
        h.conn.get_input_stream().read_bytes_async(names.MAX_IDENTITY + 1, GLib.PRIORITY_DEFAULT, h.cancel,
                                                   self._plain_in, h)

    def _plain_in(self, stream, res, h):
        try:
            data = stream.read_bytes_finish(res).get_data()
        except GLib.Error as e:
            h.fail("read identity: %s" % e.message)
            return
        if h.done:
            return
        if not data:
            h.fail("closed before its identity")
            return
        h.buf += data
        nl = h.buf.find(b"\n")
        if nl < 0:
            if len(h.buf) > names.MAX_IDENTITY:
                h.fail("identity too long")
            else:
                self._read_plain(h)
            return
        if nl > names.MAX_IDENTITY or h.buf[nl + 1:]:
            # Nothing may follow the identity before TLS (the other side waits for us).
            h.fail("identity too long" if nl > names.MAX_IDENTITY else "data after the identity")
            return
        try:
            peer = identity.Peer.from_packet(Packet.parse(h.buf[:nl], names.MAX_IDENTITY), need_name=False)
        except (BadPacket, identity.BadIdentity) as e:
            h.fail("bad identity: %s" % e)
            return
        h.buf = b""
        h.peer = peer
        why = None
        if peer.id == self.store.device_id:
            why = "our own id"
        elif peer.target_id is not None and peer.target_id != self.store.device_id:
            why = "meant for another device"
        elif peer.target_protocol is not None and peer.target_protocol != names.PROTOCOL_VERSION:
            why = "meant for another protocol version"
        elif peer.protocol < names.PROTOCOL_VERSION:
            self.on_note("old-protocol", device=peer.id, name=peer.name, protocol=peer.protocol)
            why = "protocol too old"
        elif self._downgrade(peer):
            why = "protocol downgrade"
        elif not self.store.is_trusted(peer.id) and self.unpaired_links() >= names.MAX_UNPAIRED:
            why = "too many unpaired devices"
        if why:
            h.fail(why)
            return
        h.deadline(self.handshake_timeout)
        tls = Gio.TlsClientConnection.new(h.conn, None)
        tls.set_certificate(self.gcert)
        self._start_tls(h, tls)

    # ---- TLS, both roles ----
    def _start_tls(self, h, tls):
        h.tls = tls
        tls.set_require_close_notify(False)
        tls.connect("accept-certificate", self._accept_cert, h)
        tls.handshake_async(GLib.PRIORITY_DEFAULT, h.cancel, self._handshaken, h)

    def _accept_cert(self, _tls, gcert, _errors, h):
        """Self-signed certificates are the rule here; a paired id must show its pinned one."""
        pinned = self.store.pinned(h.peer.id)
        if pinned is None:
            return True
        ok = tls_der(gcert) == pinned
        if not ok:
            h.mismatch = True
        return ok

    def _handshaken(self, tls, res, h):
        try:
            tls.handshake_finish(res)
        except GLib.Error as e:
            if h.mismatch:
                self.on_note("cert-changed", device=h.peer.id, name=h.peer.name, address=h.address)
                h.fail("certificate differs from the paired one")
            else:
                h.fail("TLS: %s" % e.message)
            return
        if h.done:
            return
        der = peer_der(tls)
        try:
            cert = certs.load(der) if der else None
        except ValueError:
            cert = None
        if cert is None:
            h.fail("no certificate")
            return
        if certs.common_name(cert) != h.peer.id:
            h.fail("certificate name differs from the device id")
            return
        pinned = self.store.pinned(h.peer.id)
        if pinned is not None and der != pinned:
            self.on_note("cert-changed", device=h.peer.id, name=h.peer.name, address=h.address)
            h.fail("certificate differs from the paired one")
            return
        h.cert = cert
        data = self.me().identity().to_bytes()
        Writer(tls.get_output_stream(), data, h.cancel, lambda err: self._sent_secure(err, h))
        h.buf = b""
        self._read_secure(h)

    def _sent_secure(self, err, h):
        if err is not None and not h.done:
            h.fail("send identity over TLS: %s" % err.message)

    def _read_secure(self, h):
        h.tls.get_input_stream().read_bytes_async(names.MAX_IDENTITY + 1, GLib.PRIORITY_DEFAULT, h.cancel,
                                                  self._secure_in, h)

    def _secure_in(self, stream, res, h):
        try:
            data = stream.read_bytes_finish(res).get_data()
        except GLib.Error as e:
            h.fail("read identity over TLS: %s" % e.message)
            return
        if h.done:
            return
        if not data:
            h.fail("closed before its identity over TLS")
            return
        h.buf += data
        nl = h.buf.find(b"\n")
        if nl < 0:
            if len(h.buf) > names.MAX_IDENTITY:
                h.fail("identity too long")
            else:
                self._read_secure(h)
            return
        if nl > names.MAX_IDENTITY:
            h.fail("identity too long")
            return
        line, leftover = h.buf[:nl], h.buf[nl + 1:]
        try:
            peer = identity.Peer.from_packet(Packet.parse(line, names.MAX_IDENTITY), need_name=True)
        except (BadPacket, identity.BadIdentity) as e:
            h.fail("bad identity over TLS: %s" % e)
            return
        if peer.id != h.peer.id:
            h.fail("device id changed during the handshake")
            return
        if peer.protocol != h.peer.protocol:
            h.fail("protocol version changed during the handshake")
            return
        h.finish(peer, h.cert, leftover)

    def _handshake_over(self, h, why):
        self.pending.discard(h)

    def _downgrade(self, peer):
        d = self.store.devices.get(peer.id)
        return bool(d) and peer.protocol < d.get("protocol", 0)


def _closed_quietly(stream, res):
    try:
        stream.close_finish(res)
    except GLib.Error:
        pass


def _keepalive(conn):
    try:
        s = conn.get_socket()
        s.set_keepalive(True)
        for opt, val in ((socket.TCP_KEEPIDLE, 30), (socket.TCP_KEEPINTVL, 10), (socket.TCP_KEEPCNT, 3),
                         (getattr(socket, "TCP_USER_TIMEOUT", 18), 60000)):
            s.set_option(socket.IPPROTO_TCP, opt, val)
    except (GLib.Error, AttributeError, TypeError):
        pass
