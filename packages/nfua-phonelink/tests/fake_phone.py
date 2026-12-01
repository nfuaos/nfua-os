"""A stand-in phone for the tests, written apart from the client on purpose.

It uses Python's own ssl module (OpenSSL, TLS 1.2 at most, as the Android app does) and plain
blocking sockets in threads, and follows the Android app's order of things: the side that hears a
UDP identity opens TCP and sends its identity with the target fields, TLS runs with the roles
turned round, then both sides send their identity again inside TLS. Knobs let a test make it
misbehave (another certificate, a different id inside TLS, an old protocol, junk before TLS ...).

Nothing here touches anything outside the test's own network namespace and work folder.
"""
import datetime
import json
import os
import queue
import socket
import ssl
import threading
import time
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

UDP_PORT = 1716
TYPE_PREFIX = "kdeconnect."


def make_cert(cn, kind="ec"):
    key = ec.generate_private_key(ec.SECP256R1()) if kind == "ec" else rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=365))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA512() if kind == "ec" else hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()),
            cert.public_bytes(serialization.Encoding.DER))


def spki_of_der(der):
    c = x509.load_der_x509_certificate(der)
    return c.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def android_key(my_der, their_der, ts):
    """The verification key as the Android app computes it (sorted unsigned, larger first)."""
    import hashlib
    a, b = spki_of_der(my_der), spki_of_der(their_der)
    cat = b + a if a < b else a + b
    return hashlib.sha256(cat + str(ts).encode()).hexdigest()[:8].upper()


class Future:
    def __init__(self, fn, *args, **kw):
        self.result = self.error = None
        self.done = threading.Event()
        threading.Thread(target=self._run, args=(fn, args, kw), daemon=True).start()

    def _run(self, fn, args, kw):
        try:
            self.result = fn(*args, **kw)
        except BaseException as e:            # the test reads it
            self.error = e
        finally:
            self.done.set()

    def ready(self):
        return self.done.is_set()


def read_line(sock, limit=1 << 20):
    buf = b""
    while not buf.endswith(b"\n"):
        c = sock.recv(1)
        if not c:
            raise ConnectionError("closed")
        buf += c
        if len(buf) > limit:
            raise ValueError("line too long")
    return buf


class Phone:
    def __init__(self, work, ip="127.0.0.2", pc_ip="127.0.0.1", device_id=None, name="Test Phone",
                 protocol=8, key="ec", cn=None, cert=None):
        self.work, self.ip, self.pc_ip = work, ip, pc_ip
        self.id = device_id or str(uuid.uuid4()).replace("-", "_")
        self.name, self.protocol = name, protocol
        if cert:
            self.cert_pem, self.key_pem, self.cert_der = cert
        else:
            self.cert_pem, self.key_pem, self.cert_der = make_cert(cn or self.id, key)
        self.chain = os.path.join(work, "phone-%s-%d.pem" % (self.id[:8], id(self)))
        with open(self.chain, "wb") as f:
            f.write(self.cert_pem + self.key_pem)
        self.pc_cert_pem = None               # the PC certificate this phone "trusts"
        self.udp = self.tcp = None
        self.tcp_port = 0
        self.link = None
        self.lock = threading.Lock()
        self.inbox = queue.Queue()
        self.seen = []
        self.pc_identity = None
        self.pc_tls_identity = None
        self.pc_cert_der = None
        self.errors = []
        self.closing = threading.Event()
        self.connected = threading.Event()
        self.auto_connect = True
        self.accepted = 0                     # TCP connections the PC opened to us
        # knobs
        self.tls_identity = {}                # fields changed in the identity sent inside TLS
        self.pre_raw = None                   # bytes sent instead of the identity before TLS
        self.skip_tls_identity = False
        self.payload_cert = None              # (pem, key) for payload TLS instead of our own
        self.caps_in = self.caps_out = None   # None = the Android app's full lists
        self.read_delay = 0.0                 # seconds to sleep between reads (a slow phone)
        self.sni = True                       # as TLS client: the PC's device id as SNI (as the iOS app does)
        self.sni_seen = []                    # as TLS server: the SNI the PC sent (it should send none)

    # ---- life ----
    def start(self, udp=True, tcp=True):
        if udp:
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp.bind((self.ip, UDP_PORT))
            self.udp.settimeout(0.2)
            threading.Thread(target=self._udp_loop, daemon=True).start()
        if tcp:
            self.tcp = socket.socket()
            self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            for port in range(1716, 1765):
                try:
                    self.tcp.bind((self.ip, port))
                    self.tcp_port = port
                    break
                except OSError:
                    continue
            self.tcp.listen(8)
            self.tcp.settimeout(0.2)
            threading.Thread(target=self._tcp_loop, daemon=True).start()
        return self

    def stop(self):
        self.closing.set()
        for s in (self.udp, self.tcp, self.link):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
        self.link = None

    def drop_link(self):
        with self.lock:
            link, self.link = self.link, None     # the reader thread may clear it too
        self.connected.clear()
        if link is not None:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            link.close()

    # What the Android app lists when all its features are on (the parts these tests use).
    CAPS_IN = ["battery", "clipboard", "clipboard.connect", "findmyphone.request", "notification.action",
               "notification.reply", "notification.request", "ping", "share.request", "share.request.update"]
    CAPS_OUT = ["battery", "clipboard", "clipboard.connect", "findmyphone.request", "notification", "ping",
                "share.request", "share.request.update"]

    def identity(self, **extra):
        caps_in = self.caps_in if self.caps_in is not None else [TYPE_PREFIX + c for c in self.CAPS_IN]
        caps_out = self.caps_out if self.caps_out is not None else [TYPE_PREFIX + c for c in self.CAPS_OUT]
        body = {"deviceId": self.id, "deviceName": self.name, "deviceType": "phone",
                "protocolVersion": self.protocol,
                "incomingCapabilities": caps_in, "outgoingCapabilities": caps_out}
        body.update(extra)
        return {"id": int(time.time() * 1000), "type": TYPE_PREFIX + "identity", "body": body}

    @staticmethod
    def line(pkt):
        return (json.dumps(pkt) + "\n").encode()

    # ---- discovery ----
    def announce(self, to=None, port=UDP_PORT, **extra):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((self.ip, 0))
        s.sendto(self.line(self.identity(tcpPort=self.tcp_port, **extra)), (to or self.pc_ip, port))
        s.close()

    def _udp_loop(self):
        while not self.closing.is_set():
            try:
                data, (addr, _p) = self.udp.recvfrom(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                pkt = json.loads(data)
            except ValueError:
                continue
            self.seen.append(("udp", pkt))
            if pkt.get("body", {}).get("deviceId") == self.id or not self.auto_connect:
                continue
            Future(self.connect_to, addr, pkt["body"].get("tcpPort"), pkt)

    # ---- the phone opens TCP (it heard the PC): phone = TLS server ----
    def connect_to(self, addr, port, pc_pkt):
        s = socket.create_connection((addr, port), timeout=5, source_address=(self.ip, 0))
        if self.pre_raw is not None:
            s.sendall(self.pre_raw)
        else:
            ident = self.identity(targetDeviceId=pc_pkt["body"]["deviceId"],
                                  targetProtocolVersion=str(pc_pkt["body"]["protocolVersion"]))
            s.sendall(self.line(ident))
        self.pc_identity = pc_pkt
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(self.chain)
        ctx.verify_mode = ssl.CERT_REQUIRED
        if self.pc_cert_pem:
            ctx.load_verify_locations(cadata=self.pc_cert_pem.decode())
        ctx.sni_callback = lambda _sock, name, _ctx: self.sni_seen.append(name)
        try:
            tls = ctx.wrap_socket(s, server_side=True)
        except (ssl.SSLError, OSError) as e:
            self.errors.append(("tls-server", repr(e)))
            s.close()
            return False
        return self._after_tls(tls)

    # ---- the PC opened TCP to us (it heard our UDP): phone = TLS client ----
    def _tcp_loop(self):
        while not self.closing.is_set():
            try:
                s, _a = self.tcp.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.accepted += 1
            Future(self._incoming, s)

    def _incoming(self, s):
        s.settimeout(5)
        try:
            pre = json.loads(read_line(s, 8192))
        except (ValueError, OSError) as e:
            self.errors.append(("pre-identity", repr(e)))
            s.close()
            return False
        self.pc_identity = pre
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE         # the phone trusts any certificate before pairing
        ctx.load_cert_chain(self.chain)
        sni = pre.get("body", {}).get("deviceId") if self.sni else None
        try:
            tls = ctx.wrap_socket(s, server_side=False, server_hostname=sni)
        except (ssl.SSLError, OSError) as e:
            self.errors.append(("tls-client", repr(e)))
            s.close()
            return False
        return self._after_tls(tls)

    def _after_tls(self, tls):
        tls.settimeout(5)
        self.pc_cert_der = tls.getpeercert(binary_form=True)
        if not self.skip_tls_identity:
            ident = self.identity()
            ident["body"].update(self.tls_identity)
            tls.sendall(self.line(ident))
        try:
            self.pc_tls_identity = json.loads(read_line(tls, 8192))
        except (ValueError, OSError) as e:
            self.errors.append(("tls-identity", repr(e)))
            tls.close()
            return False
        tls.settimeout(None)
        with self.lock:
            self.link = tls
        self.connected.set()
        threading.Thread(target=self._reader, args=(tls,), daemon=True).start()
        return True

    def _reader(self, tls):
        buf = b""
        while True:
            if self.read_delay:
                time.sleep(self.read_delay)
            try:
                data = tls.recv(16384 if self.read_delay else 65536)
            except (OSError, ValueError):
                break
            if not data:
                break
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip():
                    self.inbox.put(json.loads(line))
        if self.link is tls:
            self.connected.clear()
            self.link = None
        self.inbox.put({"type": "closed"})

    # ---- packets ----
    def send(self, ptype, body=None, **extra):
        pkt = {"id": int(time.time() * 1000), "type": ptype, "body": body or {}}
        pkt.update(extra)
        with self.lock:
            if self.link is None:
                raise ConnectionError("no link")
            self.link.sendall(self.line(pkt))

    def send_raw(self, data):
        with self.lock:
            self.link.sendall(data)

    # The test's main loop must keep running while a test waits on the phone: `pump` runs it.
    pump = None

    def expect(self, ptype, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            if Phone.pump:
                Phone.pump()
            try:
                pkt = self.inbox.get(timeout=0.005 if Phone.pump else max(0.01, end - time.time()))
            except queue.Empty:
                continue
            self.seen.append(("tcp", pkt))
            if pkt.get("type") == ptype:
                return pkt
        return None

    def wait_closed(self, timeout=5.0):
        return self.expect("closed", timeout) is not None

    # ---- payloads ----
    def offer(self, ptype, body, data, accept_timeout=10.0, send_bytes=None):
        """Send a packet with a payload; serve it once. Returns a Future (bytes sent)."""
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        port = 0
        for p in range(1739, 1765):
            try:
                srv.bind((self.ip, p))
                port = p
                break
            except OSError:
                continue
        srv.listen(1)
        srv.settimeout(accept_timeout)
        self.send(ptype, body, payloadSize=len(data), payloadTransferInfo={"port": port})

        def serve():
            try:
                s, _a = srv.accept()
            finally:
                srv.close()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            if self.payload_cert:
                chain = os.path.join(self.work, "payload-%d.pem" % id(self))
                with open(chain, "wb") as f:
                    f.write(self.payload_cert[0] + self.payload_cert[1])
                ctx.load_cert_chain(chain)
            else:
                ctx.load_cert_chain(self.chain)
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.load_verify_locations(cadata=self.pc_cert_pem.decode())
            tls = ctx.wrap_socket(s, server_side=True)
            out = data if send_bytes is None else send_bytes
            tls.sendall(out)
            tls.close()
            return len(out)
        return Future(serve)

    def fetch(self, pkt, chain=None):
        """Download the payload the PC offered with `pkt`. Returns (bytes, server cert DER)."""
        port = pkt["payloadTransferInfo"]["port"]
        s = socket.create_connection((self.pc_ip, port), timeout=5, source_address=(self.ip, 0))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.load_cert_chain(chain or self.chain)
        sni = (self.pc_identity or {}).get("body", {}).get("deviceId") if self.sni else None
        tls = ctx.wrap_socket(s, server_side=False, server_hostname=sni)
        der = tls.getpeercert(binary_form=True)
        buf = bytearray()
        while True:
            if self.read_delay:
                time.sleep(self.read_delay)
            try:
                d = tls.recv(16384 if self.read_delay else 262144)
            except ssl.SSLError:
                break
            if not d:
                break
            buf += d
        tls.close()
        return bytes(buf), der
