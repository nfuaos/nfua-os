"""Payloads: the bytes that follow a packet (a file, a notification icon) on their own TLS connection.

The sender listens on a free port in 1739-1764 and names it in the packet; the receiver connects,
and TLS runs the usual way round (TCP server = TLS server). Both sides check that the other shows
the certificate pinned at pairing; nothing else is accepted. The receiver takes exactly the
declared number of bytes: fewer is a failed transfer, more is cut off.
"""
import logging
import os

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from .. import safety   # noqa: E402
from . import names   # noqa: E402
from .link import Writer, tls_der   # noqa: E402

log = logging.getLogger("nfua-phonelink.payload")
CHUNK = 256 * 1024


class Transfer:
    """Common end of an upload or download: `on_done(transfer, ok, why)`, `on_progress(done, total)`."""

    def __init__(self, size, pinned, gcert, on_done=None, on_progress=None, timeout=names.PAYLOAD_ACCEPT_TIMEOUT_S):
        self.size = size
        self.pinned = pinned
        self.gcert = gcert
        self.on_done = on_done or (lambda t, ok, why: None)
        self.on_progress = on_progress or (lambda done, total: None)
        self.timeout = timeout
        self.cancel = Gio.Cancellable()
        self.timer = None
        self.tls = None
        self.done_bytes = 0
        self.finished = False
        self.ok = None
        self.why = None
        self.mismatch = False

    def _deadline(self, seconds):
        self._clear()
        self.timer = GLib.timeout_add(int(seconds * 1000), self._timed_out)

    def _clear(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None

    def _timed_out(self):
        self.timer = None
        self.finish(False, "timed out")
        return False

    def _accept_cert(self, _tls, gcert, _errors):
        ok = tls_der(gcert) == self.pinned
        self.mismatch = not ok
        return ok

    def abort(self, why="cancelled"):
        self.finish(False, why)

    def finish(self, ok, why=None):
        if self.finished:
            return
        self.finished = True
        self.ok, self.why = ok, why
        self._clear()
        if not ok:
            self.cancel.cancel()
        self._cleanup(ok)
        if self.tls is not None:
            self.tls.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
        try:
            self.on_done(self, ok, why)
        except Exception:
            log.exception("transfer on_done failed")

    def _cleanup(self, ok):
        pass


def _closed_quietly(stream, res):
    try:
        stream.close_finish(res)
    except GLib.Error:
        pass


# ---------------------------------------------------------------- sending
class Upload(Transfer):
    """Offer `source` (a path or bytes) to the device at `peer_address`."""

    def __init__(self, bind, peer_address, source, pinned, gcert, **kw):
        if isinstance(source, (bytes, bytearray)):
            self.data, self.path = bytes(source), None
            size = len(self.data)
        else:
            self.data, self.path = None, source
            size = os.path.getsize(source)
        super().__init__(size, pinned, gcert, **kw)
        self.bind = bind
        self.peer_address = peer_address
        self.listener = None
        self.port = 0
        self.src = None

    def open(self):
        """Listen on a free payload port; return it (0 when none is free)."""
        for port in range(names.PAYLOAD_MIN, names.PAYLOAD_MAX + 1):
            lst = Gio.SocketListener.new()
            try:
                lst.add_address(Gio.InetSocketAddress.new_from_string(self.bind, port),
                                Gio.SocketType.STREAM, Gio.SocketProtocol.TCP, None)
            except GLib.Error:
                lst.close()
                continue
            self.listener, self.port = lst, port
            break
        if not self.port:
            self.finish(False, "no free payload port")
            return 0
        self._deadline(self.timeout)
        self.listener.accept_async(self.cancel, self._accepted)
        return self.port

    def _accepted(self, lst, res):
        try:
            conn, _src = lst.accept_finish(res)
        except GLib.Error as e:
            self.finish(False, "accept: %s" % e.message)
            return
        if self.finished:
            conn.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            return
        try:
            addr = conn.get_remote_address().get_address().to_string()
        except GLib.Error:
            addr = None
        if addr != self.peer_address:
            # Someone else knocked on the port: turn them away, keep waiting for the device.
            conn.close_async(GLib.PRIORITY_DEFAULT, None, _closed_quietly)
            self.listener.accept_async(self.cancel, self._accepted)
            return
        self.listener.close()
        self.listener = None
        tls = Gio.TlsServerConnection.new(conn, self.gcert)
        tls.props.authentication_mode = Gio.TlsAuthenticationMode.REQUIRED
        tls.set_require_close_notify(False)
        tls.connect("accept-certificate", self._accept_cert)
        self.tls = tls
        tls.handshake_async(GLib.PRIORITY_DEFAULT, self.cancel, self._handshaken)

    def _handshaken(self, tls, res):
        try:
            tls.handshake_finish(res)
        except GLib.Error as e:
            self.finish(False, "certificate differs from the paired one" if self.mismatch else "TLS: %s" % e.message)
            return
        if self.path is not None:
            try:
                self.src = open(self.path, "rb")
            except OSError as e:
                self.finish(False, "open: %s" % e.strerror)
                return
        self._deadline(self.timeout)
        self._send_next()

    def _send_next(self):
        if self.finished:
            return
        if self.done_bytes >= self.size:
            self.tls.close_async(GLib.PRIORITY_DEFAULT, None, self._closed)
            return
        n = min(CHUNK, self.size - self.done_bytes)
        if self.data is not None:
            chunk = self.data[self.done_bytes:self.done_bytes + n]
        else:
            try:
                chunk = self.src.read(n)
            except OSError as e:
                self.finish(False, "read: %s" % e.strerror)
                return
        if not chunk:
            self.finish(False, "file got shorter while sending")
            return
        n = len(chunk)
        Writer(self.tls.get_output_stream(), chunk, self.cancel, lambda err: self._sent(err, n))

    def _sent(self, err, n):
        if self.finished:
            return
        if err is not None:
            self.finish(False, "send: %s" % err.message)
            return
        self.done_bytes += n
        self._deadline(self.timeout)
        self.on_progress(self.done_bytes, self.size)
        self._send_next()

    def _closed(self, tls, res):
        try:
            tls.close_finish(res)
        except GLib.Error:
            pass
        self.tls = None                   # closed already
        self.finish(True)

    def _cleanup(self, ok):
        if self.src is not None:
            self.src.close()
            self.src = None
        if self.listener is not None:
            self.listener.close()
            self.listener = None


# ---------------------------------------------------------------- receiving
class FileSink:
    """Writes into `<path>.part` (0600 while incomplete) and renames it to `path` when all bytes came."""

    def __init__(self, path):
        self.path = path
        self.part = path + ".part"
        safety.check_write(self.part)
        safety.check_write(path)
        fd = os.open(self.part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self.f = os.fdopen(fd, "wb")

    def write(self, data):
        self.f.write(data)

    def close(self, ok):
        try:
            self.f.close()
        except OSError:
            ok = False
        if ok:
            if os.path.exists(self.path):          # never overwrite: the caller picked a free name
                ok = False
            else:
                os.chmod(self.part, 0o644)
                os.rename(self.part, self.path)
        if not ok:
            try:
                os.unlink(self.part)
            except OSError:
                pass
        return ok


class MemorySink:
    def __init__(self, limit):
        self.limit = limit
        self.data = bytearray()

    def write(self, data):
        if len(self.data) + len(data) > self.limit:
            raise OSError("payload larger than %d bytes" % self.limit)
        self.data += data

    def close(self, ok):
        return ok


class Download(Transfer):
    def __init__(self, address, port, size, sink, pinned, gcert, **kw):
        super().__init__(size, pinned, gcert, **kw)
        self.address = address
        self.port = port
        self.sink = sink

    def start(self):
        client = Gio.SocketClient.new()
        client.set_enable_proxy(False)
        client.set_timeout(int(names.IDENTITY_TIMEOUT_S))
        self._deadline(self.timeout)
        client.connect_async(Gio.InetSocketAddress.new_from_string(self.address, self.port), self.cancel,
                             self._connected)
        return self

    def _connected(self, client, res):
        try:
            conn = client.connect_finish(res)
        except GLib.Error as e:
            self.finish(False, "connect: %s" % e.message)
            return
        conn.get_socket().set_timeout(0)          # our own deadline watches the transfer
        tls = Gio.TlsClientConnection.new(conn, None)
        tls.set_certificate(self.gcert)
        tls.set_require_close_notify(False)
        tls.connect("accept-certificate", self._accept_cert)
        self.tls = tls
        tls.handshake_async(GLib.PRIORITY_DEFAULT, self.cancel, self._handshaken)

    def _handshaken(self, tls, res):
        try:
            tls.handshake_finish(res)
        except GLib.Error as e:
            self.finish(False, "certificate differs from the paired one" if self.mismatch else "TLS: %s" % e.message)
            return
        if self.size == 0:
            self.finish(True)
            return
        self._read()

    def _read(self):
        n = min(CHUNK, self.size - self.done_bytes)
        self.tls.get_input_stream().read_bytes_async(n, GLib.PRIORITY_DEFAULT, self.cancel, self._got)

    def _got(self, stream, res):
        try:
            data = stream.read_bytes_finish(res).get_data()
        except GLib.Error as e:
            if not self.finished:
                self.finish(False, "read: %s" % e.message)
            return
        if self.finished:
            return
        if not data:
            self.finish(False, "the device sent %d of %d bytes" % (self.done_bytes, self.size))
            return
        try:
            self.sink.write(data)
        except OSError as e:
            self.finish(False, "write: %s" % (e.strerror or e))
            return
        self.done_bytes += len(data)
        self._deadline(self.timeout)
        self.on_progress(self.done_bytes, self.size)
        if self.done_bytes >= self.size:
            self.finish(True)
        else:
            self._read()

    def finish(self, ok, why=None):
        if self.finished:
            return
        try:
            closed_ok = self.sink.close(ok)
        except OSError as e:
            closed_ok, why = False, why or "save: %s" % (e.strerror or e)
        if ok and not closed_ok:
            ok, why = False, why or "could not keep the file"
        super().finish(ok, why)
