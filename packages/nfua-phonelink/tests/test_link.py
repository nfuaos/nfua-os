"""The client against a stand-in phone over real sockets and real TLS, inside a private network
namespace (only loopback exists; the PC side is 127.0.0.1, phones are 127.0.0.2 / .3).

Covers: discovery both ways, the inverted TLS roles, the identity inside TLS, pairing both ways
with the verification key, refusal, timeout, clock skew, reconnecting a paired phone, a changed
certificate, a certificate under another name, ids and versions that change in the handshake,
junk before TLS, payloads both ways (exact sizes, short payloads, wrong certificates), unpairing
both ways, an unpaired device that keeps sending, rate limits, the unpaired-link limit, the Claude
gate and stopping. The real Phone Link folders stay unchanged.
"""
import hashlib
import json
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import netns   # noqa: E402

try:
    netns.isolate()                   # before anything starts a thread
except netns.Unavailable as e:
    print("NOT TESTED: the network tests need their own network namespace (%s)" % e)
    print("link: 0 passed, 0 failed")
    sys.exit(0)
except netns.NotIsolated as e:
    print("FAIL network isolation: %s" % e)
    print("link: 0 passed, 1 failed")
    sys.exit(1)

from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("link")
t.ok(netns.check(), "running in a private network namespace (loopback only)")
before = sandbox.fingerprint()
w = sandbox.World().apply()

import gi   # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import GLib   # noqa: E402

from nfua_phonelink import safety   # noqa: E402
from nfua_phonelink.proto import certs, engine as eng, names, store   # noqa: E402
import fake_phone   # noqa: E402
from fake_phone import Phone   # noqa: E402

CTX = GLib.MainContext.default()
SHARE = names.PREFIX + ".share.request"


def spin(cond=lambda: False, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        while CTX.pending():
            CTX.iteration(False)
        if cond():
            return True
        time.sleep(0.003)
    while CTX.pending():
        CTX.iteration(False)
    return bool(cond())


def pump():
    while CTX.pending():
        CTX.iteration(False)


Phone.pump = staticmethod(pump)
LIVE = []                               # every rig and phone, stopped after each section


def done(fut, timeout=10.0):
    spin(fut.ready, timeout)
    return fut


class Rig:
    def __init__(self, name, targets=("127.0.0.2", "127.0.0.3"), **kw):
        self.store = store.Store(w.path(name))
        self.store.load()
        self.events = []
        kw.setdefault("announce_every", 0)
        kw.setdefault("watch_network", False)
        self.e = eng.Engine(self.store, bind="127.0.0.1", targets=list(targets), allow_loopback=True,
                            on_event=lambda k, i: self.events.append((k, i)), **kw)
        self.e.start()
        LIVE.append(self)

    def ev(self, _kind, **match):
        return [i for k, i in self.events if k == _kind and all(i.get(a) == b for a, b in match.items())]

    def wait(self, _kind, timeout=5.0, **match):
        spin(lambda: self.ev(_kind, **match), timeout)
        found = self.ev(_kind, **match)
        return found[-1] if found else None

    def dev(self, dev_id):
        d = self.e.devices.get(dev_id)
        return self.e.snapshot(d) if d else None

    def phone(self, ip="127.0.0.2", **kw):
        p = Phone(w.root, ip=ip, **kw)
        p.pc_cert_pem = self.store.cert_pem
        LIVE.append(p)
        return p

    def stop(self):
        if self.e.running:
            self.e.stop()
        spin(timeout=0.2)


def link_up(rig, phone, timeout=5.0):
    return spin(lambda: phone.connected.is_set() and (rig.dev(phone.id) or {}).get("reachable"), timeout)


def pair(rig, phone):
    """Pair from the phone's side and accept here."""
    ts = int(time.time())
    phone.send(names.T_PAIR, {"pair": True, "timestamp": ts})
    req = rig.wait("pair-request", device=phone.id)
    rig.e.accept_pair(phone.id)
    ans = phone.expect(names.T_PAIR)
    return req, ans, ts


# ------------------------------------------------------------------ discovery
def discovery_pc_first():
    phone = Phone(w.root).start()
    LIVE.append(phone)
    rig = Rig("disc1")
    phone.pc_cert_pem = rig.store.cert_pem
    rig.e.announce()
    t.ok(link_up(rig, phone), "PC announces, phone connects: link up (phone = TLS server)")
    snap = rig.dev(phone.id) or {}
    t.eq((snap.get("name"), snap.get("type"), snap.get("paired"), snap.get("state")),
         ("Test Phone", "phone", False, "unpaired"), "new phone listed, not paired")
    udp = [p for k, p in phone.seen if k == "udp"]
    t.ok(udp and udp[-1]["body"].get("tcpPort") == rig.e.lan.tcp_port and udp[-1]["body"]["protocolVersion"] == 8,
         "UDP identity carries our TCP port and protocol 8")
    t.eq(phone.pc_cert_der, certs.der(rig.store.cert), "phone saw our certificate")
    t.eq((phone.pc_tls_identity or {}).get("body", {}).get("deviceId"), rig.store.device_id,
         "identity sent again inside TLS")
    t.ok(rig.e.status()["devices"][0]["fingerprint"].count(":") == 31, "status lists the phone's fingerprint")
    t.ok(phone.sni_seen and all(n is None for n in phone.sni_seen),
         "as TLS client we send no server name (and check none: the key is pinned)", phone.sni_seen)
    rig.stop()
    t.ok(phone.wait_closed(3), "stopping closes the link")
    phone.stop()


def discovery_phone_first():
    rig = Rig("disc2")
    phone = rig.phone().start()
    phone.announce()
    t.ok(link_up(rig, phone), "phone announces, PC connects: link up (PC = TLS server)")
    t.ok(phone.sni, "... with the phone sending our id as the TLS server name, as the iOS app does")
    body = (phone.pc_identity or {}).get("body", {})
    t.eq((body.get("targetDeviceId"), body.get("targetProtocolVersion")), (phone.id, 8),
         "PC's first identity names its target")
    t.ok(body.get("deviceName") and "deviceType" in body, "PC's first identity is complete")
    t.eq(phone.accepted, 1, "one connection for one announcement")
    for _ in range(10):
        phone.announce()
    spin(timeout=0.8)
    t.eq(phone.accepted, 1, "a connected phone is not dialled again; announcements are rate limited")
    phone.stop()
    rig.stop()


# ------------------------------------------------------------------ pairing
def pairing_both_ways():
    rig = Rig("pair1")
    phone = rig.phone().start()
    phone.announce()
    link_up(rig, phone)
    phone.send(names.T_PING, {"message": "early"})
    spin(timeout=0.5)
    t.ok(not rig.ev("ping"), "ping from an unpaired phone is dropped")
    req, ans, ts = pair(rig, phone)
    t.ok(req is not None, "pairing request shown")
    want = fake_phone.android_key(phone.cert_der, certs.der(rig.store.cert), ts)
    t.eq((req or {}).get("key"), want, "verification key equals the phone's")
    t.eq((ans or {}).get("body"), {"pair": True}, "accept sent to the phone")
    t.ok(rig.wait("paired", device=phone.id) is not None and rig.store.is_trusted(phone.id), "paired and stored")
    t.eq(rig.store.pinned(phone.id), phone.cert_der, "phone certificate pinned")
    phone.send(names.T_PING, {"message": "hello"})
    t.eq((rig.wait("ping", device=phone.id) or {}).get("message"), "hello", "ping from a paired phone arrives")
    rig.e.ping(phone.id, "back")
    t.eq((phone.expect(names.T_PING) or {}).get("body"), {"message": "back"}, "ping to the phone")
    # reconnect: same certificate, still paired, no new pairing
    phone.drop_link()
    t.ok(spin(lambda: not (rig.dev(phone.id) or {}).get("reachable")) and (rig.dev(phone.id) or {}).get("paired"),
         "link lost: still paired, not reachable")
    phone.announce()
    t.ok(link_up(rig, phone), "paired phone reconnects")
    phone.send(names.T_PING, {"message": "again"})
    t.ok(rig.wait("ping", message="again") is not None, "paired at once after reconnecting")
    t.eq(len(rig.ev("pair-request")), 1, "no second pairing request")
    # unpair from the phone
    phone.send(names.T_PAIR, {"pair": False})
    t.ok(rig.wait("unpaired", device=phone.id) is not None and not rig.store.is_trusted(phone.id),
         "phone unpairs: forgotten here")
    # pair from the PC
    key = rig.e.request_pair(phone.id)
    req2 = phone.expect(names.T_PAIR)
    ts2 = (req2 or {}).get("body", {}).get("timestamp")
    t.ok(isinstance(ts2, int) and abs(ts2 - time.time()) < 5 and req2["body"]["pair"] is True,
         "PC's request carries the time")
    t.eq(key, fake_phone.android_key(phone.cert_der, certs.der(rig.store.cert), ts2 or 0),
         "PC's key equals the phone's")
    t.eq((rig.dev(phone.id) or {}).get("key"), key, "key in the device snapshot while pairing")
    phone.send(names.T_PAIR, {"pair": True})
    t.ok(spin(lambda: rig.store.is_trusted(phone.id)), "phone accepts: paired")
    t.ok("key" not in (rig.dev(phone.id) or {}), "key gone once paired")
    # unpair from the PC
    rig.e.unpair(phone.id)
    t.eq((phone.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "unpair sent to the phone")
    t.ok(not rig.store.is_trusted(phone.id), "unpaired here")
    phone.stop()
    rig.stop()


def pairing_refusals():
    rig = Rig("pair2", pair_timeout=1.0)
    phone = rig.phone().start()
    phone.announce()
    link_up(rig, phone)
    rig.e.request_pair(phone.id)
    phone.expect(names.T_PAIR)
    t.ok(rig.wait("pair-failed", device=phone.id, why="timed out", timeout=3) is not None, "our request times out")
    t.eq((phone.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "timeout tells the phone")
    rig.events.clear()
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    rig.wait("pair-request")
    rig.e.reject_pair(phone.id)
    t.eq((phone.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "refusing tells the phone")
    t.ok(rig.ev("pair-failed", why="cancelled here") and not rig.store.is_trusted(phone.id), "refused, not paired")
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    rig.wait("pair-request")
    phone.send(names.T_PAIR, {"pair": False})
    t.ok(rig.wait("pair-failed", why="cancelled by the device") is not None, "phone cancels its request")
    rig.events.clear()
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time()) - 7200})
    t.ok(rig.wait("pair-failed") is not None and not rig.ev("pair-request"), "two hours of clock skew refused")
    t.eq((phone.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "skew refusal tells the phone")
    phone.send(names.T_PAIR, {"pair": True})
    spin(timeout=0.4)
    t.ok(not rig.ev("pair-request"), "request without a time ignored")
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    rig.wait("pair-request")
    spin(timeout=1.6)
    t.ok(rig.ev("pair-failed", why="timed out") and not rig.store.is_trusted(phone.id),
         "a request nobody answers here times out")
    # an unpaired phone that keeps sending loses its link
    for i in range(60):
        phone.send(names.T_PING, {"n": i})
    t.ok(phone.wait_closed(5), "unpaired phone sending 60 packets is cut off")
    phone.stop()
    rig.stop()


# ------------------------------------------------------------------ attacks
def certificate_changed():
    rig = Rig("cert")
    phone = rig.phone().start()
    phone.announce()
    link_up(rig, phone)
    pair(rig, phone)
    spin(lambda: rig.store.is_trusted(phone.id))
    pinned = rig.store.pinned(phone.id)
    phone.auto_connect = False
    imp = rig.phone(ip="127.0.0.3", device_id=phone.id).start()
    imp.announce()
    spin(timeout=0.6)
    t.ok(not imp.connected.is_set() and imp.accepted == 0, "while the phone is linked, its id is not dialled again")
    rig.e.announce()                        # the impostor hears it and connects to us
    t.ok(rig.wait("cert-changed", device=phone.id) is not None, "same id, other certificate: refused (PC = TLS client)")
    t.ok(not imp.connected.is_set() and (rig.dev(phone.id) or {}).get("reachable"), "impostor got no link, phone kept its")
    phone.drop_link()
    spin(lambda: not (rig.dev(phone.id) or {}).get("reachable"))
    rig.events.clear()
    imp.auto_connect = False
    time.sleep(0.6)                         # past the per-address rate limit
    imp.announce()                          # now we connect to the impostor
    t.ok(rig.wait("cert-changed", device=phone.id) is not None, "same id, other certificate: refused (PC = TLS server)")
    t.ok(not imp.connected.is_set() and not (rig.dev(phone.id) or {}).get("reachable"), "impostor still has no link")
    t.eq(rig.store.pinned(phone.id), pinned, "pinned certificate unchanged")
    imp.stop()
    phone.stop()
    rig.stop()


def bad_handshakes():
    rig = Rig("bad", identity_timeout=1.0)
    cases = [
        ("certificate named after another id", dict(cn="c" * 32), {}),
        ("device id changes inside TLS", {}, {"deviceId": "d" * 32}),
        ("protocol version changes inside TLS", {}, {"protocolVersion": 9}),
        ("no name inside TLS", {}, {"deviceName": "..."}),
    ]
    ip = 2
    for what, ctor, tls_ident in cases:
        p = rig.phone(ip="127.0.0.%d" % ip, **ctor).start()
        p.tls_identity = tls_ident
        p.announce()
        spin(timeout=1.0)
        t.ok(p.id not in rig.e.devices and not p.connected.is_set(), "refused: %s" % what)
        p.stop()
        ip = 3 if ip == 2 else 2
        time.sleep(0.55)
    old = rig.phone(protocol=7).start()
    old.announce()
    t.ok(rig.wait("note", kind="old-protocol") is not None and old.id not in rig.e.devices,
         "protocol 7 phone refused with a note")
    old.stop()
    port = rig.e.lan.tcp_port

    def raw(data, label, wait=3.0):
        time.sleep(0.55)
        s = socket.create_connection(("127.0.0.1", port), timeout=5, source_address=("127.0.0.3", 0))
        s.settimeout(wait + 2)
        start = time.monotonic()
        if data:
            try:
                s.sendall(data)
            except OSError:
                pass

        def closed():
            try:
                s.setblocking(False)
                d = s.recv(1)
                return d == b""
            except BlockingIOError:
                return False
            except OSError:
                return True
        ok = spin(closed, wait)
        s.close()
        t.ok(ok, "closed: %s" % label, "%.1fs" % (time.monotonic() - start))
        return time.monotonic() - start
    raw(b"x" * 9000, "identity longer than 8 KB")
    raw(b"not json\n", "junk instead of an identity")
    took = raw(b"", "nothing sent", wait=3.0)
    t.ok(took < 2.5, "silent connection closed after the identity time", "%.1fs" % took)
    me = rig.store.device_id
    ident = {"id": 1, "type": names.T_IDENTITY, "body": {"deviceId": "e" * 32, "deviceName": "X",
                                                        "protocolVersion": 8, "targetDeviceId": "f" * 32}}
    raw((json.dumps(ident) + "\n").encode(), "identity meant for another device")
    ident["body"]["targetDeviceId"] = me
    raw((json.dumps(ident) + "\n").encode() + b"\x16\x03\x01", "data after the identity before TLS")
    ident["body"]["deviceId"] = me
    raw((json.dumps(ident) + "\n").encode(), "our own id")
    rig.stop()


def unpaired_limit():
    old = names.MAX_UNPAIRED
    names.MAX_UNPAIRED = 1
    try:
        rig = Rig("limit")
        a = rig.phone(ip="127.0.0.2").start()
        a.announce()
        link_up(rig, a)
        b = rig.phone(ip="127.0.0.3").start()
        b.announce()
        spin(timeout=1.0)
        t.ok(a.connected.is_set() and not b.connected.is_set() and b.id not in rig.e.devices,
             "unpaired-link limit keeps a second unpaired phone out",
             dict(a=a.connected.is_set(), b=b.connected.is_set(), devs=len(rig.e.devices), errs=b.errors[:2]))
        a.stop()
        b.stop()
        rig.stop()
    finally:
        names.MAX_UNPAIRED = old


def idle_links():
    """Links stay up while silent, whichever side dialled (no socket timeout left on them)."""
    rig = Rig("idle", identity_timeout=1.0)
    dialled = rig.phone(ip="127.0.0.2").start()           # we dial it (it announces)
    dialled.auto_connect = False
    dialled.announce()
    link_up(rig, dialled)
    dialler = rig.phone(ip="127.0.0.3").start()           # it dials us (it hears us)
    time.sleep(0.55)
    rig.e.announce()
    link_up(rig, dialler)
    for p in (dialled, dialler):
        pair(rig, p)
    spin(lambda: rig.store.is_trusted(dialled.id) and rig.store.is_trusted(dialler.id))
    spin(timeout=2.5)                                    # more than the 1 s connect / identity time
    for p, how in ((dialled, "we dialled"), (dialler, "it dialled")):
        t.ok((rig.dev(p.id) or {}).get("reachable") and p.connected.is_set(), "idle link stays up (%s)" % how)
        rig.e.ping(p.id, "still here")
        t.ok(p.expect(names.T_PING) is not None, "idle link still carries packets (%s)" % how)


def pairing_takeover():
    """While a pairing runs, another device with the same id and its own certificate cannot step in."""
    rig = Rig("takeover")
    phone = rig.phone(ip="127.0.0.2").start()
    phone.auto_connect = False
    phone.announce()
    link_up(rig, phone)
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    req = rig.wait("pair-request", device=phone.id)
    imp = rig.phone(ip="127.0.0.3", device_id=phone.id).start()
    time.sleep(0.55)
    rig.e.announce()                                     # the impostor hears us and dials in
    t.ok(rig.wait("note", kind="duplicate-id") is not None, "second device under a linked id refused")
    t.ok(not imp.connected.is_set() or imp.wait_closed(2), "impostor's link closed")
    t.eq((rig.dev(phone.id) or {}).get("key"), (req or {}).get("key"), "verification key unchanged")
    rig.e.accept_pair(phone.id)
    t.ok(spin(lambda: rig.store.is_trusted(phone.id)) and rig.store.pinned(phone.id) == phone.cert_der,
         "the phone that asked is the one pinned")


def mdns_finds():
    """A device found by mDNS gets the same checks as an announcement, then TCP from us."""
    rig = Rig("mdns")
    lan = rig.e.lan
    p = rig.phone(ip="127.0.0.3").start(udp=False)      # hears no broadcast (as the iOS app)
    for what, args in (("an address outside the local network", ("203.0.113.5", p.tcp_port, p.id, 8)),
                       ("a bad device id", ("127.0.0.3", p.tcp_port, "x/y", 8)),
                       ("protocol 7", ("127.0.0.3", p.tcp_port, p.id, 7)),
                       ("a port outside 1716-1764", ("127.0.0.3", 80, p.id, 8)),
                       ("our own id", ("127.0.0.3", p.tcp_port, rig.store.device_id, 8))):
        time.sleep(0.55)
        t.ok(not lan.discovered(*args) and not lan.pending, "mDNS find refused: %s" % what)
    time.sleep(0.55)
    t.ok(lan.discovered("127.0.0.3", p.tcp_port, p.id, 8, "iPhone Test"), "a good find starts a connection")
    t.ok(link_up(rig, p), "the found phone is linked (we dialled it)")
    t.ok(not lan.discovered("127.0.0.3", p.tcp_port, p.id, 8), "a linked phone is not dialled again")


# ------------------------------------------------------------------ payloads
def payloads():
    rig = Rig("pay", payload_timeout=3.0)
    got = []
    dl = w.path("dl")
    os.makedirs(dl, exist_ok=True)

    def on_share(dev, pkt, payload):
        name = pkt.get_str("filename", "x")
        if payload is None:
            got.append((name, None, False, "no payload"))
            return
        if name.startswith("mem"):
            payload.read(100, on_done=lambda data, ok, why: got.append((name, data, ok, why)))
            return
        target = eng.free_name(dl, name)
        payload.save(target, on_done=lambda tr, ok, why: got.append((name, target, ok, why)))
    rig.e.add_handler(SHARE, on_share)
    phone = rig.phone().start()
    phone.announce()
    link_up(rig, phone)
    pair(rig, phone)
    spin(lambda: rig.store.is_trusted(phone.id))
    t.ok(SHARE in rig.e.me().identity().body["incomingCapabilities"], "handler adds its capability")
    data = os.urandom(3 * 1024 * 1024 + 17)
    srv = phone.offer(SHARE, {"filename": "big.bin"}, data)
    spin(lambda: len(got) >= 1, 15)
    done(srv)
    name, target, ok, why = got[-1] if got else (None, None, False, "nothing")
    t.ok(ok and target and open(target, "rb").read() == data, "3 MB from the phone arrives intact", why)
    t.ok(target and not os.path.exists(target + ".part"), "no .part left")
    srv = phone.offer(SHARE, {"filename": "big.bin"}, b"a" * 10)
    spin(lambda: len(got) >= 2, 10)
    t.ok(got[-1][2] and got[-1][1].endswith("big (2).bin"), "same name: saved beside, never overwritten")
    srv = phone.offer(SHARE, {"filename": "short.bin"}, b"z" * 5000, send_bytes=b"z" * 1200)
    spin(lambda: len(got) >= 3, 10)
    t.ok(not got[-1][2] and "1200 of 5000" in (got[-1][3] or ""), "short payload fails", got[-1][3])
    t.ok(not any(f.startswith("short") for f in os.listdir(dl)), "short payload leaves no file")
    other_pem, other_key, _d = fake_phone.make_cert(phone.id)
    phone.payload_cert = (other_pem, other_key)
    srv = phone.offer(SHARE, {"filename": "evil.bin"}, b"e" * 100)
    spin(lambda: len(got) >= 4, 10)
    done(srv, 3)
    t.ok(not got[-1][2] and "differs" in (got[-1][3] or ""), "payload served with another certificate refused",
         got[-1][3])
    phone.payload_cert = None
    srv = phone.offer(SHARE, {"filename": "mem-big"}, b"m" * 1000)
    spin(lambda: len(got) >= 5, 5)
    t.ok(not got[-1][2] and "larger" in (got[-1][3] or ""), "small reader refuses a large payload")
    srv = phone.offer(SHARE, {"filename": "mem-small"}, b"m" * 50)
    spin(lambda: len(got) >= 6, 5)
    t.eq((got[-1][1], got[-1][2]), (b"m" * 50, True), "small payload read into memory")
    # PC -> phone
    src = w.path("send.bin")
    blob = os.urandom(2 * 1024 * 1024 + 3)
    open(src, "wb").write(blob)
    res = []
    rig.e.send(phone.id, SHARE, {"filename": "send.bin"}, payload=src, on_done=lambda tr, ok, why: res.append((ok, why)))
    pkt = phone.expect(SHARE)
    t.ok(pkt and pkt.get("payloadSize") == len(blob) and
         names.PAYLOAD_MIN <= pkt["payloadTransferInfo"]["port"] <= names.PAYLOAD_MAX, "offer names size and port")
    fut = fake_phone.Future(phone.fetch, pkt)
    done(fut, 15)
    spin(lambda: res, 5)
    body, der = fut.result if fut.result else (b"", None)
    t.ok(body == blob and res and res[-1][0], "2 MB to the phone arrives intact", res or fut.error)
    t.eq(der, certs.der(rig.store.cert), "phone fetched from our certificate")
    res.clear()
    rig.e.send(phone.id, SHARE, {"filename": "b.bin"}, payload=b"secret" * 100,
               on_done=lambda tr, ok, why: res.append((ok, why)))
    pkt = phone.expect(SHARE)
    other_chain = w.path("other-chain.pem")
    open(other_chain, "wb").write(other_pem + other_key)
    fut = fake_phone.Future(phone.fetch, pkt, other_chain)
    done(fut, 10)
    spin(lambda: res, 5)
    t.ok(res and not res[-1][0] and (not fut.result or not fut.result[0]),
         "a fetch with another certificate gets nothing", res)
    # a slow phone: the socket fills up, every write is partial (the bytes must stay valid meanwhile)
    phone.read_delay = 0.001
    blob3 = os.urandom(3 * 1024 * 1024)
    res.clear()
    rig.e.send(phone.id, SHARE, {"filename": "slow.bin"}, payload=blob3,
               on_done=lambda tr, ok, why: res.append((ok, why)))
    pkt = phone.expect(SHARE)
    fut = fake_phone.Future(phone.fetch, pkt)
    done(fut, 60)
    spin(lambda: res, 10)
    got3 = (fut.result or (b"", None))[0]
    t.ok(hashlib.sha256(got3).digest() == hashlib.sha256(blob3).digest() and res and res[-1][0],
         "3 MB to a slow phone arrives intact", (len(got3), res))
    msgs = [hashlib.sha256(str(i).encode()).hexdigest() * 300 for i in range(120)]     # ~2.3 MB of packets
    for m in msgs:
        rig.e.send(phone.id, names.T_PING, {"message": m})
    seen = []
    end = time.time() + 30
    while len(seen) < len(msgs) and time.time() < end:
        pkt = phone.expect(names.T_PING, 2)
        if pkt is None:
            break
        seen.append(pkt["body"].get("message"))
    t.ok(seen == msgs, "120 large packets to a slow phone arrive whole and in order", len(seen))
    phone.read_delay = 0.0
    res.clear()
    rig.e.send(phone.id, SHARE, {"filename": "c.bin"}, payload=b"late",
               on_done=lambda tr, ok, why: res.append((ok, why)))
    phone.expect(SHARE)
    t.ok(spin(lambda: res, 6) and not res[-1][0] and "timed out" in res[-1][1], "nobody fetches: offer times out")
    # the gate
    os.environ["CLAUDE_X"] = "1"
    for what, fn in (("send", lambda: rig.e.send(phone.id, SHARE, {"filename": "g"}, payload=b"x")),
                     ("ping", lambda: rig.e.ping(phone.id)),
                     ("unpair", lambda: rig.e.unpair(phone.id)),
                     ("request_pair", lambda: rig.e.request_pair(phone.id)),
                     ("accept_pair", lambda: rig.e.accept_pair(phone.id))):
        t.raises(safety.Refused, fn, "Claude gate refuses %s" % what)
    del os.environ["CLAUDE_X"]
    t.ok(rig.store.is_trusted(phone.id), "gate left the pairing alone")
    phone.stop()
    rig.stop()
    t.ok(not rig.e.transfers, "no transfer left after stopping")


for fn in (discovery_pc_first, discovery_phone_first, pairing_both_ways, pairing_refusals, certificate_changed,
           bad_handshakes, unpaired_limit, idle_links, pairing_takeover, mdns_finds, payloads):
    t.section(fn)
    for thing in LIVE:
        thing.stop()
    LIVE.clear()
    spin(timeout=0.6)                   # rate limits and closing sockets settle
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
sys.exit(t.finish())
