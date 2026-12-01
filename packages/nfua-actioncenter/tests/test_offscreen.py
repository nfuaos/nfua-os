"""Offscreen unit tests: store, markup, notification intake, panel layout and clicks,
tiles against stubs, focus assist, volume, timing.  python3 tests/test_offscreen.py"""
import common
from common import check, notif
from nfua_common import testing
import json
import os
import sys
import time

from PyQt6.QtCore import QPoint, QPointF, Qt, QEvent
from PyQt6.QtGui import QImage, QMouseEvent, QKeyEvent, QColor
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])

import store as store_mod
import crisp
import panel as panel_mod
panel_mod.STACK = 99          # these tests look at every card; stacks are tested in test_v2.py
import tiles
import actioncenter

STUB = os.environ["NFUA_AC_STUB"]


def stub(name, value=None):
    p = os.path.join(STUB, name)
    if value is None:
        try:
            return open(p).read().strip()
        except OSError:
            return None
    open(p, "w").write(value)


def actions_log():
    try:
        return open(os.path.join(STUB, "actions.log")).read()
    except OSError:
        return ""


# ---------------------------------------------------------------- markup / text
check(store_mod.plain("Hello <b>there</b> &amp; you") == "Hello there & you", "plain markup")
check(store_mod.plain("a<br>b") == "a\nb", "plain br")
check(store_mod.plain("<a href='x'>link</a>") == "link", "plain link")
check(store_mod.plain("5 < 6", markup=False) == "5 < 6", "plain no markup")
check(store_mod.plain(None) == "", "plain none")
check(store_mod.plain("x\x00y") == "xy", "plain nul")

f = crisp.font(13)
lines = crisp.wrap("word " * 200, f, 2.0, 200, 3)
check(len(lines) == 3, "wrap max lines", lines)
check(all(crisp.width(l, f, 2.0) <= 200.5 for l in lines), "wrap fits")
check(lines[-1].endswith("…"), "wrap elided", lines[-1])
check(crisp.wrap("short", f, 2.0, 200, 3) == ["short"], "wrap short")
long = crisp.wrap("x" * 500, f, 2.0, 100, 2)
check(len(long) == 2 and all(crisp.width(l, f, 2.0) <= 100.5 for l in long), "wrap long word")
check(crisp.wrap("a\n\nb", f, 2.0, 200, 3) == ["a", "b"], "wrap paragraphs")
check(crisp.wrap("", f, 2.0, 200, 3) == [], "wrap empty")
for nasty in ("B" * 4000, "e\u0301\u0301\u0301" * 1000, "\U0001F468\u200d\U0001F469\u200d\U0001F467" * 1300):
    t0 = time.perf_counter()
    out = crisp.wrap(nasty, f, 2.0, 340, 3)
    ms = (time.perf_counter() - t0) * 1000
    check(len(out) == 3 and ms < 150, "wrap bounded on pathological text", (repr(nasty[:6]), round(ms)))

now = time.time()
from nfua_common import fmt
check(panel_mod.fmt_time(now, now) == fmt.time(now), "time today")
check(panel_mod.fmt_time(now - 86400 * 1.0, now) in ("Yesterday", fmt.time(now - 86400)), "time yesterday")
check(len(panel_mod.fmt_time(now - 86400 * 30, now)) == 8, "time old date")
os.environ["NFUA_SHELL_REGION"] = "en_US:uk_UA"          # today's setting: dates and times uk_UA
check(panel_mod.fmt_time(now, now) == time.strftime("%H:%M", time.localtime(now)), "time today follows the Region setting (uk_UA: 24 h)")
os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"

# ---------------------------------------------------------------- store
sd = os.path.join(common.TMP, "store1")
s = store_mod.Store(sd).load()
for i in range(5):
    s.add({"uid": s.new_uid(), "nid": i + 1, "owner": ":1.5", "key": "A" if i % 2 else "B", "app": "x",
           "summary": f"s{i}", "body": "", "actions": []})
check(s.count() == 5, "store add")
g = s.groups()
check([k for k, _ in g] == ["B", "A"], "groups newest first", [k for k, _ in g])
check([e["summary"] for e in g[0][1]] == ["s4", "s2", "s0"], "group entries newest first")
s.add({"uid": s.new_uid(), "nid": 99, "owner": ":1.5", "key": "B", "app": "x", "summary": "rep",
       "replaces": 3, "actions": []})
check(s.count() == 5 and s.find_nid(":1.5", 3) is None and s.find_nid(":1.5", 99), "store replace")
check(s.add({"uid": s.new_uid(), "nid": 7, "owner": ":1.9", "replaces": 1, "key": "C", "actions": []}) and s.count() == 6,
      "replace from another server is new")
s.save()
st = os.stat(s.file)
check(oct(st.st_mode & 0o777) == "0o600", "history mode", oct(st.st_mode))
check(oct(os.stat(sd).st_mode & 0o777) == "0o700", "dir mode")
s2 = store_mod.Store(sd).load()
check(s2.count() == 6 and s2.next_uid == s.next_uid, "store reload")
check(len(s2.remove_group("A")) == 2 and s2.count() == 4, "remove group")
s2.clear()
check(s2.count() == 0, "clear")
open(s.file, "w").write("{broken")
s3 = store_mod.Store(sd).load()
check(s3.count() == 0 and s3.recovered and os.path.exists(s.file + ".corrupt"), "corrupt recovered")
open(s.file, "w").write(json.dumps({"entries": [{"uid": 1, "key": 5, "summary": None, "actions": "x",
                                                  "image": "../../etc/passwd", "time": "x"}, 7, {"uid": "z"}]}))
s5 = store_mod.Store(sd).load()
e5 = s5.entries[0] if s5.entries else {}
check(s5.count() == 1 and e5["key"] == "5" and e5["summary"] == "" and e5["actions"] == [] and e5["image"] == ""
      and e5["time"] == 0.0, "odd field types normalised", e5)
s4 = store_mod.Store(os.path.join(common.TMP, "store2")).load()
for i in range(store_mod.MAX_ENTRIES + 40):
    s4.add({"uid": s4.new_uid(), "nid": i, "owner": "o", "key": "k", "actions": []})
check(s4.count() == store_mod.MAX_ENTRIES and s4.entries[0]["nid"] == 40, "store cap")
open(os.path.join(s4.img_dir, "stray.png"), "w").write("x")
s4.save()
store_mod.Store(s4.path).load()
check(not os.path.exists(os.path.join(s4.img_dir, "stray.png")), "orphan images removed")

# ---------------------------------------------------------------- daemon intake
d = actioncenter.Daemon(app)
p = d.panel


class FakeWatcher:
    owner = ":1.7"
    is_registered = True
    rejected = 0

    def __init__(self):
        self.calls = []
        self.inh = set()

    def invoke_action(self, nid, key="default"):
        self.calls.append(("invoke", nid, key))

    def close_notification(self, nid):
        self.calls.append(("close", nid))

    def inhibit(self, reason="x"):
        c = len(self.calls) + 100
        self.calls.append(("inhibit", c))
        self.inh.add(c)
        return c

    def uninhibit(self, c):
        self.calls.append(("uninhibit", c))
        self.inh.discard(c)
        return True

    def inhibited(self):
        return bool(self.inh)

    def unregister(self):
        pass


w = d.watcher = FakeWatcher()
d.on_notify(notif(1, summary="Alice", body="Hi <b>bold</b>", actions=["default", "Open", "reply", "Reply"]))
d.on_notify(notif(2, app="Google Chrome", summary="Build", body="passed", actions=["default", "Open"]))
d.on_notify(notif(3, summary="Bob", body="ok"))
check(d.store.count() == 3, "intake")
e = d.store.entries[0]
check(e["body"] == "Hi bold" and e["key"] == "org.telegram.desktop" and e["actions"][1] == ["reply", "Reply"], "entry fields", e)
d.on_notify(notif(4, summary="tmp", hints={"transient": True}))
check(d.store.count() == 3 and d.skipped == 1, "transient skipped")
d.on_notify(notif(5, summary="low", hints={"urgency": b"\x00"}))
check(d.store.entries[-1]["urgency"] == 0, "urgency bytes")
d.settings["keep_low_urgency"] = False
d.on_notify(notif(6, summary="low2", hints={"urgency": b"\x00"}))
check(d.store.entries[-1]["summary"] == "low", "low urgency dropped when asked")
d.settings["keep_low_urgency"] = True
# picture as image-data (RGBA 2x1)
d.on_notify(notif(7, summary="pic", hints={"image-data": (2, 1, 8, True, 8, 4, bytes([255, 0, 0, 255, 0, 255, 0, 255]))}))
pe = d.store.entries[-1]
check(pe["image"] and os.path.exists(d.store.image_path(pe)), "image-data saved")
img = QImage(d.store.image_path(pe))
check(img.width() == 2 and QColor(img.pixel(0, 0)).red() == 255 and QColor(img.pixel(1, 0)).green() == 255, "image-data pixels")
big = os.path.join(common.TMP, "big.png")
QImage(800, 400, QImage.Format.Format_RGB32).save(big)
d.on_notify(notif(8, summary="file pic", hints={"image-path": "file://" + big}))
pe = d.store.entries[-1]
im2 = QImage(d.store.image_path(pe))
check(pe["image"] and im2.width() == 96 and im2.height() == 48, "image-path scaled copy", (im2.width(), im2.height()))
d.on_notify(notif(9, summary="named", hints={"image-path": "dialog-information"}))
check(d.store.entries[-1]["image_icon"] == "dialog-information", "image icon name")
d.on_notify(notif(10, summary="bad", hints={"image-data": (99999, 1, 8, True, 8, 4, b"x")}))
check(d.store.entries[-1]["image"] == "", "bad image-data ignored")
d.on_notify(notif(11, summary="replaced", replaces=3))
check(d.store.find_nid(":1.7", 3) is None, "replaces_id")
# app revokes vs. expired
n_before = d.store.count()
d.on_closed(":1.7", 2, 1)
check(d.store.count() == n_before, "expired kept")
d.on_closed(":1.7", 2, 3)
check(d.store.count() == n_before - 1, "revoked removed")
d.on_closed(":1.99", 1, 3)
check(d.store.count() == n_before - 1, "other server ignored")
# the tray's ShowInHistory=false switch
rc = os.path.join(common.TMP, "notifyrc")
open(rc, "w").write("[Applications][quiet.app]\nShowInHistory=false\n\n[DoNotDisturb]\nUntil=2020,1,1,0,0,0\n")
actioncenter.NOTIFYRC = rc
d.on_notify(notif(12, app="Quiet", summary="x", hints={"desktop-entry": "quiet.app"}))
check(d.store.entries[-1]["summary"] != "x", "ShowInHistory=false respected")
open(rc, "w").write("[DoNotDisturb]\nUntil=2099,1,1,0,0,0\n")
check(not d.dnd_active(), "a DoNotDisturb section in the switch file is ignored")
open(rc, "w").write("")
check(d.unseen() == d.store.count(), "unseen before open")

# ---------------------------------------------------------------- panel
d.on_notify(notif(30, app="Snip", summary="Saved"))
p.open()
p.resize(396, 1040)
p.relayout()
for _ in range(5):
    app.processEvents()
check(p.isVisible(), "panel visible")
cards = [r for r in p.rows if r.kind == "card"]
groups = [r for r in p.rows if r.kind == "group"]
check(cards[-1].entry["uid"] == max(e["uid"] for e in d.store.entries), "newest card at the bottom")
check(p.scroll == p._max_scroll(), "opens scrolled to the newest")
lr = p.rows[-1]
vr0 = p.view_rect()
check(p.list_top() + p.content_h == vr0.top() + vr0.height() and lr.y + lr.h <= p.content_h, "newest sits at the bottom of the list (above the tiles)", (p.list_top(), lr.y, lr.h, vr0))
check(p._tile_rects()[0][1].top() > p.view_rect().bottom(), "tiles under the notifications (Windows 10)")
check(len(groups) >= 2, "grouped")
check(d.unseen() == 0, "seen after open")


def click(pos, button=Qt.MouseButton.LeftButton):
    pf = QPointF(pos)
    g = QPointF(p.mapToGlobal(pos))
    for t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        ev = QMouseEvent(t, pf, g, button, button if t == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(p, ev)
    app.processEvents()


def row_pos(r, dx=60, dy=20):
    return QPoint(dx, p.list_top() + r.y + dy)


# hit test of every card
ok = all(p.hit(row_pos(r)) == ("card", r.entry["uid"]) for r in cards if p.view_rect().contains(row_pos(r)))
check(ok, "card hit test")
# close button dismisses the right card
target = cards[1]
uid = target.entry["uid"]
rect = panel_mod.QRect(panel_mod.SIDE, p.list_top() + target.y, p.card_w(), target.h)
cpos = p._close_rect(rect).center()
check(p.hit(cpos) == ("close", uid), "close hit")
nid = target.entry["nid"]
click(cpos)
check(d.store.get(uid) is None and p.undo_n == 1 and ("close", nid) not in w.calls, "dismiss (undo possible)")
d._undo_expire()
check(("close", nid) in w.calls and p.undo_n == 0, "app told once the undo time is over")
# action button on Alice
p.relayout()
alice = next(r for r in p.rows if r.kind == "card" and r.entry["summary"] == "Alice")
rect = panel_mod.QRect(panel_mod.SIDE, p.list_top() + alice.y, p.card_w(), alice.h)
br = p._button_rects(rect, 1)[0]
check(p.hit(br.center()) == ("btn", alice.entry["uid"], "reply"), "action button hit")
click(br.center())
check(("invoke", 1, "reply") in w.calls and not p.isVisible(), "action invoked, panel closed")
# card click = default action
p.open(); p.resize(396, 1040); p.relayout()
chrome = next((r for r in p.rows if r.kind == "card" and r.entry["app"] == "Google Chrome"), None)
if chrome is None:
    d.on_notify(notif(20, app="Google Chrome", summary="Build", actions=["default", "Open"]))
    p.relayout()
    chrome = next(r for r in p.rows if r.kind == "card" and r.entry["app"] == "Google Chrome")
cn = chrome.entry["nid"]
click(row_pos(chrome))
check(("invoke", cn, "default") in w.calls, "default action invoked", w.calls)
check(not any(e["nid"] == cn and e["app"] == "Google Chrome" for e in d.store.entries), "clicked entry removed")
# stale owner: no invoke
d.on_notify(notif(21, app="Old", summary="stale", actions=["default", "Open"], owner=":1.2"))
p.open(); p.resize(396, 1040); p.relayout()
old = next(r for r in p.rows if r.kind == "card" and r.entry["summary"] == "stale")
n_calls = len(w.calls)
click(row_pos(old))
check(not any(c[0] == "invoke" and c[1] == 21 for c in w.calls[n_calls:]), "stale server: no invoke")
# group close
p.open(); p.resize(396, 1040); p.relayout()
g0 = next(r for r in p.rows if r.kind == "group")
gp = p._gclose_rect(p.list_top() + g0.y).center()
check(p.hit(gp) == ("gclose", g0.key), "group close hit")
click(gp)
check(not any(e["key"] == g0.key for e in d.store.entries), "group dismissed")
# right-click menu does not crash (closed at once)
from PyQt6.QtCore import QTimer
QTimer.singleShot(50, lambda: [m.close() for m in app.topLevelWidgets() if m.inherits("QMenu") and m.isVisible()])
click(row_pos(next(r for r in p.rows if r.kind == "card")), Qt.MouseButton.RightButton)
check(not p._menu_open, "context menu closed")
# clear all
p.relayout()
check(p.hit(p._clear_rect().center()) == ("clear",), "clear hit")
click(p._clear_rect().center())
check(d.store.count() == 0 and p.rows == [], "clear all")
check(p.hit(p._clear_rect().center()) != ("clear",), "no clear link when empty")

# collapse / expand
n_tiles = len(p._tile_rects())
click(p._collapse_rect().center())
check(p.collapsed and len(p._tile_rects()) == 4 and d.settings["collapsed"], "collapse")
click(p._collapse_rect().center())
check(not p.collapsed and len(p._tile_rects()) == n_tiles, "expand")

# ---------------------------------------------------------------- tiles (stubs)
d.refresh_tiles()
t0 = time.time()
while time.time() - t0 < 2:
    app.processEvents()
    if p.volume is not None:
        break
check(p.volume == (0.3, False), "volume read", p.volume)
rects = dict((t.id, r) for t, r in p._tile_rects())
for tid in ("mic",):
    before = stub(tid)
    cur = p.tile_states[tid]["on"]
    click(rects[tid].center())
    check(p.tile_states[tid]["on"] == (not cur), f"{tid} optimistic flip")
    t0 = time.time()
    while time.time() - t0 < 2 and tid in d._tile_busy:
        app.processEvents()
    app.processEvents()
    check(stub(tid) != before or (before is None and stub(tid) is not None), f"{tid} stub changed", (before, stub(tid)))
    check(p.tile_states[tid]["on"] == (not cur), f"{tid} confirmed", p.tile_states[tid])
# focus assist = our own switch (no Inhibit on anybody)
n_calls = len(w.calls)
click(rects["dnd"].center())
check(d.settings["dnd"] and d.dnd_active() and not any(c[0] == "inhibit" for c in w.calls[n_calls:]), "dnd on")
check(p.tile_states["dnd"]["on"] is True, "dnd tile on")
click(rects["dnd"].center())
check(not d.settings["dnd"] and not d.dnd_active(), "dnd off")
# action tiles
p.open(); p.resize(396, 1040); p.relayout()
rects = dict((t.id, r) for t, r in p._tile_rects())
check(set(rects) == {"dnd", "mic", "snip", "screen_off", "clipboard", "settings", "network"},
      "default tiles (brightness is a slider; compositor unpinned; network since v3; ventilation needs home-assistant.json)", sorted(rects))
click(rects["settings"].center())
check("nfua-settings" in actions_log(), "settings spawned")
check(not p.isVisible(), "panel closes for app tiles")
p.open(); p.resize(396, 1040); p.relayout()
click(rects["snip"].center())
check(not p.isVisible() and "snip" not in actions_log(), "snip waits until panel is gone")
t0 = time.time()
while time.time() - t0 < 1:
    app.processEvents()
check("bin/snip" in actions_log(), "snip spawned after close")
# volume drag / wheel / mute
p.open(); p.resize(396, 1040); p.relayout()
tr = p._track_rect()
click(QPoint(tr.x() + tr.width() * 3 // 4, tr.center().y()))
t0 = time.time()
while time.time() - t0 < 1:
    app.processEvents()
check(stub("volume").startswith("0.75"), "volume set by click", stub("volume"))
click(p._speaker_rect().center())
t0 = time.time()
while time.time() - t0 < 0.5:
    app.processEvents()
check(stub("volume").endswith(" 1") and p.volume[1], "mute toggled", stub("volume"))
# keyboard: Esc closes, Meta+A closes
p.open()
QApplication.sendEvent(p, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
t0 = time.time()
while time.time() - t0 < 0.6 and p.isVisible():
    app.processEvents()
check(not p.isVisible(), "Esc closes")
p.open()
QApplication.sendEvent(p, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.MetaModifier))
t0 = time.time()
while time.time() - t0 < 0.6 and p.isVisible():
    app.processEvents()
check(not p.isVisible(), "Meta+A closes")
# toggle right after an outside-click close stays closed
p.open(); p.outside_closed_at = time.monotonic(); p.close()
d.toggle(from_tray=True)
check(not p.isVisible(), "tray click right after an outside-click close ignored")
d.toggle()
check(p.isVisible(), "Meta+A toggle opens at once")
d.toggle()
app.processEvents()

# turn off a source
d.on_notify(notif(500, app="Spam", summary="s1"))
d.mute_source("Spam", "Spam")
check(not any(e["key"] == "Spam" for e in d.store.entries), "mute clears its group")
w.calls.clear()
d.on_notify(notif(501, app="Spam", summary="s2"))
check(not any(e["key"] == "Spam" for e in d.store.entries) and ("close", 501) in w.calls, "muted: skipped + popup closed")
check(json.load(open(actioncenter.CONFIG))["muted"] == [["Spam", "Spam"]], "mute saved")
check(actioncenter.DEFAULTS["muted"] == [], "defaults untouched")
d.unmute_source("Spam")
d.on_notify(notif(502, app="Spam", summary="s3"))
check(any(e["summary"] == "s3" for e in d.store.entries), "turned on again")

# ---------------------------------------------------------------- scale / speed
for i in range(300):
    d.on_notify(notif(1000 + i, app=f"App{i % 12}", summary=f"Message {i}", body="lorem ipsum dolor sit amet " * (i % 7)))
check(d.store.count() == 300, "300 entries")
p.open(); p.resize(396, 1040)
t0 = time.perf_counter()
for _ in range(10):
    p.relayout()
lay_ms = (time.perf_counter() - t0) * 100
t0 = time.perf_counter()
for _ in range(10):
    p.grab()
paint_ms = (time.perf_counter() - t0) * 100
print(f"relayout 300 entries: {lay_ms:.1f} ms, paint: {paint_ms:.1f} ms")
check(lay_ms < 60, "relayout fast", lay_ms)
check(paint_ms < 40, "paint fast", paint_ms)
# scrolling clamps
p.scroll = 10 ** 6
p._clamp_scroll()
check(p.scroll == p._max_scroll() > 0, "scroll clamp")
from PyQt6.QtGui import QWheelEvent
ev = QWheelEvent(QPointF(100, 700), QPointF(p.mapToGlobal(QPoint(100, 700))), QPoint(0, 0), QPoint(0, 120),
                 Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
s0 = p.scroll
QApplication.sendEvent(p, ev)
check(p.scroll == s0 - panel_mod.WHEEL_STEP, "wheel scrolls")
d._save()
check(json.load(open(d.store.file))["entries"][-1]["summary"] == "Message 299", "saved")

# ---------------------------------------------------------------- icons all draw
from PyQt6.QtGui import QPixmap, QPainter
import icons
pm = QPixmap(48, 48)
ok = True
for n in icons.NAMES:
    pm.fill(QColor("black"))
    pa = QPainter(pm)
    ok &= icons.draw(pa, n, 24, 24, 40, QColor("white"))
    pa.end()
    im = pm.toImage()
    lit = sum(1 for x in range(0, 48, 2) for y in range(0, 48, 2) if QColor(im.pixel(x, y)).red() > 128)
    if lit < 3:
        ok = False
        print("icon empty:", n)
check(ok, "icons draw")
ti = actioncenter.tray_icon(3, True)
check(not ti.isNull() and len(ti.availableSizes()) >= 5, "tray icon")

d.quit()
testing.qt_exit(common.done("offscreen"))
