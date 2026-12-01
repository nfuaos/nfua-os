"""The features against a stand-in phone, with stand-in desktop adapters (notifications,
clipboard, ringing, opening, the reply box), inside a private network namespace.

Covers: capabilities, what happens on connect, phone notifications (icons, quiet ones, updates,
actions, reply, dismissing both ways, limits), files / links / text from the phone (safe names,
no overwrite, refusals, free space), files / links / text to the phone, the shared clipboard
(no echo, secrets stay, both switches, connect times), find my phone both ways, battery, ping,
the pairing card, unpairing and the Claude gate.
"""
import hashlib
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import netns   # noqa: E402

try:
    netns.isolate()
except netns.Unavailable as e:
    print("NOT TESTED: the feature tests need their own network namespace (%s)" % e)
    print("plugins: 0 passed, 0 failed")
    sys.exit(0)
except netns.NotIsolated as e:
    print("FAIL network isolation: %s" % e)
    print("plugins: 0 passed, 1 failed")
    sys.exit(1)

from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("plugins")
t.ok(netns.check(), "running in a private network namespace (loopback only)")
before = sandbox.fingerprint()
w = sandbox.World().apply()

from nfua_phonelink import safety   # noqa: E402
from nfua_phonelink.plugins import share as share_mod   # noqa: E402
from nfua_phonelink.proto import names   # noqa: E402
import fake_phone   # noqa: E402
from netrig import ServiceRig, spin, stop_all   # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


def capabilities():
    rig = ServiceRig(w, "caps")
    rig.a["clipboard"].text = "on the PC before"
    p = rig.paired_phone()
    body = (p.pc_tls_identity or {}).get("body", {})
    inc, out = set(body.get("incomingCapabilities", [])), set(body.get("outgoingCapabilities", []))
    t.ok({names.T_NOTIFICATION, names.T_SHARE, names.T_CLIPBOARD, names.T_CLIPBOARD_CONNECT, names.T_BATTERY,
          names.T_FINDMYPHONE, names.T_PING} <= inc, "identity lists what we take", sorted(inc))
    t.ok({names.T_NOTIFICATION_REQUEST, names.T_NOTIFICATION_REPLY, names.T_NOTIFICATION_ACTION, names.T_SHARE,
          names.T_CLIPBOARD, names.T_FINDMYPHONE} <= out, "identity lists what we send", sorted(out))
    t.ok(not any("runcommand" in x or "sftp" in x or "mousepad" in x for x in inc | out),
         "no remote commands, file browsing or remote input")
    p.connected.wait(0)


def on_connect():
    rig = ServiceRig(w, "conn")
    rig.a["clipboard"].text = "copied before the phone came"
    p = rig.phone().start()
    # the fake phone says it sends notifications and takes clipboard + notification requests
    caps = [names.T_NOTIFICATION, names.T_NOTIFICATION_REQUEST, names.T_CLIPBOARD, names.T_CLIPBOARD_CONNECT,
            names.T_SHARE, names.T_FINDMYPHONE, names.T_PING, names.T_BATTERY]
    p.caps_in = p.caps_out = caps
    p.auto_connect = False
    p.announce()
    spin(lambda: p.connected.is_set())
    p.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    card = None
    spin(lambda: rig.a["notifier"].find("pair:"))
    card = rig.a["notifier"].find("pair:%s" % p.id)
    t.ok(card and [k for k, _l in card["pair:%s" % p.id]["actions"]] == ["accept", "refuse", "default"],
         "pairing card with Pair / Refuse (a click opens Phone Link)")
    t.ok(card and rig.ev("pair-request")[-1]["key"] in card["pair:%s" % p.id]["body"], "card shows the key")
    rig.a["notifier"].on_action("pair:%s" % p.id, "accept")
    t.eq((p.expect(names.T_PAIR) or {}).get("body"), {"pair": True}, "Pair on the card pairs")
    req = p.expect(names.T_NOTIFICATION_REQUEST)
    t.eq((req or {}).get("body"), {"request": True}, "on connect: ask for the phone's notifications")
    clip = p.expect(names.T_CLIPBOARD_CONNECT)
    t.ok(clip and clip["body"].get("content") == "copied before the phone came" and clip["body"].get("timestamp", 0) > 0,
         "on connect: our clipboard with its time")
    t.ok("pair:%s" % p.id in rig.a["notifier"].closed, "pairing card closed once paired")
    # refuse by dismissing the card
    p2 = rig.phone(ip="127.0.0.3").start()
    p2.caps_in = p2.caps_out = caps
    p2.auto_connect = False
    p2.announce()
    spin(lambda: p2.connected.is_set())
    p2.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    spin(lambda: rig.a["notifier"].find("pair:%s" % p2.id))
    rig.a["notifier"].dismiss("pair:%s" % p2.id)
    t.eq((p2.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "dismissing the pairing card refuses")
    t.ok(not rig.store.is_trusted(p2.id), "not paired after dismissing")
    # a click on the (resident) pairing card: the card leaves the center, nothing is closed or
    # refused; the request stays open for the window, which the click opens
    p2.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
    spin(lambda: rig.a["notifier"].find("pair:%s" % p2.id))
    rig.a["notifier"].click("pair:%s" % p2.id, "default")
    t.eq(rig.a["launcher"].windows, [p2.id], "a click on the pairing card opens Phone Link")
    t.ok(p2.expect(names.T_PAIR, 0.6) is None and rig.s.engine.devices[p2.id].state == "requested-by-peer",
         "... and the request stays open (not refused)")
    rig.s.refuse(p2.id)
    t.eq((p2.expect(names.T_PAIR) or {}).get("body"), {"pair": False}, "refusing it later (in the window) works")


def notifications():
    rig = ServiceRig(w, "notes")
    n = rig.a["notifier"]
    p = rig.paired_phone()
    h = hashlib.md5(PNG).hexdigest()
    body = {"id": "0|com.chat|7|null|10", "appName": "Chat", "title": "Alice‮", "text": "Lunch?\x07",
            "isClearable": True, "requestReplyId": "r-123", "actions": ["Mark as read", "Mute"], "payloadHash": h,
            "silent": False, "time": str(int(time.time() * 1000))}
    p.offer(names.T_NOTIFICATION, body, PNG)
    spin(lambda: n.find("note:"), 5)
    cards = n.find("note:")
    tag, c = next(iter(cards.items())) if cards else (None, {})
    t.ok(c.get("app") == "Chat · Test Phone" and c.get("title") == "Alice" and c.get("body") == "Lunch?",
         "notification shown: app and phone, title, text (control and direction marks gone)", c)
    t.eq([k for k, _l in c.get("actions", [])], ["reply", "a0", "a1", "default"],
         "Reply first, then the phone's actions, a click opens Phone Link")
    t.ok(c.get("icon") and open(c["icon"], "rb").read() == PNG and c["icon"].endswith(h + ".png"),
         "icon fetched, cached by its hash")
    t.eq(c.get("urgency"), 1, "a new notification pops up")
    shows = n.shows("note:")
    p.send(names.T_NOTIFICATION, dict(body, silent=True))
    spin(timeout=0.5)
    t.eq(n.shows("note:"), shows, "the same one again (quiet) adds nothing")
    p.send(names.T_NOTIFICATION, dict(body, text="Lunch at 1?"))
    spin(lambda: n.shows("note:") > shows)
    t.ok(n.shown.get(tag, {}).get("body") == "Lunch at 1?" and len(n.find("note:")) == 1,
         "an update replaces its card")
    t.ok(n.shown.get(tag, {}).get("icon", "").endswith(h + ".png"), "icon from the cache when no payload comes")
    p.send(names.T_NOTIFICATION, {"id": "old-1", "appName": "Mail", "title": "Old", "text": "x", "silent": True})
    spin(lambda: len(n.find("note:")) == 2)
    old = [v for v in n.find("note:").values() if v["title"] == "Old"]
    t.ok(old and old[0]["urgency"] == 0, "a notification already on the phone goes in quietly")
    # buttons: at most 3, the phone's own "Reply" not twice
    p.send(names.T_NOTIFICATION, {"id": "many", "appName": "Chat", "title": "Many", "text": "t", "requestReplyId": "r-9",
                                  "actions": ["Reply", "Mark as read", "Mute"]})
    spin(lambda: [v for v in n.find("note:").values() if v["title"] == "Many"])
    many = [v for v in n.find("note:").values() if v["title"] == "Many"]
    t.eq([(k, lab) for k, lab in (many[0]["actions"] if many else [])],
         [("reply", "Reply"), ("a1", "Mark as read"), ("a2", "Mute"), ("default", "Open")],
         "at most 3 buttons; the phone's own Reply not twice")
    p.send(names.T_NOTIFICATION, {"id": "four", "appName": "Mail", "title": "Four", "text": "t", "requestReplyId": "r-4",
                                  "actions": ["Archive", "Delete", "Mark read"]})
    spin(lambda: [v for v in n.find("note:").values() if v["title"] == "Four"])
    four = [v for v in n.find("note:").values() if v["title"] == "Four"]
    t.eq([k for k, _l in (four[0]["actions"] if four else [])], ["reply", "a0", "a1", "default"],
         "Reply + two of the phone's actions when it has three")
    # a button press: the phone gets the action, the close that follows does NOT dismiss on the phone
    n.click(tag, "a1")
    act = p.expect(names.T_NOTIFICATION_ACTION)
    t.eq((act or {}).get("body"), {"key": body["id"], "action": "Mute"}, "phone action sent back")
    t.ok(p.expect(names.T_NOTIFICATION_REQUEST, 0.6) is None, "the close after a button press is not a dismissal")
    p.send(names.T_NOTIFICATION, dict(body, text="Lunch at two?"))
    spin(lambda: tag in n.shown)
    n.click(tag, "reply")
    rep = rig.a["launcher"].replies
    t.ok(rep and rep[-1][0] == p.id and rep[-1][1]["reply"] == "r-123" and rep[-1][1]["title"] == "Alice",
         "Reply opens the reply box")
    t.ok(p.expect(names.T_NOTIFICATION_REQUEST, 0.6) is None, "... and does not dismiss it on the phone")
    rig.s.reply(p.id, "r-123", "Yes!")
    t.eq((p.expect(names.T_NOTIFICATION_REPLY) or {}).get("body"), {"requestReplyId": "r-123", "message": "Yes!"},
         "reply sent to the phone")
    t.raises(ValueError, lambda: rig.s.reply(p.id, "r-123", "   "), "empty reply refused")
    p.send(names.T_NOTIFICATION, dict(body, text="Lunch at three?"))
    spin(lambda: tag in n.shown)
    n.click(tag, "default")
    t.ok(rig.a["launcher"].windows[-1:] == [p.id], "a click on the card opens Phone Link on the phone")
    t.ok(p.expect(names.T_NOTIFICATION_REQUEST, 0.6) is None, "... and does not dismiss it on the phone")
    # dismiss here -> cancel on the phone
    p.send(names.T_NOTIFICATION, dict(body, text="Lunch at four?"))
    spin(lambda: tag in n.shown)
    n.dismiss(tag)
    t.eq((p.expect(names.T_NOTIFICATION_REQUEST) or {}).get("body"), {"cancel": body["id"]},
         "dismissing here dismisses on the phone")
    p.send(names.T_NOTIFICATION, {"id": "pinned", "appName": "Music", "title": "Playing", "text": "x",
                                  "isClearable": False})
    spin(lambda: [v for v in n.find("note:").values() if v["title"] == "Playing"])
    ptag = [k for k, v in n.find("note:").items() if v["title"] == "Playing"][0]
    n.dismiss(ptag)
    t.ok(p.expect(names.T_NOTIFICATION_REQUEST, 0.6) is None, "a notification the phone keeps is not dismissed there")
    # the phone dismisses one
    otag = [k for k, v in n.find("note:").items() if v["title"] == "Old"][0]
    p.send(names.T_NOTIFICATION, {"id": "old-1", "isCancel": True})
    t.ok(spin(lambda: otag in n.closed), "dismissed on the phone: card closed here")
    # bad icons
    p.offer(names.T_NOTIFICATION, {"id": "gif", "appName": "X", "title": "Gif icon", "text": "t",
                                   "payloadHash": "0" * 32}, b"GIF89a....")
    spin(lambda: [v for v in n.find("note:").values() if v["title"] == "Gif icon"])
    g = [v for v in n.find("note:").values() if v["title"] == "Gif icon"]
    t.ok(g and g[0]["icon"] is None, "an icon that is not PNG is left out")
    p.offer(names.T_NOTIFICATION, {"id": "big", "appName": "X", "title": "Big icon", "text": "t",
                                   "payloadHash": "1" * 32}, b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024 + 10))
    spin(lambda: [v for v in n.find("note:").values() if v["title"] == "Big icon"], 6)
    g = [v for v in n.find("note:").values() if v["title"] == "Big icon"]
    t.ok(g and g[0]["icon"] is None, "an icon over 1 MB is not fetched")
    # switched off
    rig.settings.set("notifications", False)
    count = n.shows("note:")
    p.send(names.T_NOTIFICATION, {"id": "off", "appName": "X", "title": "Hidden", "text": "t"})
    spin(timeout=0.5)
    t.eq(n.shows("note:"), count, "notifications switched off: nothing shown")
    rig.settings.set("notifications", True)
    # unpair closes the phone's cards
    left = set(n.find("note:"))
    rig.s.unpair(p.id)
    t.ok(left and left <= set(n.closed), "unpairing closes the phone's cards")


def from_phone():
    rig = ServiceRig(w, "share-in", payload_timeout=3.0)
    n, op = rig.a["notifier"], rig.a["opener"]
    p = rig.paired_phone()
    data = os.urandom(300 * 1024)
    p.offer(names.T_SHARE, {"filename": "../../.config/evil.sh"}, data)
    spin(lambda: rig.ev("transfer", ok=True), 8)
    saved = os.path.join(rig.downloads, "evil.sh")
    t.ok(os.path.isfile(saved) and open(saved, "rb").read() == data, "file saved under a safe name in Downloads")
    t.ok(not os.path.exists(os.path.join(rig.downloads, ".config")) and not os.path.exists(w.path("share-in", ".config")),
         "no folder from the phone's name")
    card = [(k, v) for k, v in n.find("share:").items() if v["title"].startswith("Received")]
    t.ok(card and [a for a, _l in card[-1][1]["actions"]] == ["open", "folder", "default"],
         "card offers Open / Open folder (a click shows the folder)")
    t.ok(not op.paths, "a received file is never opened by itself")
    n.on_action(card[-1][0], "open")
    n.on_action(card[-1][0], "folder")
    t.ok(op.paths == [saved] and op.folders == [saved], "Open / Open folder on the card")
    n.click(card[-1][0], "default")
    t.ok(op.folders == [saved, saved] and op.paths == [saved], "a click on the card shows it in its folder")
    p.offer(names.T_SHARE, {"filename": "evil.sh"}, b"second")
    spin(lambda: len(rig.ev("transfer", ok=True)) >= 2, 8)
    t.ok(open(os.path.join(rig.downloads, "evil (2).sh"), "rb").read() == b"second" and
         open(saved, "rb").read() == data, "same name: saved beside, the first kept")
    for raw, want in ((".bashrc", "bashrc"), ("a‮gnp.exe", "a_gnp.exe"), ("", "file"), ("..", "file"),
                      ("x" * 300 + ".txt", "x" * 196 + ".txt"), ("dir\\sub\\name.txt", "name.txt")):
        t.eq(share_mod.safe_name(raw), want, "safe name: %r" % raw[:20])
    rig.settings.set("files", False)
    srv = p.offer(names.T_SHARE, {"filename": "nope.bin"}, b"n" * 10, accept_timeout=1.0)
    spin(lambda: srv.ready(), 3)
    t.ok(not os.path.exists(os.path.join(rig.downloads, "nope.bin")) and srv.error is not None,
         "files switched off: nothing fetched")
    rig.settings.set("files", True)
    old = share_mod.SPACE_MARGIN
    share_mod.SPACE_MARGIN = 1 << 62
    try:
        p.offer(names.T_SHARE, {"filename": "huge.bin"}, b"h" * 10, accept_timeout=1.0)
        spin(lambda: [v for v in n.find("share:").values() if "huge.bin" in v["title"]], 3)
        t.ok([v for v in n.find("share:").values() if "huge.bin" in v["title"] and v["title"].startswith("Could not")],
             "not enough space: refused with a note")
    finally:
        share_mod.SPACE_MARGIN = old
    # links
    p.send(names.T_SHARE, {"url": "https://example.org/a?b=1"})
    t.ok(spin(lambda: op.urls == ["https://example.org/a?b=1"]), "https link opened in the browser")
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "tel:+15550100", "http://", "https://a b.org"):
        p.send(names.T_SHARE, {"url": bad})
    spin(lambda: len([v for v in n.find("share:").values() if v["title"].startswith("Link from")]) >= 5, 3)
    t.eq(op.urls, ["https://example.org/a?b=1"], "other kinds of links are never opened")
    links = [v for v in n.find("share:").values() if v["title"].startswith("Link from")]
    t.ok(links and all([a for a, _l in v["actions"]] == ["copy"] for v in links), "they show with Copy only")
    rig.settings.set("open_links", False)
    p.send(names.T_SHARE, {"url": "https://example.org/later"})
    spin(lambda: [v for v in n.find("share:").values() if v["body"] == "https://example.org/later"])
    k = [k for k, v in n.find("share:").items() if v["body"] == "https://example.org/later"]
    t.ok(k and "https://example.org/later" not in op.urls, "links switched off: shown, not opened")
    n.on_action(k[0], "openurl")
    t.ok("https://example.org/later" in op.urls, "Open on the card opens it")
    rig.settings.set("open_links", True)
    # text
    p.send(names.T_SHARE, {"text": "a note\nfrom the phone"})
    spin(lambda: [v for v in n.find("share:").values() if v["title"].startswith("Text from")])
    k = [k for k, v in n.find("share:").items() if v["title"].startswith("Text from")]
    n.on_action(k[0], "copy")
    t.eq(rig.a["clipboard"].sets[-1:], ["a note\nfrom the phone"], "text card copies to the clipboard")


def to_phone():
    rig = ServiceRig(w, "share-out", payload_timeout=5.0)
    p = rig.paired_phone()
    a, b = w.path("share-out", "a.txt"), w.path("share-out", "b.bin")
    open(a, "wb").write(b"alpha" * 1000)
    open(b, "wb").write(os.urandom(500 * 1024))
    rig.s.send_files(p.id, [a, b])
    upd = p.expect(names.T_SHARE_UPDATE)
    t.eq((upd or {}).get("body"), {"numberOfFiles": 2, "totalPayloadSize": 5000 + 500 * 1024}, "totals sent first")
    got = []
    for _ in range(2):
        pkt = p.expect(names.T_SHARE, 8)
        if pkt is None:
            break
        fut = fake_phone.Future(p.fetch, pkt)
        spin(fut.ready, 10)
        got.append((pkt["body"]["filename"], (fut.result or (b"", None))[0]))
    t.eq([g[0] for g in got], ["a.txt", "b.bin"], "files go one after another")
    t.ok(len(got) == 2 and got[0][1] == open(a, "rb").read() and got[1][1] == open(b, "rb").read(),
         "both arrive intact", [(g[0], len(g[1])) for g in got] + rig.ev("transfer", direction="out"))
    spin(lambda: len(rig.ev("transfer", direction="out", ok=True)) == 2, 5)
    t.eq(len(rig.ev("transfer", direction="out", ok=True)), 2, "both transfers reported done")
    t.raises(FileNotFoundError, lambda: rig.s.send_files(p.id, [w.path("missing")]), "a missing file is refused")
    t.raises(FileNotFoundError, lambda: rig.s.send_files(p.id, [w.root]), "a folder is refused")
    rig.s.send_url(p.id, "https://example.org/x")
    t.eq((p.expect(names.T_SHARE) or {}).get("body"), {"url": "https://example.org/x"}, "link sent")
    rig.s.send_text(p.id, "hello phone")
    t.eq((p.expect(names.T_SHARE) or {}).get("body"), {"text": "hello phone"}, "text sent")
    rig.a["clipboard"].text = "clip text"
    rig.s.send_clipboard(p.id)
    t.eq((p.expect(names.T_SHARE) or {}).get("body"), {"text": "clip text"}, "clipboard sent on request")
    rig.a["clipboard"].secret = True
    t.raises(ValueError, lambda: rig.s.send_clipboard(p.id), "a secret clipboard is never sent")


def clipboard():
    rig = ServiceRig(w, "clip")
    cb = rig.a["clipboard"]
    p = rig.paired_phone()
    p.expect(names.T_NOTIFICATION_REQUEST, 0.3)
    p.send(names.T_CLIPBOARD, {"content": "from the phone"})
    t.ok(spin(lambda: cb.text == "from the phone"), "phone's clipboard lands here")
    t.ok(p.expect(names.T_CLIPBOARD, 0.6) is None, "no echo back to the phone")
    cb.copy("copied on the PC")
    t.eq((p.expect(names.T_CLIPBOARD) or {}).get("body"), {"content": "copied on the PC"}, "PC copy goes to the phone")
    cb.copy("hunter2", secret=True)
    t.ok(p.expect(names.T_CLIPBOARD, 0.6) is None, "a password manager's secret stays here")
    rig.settings.set("clipboard_to_phone", False)
    cb.copy("private")
    t.ok(p.expect(names.T_CLIPBOARD, 0.6) is None, "sending switched off: nothing goes")
    rig.settings.set("clipboard_to_phone", True)
    rig.settings.set("clipboard_from_phone", False)
    p.send(names.T_CLIPBOARD, {"content": "ignored"})
    spin(timeout=0.5)
    t.ok(cb.text != "ignored", "taking switched off: nothing lands")
    rig.settings.set("clipboard_from_phone", True)
    p.send(names.T_CLIPBOARD_CONNECT, {"content": "older", "timestamp": 1000})
    spin(timeout=0.5)
    t.ok(cb.text != "older", "an older clipboard at connect is ignored")
    p.send(names.T_CLIPBOARD_CONNECT, {"content": "newer", "timestamp": int(time.time() * 1000) + 5000})
    t.ok(spin(lambda: cb.text == "newer"), "a newer clipboard at connect is taken")
    p.send(names.T_CLIPBOARD, {"content": "x" * (1024 * 1024 + 1)})
    spin(timeout=0.5)
    t.ok(cb.text == "newer", "clipboard over 1 MB ignored")


def find_and_battery():
    rig = ServiceRig(w, "find")
    n, r = rig.a["notifier"], rig.a["ringer"]
    p = rig.paired_phone()
    rig.s.ring(p.id)
    t.ok(p.expect(names.T_FINDMYPHONE) is not None, "ring the phone")
    p.send(names.T_FINDMYPHONE, {})
    t.ok(spin(lambda: r.ringing) and r.starts == [60], "phone looks for the PC: it rings for 60 s")
    c = n.find("find:ring").get("find:ring", {})
    t.ok(c.get("urgency") == 2 and [a for a, _l in c.get("actions", [])] == ["stop"], "ringing card with Stop")
    n.on_action("find:ring", "stop")
    t.ok(not r.ringing and "find:ring" in n.closed, "Stop stops ringing and closes the card")
    p.send(names.T_FINDMYPHONE, {})
    spin(lambda: r.ringing)
    p.send(names.T_FINDMYPHONE, {})
    t.ok(spin(lambda: not r.ringing), "a second request stops the ringing")
    p.send(names.T_FINDMYPHONE, {})
    spin(lambda: r.ringing)
    n.closed.clear()
    r.time_up()
    t.ok("find:ring" in n.closed, "time up: card closed")
    # battery
    p.send(names.T_BATTERY, {"currentCharge": 14, "isCharging": False, "thresholdEvent": 1})
    spin(lambda: rig.ev("battery"))
    snap = [d for d in rig.s.devices() if d["id"] == p.id]
    t.eq((snap[0] if snap else {}).get("battery"), {"charge": 14, "charging": False, "low": True},
         "battery in the device list")
    t.ok(n.find("battery:"), "low battery note")
    count = n.shows("battery:")
    p.send(names.T_BATTERY, {"currentCharge": 13, "isCharging": False, "thresholdEvent": 1})
    spin(timeout=0.4)
    t.eq(n.shows("battery:"), count, "low battery noted once")
    p.send(names.T_BATTERY, {"currentCharge": 15, "isCharging": True, "thresholdEvent": 0})
    t.ok(spin(lambda: "battery:%s" % p.id in n.closed), "charging closes the note")
    p.send(names.T_BATTERY, {"currentCharge": 500, "isCharging": True})
    spin(timeout=0.3)
    t.eq([d for d in rig.s.devices() if d["id"] == p.id][0]["battery"]["charge"], 15, "impossible charge ignored")
    # ping
    p.send(names.T_PING, {"message": "hi‮ there"})
    t.ok(spin(lambda: n.find("ping:")) and list(n.find("ping:").values())[0]["body"] == "hi there", "ping shown")


def gate():
    rig = ServiceRig(w, "gate")
    p = rig.paired_phone()
    os.environ["CLAUDE_X"] = "1"
    try:
        for what, fn in (("ring", lambda: rig.s.ring(p.id)),
                         ("send files", lambda: rig.s.send_files(p.id, [w.path("gate", "identity.json")])),
                         ("send link", lambda: rig.s.send_url(p.id, "https://example.org")),
                         ("send text", lambda: rig.s.send_text(p.id, "x")),
                         ("send clipboard", lambda: rig.s.send_clipboard(p.id)),
                         ("reply", lambda: rig.s.reply(p.id, "r", "x")),
                         ("rename", lambda: rig.s.set_name("x")),
                         ("setting", lambda: rig.settings.set("files", False)),
                         ("unpair", lambda: rig.s.unpair(p.id))):
            t.raises(safety.Refused, fn, "Claude gate refuses: %s" % what)
        p.send(names.T_SHARE, {"url": "https://example.org/gated"})
        spin(timeout=0.5)
        t.ok("https://example.org/gated" not in rig.a["opener"].urls, "Claude gate: links are not opened")
    finally:
        del os.environ["CLAUDE_X"]
    t.ok(rig.store.is_trusted(p.id), "gate left everything as it was")


for fn in (capabilities, on_connect, notifications, from_phone, to_phone, clipboard, find_and_battery, gate):
    t.section(fn)
    stop_all()
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
sys.exit(t.finish())
