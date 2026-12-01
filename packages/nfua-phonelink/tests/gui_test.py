"""The Phone Link window and reply box on the harness's hidden 4K screen at scale 2, against the
real daemon and a stand-in phone inside a private network namespace (plus a stand-in notification
server on the private bus). Pages: offline (Start Phone Link), help, a phone not paired, pairing
asked here (the key equals the phone's), paired with battery, Ring / Send clipboard / Send files with
the transfer list, Settings (a switch, a new name), a pairing asked by a second phone, Unpair (a
No-default question), the reply box, read-only in a Claude session, the daemon going away.
Screenshots in shots/<page>-<dark|light>.png.

    gui_test.py dark|light
Never touches :0, the real home, the real network or a real phone."""
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import automation   # noqa: E402
import netns   # noqa: E402

try:
    netns.isolate(reexec=True, drop_prefixes=automation.prefixes())
except netns.Unavailable as e:
    print("NOT TESTED: the window tests need their own network namespace (%s)" % e)
    print("gui-%s: 0 passed, 0 failed" % MODE)
    sys.exit(0)
except netns.NotIsolated as e:
    print("FAIL network isolation: %s" % e)
    print("gui-%s: 0 passed, 1 failed" % MODE)
    sys.exit(1)
os.environ["NFUA_SHELL_THEME"] = MODE

from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import scale, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import sandbox   # noqa: E402

testing.require_harness()
t = Checks("gui-" + MODE)
before = sandbox.fingerprint()
w = sandbox.World().apply()
os.environ["NFUA_SHELL_THEME"] = MODE
scale.qt_scaling_off("nfua-phonelink")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox   # noqa: E402
from nfua_common.qt import widgets   # noqa: E402

with widgets.plain_platform_theme():
    qapp = QApplication(["nfua-phonelink"])

import gi   # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from nfua_common import restart   # noqa: E402
from nfua_phonelink import interop   # noqa: E402
from nfua_phonelink.dbus_api import NAME   # noqa: E402
from nfua_phonelink.proto import certs, names   # noqa: E402
from nfua_phonelink.ui import reply as reply_mod, window   # noqa: E402
import fake_phone   # noqa: E402
from standin_notify import Notifications   # noqa: E402

SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=30):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


fake_phone.Phone.pump = staticmethod(lambda: spin(5))


def shot(widget, name):
    spin(150)
    path = os.path.join(SHOTS, "%s-%s.png" % (name, MODE))
    ok = widget.grab().save(path, "PNG")
    t.ok(ok and os.path.getsize(path) > 2000, "picture %s" % os.path.basename(path))


def standin(name, body):
    p = w.path(name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho \"%s $*\" >> %s\n%s\n" % (name, w.path("outside.log"), body))
    os.chmod(p, 0o755)
    return p


BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
notes = Notifications(BUS, lambda cond, timeout: until(cond, timeout))
until(lambda: notes.owned, 5)
ENV = dict(os.environ, NFUA_PHONELINK_BIND="127.0.0.1", NFUA_PHONELINK_TARGETS="127.0.0.2,127.0.0.3",
           NFUA_PHONELINK_LOOPBACK="1", NFUA_PHONELINK_PLAYER=standin("player", "exec sleep 30"),
           NFUA_PHONELINK_OPEN=standin("open", "exit 0"), NFUA_PHONELINK_LAUNCH=standin("launch", "exit 0"))
phones = []
daemon = None


def has_owner():
    return BUS.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                         GLib.Variant("(s)", (NAME,)), GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 2000,
                         None).unpack()[0]


app, win = window.build(scale_factor=2)
win.show()
until(lambda: win.painted, 5)
t.ok(win.page == "offline" and win.start_btn.isVisible(), "no daemon: the offline page with Start")
shot(win, "offline")
restart.test_calls(clear=True)
# In test mode the library records the unit AND starts the command detached with this process's
# environment: give it the test network first, then the daemon Start launches is the one we use.
os.environ.update({k: v for k, v in ENV.items() if k.startswith("NFUA_PHONELINK_")})
win.start_btn.click()
calls = restart.test_calls()
t.ok(any(c.get("op") == "start" and c.get("unit") == "nfua-phonelink" and "--daemon" in " ".join(c.get("argv", []))
         for c in calls), "Start asks for the user unit nfua-phonelink", calls)
t.ok(until(has_owner, 15), "Start brought the daemon up")


def daemon_pid():
    pid = BUS.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "GetConnectionUnixProcessID", GLib.Variant("(s)", (NAME,)), GLib.VariantType("(u)"),
                        Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    env = open("/proc/%d/environ" % pid, "rb").read().split(b"\0")
    mine = ("DISPLAY=" + os.environ["DISPLAY"]).encode() in env and b"NFUA_PHONELINK_TEST=1" in env
    return pid if mine else None


daemon = daemon_pid()
t.ok(daemon is not None, "the daemon is this test's own (its display and test marker)")
t.ok(until(lambda: win.page == "help" and win.c.status.get("name"), 8), "the window finds the daemon: help page")
pc_name = win.c.status.get("name", "")
t.ok(interop.PHONE_APP_NAME in win.help_steps[0].text() and pc_name in win.help_steps[2].text(),
     "help names the phone app and this PC")
t.ok(win.empty_note.isVisible(), "the list says no phone yet")
shot(win, "help")
cfg = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "phonelink")
pc_cert = open(os.path.join(cfg, "certificate.pem"), "rb").read()


def phone(ip, name):
    p = fake_phone.Phone(w.root, ip=ip, name=name)
    p.pc_cert_pem = pc_cert
    p.start()
    p.auto_connect = False
    phones.append(p)
    p.announce()
    until(lambda: p.connected.is_set(), 8)
    return p


def section_pairing():
    p = phone("127.0.0.2", "Pixel Test")
    t.ok(until(lambda: win.list.count() == 1, 5), "the phone shows in the list")
    t.ok("Pixel Test" in win.list.item(0).text() and "Not paired" in win.list.item(0).text(), "named, not paired")
    win.list.setCurrentRow(0)
    t.ok(until(lambda: win.page == "device" and win.pair_btn.isVisible() and win.pair_btn.isEnabled(), 3),
         "picking it opens its page with Pair")
    shot(win, "unpaired")
    win.pair_btn.click()
    req = p.expect(names.T_PAIR)
    ts = (req or {}).get("body", {}).get("timestamp", 0)
    want = fake_phone.android_key(p.cert_der, certs.der(certs.load(pc_cert)), ts)
    t.ok(until(lambda: win.key_label.isVisible() and win.key_label.text() == want, 4),
         "Pair shows the same key as the phone", (win.key_label.text(), want, ts))
    t.ok(win.cancel_btn.isVisible() and not win.refuse_btn.isVisible(), "while asking: Cancel")
    shot(win, "pairing")
    p.send(names.T_PAIR, {"pair": True})
    t.ok(until(lambda: win.act_card.isVisible() and not win.pair_card.isVisible(), 4), "accepted: the actions show")
    p.send(names.T_BATTERY, {"currentCharge": 76, "isCharging": False, "thresholdEvent": 0})
    t.ok(until(lambda: "76%" in win.dev_state.text(), 4), "battery in the state line", win.dev_state.text())
    t.ok(win.send_btn.isEnabled() and win.ring_btn.isEnabled() and win.clip_btn.isEnabled(), "the actions are on")
    shot(win, "paired")
    win.ring_btn.click()
    t.ok(p.expect(names.T_FINDMYPHONE) is not None, "Ring phone rings it")
    qapp.clipboard().setText("from the window test")
    spin(300)
    win.clip_btn.click()
    got = None
    for _ in range(4):
        pkt = p.expect(names.T_SHARE, 3)
        if pkt and pkt["body"].get("text"):
            got = pkt["body"]["text"]
            break
    t.eq(got, "from the window test", "Send clipboard sends the copied text")
    f = w.path("photo.jpg")
    open(f, "wb").write(os.urandom(200 * 1024))
    win.send_files([f])
    pkt = p.expect(names.T_SHARE, 5)
    while pkt and "filename" not in pkt["body"]:
        pkt = p.expect(names.T_SHARE, 5)
    fut = fake_phone.Future(p.fetch, pkt) if pkt else None
    if fut:
        until(fut.ready, 10)
    t.ok(fut and fut.result and fut.result[0] == open(f, "rb").read(), "Send files sends the file")
    t.ok(until(lambda: win.tr_list.isVisible() and win.tr_list.count() == 1 and
               "photo.jpg" in win.transfers[next(iter(win.transfers))][3].text(), 4), "the transfer is listed")
    t.ok(until(lambda: "sent" in win.transfers[next(iter(win.transfers))][3].text(), 4), "... as sent")
    shot(win, "transfer")
    return p


def section_settings():
    win.settings_btn.click()
    t.ok(until(lambda: win.page == "settings" and win.name_edit.text() == pc_name, 3), "Settings shows this PC's name")
    t.ok(all(cb.isChecked() for cb in win.checks.values()), "every switch on by default")
    win.checks["open_links"].setChecked(False)
    t.ok(until(lambda: win.c.status.get("settings", {}).get("open_links") is False, 4), "a switch reaches the daemon")
    win.name_edit.setText("Desk PC")
    win.rename_btn.click()
    t.ok(until(lambda: win.c.status.get("name") == "Desk PC", 4), "Rename reaches the daemon")
    t.ok(win.fingerprint.text().count(":") >= 31, "this PC's key fingerprint is shown")
    shot(win, "settings")
    win.checks["open_links"].setChecked(True)


def section_request(p1):
    win.howto_btn.click()
    until(lambda: win.page == "help", 2)
    p2 = phone("127.0.0.3", "Tablet Test")
    until(lambda: win.list.count() == 2, 5)
    ts = int(time.time())
    p2.send(names.T_PAIR, {"pair": True, "timestamp": ts})
    want = fake_phone.android_key(p2.cert_der, certs.der(certs.load(pc_cert)), ts)
    t.ok(until(lambda: win.page == "device" and win.selected == p2.id and win.key_label.text() == want, 5),
         "a phone asking to pair brings up its page with the key")
    t.ok(win.pair_btn.isVisible() and win.refuse_btn.isVisible(), "Pair / Refuse")
    shot(win, "request")
    win.pair_btn.click()
    t.eq((p2.expect(names.T_PAIR) or {}).get("body"), {"pair": True}, "Pair accepts")
    t.ok(until(lambda: win.act_card.isVisible(), 3), "paired")
    # unpair the first phone: a question with No as the default
    for i in range(win.list.count()):
        if win.list.item(i).data(0x0100) == p1.id:
            win.list.setCurrentRow(i)
    until(lambda: win.selected == p1.id, 2)
    win.unpair_btn.click()
    until(lambda: getattr(win, "_unpair_box", None) is not None and win._unpair_box.isVisible(), 3)
    box = win._unpair_box
    t.ok(box.defaultButton() is box.button(QMessageBox.StandardButton.No), "Unpair asks, No is the default")
    shot(box, "unpair")
    box.button(QMessageBox.StandardButton.Yes).click()
    t.eq((p1.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "Yes unpairs")
    t.ok(until(lambda: (win.c.device(p1.id) or {}).get("paired") is False, 4), "the list shows it not paired")
    return p2


def section_reply(p2):
    box = reply_mod.ReplyBox(win.lk, p2.id, "rr-1", "Chat", "Bob", "Lunch at one?")
    box.show()
    until(lambda: box.isVisible(), 2)
    t.ok(not box.send_btn.isEnabled(), "an empty reply cannot be sent")
    box.edit.setPlainText("Yes, see you")
    t.ok(box.send_btn.isEnabled(), "a reply can be sent")
    shot(box, "reply")
    box.send_btn.click()
    t.eq((p2.expect(names.T_NOTIFICATION_REPLY) or {}).get("body"), {"requestReplyId": "rr-1", "message": "Yes, see you"},
         "the reply reaches the phone")
    t.ok(until(lambda: box.sent and not box.isVisible(), 3), "the box closes once sent")


def section_readonly():
    os.environ["CLAUDE_X"] = "1"
    try:
        win.apply_gate()
        t.ok(win.banner.isVisible() and "automation" in win.banner.text(), "automation session: a banner")
        t.ok(not win.send_btn.isEnabled() and not win.ring_btn.isEnabled() and not win.unpair_btn.isEnabled(),
             "Claude session: nothing can be sent or changed")
        shot(win, "readonly")
    finally:
        del os.environ["CLAUDE_X"]
        win.apply_gate()
    t.ok(not win.banner.isVisible(), "banner gone outside a Claude session")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[marker] = "1"
        try:
            win.apply_gate()
            t.ok(win.banner.isVisible() and not win.send_btn.isEnabled(),
                 "agent session (%s): banner shown and actions disabled" % marker)
        finally:
            os.environ.pop(marker, None)
            win.apply_gate()


def section_start_on_open():
    """H-40: `--start` at sign-in starts nothing while no phone is paired, so the real program's
    window (start_on_open) starts the daemon on demand when it opens and finds none; read-only
    mode (or a Claude session) keeps the offline page and starts nothing."""
    global daemon
    t.ok(until(lambda: not has_owner(), 5), "no daemon before the window opens")
    restart.test_calls(clear=True)
    os.environ["NFUA_PHONELINK_READONLY"] = "1"
    w_ro = window.Main(win.lk, start_on_open=True)
    w_ro.show()
    until(lambda: w_ro.painted, 5)
    spin(300)
    t.ok(w_ro.page == "offline" and not [c for c in restart.test_calls() if c.get("op") == "start"],
         "read-only: the window opens offline and starts nothing", restart.test_calls())
    w_ro.hide()
    w_ro.c.close()
    del os.environ["NFUA_PHONELINK_READONLY"]
    w_on = window.Main(win.lk, start_on_open=True)
    w_on.show()
    t.ok(until(lambda: any(c.get("op") == "start" and c.get("unit") == "nfua-phonelink"
                           for c in restart.test_calls()), 8),
         "opening the window with no daemon asks for the unit nfua-phonelink once", restart.test_calls())
    t.ok(until(has_owner, 15), "... and the daemon comes up for pairing")
    daemon = daemon_pid()
    t.ok(daemon is not None, "the started daemon is this test's own")
    t.ok(until(lambda: w_on.page == "help", 8), "the window leaves the offline page by itself")
    t.eq(len([c for c in restart.test_calls() if c.get("op") == "start"]), 1, "one start, not one per answer")
    w_on.hide()
    w_on.c.close()
    if daemon:
        os.kill(daemon, signal.SIGTERM)                 # by pid, checked to be this test's


p1 = p2 = None
try:
    for fn in (section_pairing, section_settings, section_request, section_reply, section_readonly):
        if fn is section_pairing:
            res = []
            t.section(lambda: res.append(section_pairing()), "pairing")
            p1 = res[0] if res else None
        elif fn is section_request:
            res = []
            t.section(lambda: res.append(section_request(p1)), "request")
            p2 = res[0] if res else None
        elif fn is section_reply:
            t.section(lambda: section_reply(p2), "reply")
        else:
            t.section(fn)
    if daemon:
        os.kill(daemon, signal.SIGTERM)                 # by pid, checked above to be this test's
    t.ok(until(lambda: win.page == "offline", 5), "daemon gone: the window says so")
    t.section(section_start_on_open, "start on open")
finally:
    for p in phones:
        p.stop()
    if daemon and until(lambda: not os.path.exists("/proc/%d" % daemon), 3) is False:
        os.kill(daemon, signal.SIGKILL)
win.hide()
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
testing.qt_exit(t)
