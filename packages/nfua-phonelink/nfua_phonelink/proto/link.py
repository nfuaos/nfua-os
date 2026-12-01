"""A live TLS link to one device: reads packet lines, queues writes. GLib main loop, no threads."""
import logging

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from . import names   # noqa: E402
from .packet import BadPacket, LineBuffer, Packet   # noqa: E402

log = logging.getLogger("nfua-phonelink.link")
READ_CHUNK = 64 * 1024


def peer_der(tls):
    """DER bytes of the peer certificate of a Gio TLS connection (or None)."""
    c = tls.get_peer_certificate()
    return tls_der(c) if c is not None else None


def tls_der(gcert):
    data = gcert.props.certificate
    if data is None:
        return None
    return bytes(data.data) if hasattr(data, "data") else bytes(data)


class Writer:
    """Write all of `data` to a Gio output stream asynchronously, then call on_done(error_or_None).

    PyGObject's write_all_async does not keep the Python buffer alive for the whole operation:
    when the socket is full, the rest would be written from freed memory. GLib.Bytes is
    reference-counted and held by the operation itself, so every write goes through it.
    """

    def __init__(self, stream, data, cancellable, on_done):
        self.stream, self.cancel, self.on_done = stream, cancellable, on_done
        self.data = GLib.Bytes.new(bytes(data))
        self.size = self.data.get_size()
        self.offset = 0
        self._next()

    def _next(self):
        if self.offset >= self.size:
            self.on_done(None)
            return
        piece = self.data if self.offset == 0 else GLib.Bytes.new_from_bytes(self.data, self.offset,
                                                                            self.size - self.offset)
        self.stream.write_bytes_async(piece, GLib.PRIORITY_DEFAULT, self.cancel, self._wrote, piece)

    def _wrote(self, stream, res, _piece):
        try:
            n = stream.write_bytes_finish(res)
        except GLib.Error as e:
            self.on_done(e)
            return
        if n <= 0:
            self.on_done(GLib.Error("nothing written"))
            return
        self.offset += n
        self._next()


class Link:
    """`on_packet(link, packet)`, `on_closed(link, why)` run on the main loop."""

    def __init__(self, tls, address, peer, cert, on_packet, on_closed, limit=names.MAX_LINE):
        self.tls = tls
        self.address = address
        self.peer = peer                  # identity.Peer (the identity sent inside TLS)
        self.cert = cert                  # their certificate (cryptography object)
        self.on_packet = on_packet
        self.on_closed = on_closed
        self.lines = LineBuffer(limit, strict=False)
        self.cancel = Gio.Cancellable()
        self.queue = []
        self.writing = False
        self.closed = False
        self.why = None
        self.bad = 0
        self.inp = tls.get_input_stream()
        self.out = tls.get_output_stream()

    def start(self, leftover=b""):
        if leftover:
            self._feed(leftover)
        if not self.closed:
            self._read()

    # ---- reading ----
    def _read(self):
        self.inp.read_bytes_async(READ_CHUNK, GLib.PRIORITY_DEFAULT, self.cancel, self._read_done, None)

    def _read_done(self, stream, res, _data):
        try:
            data = stream.read_bytes_finish(res).get_data()
        except GLib.Error as e:
            if not self.closed:
                self.close("read: %s" % e.message)
            return
        if self.closed:
            return
        if not data:
            self.close("closed by the device")
            return
        self._feed(data)
        if not self.closed:
            self._read()

    def _feed(self, data):
        for line in self.lines.feed(data):
            try:
                pkt = Packet.parse(line)
            except BadPacket as e:
                self.bad += 1
                log.warning("bad packet from %s: %s", self.peer.id, e)
                if self.bad > 50:
                    self.close("too many bad packets")
                    return
                continue
            try:
                self.on_packet(self, pkt)
            except Exception:                   # a handler bug never ends the link or the loop
                log.exception("packet handler failed for %s", pkt.type)
            if self.closed:
                return

    # ---- writing ----
    def send(self, pkt):
        if self.closed:
            return False
        self.queue.append(pkt.to_bytes() if isinstance(pkt, Packet) else pkt)
        if not self.writing:
            self._write_next()
        return True

    def _write_next(self):
        if self.closed or not self.queue:
            self.writing = False
            return
        self.writing = True
        Writer(self.out, self.queue.pop(0), self.cancel, self._write_done)

    def _write_done(self, err):
        if err is not None:
            self.writing = False
            if not self.closed:
                self.close("write: %s" % err.message)
            return
        self._write_next()

    # ---- end ----
    def close(self, why="closed", notify=True):
        if self.closed:
            return
        self.closed = True
        self.why = why
        self.queue.clear()
        self.cancel.cancel()
        try:
            self.tls.close_async(GLib.PRIORITY_DEFAULT, None, _close_done, None)
        except GLib.Error:
            pass
        if notify:
            try:
                self.on_closed(self, why)
            except Exception:
                log.exception("on_closed failed")


def _close_done(stream, res, _data):
    try:
        stream.close_finish(res)
    except GLib.Error:
        pass
