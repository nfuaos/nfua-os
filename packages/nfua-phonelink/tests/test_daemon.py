"""The real daemon process end to end, on the harness's hidden screen and private session bus,
inside a private network namespace: a stand-in notification server owned by this test, a
stand-in phone, the real X clipboard, stand-in programs for sound / opening / the reply box.

Covers: start and the bus name, one copy only, the Claude gate at start and on D-Bus calls
(the caller's environment), pairing through the notification card, forged notification signals
ignored, the D-Bus API (devices, ring, send text / files, options, status), phone notifications as
real cards (markup escaped, picture, buttons, dismiss sync), the reply button, links opened through
the opener, ringing with the player and Stop, the clipboard both ways through X (secrets stay),
the command line against the daemon, quitting on SIGTERM.
"""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import automation, testing   # noqa: E402
import netns   # noqa: E402

try:
    # Started again inside the namespace without agent markers: the daemon judges its callers by their
    # start-up environment (/proc/<pid>/environ), which it can only read for processes started
    # inside the same user namespace.
    netns.isolate(reexec=True, drop_prefixes=automation.prefixes())
except netns.Unavailable as e:
    print("NOT TESTED: the daemon tests need their own network namespace (%s)" % e)
    print("daemon: 0 passed, 0 failed")
    sys.exit(0)
except netns.NotIsolated as e:
    print("FAIL network isolation: %s" % e)
    print("daemon: 0 passed, 1 failed")
    sys.exit(1)

from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("daemon")
t.ok(netns.check(), "running in a private network namespace (loopback only)")
t.ok(os.environ.get("NFUA_HIDDEN_DISPLAY") and os.environ.get("DISPLAY") not in (None, "", ":0"),
     "on the harness's hidden screen")
before = sandbox.fingerprint()
w = sandbox.World().apply()

import gi   # noqa: E402

gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk   # noqa: E402

from nfua_phonelink.dbus_api import IFACE, NAME, PATH   # noqa: E402
from nfua_phonelink.proto import names   # noqa: E402
import fake_phone   # noqa: E402
from netrig import LIVE, spin, stop_all   # noqa: E402
from standin_notify import Notifications   # noqa: E402
from standin_avahi import Avahi   # noqa: E402

Gtk.init_check([])
BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
RUN = [sys.executable, os.path.join(HERE, "run.py")]
LOG = w.path("outside.log")
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


def standin(name, body):
    p = w.path(name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho \"%s $*\" >> %s\n%s\n" % (name, LOG, body))
    os.chmod(p, 0o755)
    return p


def outside(prefix):
    try:
        return [line.rstrip("\n") for line in open(LOG) if line.startswith(prefix)]
    except OSError:
        return []


ENV = dict(os.environ, NFUA_PHONELINK_AVAHI_BUS=os.environ["DBUS_SESSION_BUS_ADDRESS"], NFUA_PHONELINK_MDNS_RETRY="0.5,1",
           NFUA_PHONELINK_DEBUG="1", NFUA_PHONELINK_BIND="127.0.0.1", NFUA_PHONELINK_TARGETS="127.0.0.2",
           NFUA_PHONELINK_LOOPBACK="1", NFUA_PHONELINK_PLAYER=standin("player", "exec sleep 30"),
           NFUA_PHONELINK_OPEN=standin("open", "exit 0"), NFUA_PHONELINK_LAUNCH=standin("launch", "exit 0"))


def dcall(method, args=None, sig=None, timeout=8000):
    return BUS.call_sync(NAME, PATH, IFACE, method, GLib.Variant(sig, tuple(args)) if sig else None, None,
                         Gio.DBusCallFlags.NONE, timeout, None).unpack()


def has_owner(name):
    return BUS.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                         GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 2000,
                         None).unpack()[0]


def clipboard_text():
    cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    return cb.wait_for_text()


# ---------------------------------------------------------------- the run
notes = Notifications(BUS, spin)
spin(lambda: notes.owned, 5)
avahi = Avahi(BUS)                                  # mDNS stand-in on the PRIVATE bus only
spin(lambda: avahi.owned, 5)
t.ok(avahi.owned, "stand-in avahi on the private bus")
t.ok(notes.owned, "stand-in notification server on the private bus")

r = subprocess.run(RUN + ["--daemon"], env=dict(ENV, CLAUDE_X="1"), capture_output=True, text=True, timeout=30)
t.ok(r.returncode == 1 and "automation" in r.stderr and not has_owner(NAME), "daemon refuses to start from an automation session")

daemon_log = open(w.path("daemon.out"), "w")
daemon = subprocess.Popen(RUN + ["--daemon"], env=ENV, stdout=daemon_log, stderr=subprocess.STDOUT)
t.ok(spin(lambda: has_owner(NAME), 15), "daemon owns its bus name")
cfg = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "phonelink")
t.ok(spin(lambda: os.path.isfile(os.path.join(cfg, "certificate.pem")), 5), "daemon made its identity")
second = subprocess.run(RUN + ["--daemon"], env=ENV, capture_output=True, text=True, timeout=30)
t.eq(second.returncode, 0, "a second copy leaves at once")
t.ok(daemon.poll() is None, "the first copy keeps running")

phone = fake_phone.Phone(w.root, ip="127.0.0.2")
phone.pc_cert_pem = open(os.path.join(cfg, "certificate.pem"), "rb").read()
LIVE.append(phone)
phone.start()
phone.auto_connect = False
phone.announce()
t.ok(spin(lambda: phone.connected.is_set(), 8), "phone linked to the daemon")


def section_pairing():
    phone.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    card = notes.wait(lambda c: c["actions"] == ["accept", "refuse", "default"])
    t.ok(card and card["hints"].get("urgency") == 2, "pairing card from the daemon")
    other = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
                                                     Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                                                     Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    notes.click(card, "accept", conn=other)            # a forged signal from another connection
    t.ok(phone.expect(names.T_PAIR, 1.0) is None, "a forged button press from another program is ignored")
    other.close_sync(None)
    notes.click(card, "accept")
    t.eq((phone.expect(names.T_PAIR) or {}).get("body"), {"pair": True}, "Pair on the card pairs")
    devs = []
    spin(lambda: [d for d in json.loads(dcall("Devices")[0]) if d.get("paired")], 5)
    devs = json.loads(dcall("Devices")[0])
    t.ok(devs and devs[0]["id"] == phone.id and devs[0]["paired"] and devs[0]["reachable"], "Devices() lists it paired")
    t.eq((phone.expect(names.T_NOTIFICATION_REQUEST) or {}).get("body"), {"request": True},
         "daemon asks for the phone's notifications")


def section_api():
    dcall("Ring", [phone.id], "(s)")
    t.ok(phone.expect(names.T_FINDMYPHONE) is not None, "Ring() rings the phone")
    dcall("SendText", [phone.id, "via D-Bus"], "(ss)")
    t.eq((phone.expect(names.T_SHARE) or {}).get("body"), {"text": "via D-Bus"}, "SendText()")
    f = w.path("note.txt")
    open(f, "w").write("file body")
    t.eq(dcall("SendFiles", [phone.id, [f]], "(sas)"), (1,), "SendFiles() takes the file")
    phone.expect(names.T_SHARE_UPDATE)
    pkt = phone.expect(names.T_SHARE)
    fut = fake_phone.Future(phone.fetch, pkt) if pkt else None
    if fut:
        spin(fut.ready, 10)
    t.ok(fut and fut.result and fut.result[0] == b"file body", "file arrives on the phone")
    for method, args, sig, err in (("Ring", ["nope"], "(s)", "NoSuchDevice"),
                                   ("SendFiles", [phone.id, [w.path("missing")]], "(sas)", "NoSuchFile"),
                                   ("SetOption", ["bogus", GLib.Variant("b", True)], "(sv)", "Invalid")):
        try:
            dcall(method, args, sig)
            t.ok(False, "%s refused with %s" % (method, err))
        except GLib.Error as e:
            t.ok(err in (Gio.DBusError.get_remote_error(e) or ""), "%s refused with %s" % (method, err), e.message)
    dcall("SetOption", ["open_links", GLib.Variant("b", False)], "(sv)")
    st = json.loads(dcall("Status")[0])
    t.ok(st["settings"]["open_links"] is False and st["id"] and st["port"] == 1716, "SetOption() and Status()")
    dcall("SetOption", ["open_links", GLib.Variant("b", True)], "(sv)")
    # the caller's environment decides: a Claude session's call is refused, reading works
    script = ("import sys; from gi.repository import Gio, GLib; b=Gio.bus_get_sync(Gio.BusType.SESSION,None)\n"
              "m=sys.argv[1]; a=GLib.Variant('(s)',(sys.argv[2],)) if len(sys.argv)>2 else None\n"
              "try:\n b.call_sync('%s','%s','%s',m,a,None,0,5000,None); print('OK')\n"
              "except GLib.Error as e: print(Gio.DBusError.get_remote_error(e))" % (NAME, PATH, IFACE))
    claude = dict(ENV, CLAUDE_X="1")
    r1 = subprocess.run([sys.executable, "-c", script, "Ring", phone.id], env=claude, capture_output=True, text=True)
    t.ok(r1.stdout.strip().endswith("Refused"), "a Claude session cannot ring through D-Bus", r1.stdout + r1.stderr)
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        r_m = subprocess.run([sys.executable, "-c", script, "Ring", phone.id], env=dict(ENV, **{marker: "1"}),
                             capture_output=True, text=True)
        t.ok(r_m.stdout.strip().endswith("Refused"), "%s cannot ring through D-Bus" % marker, r_m.stdout + r_m.stderr)
    t.ok(phone.expect(names.T_FINDMYPHONE, 0.6) is None, "nothing reached the phone")
    r2 = subprocess.run([sys.executable, "-c", script, "Status"], env=claude, capture_output=True, text=True)
    t.eq(r2.stdout.strip(), "OK", "a Claude session may read Status()")
    r3 = subprocess.run([sys.executable, "-c", script, "Ring", phone.id], env=ENV, capture_output=True, text=True)
    t.eq(r3.stdout.strip(), "OK", "the same call from the user's session works")
    phone.expect(names.T_FINDMYPHONE)


def section_notifications():
    body = {"id": "chat-1", "appName": "Chat", "title": "Bob", "text": "<b>bold</b> & co", "requestReplyId": "rr-9",
            "actions": ["Mark read"], "payloadHash": "a" * 32, "isClearable": True}
    phone.offer(names.T_NOTIFICATION, body, PNG)
    card = notes.wait(lambda c: c["summary"] == "Bob")
    t.ok(card and card["app"] == "Chat · Test Phone", "phone notification is a real card", card)
    t.eq((card or {}).get("body"), "&lt;b&gt;bold&lt;/b&gt; &amp; co", "its text is escaped for the markup")
    t.eq((card or {}).get("actions"), ["reply", "a0", "default"], "Reply, the phone's action, a click opens Phone Link")
    img = (card or {}).get("hints", {}).get("image-path", "")
    t.ok(img.startswith("file://") and open(img[7:], "rb").read() == PNG, "its picture is the phone's icon",
         (card or {}).get("hints"))
    t.eq((card or {}).get("app_icon"), img, "the phone app's icon is the card's app icon too")
    notes.click(card, "reply")
    t.ok(spin(lambda: outside("launch"), 5) and "--reply %s --reply-id rr-9" % phone.id in outside("launch")[-1],
         "Reply starts the reply box")
    dcall("Reply", [phone.id, "rr-9", "on my way"], "(sss)")
    t.eq((phone.expect(names.T_NOTIFICATION_REPLY) or {}).get("body"),
         {"requestReplyId": "rr-9", "message": "on my way"}, "Reply() reaches the phone")
    notes.click(card, "a0")
    t.eq((phone.expect(names.T_NOTIFICATION_ACTION) or {}).get("body"), {"key": "chat-1", "action": "Mark read"},
         "the phone's action button")
    notes.click_and_close(card, "default")
    t.ok(spin(lambda: [x for x in outside("launch") if "--device %s" % phone.id in x], 5),
         "a click on the card opens Phone Link on the phone")
    t.ok(phone.expect(names.T_NOTIFICATION_REQUEST, 0.8) is None, "the close after the click is not a dismissal")
    phone.offer(names.T_NOTIFICATION, dict(body, text="again"), PNG)
    card = notes.wait(lambda c: c["summary"] == "Bob" and c["body"] == "again")
    notes.dismiss(card)
    t.eq((phone.expect(names.T_NOTIFICATION_REQUEST) or {}).get("body"), {"cancel": "chat-1"},
         "dismissing the card dismisses it on the phone")
    phone.send(names.T_NOTIFICATION, {"id": "mail-2", "appName": "Mail", "title": "Hi", "text": "x"})
    c2 = notes.wait(lambda c: c["summary"] == "Hi")
    phone.send(names.T_NOTIFICATION, {"id": "mail-2", "isCancel": True})
    t.ok(c2 and spin(lambda: c2["id"] in notes.closed), "dismissed on the phone: card closed")


def section_links_and_ring():
    phone.send(names.T_SHARE, {"url": "https://example.org/from-phone"})
    t.ok(spin(lambda: [x for x in outside("open") if x.endswith("https://example.org/from-phone")], 5),
         "a link from the phone goes to the opener")
    phone.send(names.T_SHARE, {"url": "file:///etc/passwd"})
    spin(timeout=0.8)
    t.ok(not [x for x in outside("open") if "passwd" in x], "a file: link is not opened")
    phone.send(names.T_FINDMYPHONE, {})
    card = notes.wait(lambda c: c["actions"] == ["stop"])
    t.ok(card and spin(lambda: [x for x in outside("player") if "phone-incoming-call" in x], 5),
         "the phone looks for the PC: it plays the ringing sound")
    st = json.loads(dcall("Status")[0])
    t.ok(st.get("ringing") is True, "Status() says ringing")
    notes.click(card, "stop")
    t.ok(spin(lambda: not json.loads(dcall("Status")[0]).get("ringing"), 5) and spin(lambda: card["id"] in notes.closed),
         "Stop ends the ringing and closes the card")


def section_clipboard():
    phone.send(names.T_CLIPBOARD, {"content": "copied on the phone"})
    t.ok(spin(lambda: clipboard_text() == "copied on the phone", 5), "phone's clipboard lands in X")
    t.ok(phone.expect(names.T_CLIPBOARD, 0.8) is None, "no echo to the phone")
    owner = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "clip_owner.py"), "copied on the PC", "4"],
                             env=ENV, stdout=subprocess.PIPE, text=True)
    t.eq((phone.expect(names.T_CLIPBOARD, 6) or {}).get("body"), {"content": "copied on the PC"},
         "another program's copy goes to the phone")
    owner.wait(10)
    owner = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "clip_owner.py"), "s3cret!", "3",
                              "--secret"], env=ENV, stdout=subprocess.PIPE, text=True)
    t.ok(phone.expect(names.T_CLIPBOARD, 2.5) is None, "a password manager's secret is not sent")
    owner.wait(10)


def section_mdns():
    st = json.loads(dcall("Status")[0])
    spin(lambda: avahi.announced(), 5)
    ann = avahi.announced()
    t.ok(len(ann) == 1 and ann[0]["name"] == st["id"] and ann[0]["type"] == "_kdeconnect._udp" and
         ann[0]["port"] == st["port"] and ann[0]["protocol"] == 0, "announced over mDNS: our id, our TCP port, IPv4", ann)
    t.eq((ann[0] if ann else {}).get("txt"), {"id": st["id"], "name": st["name"], "type": "desktop", "protocol": "8"},
         "the TXT fields the phone apps read")
    t.ok([b for b in avahi.browsers.values() if b["started"] and b["type"] == "_kdeconnect._udp"],
         "browsing for phones")
    # an iPhone-like phone: hears no broadcast, only shows up in mDNS
    ip = fake_phone.Phone(w.root, ip="127.0.0.3", name="iPhone Test")
    ip.pc_cert_pem = open(os.path.join(cfg, "certificate.pem"), "rb").read()
    LIVE.append(ip)
    ip.start(udp=False)
    avahi.show(ip.id, "127.0.0.3", ip.tcp_port, {"id": ip.id, "name": "iPhone Test", "type": "phone", "protocol": "8"})
    t.ok(spin(lambda: ip.connected.is_set(), 8), "a phone found by mDNS is dialled and linked")
    devs = json.loads(dcall("Devices")[0])
    t.ok([d for d in devs if d["id"] == ip.id and d["reachable"] and d["name"] == "iPhone Test"],
         "it shows in Devices()")
    n = len(avahi.calls)
    avahi.show(st["id"], "127.0.0.1", st["port"], {"id": st["id"], "protocol": "8"})
    spin(timeout=0.8)
    t.ok("ResolveService" not in avahi.calls[n:], "our own announcement is not even resolved")
    dcall("SetName", ["Desk Two"], "(s)")
    t.ok(spin(lambda: [g for g in avahi.groups.values() if g["txt_updates"] and
                       g["txt_updates"][-1].get("name") == "Desk Two"], 5), "a new name updates the mDNS TXT")
    # a sleeping phone: no answer to the resolve at first; quiet retries, then it links
    sp = fake_phone.Phone(w.root, ip="127.0.0.5", name="Sleepy Phone")
    sp.pc_cert_pem = ip.pc_cert_pem
    LIVE.append(sp)
    sp.start(udp=False)
    n = avahi.calls.count("ResolveService")
    avahi.appear(sp.id)
    spin(lambda: avahi.calls.count("ResolveService") >= n + 2, 5)
    t.ok(avahi.calls.count("ResolveService") >= n + 2 and not sp.connected.is_set(),
         "a phone that does not answer is resolved again later")
    avahi.answer(sp.id, "127.0.0.5", sp.tcp_port, {"id": sp.id, "name": "Sleepy Phone", "type": "phone", "protocol": "8"})
    t.ok(spin(lambda: sp.connected.is_set(), 6), "... and linked once it answers")
    log_file = os.path.join(os.environ["XDG_CACHE_HOME"], "nfua", "phonelink", "daemon.log")
    warn = [l for l in open(log_file) if "WARNING" in l and "ResolveService" in l]
    t.eq(warn, [], "a resolve that times out is no warning in the log")
    sp.stop()
    # a typed-in address: the phone there is told we are here and connects
    ap = fake_phone.Phone(w.root, ip="127.0.0.4", name="Typed Phone")
    ap.pc_cert_pem = ip.pc_cert_pem
    LIVE.append(ap)
    ap.start()
    t.eq(dcall("AddAddress", ["127.0.0.4"], "(s)"), (1,), "AddAddress() tells the address")
    t.ok(spin(lambda: ap.connected.is_set(), 8), "the phone at the typed address links")
    t.eq(json.loads(dcall("Status")[0])["settings"]["addresses"], ["127.0.0.4"], "the address is kept")
    try:
        dcall("AddAddress", ["8.8.8.8"], "(s)")
        t.ok(False, "an address outside the local network is refused")
    except GLib.Error as e:
        t.ok("Invalid" in (Gio.DBusError.get_remote_error(e) or ""), "an address outside the local network is refused")
    r = subprocess.run(RUN + ["--connect", "127.0.0.4"], env=dict(ENV, CLAUDE_X="1"), capture_output=True, text=True,
                       timeout=30)
    t.ok(r.returncode == 1 and "Refused" in r.stderr, "--connect from a Claude session is refused", r.stderr)
    dcall("RemoveAddress", ["127.0.0.4"], "(s)")
    t.eq(json.loads(dcall("Status")[0])["settings"]["addresses"], [], "RemoveAddress()")
    for p in (ip, ap):
        p.stop()


def section_cli():
    r = subprocess.run(RUN + ["--status", "--json"], env=ENV, capture_output=True, text=True, timeout=30)
    st = json.loads(r.stdout) if r.returncode == 0 else {}
    t.ok(st.get("daemon") is True and [d for d in st.get("devices", []) if d["id"] == phone.id and d["reachable"]],
         "--status asks the running daemon", r.stdout[:200] + r.stderr[:200])
    t.ok(st.get("running") is True and isinstance(st.get("pid"), int) and st["pid"] > 0
         and os.path.exists("/proc/%d" % st["pid"]) and "--daemon" in open("/proc/%d/cmdline" % st["pid"]).read(),
         "--status with the daemon: running true, pid = the daemon's process", str({k: st.get(k) for k in ("running", "pid")}))
    f = w.path("cli.txt")
    open(f, "w").write("from the command line")
    r = subprocess.run(RUN + ["--send", f], env=ENV, capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 0, "--send FILE to the only connected phone", r.stderr)
    pkt = phone.expect(names.T_SHARE)
    while pkt and "filename" not in pkt["body"]:
        pkt = phone.expect(names.T_SHARE)
    fut = fake_phone.Future(phone.fetch, pkt) if pkt else None
    if fut:
        spin(fut.ready, 10)
    t.ok(fut and fut.result and fut.result[0] == b"from the command line", "the file arrives")
    r = subprocess.run(RUN + ["--ring"], env=dict(ENV, CLAUDE_X="1"), capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 1 and "Refused" in r.stderr, "--ring from a Claude session is refused", r.stderr)
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        r2 = subprocess.run(RUN + ["--ring"], env=dict(ENV, **{marker: "1"}), capture_output=True, text=True, timeout=30)
        t.ok(r2.returncode == 1 and "Refused" in r2.stderr, "--ring from %s is refused" % marker, r2.stderr)


for fn in (section_pairing, section_api, section_notifications, section_links_and_ring, section_clipboard,
           section_mdns, section_cli):
    t.section(fn)

def owner_pid():
    return BUS.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "GetConnectionUnixProcessID", GLib.Variant("(s)", (NAME,)), GLib.VariantType("(u)"),
                         Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]


# --restart (what the shell runs when deploying): the old copy quits, a new one comes up as the unit
first = owner_pid()
t.eq(first, daemon.pid, "the daemon we started owns the name")
phone.auto_connect = True
r = subprocess.run(RUN + ["--restart"], env=dict(ENV, CLAUDE_X="1"), capture_output=True, text=True, timeout=60)
t.eq(r.returncode, 0, "--restart works (also from a Claude session)", r.stdout + r.stderr)
try:
    old_rc = daemon.wait(5)
except subprocess.TimeoutExpired:
    old_rc = None
t.eq(old_rc, 0, "the old copy quit cleanly")
calls = [c for c in __import__("nfua_common.restart", fromlist=["x"]).test_calls() if c.get("unit") == "nfua-phonelink"]
t.ok(any(c.get("op") == "start" for c in calls), "the new copy was asked for as the unit nfua-phonelink", calls)
spin(lambda: has_owner(NAME), 10)
new = owner_pid() if has_owner(NAME) else None
env_ok = False
if new:
    raw_env = open("/proc/%d/environ" % new, "rb").read()
    env = raw_env.split(b"\0")
    env_ok = ("DISPLAY=" + os.environ["DISPLAY"]).encode() in env and not automation.env_keys(raw_env)
t.ok(new and new != first and env_ok, "a new copy runs, this test's own, without CLAUDE*", new)
t.ok(spin(lambda: phone.connected.is_set(), 10), "the phone links again to the new copy")

start = time.monotonic()
if new and env_ok:
    os.kill(new, signal.SIGTERM)                    # by pid, checked above
gone = spin(lambda: not os.path.exists("/proc/%d" % new) if new else True, 5)
took = time.monotonic() - start
t.ok(gone and took < 2.0, "SIGTERM: the daemon quits at once", "%.2fs" % took)
t.ok(spin(lambda: not has_owner(NAME), 3), "bus name released")
t.ok(phone.wait_closed(3), "the phone's link closed")
t.ok(spin(lambda: all(g["freed"] for g in avahi.groups.values()) and avahi.groups, 3),
     "the mDNS announcement is withdrawn when the daemon stops")
daemon_log.close()
log_text = open(w.path("daemon.out")).read()
t.ok("Traceback" not in log_text, "no tracebacks in the daemon's output", log_text[-600:])
if t.failed:
    print("---- daemon output (last 40 lines)\n" + "\n".join(log_text.splitlines()[-40:]))

stop_all()
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
sys.exit(t.finish())
