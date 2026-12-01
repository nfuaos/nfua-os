"""The protocol's pieces without a network: packets, line splitting, identities, addresses,
certificates, the verification key, the store on disk and the Claude gate."""
import json
import os
import stat
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("units")
before = sandbox.fingerprint()
w = sandbox.World().apply()

from nfua_phonelink import interop, safety   # noqa: E402
from nfua_phonelink.proto import certs, identity, names, store   # noqa: E402
from nfua_phonelink.proto.packet import BadPacket, LineBuffer, Packet   # noqa: E402
import fake_phone   # noqa: E402


def packets():
    p = Packet(names.T_PING, {"message": "hi\nthere"})
    raw = p.to_bytes()
    t.ok(raw.endswith(b"\n") and raw.count(b"\n") == 1, "a packet is one line, newlines escaped")
    q = Packet.parse(raw)
    t.eq((q.type, q.body), (names.T_PING, {"message": "hi\nthere"}), "packet round trip")
    t.ok(isinstance(q.id, int) and q.id > 1_600_000_000_000, "id is a millisecond time")
    t.eq(Packet.parse(b'{"id":"123","type":"kdeconnect.ping","body":{}}').id, 123, "id sent as a string is read")
    for bad, what in ((b"nope", "not JSON"), (b"[1]", "an array"), (b'{"type":"other.ping","body":{}}', "foreign type"),
                      (b'{"type":"kdeconnect.Ping","body":{}}', "type with capitals"),
                      (b'{"type":"kdeconnect.ping","body":[]}', "body not an object"),
                      (b'{"type":"kdeconnect.ping","body":{},"payloadSize":5}', "payload without transfer info"),
                      (b'{"type":"kdeconnect.ping","body":{},"payloadSize":-1,"payloadTransferInfo":{"port":1739}}',
                       "negative payload size"),
                      (b'{"type":"kdeconnect.ping","body":{},"payloadSize":5,"payloadTransferInfo":{"port":80}}',
                       "payload port outside the range"),
                      (b'{"type":"kdeconnect.ping","body":{},"payloadSize":true,"payloadTransferInfo":{"port":1739}}',
                       "payload size a boolean"),
                      (b"[" * 100000 + b"]" * 100000, "deep nesting"),
                      (b'\xff\xfe', "not UTF-8")):
        t.raises(BadPacket, lambda b=bad: Packet.parse(b), "refused: %s" % what)
    t.raises(BadPacket, lambda: Packet.parse(b"x" * 9000, limit=8192), "refused: longer than the limit")
    ok = Packet.parse(b'{"type":"kdeconnect.share.request","body":{"filename":"a"},"payloadSize":5,'
                      b'"payloadTransferInfo":{"port":1740,"extra":1}}')
    t.ok(ok.has_payload() and ok.transfer == {"port": 1740} and ok.payload_size == 5, "payload declaration read")
    p2 = Packet(names.T_PING, {"n": 1, "s": "5", "b": True, "l": ["a", "b"], "bad": ["a", 1]})
    t.eq((p2.get_int("n"), p2.get_int("s"), p2.get_int("b"), p2.get_bool("b"), p2.get_list("l"), p2.get_list("bad")),
         (1, 5, None, True, ["a", "b"], None), "typed body reads")


def lines():
    lb = LineBuffer(10)
    t.eq(lb.feed(b"ab\ncd"), [b"ab"], "line split, rest kept")
    t.eq(lb.feed(b"e\n\nfg\n"), [b"cde", b"fg"], "rest joined, empty lines skipped")
    t.eq(lb.feed(b"x" * 11), [], "over-long line starts discarding")
    t.eq(lb.feed(b"yyy\nok\n"), [b"ok"], "over-long line dropped whole, link goes on")
    t.eq(lb.dropped, 1, "dropped line counted")
    strict = LineBuffer(8, strict=True)
    t.raises(BadPacket, lambda: strict.feed(b"123456789"), "strict buffer refuses an over-long line")


def identities():
    i = identity.new_device_id()
    t.ok(identity.valid_id(i) and identity.dns_safe(i) and len(i) == 32 and set(i) <= set("0123456789abcdef"),
         "new device id: 32 hex digits (a DNS name: the iOS app sends it as the TLS server name)")
    t.ok(identity.valid_id("a" * 8 + "_" + "b" * 27) and not identity.dns_safe("a" * 8 + "_" + "b" * 27),
         "an id with _ is valid for a peer but not DNS-safe for us")
    for bad in ("short", "x" * 39, "a b" * 12, "../../" * 6, None, 5):
        t.ok(not identity.valid_id(bad), "bad device id refused: %r" % (bad,))
    t.eq(identity.filter_name('Pixel "8" <Pro>; (test)!'), "Pixel 8 Pro test", "name loses protocol-forbidden marks")
    t.eq(identity.filter_name("a‮b\nc\x00d"), "abcd", "name loses control and direction marks")
    t.eq(len(identity.filter_name("x" * 100)), 32, "name cut at 32")
    t.eq(identity.device_type("smartphone"), "phone", "old type name mapped")
    me = identity.Me(i, "Desk", incoming=["b", "a", "a"], outgoing=["c"])
    body = me.identity().body
    t.eq((body["protocolVersion"], body["deviceType"], body["incomingCapabilities"]), (8, "desktop", ["a", "b"]),
         "own identity packet")
    conn = me.connection_identity("y" * 32, 8).body
    t.ok(conn["targetDeviceId"] == "y" * 32 and conn["targetProtocolVersion"] == 8 and "deviceName" in conn,
         "connection identity carries the target fields and the full identity")
    pkt = Packet(names.T_IDENTITY, {"deviceId": "z" * 32, "deviceName": "", "protocolVersion": "8"})
    t.raises(identity.BadIdentity, lambda: identity.Peer.from_packet(pkt), "identity without a name refused inside TLS")
    p = identity.Peer.from_packet(pkt, need_name=False)
    t.eq((p.id, p.protocol), ("z" * 32, 8), "identity before TLS needs no name; numeric string read")
    allow = identity.address_allowed
    t.ok(allow("10.20.30.40") and allow("10.0.0.5") and allow("172.16.3.4") and allow("169.254.1.1"),
         "private and link-local IPv4 allowed")
    t.ok(allow("fe80::1%wlan0") and allow("fd12::1") and allow("::ffff:10.1.2.3"), "local IPv6 allowed")
    t.ok(not allow("8.8.8.8") and not allow("2001:db8::1") and not allow("100.64.1.1") and not allow("224.0.0.1"),
         "public, documentation, shared and multicast refused")
    t.ok(not allow("203.0.113.5") and not allow("198.51.100.7") and not allow("192.0.2.1") and not allow("0.0.0.0")
         and not allow("255.255.255.255"), "documentation and special IPv4 ranges refused")
    t.ok(not allow("127.0.0.1") and allow("127.0.0.1", allow_loopback=True), "loopback only in test mode")
    t.ok(not allow("junk"), "junk address refused")


def certificates():
    dev = identity.new_device_id()
    cpem, kpem = certs.make(dev)
    c = certs.load(cpem)
    t.eq(certs.common_name(c), dev, "certificate name is the device id")
    t.ok(certs.valid_now(c) and (c.not_valid_after_utc - c.not_valid_before_utc).days >= 3650 + 364,
         "valid from a year ago for ten years")
    t.ok(certs.key_matches(c, kpem), "key matches")
    t.ok(b"KDE" not in cpem and certs.ORG == "NFUA OS", "our name parts in the certificate")
    t.eq(certs.load(certs.der(c)).serial_number, c.serial_number, "DER round trip")
    other_pem, _k, other_der = fake_phone.make_cert("p" * 32)
    o = certs.load(other_pem)
    k1 = certs.verification_key(c, o, 1763600000)
    k2 = certs.verification_key(o, c, 1763600000)
    t.ok(k1 == k2 and len(k1) == 8 and k1 == k1.upper(), "verification key is the same from both sides", k1)
    t.eq(k1, fake_phone.android_key(other_der, certs.der(c), 1763600000), "key matches the phone app's way")
    t.ok(certs.verification_key(c, o, 1763600001) != k1, "key changes with the request time")
    rsa_pem, _k, rsa_der = fake_phone.make_cert("r" * 32, "rsa")
    t.eq(certs.verification_key(c, certs.load(rsa_pem), 5), fake_phone.android_key(rsa_der, certs.der(c), 5),
         "key with an RSA phone certificate")


def stores():
    folder = w.path("store1")
    s = store.Store(folder)
    t.ok(s.load(), "store made")
    t.eq(stat.S_IMODE(os.stat(folder).st_mode), 0o700, "folder 0700")
    for f in ("private.pem", "devices.json") if os.path.exists(os.path.join(folder, "devices.json")) else ("private.pem",):
        t.eq(stat.S_IMODE(os.stat(os.path.join(folder, f)).st_mode), 0o600, "%s is 0600" % f)
    s2 = store.Store(folder)
    s2.load()
    t.eq((s2.device_id, s2.cert_pem), (s.device_id, s.cert_pem), "id and certificate kept across starts")
    peer_pem, _k, _d = fake_phone.make_cert("q" * 32)
    peer = identity.Peer.from_packet(Packet(names.T_IDENTITY, {"deviceId": "q" * 32, "deviceName": "Phone",
                                                               "deviceType": "phone", "protocolVersion": 8}))
    s2.trust(peer, certs.load(peer_pem), "192.0.2.7")
    t.eq(stat.S_IMODE(os.stat(os.path.join(folder, "devices.json")).st_mode), 0o600, "devices.json is 0600")
    s3 = store.Store(folder)
    s3.load()
    t.ok(s3.is_trusted("q" * 32) and s3.pinned("q" * 32) == certs.der(certs.load(peer_pem)), "paired device kept, pinned")
    t.eq(s3.devices["q" * 32]["address"], "192.0.2.7", "last address kept")
    # a pinned certificate under another id is dropped
    data = json.load(open(os.path.join(folder, "devices.json")))
    data["devices"]["w" * 32] = dict(data["devices"]["q" * 32])
    json.dump(data, open(os.path.join(folder, "devices.json"), "w"))
    s4 = store.Store(folder)
    s4.load()
    t.ok(not s4.is_trusted("w" * 32), "a certificate whose name is another id is not trusted")
    # damaged devices.json: kept aside, no paired devices
    open(os.path.join(folder, "devices.json"), "w").write("{broken")
    s5 = store.Store(folder)
    s5.load()
    t.ok(s5.devices == {} and any(n.startswith("devices.json unreadable") for n in s5.notes), "damaged devices.json set aside")
    t.ok(any(f.startswith("devices.json.broken-") for f in os.listdir(folder)), "damaged copy kept")
    # a certificate that does not fit the id: new certificate, paired devices forgotten
    s5.trust(peer, certs.load(peer_pem))
    ident = json.load(open(os.path.join(folder, "identity.json")))
    ident["deviceId"] = identity.new_device_id()
    json.dump(ident, open(os.path.join(folder, "identity.json"), "w"))
    s6 = store.Store(folder)
    s6.load()
    t.ok(certs.common_name(s6.cert) == s6.device_id and s6.devices == {}, "new id: new certificate, pairings dropped")
    t.eq(s6.set_name("Desk: (2)"), "Desk 2", "own name filtered and saved")
    # an old id with "_" (before 2026-11-20): made DNS-safe once, new certificate, pairings dropped
    s6.trust(peer, certs.load(peer_pem))
    old_id = "3100a793_c671_4f1f_a25c_c510234d2762"
    json.dump({"deviceId": old_id, "name": "Desk"}, open(os.path.join(folder, "identity.json"), "w"))
    s7 = store.Store(folder)
    s7.load()
    t.eq(s7.device_id, old_id.replace("_", ""), "an old id with _ becomes DNS-safe (same digits)")
    t.ok(certs.common_name(s7.cert) == s7.device_id and s7.devices == {} and
         any("DNS-safe" in n for n in s7.notes), "... with a new certificate; paired phones must pair again")
    t.eq(len(s7.notes), 1, "... said once (no second note about the certificate)", s7.notes)
    t.eq(json.load(open(os.path.join(folder, "identity.json")))["deviceId"], s7.device_id, "... and it is saved")
    s8 = store.Store(folder)
    s8.load()
    t.ok(s8.device_id == s7.device_id and s8.cert_pem == s7.cert_pem and not s8.notes, "... once only")
    # the fence
    os.environ["NFUA_PHONELINK_FENCE"] = w.path("elsewhere")
    t.raises(safety.Refused, lambda: store.Store(w.path("store2")).load(), "store refuses to write outside the fence")
    os.environ["NFUA_PHONELINK_FENCE"] = w.root


def gate():
    t.ok(safety.gate() is None, "no gate in the sandbox")
    for marker in ("CLAUDE_X", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[marker] = "1"
        try:
            t.ok(safety.gate() is not None, "gate shut with %s" % marker)
            t.raises(safety.Refused, safety.require, "require() refuses (%s)" % marker)
        finally:
            os.environ.pop(marker, None)
    t.ok(interop.PHONE_APP_NAME and isinstance(interop.PHONE_APP_STORES, tuple), "phone app name in ONE constant")


def command_line():
    import subprocess
    run = [sys.executable, os.path.join(HERE, "run.py")]
    env = dict(os.environ)
    folder = os.path.join(w.home, ".config", "nfua", "phonelink")

    def cli(*a, extra=None):
        e = dict(env, **(extra or {}))
        r = subprocess.run(run + list(a), capture_output=True, text=True, timeout=60, env=e)
        return r.returncode, r.stdout, r.stderr
    rc, out, _e = cli("--list", "--json")
    t.ok(rc == 0 and json.loads(out) == {"devices": []}, "--list --json before set-up: empty", out)
    rc, out, _e = cli("--status", "--json")
    st = json.loads(out) if rc == 0 else {}
    t.ok(rc == 0 and st.get("identity") is None and st.get("folder") == folder, "--status before set-up", out[:200])
    # nfua_common.cli convention: exit 0, "running": false + "pid": null when no daemon runs (the shell's
    # status read a JSON without "running" as up: "process not found but own status says up")
    t.ok(rc == 0 and st.get("running") is False and "pid" in st and st["pid"] is None and st.get("daemon") is False,
         "--status --json with no daemon: running false, pid null, exit 0", out[:200])
    rc, out, _e = cli("--status")
    t.ok(rc == 0 and "(not running)" in out.splitlines()[0], "--status (text) with no daemon says not running", out[:200])
    t.ok(not os.path.exists(folder), "read-only commands create nothing")
    s = store.Store(folder)
    s.load()
    peer_pem, _k, _d = fake_phone.make_cert("v" * 32)
    peer = identity.Peer.from_packet(Packet(names.T_IDENTITY, {"deviceId": "v" * 32, "deviceName": "Pixel",
                                                               "deviceType": "phone", "protocolVersion": 8}))
    s.trust(peer, certs.load(peer_pem), "192.0.2.9")
    before_files = sorted(os.listdir(folder))
    rc, out, _e = cli("--list", "--json", extra={"CLAUDE_X": "1"})
    devs = json.loads(out)["devices"] if rc == 0 else []
    t.ok(rc == 0 and len(devs) == 1 and devs[0]["name"] == "Pixel" and devs[0]["id"] == "v" * 32,
         "--list --json from a Claude session lists the paired phone", out[:200])
    rc, out, _e = cli("--status", "--json", extra={"CLAUDE_X": "1"})
    st = json.loads(out) if rc == 0 else {}
    t.ok(st.get("read_only") and st.get("identity", {}).get("id") == s.device_id, "--status: identity, read-only flag")
    t.eq(sorted(os.listdir(folder)), before_files, "read-only commands changed no file")
    rc, _o, _e = cli("--bogus")
    t.eq(rc, 2, "unknown option: usage error")


def start_without_phone():
    """H-40: `--start` (the sign-in autostart) exits 0 at once when no phone is paired: no daemon,
    no unit, no bus, no file. Every run here is read-only mode (or a Claude session), so even a
    broken shortcut could never start a daemon: it would only refuse (exit 1)."""
    import subprocess
    import time
    run = [sys.executable, os.path.join(HERE, "run.py"), "--start"]
    home = w.path("empty-home")
    os.makedirs(home)
    record = w.path("restart-calls.jsonl")
    from nfua_common import automation
    base = {k: v for k, v in os.environ.items()
            if not automation.is_marker(k) and not k.startswith(("XDG_", "NFUA_PHONELINK_"))}
    base.update({"HOME": home, "NFUA_PHONELINK_TEST": "1", "NFUA_PHONELINK_FENCE": w.root,
                 "NFUA_PHONELINK_READONLY": "1", "NFUA_COMMON_RESTART_TEST": record,
                 "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + w.path("no-bus")})

    def start(extra=None):
        t0 = time.monotonic()
        r = subprocess.run(run, capture_output=True, text=True, timeout=60, env=dict(base, **(extra or {})))
        return r.returncode, r.stdout + r.stderr, time.monotonic() - t0
    rc, out, took = start()
    t.ok(rc == 0 and "no paired phone" in out, "--start in an empty HOME: exit 0, nothing to start", (rc, out[-300:]))
    t.ok(took < 10, "... at once (%.1f s, no bus, no network)" % took)
    t.eq(os.listdir(home), [], "... and no file made in the empty HOME")
    t.ok(not os.path.exists(record), "... and no unit asked for")
    rc, out, _ = start({"CLAUDE_X": "1"})
    t.eq(rc, 0, "no paired phone from a Claude session: exit 0 too (nothing to refuse)", out[-200:])
    folder = os.path.join(home, ".config", "nfua", "phonelink")
    os.makedirs(folder)
    dev = os.path.join(folder, "devices.json")
    with open(dev, "w") as f:
        json.dump({"version": 1, "devices": {}}, f)
    rc, out, _ = start()
    t.eq(rc, 0, "devices.json with no device: exit 0", out[-200:])
    with open(dev, "w") as f:
        json.dump({"version": 1, "devices": {"p" * 32: {"name": "Phone", "type": "phone"}}}, f)
    rc, out, _ = start()
    t.ok(rc == 1 and "Read-only" in out, "a paired phone: --start goes on (here it meets read-only mode)", (rc, out[-200:]))
    with open(dev, "w") as f:
        f.write("{broken")
    rc, out, _ = start()
    t.ok(rc == 1 and os.path.exists(dev), "an unreadable devices.json: goes on as well, the file left alone", (rc, out[-200:]))
    t.ok(not os.path.exists(record), "no unit asked for in any case")
    sys.path.insert(0, HERE)
    import importlib.util
    spec = importlib.util.spec_from_file_location("plrun", os.path.join(HERE, "run.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    t.eq((m.paired_count(w.path("nowhere")), m.paired_count(folder)), (0, None), "paired_count: missing 0, broken None")


def mdns_helpers():
    from nfua_phonelink.proto import mdns
    me = identity.Me("m" * 32, "Desk: PC")
    recs = mdns.txt_records(me)
    t.eq(mdns.parse_txt(recs), {"id": "m" * 32, "name": "Desk PC", "type": "desktop", "protocol": "8"},
         "mDNS TXT fields: id, name, type, protocol")
    t.eq(mdns.parse_txt([b"ID=x", b"junk", b"\xff\xfe=1", b"k=" + b"v" * 400, b"a=1", b"a=2"]), {"id": "x", "a": "1"},
         "TXT parsing: case, junk, bad UTF-8, long values, first wins")
    old = os.environ.pop("NFUA_PHONELINK_AVAHI_BUS", None)
    t.eq(mdns.bus_address(), "", "in a test harness without a stand-in, mDNS stays off (never the real avahi)")
    os.environ["NFUA_PHONELINK_AVAHI_BUS"] = "unix:path=/nonexistent"
    t.eq(mdns.bus_address(), "unix:path=/nonexistent", "... and uses the stand-in's bus when given")
    del os.environ["NFUA_PHONELINK_AVAHI_BUS"]
    if old is not None:
        os.environ["NFUA_PHONELINK_AVAHI_BUS"] = old
    from nfua_phonelink import settings as settings_mod
    t.eq(settings_mod.clean_addresses(["10.0.0.9", "10.0.0.9", "8.8.8.8", 5, " fe80::1 "]), ["10.0.0.9", "fe80::1"],
         "typed addresses: local network only, no repeats")


def namespace_rule():
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(HERE, "tests", "test_link.py")], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, NFUA_PHONELINK_FAKE_NO_USERNS="1"))
    out = r.stdout
    t.ok(r.returncode == 0 and "NOT TESTED" in out and "link: 0 passed, 0 failed" in out and "PASS" not in out,
         "blocked user namespaces: network tests say NOT TESTED, nothing runs", out[-300:])


for fn in (packets, lines, identities, certificates, stores, gate, command_line, start_without_phone, mdns_helpers,
           namespace_rule):
    t.section(fn)
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
sys.exit(t.finish())
