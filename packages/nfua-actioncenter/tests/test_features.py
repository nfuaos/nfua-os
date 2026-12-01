"""Offscreen tests of the 2026-11-12 features: own toasts, focus assist, links / expandable cards, tile editing, CO2 reading, the unified turn-off list.
python3 tests/test_features.py"""
import common
from common import check, notif
from nfua_common import testing
import json
import os
import sys
import time

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])
import actioncenter
import store as store_mod
import toasts as toasts_mod

CFG = os.environ["XDG_CONFIG_HOME"]
RC = os.path.join(os.path.dirname(os.environ["NFUA_AC_CONFIG"]), "notifyrc")
os.makedirs(os.path.dirname(RC), exist_ok=True)
STUB = os.environ["NFUA_AC_STUB"]
actioncenter.NOTIFYRC = RC


def rc_text():
    try:
        return open(RC).read()
    except OSError:
        return ""


def spin(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.005)


class FakeWatcher:
    owner = ":1.7"
    is_registered = True
    rejected = 0

    def __init__(self):
        self.calls = []

    def invoke_action(self, nid, key="default"):
        self.calls.append(("invoke", nid, key))

    def close_notification(self, nid):
        self.calls.append(("close", nid))

    def inhibit(self, reason="x"):
        self.calls.append(("inhibit",))
        return 77

    def uninhibit(self, c):
        self.calls.append(("uninhibit", c))

    def inhibited(self):
        return False

    def unregister(self):
        pass


def click(widget, pos, button=Qt.MouseButton.LeftButton):
    for t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        ev = QMouseEvent(t, QPointF(pos), QPointF(widget.mapToGlobal(pos)), button,
                         button if t == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, ev)
    app.processEvents()


check(toasts_mod.popup_timeout() == 5000, "popup timeout default")

# ---------------------------------------------------------------- daemon, own popups
d = actioncenter.Daemon(app)
w = d.watcher = FakeWatcher()
d.settings["toast_ms"] = 400
d.on_notify(notif(1, summary="Alice", body="Hi", actions=["default", "Open"]))
spin(0.05)
check(len(d.toasts.visible_uids()) == 1, "toast shown")
t0 = d.toasts.shown[0]
check(t0.isVisible() and t0.width() == toasts_mod.WIDTH, "toast window")
scr = app.primaryScreen().availableGeometry()
check(t0.geometry().right() == scr.right() - toasts_mod.MARGIN and t0.geometry().bottom() == scr.bottom() - toasts_mod.MARGIN,
      "toast bottom right", (t0.geometry(), scr))
spin(0.6)
check(d.toasts.visible_uids() == [] and d.store.count() == 1, "toast expires, stays in history")
# stacking + queue
for i in range(5):
    d.on_notify(notif(10 + i, app=f"A{i}", summary=f"n{i}"))
spin(0.02)
vis = d.toasts.visible_uids()
check(len(vis) == 3 and len(d.toasts.queue) == 2, "3 visible, rest queued", (vis, len(d.toasts.queue)))
ys = [t.y() for t in d.toasts.shown]
check(ys == sorted(ys), "newest at the bottom", ys)
d.toasts.remove(vis[0])
check(len(d.toasts.visible_uids()) == 3 and len(d.toasts.queue) == 1, "queue moves up")
d.toasts.hide_all()
# X keeps it in history, click opens it
d.on_notify(notif(20, summary="X me", actions=["default", "Open"]))
spin(0.02)
t = d.toasts.shown[0]
uid = t.entry["uid"]
t.hover = ("close",)
click(t, t._close_rect().center())
check(d.toasts.visible_uids() == [] and d.store.get(uid), "toast X: hidden, kept")
d.on_notify(notif(21, summary="Click me", actions=["default", "Open", "reply", "Reply"]))
spin(0.02)
t = d.toasts.shown[0]
br = t._btn_rects()
check(len(br) == 1, "toast action button")
click(t, br[0].center())
check(("invoke", 21, "reply") in w.calls, "toast action invoked")
d.on_notify(notif(22, summary="Body click", actions=["default", "Open"]))
spin(0.02)
t = d.toasts.shown[0]
click(t, QPoint(60, t.height() - 10))
check(("invoke", 22, "default") in w.calls and not any(e["nid"] == 22 for e in d.store.entries),
      "toast click = default action, removed")
# revoked by the app
d.on_notify(notif(23, summary="revoke"))
spin(0.02)
d.on_closed(":1.7", 23, 3)
check(d.toasts.visible_uids() == [], "revoked: toast gone")
# replaces_id updates the shown toast
d.on_notify(notif(24, summary="progress 1"))
spin(0.02)
d.on_notify(notif(24, summary="progress 2", replaces=24))
spin(0.02)
check(len(d.toasts.shown) == 1 and d.toasts.shown[0].entry["summary"] == "progress 2", "replace updates toast")
d.toasts.hide_all()
# critical sticks, low urgency none, panel open none
d.on_notify(notif(25, summary="crit", hints={"urgency": b"\x02"}))
spin(0.6)
check(len(d.toasts.visible_uids()) == 1, "critical stays")
d.toasts.hide_all()
d.on_notify(notif(26, summary="low", hints={"urgency": b"\x00"}))
spin(0.02)
check(d.toasts.visible_uids() == [], "low urgency: no toast")
d.panel.open()
d.on_notify(notif(27, summary="while open"))
spin(0.02)
check(d.toasts.visible_uids() == [], "panel open: no toast")
d.panel.close()
d.on_notify(notif(28, summary="t"))
spin(0.02)
d.show()
check(d.toasts.visible_uids() == [], "opening the panel hides toasts")
d.panel.close()
# focus assist (our switch: toasts held back, critical still shown)
n_calls = len(w.calls)
d.set_dnd(True)
check(d.dnd_active() and not any(c[0] == "inhibit" for c in w.calls[n_calls:]), "focus assist without Inhibit")
d.on_notify(notif(29, summary="quiet"))
spin(0.02)
check(d.toasts.visible_uids() == [] and d.toasts.suppressed >= 1, "focus assist holds toasts back")
d.on_notify(notif(30, summary="crit2", hints={"urgency": b"\x02"}))
spin(0.02)
check(len(d.toasts.visible_uids()) == 1, "critical breaks through focus assist")
d.toasts.hide_all()
d.set_dnd(False)
check(not d.dnd_active(), "focus assist off")
check(d.toasts.visible_uids() == [-2] and "1 notification " in d.toasts.shown[0].entry["body"],
      "summary toast when focus assist ends", d.toasts.visible_uids())
d.toasts.hide_all()
# ShowPopups=false in the tray's switch file (Notification Area Icons 'Hide'): history yes, toast no
open(RC, "w").write("[Applications][quiet.app]\nShowPopups=false\n")
d.on_notify(notif(31, app="Q", summary="no popup", hints={"desktop-entry": "quiet.app"}))
spin(0.02)
check(d.toasts.visible_uids() == [] and d.store.entries[-1]["summary"] == "no popup", "ShowPopups=false: history only")
# sound hints & M-31 event sound triggers
snd = actioncenter._sound_for("message-new-instant")
check(snd.endswith("/message-new-instant.oga"), "sound name lookup (freedesktop theme)", snd)
FAKE_SOUND = os.path.join(common.TMP, "fake-nfua-sound")
with open(FAKE_SOUND, "w") as _f:
    _f.write("#!/bin/sh\nexit 0\n")
os.chmod(FAKE_SOUND, 0o755)
os.environ["NFUA_AC_SOUND_CMD"] = FAKE_SOUND
try:
    s0 = d.sounds
    d.on_notify(notif(32, summary="ding", hints={"sound-name": "message-new-instant"}))
    check(d.sounds == s0 + 1, "sound played with the toast")
    d.on_notify(notif(33, summary="silent", hints={"sound-name": "message-new-instant", "suppress-sound": True}))
    check(d.sounds == s0 + 1, "suppress-sound honoured")
    alog0 = open(os.path.join(STUB, "actions.log")).read()
    d.on_notify(notif(34, summary="plain info"))
    alog1 = open(os.path.join(STUB, "actions.log")).read()[len(alog0):]
    check(d.sounds == s0 + 2 and "--play notification" in alog1, "M-31: default notification triggers --play notification", alog1)
    d.on_notify(notif(35, summary="warn", hints={"category": "device.warning"}))
    alog2 = open(os.path.join(STUB, "actions.log")).read()[len(alog0) + len(alog1):]
    check(d.sounds == s0 + 3 and "--play exclamation" in alog2, "M-31: warning category triggers --play exclamation", alog2)
    d.on_notify(notif(36, summary="crit boom", hints={"urgency": b"\x02"}))
    alog3 = open(os.path.join(STUB, "actions.log")).read()[len(alog0) + len(alog1) + len(alog2):]
    check(d.sounds == s0 + 4 and "--play error" in alog3, "M-31: critical notification triggers --play error", alog3)
    d.set_dnd(True)
    s_dnd = d.sounds
    d.on_notify(notif(37, summary="crit during dnd", hints={"urgency": b"\x02"}))
    check(d.sounds == s_dnd, "M-31: DND / Focus Assist keeps notifications silent (even critical)")
    d.set_dnd(False)
finally:
    os.environ.pop("NFUA_AC_SOUND_CMD", None)
d.toasts.hide_all()

# ---------------------------------------------------------------- links / expand / copy
raw = 'See <a href="https://example.com/a?x=1&amp;y=2">this</a> and https://kde.org/news. or ftp://no'
check(store_mod.links(raw) == ["https://example.com/a?x=1&y=2", "https://kde.org/news"], "links", store_mod.links(raw))
check(store_mod.links("") == [] and len(store_mod.links(" ".join(f"https://h{i}.org" for i in range(9)))) == 5, "links cap")
long = "word " * 120 + " https://example.com/very/long/path"
d.on_notify(notif(40, app="Long", summary="Long one", body=long))
p = d.panel
p.open()
p.resize(396, 1040)
p.relayout()
r = next(r for r in p.rows if r.kind == "card" and r.entry["summary"] == "Long one")
check(r.more and len(r.body) == 3, "long card collapsed with chevron")
h0 = r.h
uid = r.entry["uid"]
card = p.list_top() + r.y
from PyQt6.QtCore import QRect
rect = QRect(8, card, p.card_w(), r.h)
p.hover = ("card", uid)
check(p.hit(p._chev_rect(rect).center()) == ("chev", uid), "chevron hit")
click(p, p._chev_rect(rect).center())
r = next(r for r in p.rows if r.kind == "card" and r.entry["summary"] == "Long one")
check(uid in p.expanded and len(r.body) > 3 and r.h > h0, "expanded", (len(r.body), r.h, h0))
rect = QRect(8, p.list_top() + r.y, p.card_w(), r.h)
lr = p._link_rects(rect, r, p.dpr())
check(len(lr) == 1, "link row shown")
check(p.hit(lr[0].center()) == ("link", uid, 0), "link hit")
log0 = open(os.path.join(STUB, "actions.log")).read() if os.path.exists(os.path.join(STUB, "actions.log")) else ""
click(p, lr[0].center())
log1 = open(os.path.join(STUB, "actions.log")).read()
check("xdg-open https://example.com/very/long/path" in log1[len(log0):], "link opens with xdg-open")
p.open(); p.resize(396, 1040); p.relayout()

# ---------------------------------------------------------------- tile editing
ids0 = [t.id for t in p.tiles]
p.toggle_edit()
check(p.edit_tiles and sorted(t.id for t in p.hidden_tiles()) == ["brightness", "compositor", "search", "taskmgr", "ventilation"],
      "edit mode: brightness, compositor, search, task manager, ventilation unpinned")
for extra in ("brightness", "compositor", "search", "taskmgr", "ventilation"):
    p.tiles.append(p.all_tiles[extra])
p.relayout()
first = p._tile_rects()[0]
up = p._unpin_rect(first[1]).center()
check(p.hit(up) == ("unpin", first[0].id), "unpin hit")
click(p, up)
check(first[0].id not in [t.id for t in p.tiles], "tile unpinned")
add = [r for t, r in p._tile_rects() if t is None]
check(len(add) == 1 and p.hit(add[0].center()) == ("addtile",), "+ Add slot")
p.tiles.append(p.all_tiles[first[0].id])     # what the Add menu does
p.relayout()
# drag the last tile to the first slot
rects = p._tile_rects()
src, dst = rects[len(p.shown_tiles()) - 1][1].center(), rects[0][1].center()
QApplication.sendEvent(p, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(src), QPointF(p.mapToGlobal(src)),
                                      Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
for f in (0.2, 0.6, 1.0):
    pt = src + (dst - src) * f
    QApplication.sendEvent(p, QMouseEvent(QEvent.Type.MouseMove, QPointF(pt), QPointF(p.mapToGlobal(pt)),
                                          Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
QApplication.sendEvent(p, QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(dst), QPointF(p.mapToGlobal(dst)),
                                      Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
check(p.tiles[0].id == first[0].id, "drag reorders", [t.id for t in p.tiles])
click(p, (p._edit_rect() if p._collapse_hidden() else p._collapse_rect()).center())   # "Done" (brightness row or Collapse spot)
check(not p.edit_tiles and d.settings["tiles"][0] == first[0].id and [t.id for t in d.tiles] == d.settings["tiles"],
      "Done saves the order", d.settings.get("tiles"))
check(json.load(open(actioncenter.CONFIG))["tiles"] == d.settings["tiles"], "order on disk")
d.settings.pop("tiles")

# ---------------------------------------------------------------- CO2 on the ventilation tile
open(os.path.join(STUB, "ventilation.sub"), "w").write("1142 ppm")
open(os.path.join(STUB, "ventilation.warn"), "w").write("1")
st = p.all_tiles["ventilation"].read()
check(st.get("sub") == "1142 ppm" and st.get("warn"), "CO2 reading on the tile")

# ---------------------------------------------------------------- unified turn-off
apps = os.path.join(os.environ["XDG_DATA_HOME"], "applications")
open(os.path.join(apps, "org.test.chatty.desktop"), "w").write("[Desktop Entry]\nName=Chatty\nExec=true\nType=Application\n")
open(RC, "w").write("[Applications][org.test.other]\nShowPopups=false\nShowInHistory=false\n")
d.on_notify(notif(50, app="Chatty", summary="hi", hints={"desktop-entry": "org.test.chatty"}))
d.mute_source("org.test.chatty", "Chatty")
check("org.test.chatty" not in rc_text(), "turn off doesn't write the tray's switch file")
lst = dict(d.muted_list())
check(lst.get("org.test.chatty") == "Chatty" and "org.test.other" in lst, "turned-off list = ours + the tray's", lst)
d.mute_source("Script", "Script")
check("[Applications][Script]" not in rc_text(), "no desktop entry: our list only")
d.unmute_source("org.test.chatty")
d.unmute_source("org.test.other")
txt = rc_text()
check("org.test.chatty" not in dict(d.muted_list()) and "ShowPopups=false" not in txt
      and "[Applications][org.test.other]" in txt, "turn on again (own list, tray switch lines dropped)", txt)
check("Script" in dict(d.muted_list()), "others stay off")
# one-time move of the old-named switch file
old, new = os.path.join(CFG, "oldrc"), os.path.join(CFG, "moved", "notifyrc")
body = "[Applications][a.b]\nShowPopups=false\n\n[Notifications]\nPopupTimeout=1000\n"
open(old, "w").write(body)
check(actioncenter.adopt_old_notifyrc(new, old) and open(new).read() == body and not os.path.exists(old),
      "old switch file moved over once, old one deleted")
open(old, "w").write("[Applications][late]\nShowPopups=false\n")
check(not actioncenter.adopt_old_notifyrc(new, old) and open(new).read() == body and os.path.exists(old),
      "with our file present the old name is left alone")
os.unlink(old)
check(not actioncenter.adopt_old_notifyrc(new + "2", old) and not os.path.exists(new + "2"), "nothing to move: nothing created")

# ---------------------------------------------------------------- shortcuts forwarded while open
from PyQt6.QtGui import QKeyEvent
fw = []
p.forwarded.connect(fw.append)


def key(k, mods=Qt.KeyboardModifier.NoModifier, code=24):
    ev = QKeyEvent(QEvent.Type.KeyPress, k, mods, code, 0, 0)
    QApplication.sendEvent(p, ev)
    app.processEvents()


for k, mods, should, label in (
        (Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, False, "plain letter"),
        (Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier, False, "arrow"),
        (Qt.Key.Key_Print, Qt.KeyboardModifier.NoModifier, False, "Print (Snip's watcher has it)"),
        (Qt.Key.Key_Shift, Qt.KeyboardModifier.ShiftModifier, False, "modifier alone"),
        (Qt.Key.Key_Q, Qt.KeyboardModifier.AltModifier, True, "Alt+Q"),
        (Qt.Key.Key_V, Qt.KeyboardModifier.MetaModifier, True, "Meta+V"),
        (Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier, True, "Ctrl+Shift+N"),
        (Qt.Key.Key_F12, Qt.KeyboardModifier.NoModifier, True, "F12"),
        (Qt.Key.Key_Insert, Qt.KeyboardModifier.NoModifier, True, "Insert"),
        (Qt.Key.Key_ScrollLock, Qt.KeyboardModifier.AltModifier, True, "Alt+ScrollLock")):
    p.open()
    n = len(fw)
    key(k, mods)
    check((len(fw) > n) == should and p.isVisible() != should, f"forward: {label}", (len(fw) - n, p.isVisible()))
p.open()
n = len(fw)
key(Qt.Key.Key_Escape)
check(len(fw) == n and not p.isVisible(), "Esc closes, nothing forwarded")
p.open()
key(Qt.Key.Key_A, Qt.KeyboardModifier.MetaModifier)
check(not p.isVisible() and len(fw) == n, "Meta+A closes (it is our own shortcut)")

d.quit()
testing.qt_exit(common.done("features"))
