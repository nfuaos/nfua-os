"""Offscreen tests of the v2 panel (2026-11-13): header, brightness slider, mixer, now
playing, stacks, filter, keyboard, swipe / middle-click dismiss, undo, remind me later,
quiet apps, focus assist timers, progress bars, settings migration.
python3 tests/test_v2.py"""
import common
from common import check, notif
from nfua_common import testing
import json
import os
import sys
import time

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication

STUB = os.environ["NFUA_AC_STUB"]
# an old (v1) settings file: brightness tile pinned, no clipboard
json.dump({"tiles": ["compositor", "brightness", "ventilation", "dnd", "mic", "snip", "screen_off", "settings"],
           "toast_ms": 3000}, open(os.environ["NFUA_AC_CONFIG"], "w"))
json.dump([{"bus": "org.mpris.MediaPlayer2.test", "name": "Player", "status": "Playing", "title": "Song",
            "artist": "Band", "art": "", "can_next": True, "can_prev": False, "can_play": True}],
          open(os.path.join(STUB, "media.json"), "w"))
json.dump({"sinks": [{"name": "s1", "label": "Speakers", "default": True},
                     {"name": "s2", "label": "HDMI", "default": False}],
           "apps": [{"id": 7, "name": "Chrome", "icon": "", "volume": 0.5, "muted": False}]},
          open(os.path.join(STUB, "mixer.json"), "w"))
open(os.path.join(STUB, "glance"), "w").write('{"temp": 21.5, "hum": 40, "co2": 1200}')
open(os.path.join(STUB, "brightness.value"), "w").write("60")
open(os.path.join(STUB, "load"), "w").write('{"cpu": 12, "ram": 31, "gpu": 5}')

app = QApplication(sys.argv[:1])
import actioncenter
import panel as panel_mod


def spin(sec, until=None):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.004)
    return bool(until and until())


def log():
    try:
        return open(os.path.join(STUB, "actions.log")).read()
    except OSError:
        return ""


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

    def inhibited(self):
        return False

    def unregister(self):
        pass


def mouse(pos, kind, button=Qt.MouseButton.LeftButton, buttons=None):
    if buttons is None:
        buttons = button if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton
    QApplication.sendEvent(p, QMouseEvent(kind, QPointF(pos), QPointF(p.mapToGlobal(pos)), button, buttons,
                                          Qt.KeyboardModifier.NoModifier))


def click(pos, button=Qt.MouseButton.LeftButton):
    mouse(pos, QEvent.Type.MouseButtonPress, button)
    mouse(pos, QEvent.Type.MouseButtonRelease, button)
    app.processEvents()


def key(k, text="", mods=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(p, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))
    app.processEvents()


def reopen():
    p.open()
    p.resize(396, 1040)
    p.relayout()
    p.scroll = p._max_scroll()
    app.processEvents()


def card(summary):
    return next((r for r in p.rows if r.kind == "card" and r.entry["summary"] == summary), None)


d = actioncenter.Daemon(app)
w = d.watcher = FakeWatcher()
p = d.panel

# ---------------------------------------------------------------- migration
ids = [t.id for t in p.tiles]
check("brightness" not in ids and "clipboard" in ids and ids[:2] == ["settings", "network"] and d.settings["v"] == 3,
      "v1 settings migrated (brightness out, clipboard in, then v3: Windows order + network)", ids)
check(json.load(open(actioncenter.CONFIG))["v"] == 3 and d.settings["toast_ms"] == 3000, "migration saved, rest kept")

# ---------------------------------------------------------------- header, sliders, media
reopen()
d._shown()
check(spin(3, lambda: p.media and p.brightness == 60 and p.glance.get("co2") == 1200 and p.volume),
      "open reads media, brightness, climate, volume", (p.media, p.brightness, p.glance, p.volume))
L = p.top()
B = p.bottom()
check(L["vol"] == panel_mod.HEADER_H and L["vol"] < L["media"] < L["end"] == p.bottom_h() < B["coll"] < B["bri"] < B["tiles"],
      "block order (tiles + brightness at the bottom)", (L, B))
check(p.view_rect().top() == p.bottom_h() + panel_mod.HEAD_H, "list starts under its header")
check(panel_mod.fmt_date(0)[-len("January"):] == "January" or "December" in panel_mod.fmt_date(0), "date text")
p.grab()
# brightness: click on the track, wheel, sun toggle
tr = p._bri_track()
click(QPoint(tr.x() + tr.width() // 4, tr.center().y()))
check(spin(2, lambda: open(os.path.join(STUB, "brightness.value")).read().strip() == "25") and p.brightness == 25,
      "brightness slider sets the monitor", p.brightness)
# drag sends only whole values and ends on the release point
mouse(QPoint(tr.x(), tr.center().y()), QEvent.Type.MouseButtonPress)
for f in (0.2, 0.5, 0.8):
    mouse(QPoint(tr.x() + int(tr.width() * f), tr.center().y()), QEvent.Type.MouseMove, Qt.MouseButton.NoButton,
          Qt.MouseButton.LeftButton)
mouse(QPoint(tr.x() + int(tr.width() * 0.8), tr.center().y()), QEvent.Type.MouseButtonRelease)
check(spin(2, lambda: open(os.path.join(STUB, "brightness.value")).read().strip() == "80") and p._drag is None,
      "brightness drag", open(os.path.join(STUB, "brightness.value")).read())
check(p.hit(p._sun_rect().center()) == ("sun",) and p.hit(p._speaker_rect().center()) == ("speaker",), "slider icons hit")
# media
br = dict(p._media_buttons())
check(p.hit(br["mplay"].center()) == ("mplay",) and p.hit(p._media_rect().topLeft() + QPoint(80, 20)) == ("media",),
      "media hits")
click(br["mplay"].center())
check(spin(1, lambda: "media PlayPause org.mpris.MediaPlayer2.test" in log()) and p.media["status"] == "Paused",
      "play/pause")
click(br["mnext"].center())
check(spin(1, lambda: "media Next" in log()), "next")
n = log().count("media Previous")
click(br["mprev"].center())
spin(0.2)
check(log().count("media Previous") == n, "previous is off when the player can't")
os.unlink(os.path.join(STUB, "media.json"))
h0 = p.bottom_h()
d.refresh_media()
check(spin(2, lambda: p.media is None) and p.bottom_h() == h0 - panel_mod.MEDIA_H - 4, "card goes when nothing plays")
# mixer
check(p.hit(p._mixchev_rect().center()) == ("mixchev",) and not p.mixer_open, "mixer closed by default")
click(p._mixchev_rect().center())
check(p.mixer_open and spin(2, lambda: len(p.mixer["apps"]) == 1), "mixer opens and loads", p.mixer)
kinds = [k for k, _d, _r in p._mixer_rects()]
check(kinds == ["label", "sink", "sink", "label", "app"], "mixer rows", kinds)
rects = {(k, (dd.get("name") if k == "sink" else dd.get("id")) if isinstance(dd, dict) else dd): r
         for k, dd, r in p._mixer_rects()}
click(rects[("sink", "s2")].center())
check(spin(2, lambda: [s["default"] for s in json.load(open(os.path.join(STUB, "mixer.json")))["sinks"]] == [False, True]),
      "output device switched")
ar = rects[("app", 7)]
at = p._app_track(ar)
click(QPoint(at.x() + at.width(), at.center().y()))
check(spin(2, lambda: json.load(open(os.path.join(STUB, "mixer.json")))["apps"][0]["volume"] == 1.0), "app volume")
click(QPoint(ar.x() + 20, ar.center().y()))
check(spin(2, lambda: json.load(open(os.path.join(STUB, "mixer.json")))["apps"][0]["muted"] is True), "app mute by name")
click(p._mixchev_rect().center())
check(not p.mixer_open and p._mixer_rects() == [], "mixer closes")

# ---------------------------------------------------------------- stacks
for i in range(5):
    d.on_notify(notif(100 + i, summary=f"T{i}", body=f"message {i}"))
d.on_notify(notif(200, app="Mail", summary="Invoice", body="Your invoice is ready"))
d.on_notify(notif(201, app="DL", summary="Downloading", body="file.iso", hints={"value": 40}))
reopen()
tg = [r for r in p.rows if r.key == "org.telegram.desktop"]
check([r.kind for r in tg] == ["group", "more", "card", "card"] and tg[1].title == "3 older"
      and [r.entry["summary"] for r in tg[2:]] == ["T3", "T4"], "stack shows the 2 newest", [(r.kind, r.title) for r in tg])
check(p.rows[-1].entry["summary"] == "Downloading" and p.list_top() + p.rows[-1].y + p.rows[-1].h <= p.height(),
      "newest at the very bottom")
more = tg[1]
mp = QPoint(60, p.list_top() + more.y + 10)
check(p.hit(mp) == ("more", "org.telegram.desktop"), "stack row hit")
click(mp)
tg = [r for r in p.rows if r.key == "org.telegram.desktop"]
check(len(tg) == 7 and tg[1].title == "Show less" and tg[2].entry["summary"] == "T0", "stack opens")
click(QPoint(60, p.list_top() + tg[1].y + 10))
check(len([r for r in p.rows if r.key == "org.telegram.desktop"]) == 4, "stack closes")
# progress
r = card("Downloading")
check(r.entry["value"] == 40 and p._progress_rect(p.card_rect(r), r).height() == 4, "progress value kept")
d.on_notify(notif(202, app="DL", summary="Downloading", body="file.iso", hints={"value": 90}, replaces=201))
check(card("Downloading").entry["value"] == 90 and sum(1 for e in d.store.entries if e["key"] == "DL") == 1,
      "progress updates in place")

# ---------------------------------------------------------------- filter + keyboard
for ch in "inv":
    key(Qt.Key.Key_I, ch)
check(p.filter == "inv" and [r.entry["summary"] for r in p.cards()] == ["Invoice"], "typing filters", p.filter)
key(Qt.Key.Key_Backspace)
check(p.filter == "in", "backspace")
key(Qt.Key.Key_Escape)
check(p.filter == "" and p.isVisible() and len(p.cards()) == 4, "Esc clears the filter first")
for ch in "message":
    key(Qt.Key.Key_M, ch)
check(len(p.cards()) == 5, "a filter looks into stacks too", len(p.cards()))
key(Qt.Key.Key_Escape)
key(Qt.Key.Key_Up)
check(p.sel == p.cards()[-1].entry["uid"], "Up selects the newest")
key(Qt.Key.Key_Up)
check(p.sel == p.cards()[-2].entry["uid"], "Up again")
key(Qt.Key.Key_Down)
# ---------------------------------------------------------------- Task Manager and Search (2026-11-14)
check(spin(2, lambda: p.load.get("cpu") == 12) and p._load_text() == "CPU 12 %    RAM 31 %    GPU 5 %", "system load line", p.load)
check(p.hit(p._load_rect().center()) == ("load",) and p._load_rect().bottom() < p.top()["vol"], "load line hit, in the header")
check({"taskmgr", "search", "brightness", "ventilation", "compositor"} == {t.id for t in p.hidden_tiles()}, "Task Manager and Search tiles offered in + Add",
      [t.id for t in p.hidden_tiles()])
click(p._load_rect().center())
check(spin(1, lambda: "bin/nfua-taskmgr --show performance" in log()) and not p.isVisible(), "load line opens Task Manager")
reopen()
for ch in "zzqq":
    key(Qt.Key.Key_Z, ch)
check(p.cards() == [] and p.hit(p._searchpc_rect().center()) == ("searchpc",), "Search PC link while filtering")
p.grab()
key(Qt.Key.Key_Return)
check(spin(1, lambda: "bin/nfua-search --query zzqq" in log()) and not p.isVisible(), "Enter with no match searches the PC")
reopen()
check(p.filter == "" and p.hit(p._searchpc_rect().center()) != ("searchpc",), "no Search PC link without a filter")
for ch in "inv":
    key(Qt.Key.Key_I, ch)
n = log().count("nfua-search")
click(p._searchpc_rect().center())
check(spin(1, lambda: log().count("nfua-search --query inv") == 1) and log().count("nfua-search") == n + 1, "Search PC link")
reopen()
for tid, want in (("taskmgr", "bin/nfua-taskmgr --show"), ("search", "bin/nfua-search --show")):
    n = log().count(want)
    d.tile_clicked_any = p.all_tiles[tid]
    p.tiles.append(p.all_tiles[tid]); d.tiles = list(p.tiles); p.relayout()
    click(dict((t.id, r) for t, r in p._tile_rects())[tid].center())
    check(spin(1.5, lambda: log().count(want) == n + 1), f"{tid} tile starts it", log()[-200:])
    reopen()
p.tiles = [t for t in p.tiles if t.id not in ("taskmgr", "search")]; d.tiles = list(p.tiles); p.relayout()
key(Qt.Key.Key_Up)
key(Qt.Key.Key_Up)
key(Qt.Key.Key_Down)
sel = p.sel
n0 = d.store.count()
key(Qt.Key.Key_Delete)
check(d.store.get(sel) is None and d.store.count() == n0 - 1 and p.sel is not None and p.undo_n == 1,
      "Delete after the detour")
p.grab()
# ---------------------------------------------------------------- undo
check(p.hit(p._undo_rect().center()) == ("undo",) and p.hit(p._clear_rect().center()) == ("clear",), "Undo beside Clear all")
click(p._undo_rect().center())
check(d.store.get(sel) is not None and p.undo_n == 0 and not w.calls, "Undo brings it back, app not told")
click(p._clear_rect().center())
check(p.rows == [] and p.undo_n == n0 and d.store.count() == 0, "Clear all is undoable", p.undo_n)
check(p.hit(p._undo_rect().center()) == ("undo",), "Undo stays when the list is empty")
d.undo()
check(d.store.count() == n0 and [e["uid"] for e in d.store.entries] == sorted(e["uid"] for e in d.store.entries),
      "all back in order")
r = card("Invoice")
iuid, inid = r.entry["uid"], r.entry["nid"]
# middle click
click(QPoint(60, p.list_top() + r.y + 15), Qt.MouseButton.MiddleButton)
check(d.store.get(iuid) is None and p.isVisible(), "middle-click dismisses")
d._undo_timer.setInterval(100)
d._undo_timer.start()
check(spin(1, lambda: ("close", inid) in w.calls) and p.undo_n == 0 and d.store.trash == [], "undo time over: gone, app told")
# swipe
r = card("T4")
y = p.list_top() + r.y + 15
mouse(QPoint(60, y), QEvent.Type.MouseButtonPress)
mouse(QPoint(100, y), QEvent.Type.MouseMove, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
check(p._swipe and p._swipe[2] == 40, "swipe follows the pointer")
p.grab()
mouse(QPoint(100, y), QEvent.Type.MouseButtonRelease)
check(d.store.get(r.entry["uid"]) is not None and p.isVisible() and not w.calls[1:], "short swipe: nothing happens")
mouse(QPoint(60, y), QEvent.Type.MouseButtonPress)
mouse(QPoint(200, y), QEvent.Type.MouseMove, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
mouse(QPoint(200, y), QEvent.Type.MouseButtonRelease)
check(d.store.get(r.entry["uid"]) is None and p.isVisible(), "swipe right dismisses")
d.undo()

# ---------------------------------------------------------------- remind me later
ch = panel_mod.Panel.snooze_choices(1000000000.0)
check([c[0] for c in ch] == ["In 10 minutes", "In 1 hour", "Tomorrow at 9:00"] and ch[0][1] == 1000000600.0
      and time.localtime(ch[2][1])[3:5] == (9, 0) and ch[2][1] > 1000000000.0, "remind-me choices")
r = card("T4")
uid = r.entry["uid"]
d.settings["seen_uid"] = d.store.next_uid - 1
d.snooze_entry(uid, time.time() + 0.4)
check(card("T4") is None and d.store.get(uid) is not None and d.store.visible_count() == d.store.count() - 1,
      "snoozed: hidden, kept")
d._save()
check(any(e.get("snooze_until") for e in json.load(open(d.store.file))["entries"]), "reminder survives a restart (saved)")
p.close()
check(spin(2, lambda: len(d.toasts.visible_uids()) == 1), "reminder comes back as a toast")
e = d.store.entries[-1]
check(e["summary"] == "T4" and e.get("reminded") and "snooze_until" not in e and d.unseen() == 1, "woken = newest, counted new")
d.toasts.hide_all()

# ---------------------------------------------------------------- deliver quietly
d.quiet_source("Mail", "Mail", True)
check(p.quiet_keys == {"Mail"} and json.load(open(actioncenter.CONFIG))["quiet"] == [["Mail", "Mail"]], "quiet saved")
d.on_notify(notif(300, app="Mail", summary="Quiet one"))
spin(0.05)
check(d.toasts.visible_uids() == [] and d.store.entries[-1]["summary"] == "Quiet one", "quiet app: history only")
d.on_notify(notif(301, app="Mail", summary="Urgent", hints={"urgency": b"\x02"}))
spin(0.05)
check(len(d.toasts.visible_uids()) == 1, "critical still shows")
d.toasts.hide_all()
d.quiet_source("Mail", "Mail", False)
d.on_notify(notif(302, app="Mail", summary="Loud again"))
spin(0.05)
check(len(d.toasts.visible_uids()) == 1 and p.quiet_keys == set(), "quiet off")
d.toasts.hide_all()

# ---------------------------------------------------------------- focus assist timer
fc = panel_mod.Panel.focus_choices(time.mktime((2026, 11, 13, 22, 0, 0, 0, 0, -1)))
check(time.localtime(fc[-1][1])[2:5] == (14, 8, 0) and fc[0][1] - time.mktime((2026, 11, 13, 22, 0, 0, 0, 0, -1)) == 1800,
      "focus choices")
d.focus_until(time.time() + 0.5)
st = d.all_tiles["dnd"].read()
check(d.dnd_active() and st["on"] and st.get("sub", "").startswith("until "), "timed focus assist on", st)
d.on_notify(notif(310, app="Chat", summary="held 1"))
d.on_notify(notif(311, app="Chat", summary="held 2"))
spin(0.05)
check(d.toasts.visible_uids() == [], "held back")
check(spin(2, lambda: not d.dnd_active()) and d.settings["dnd_until"] == 0, "switches itself off")
check(d.toasts.visible_uids() == [-2] and d.toasts.shown[0].entry["body"].startswith("2 notifications"), "summary toast")
t = d.toasts.shown[0]
t.clicked.emit(-2)
check(spin(1, lambda: p.isVisible()) and d.toasts.visible_uids() == [], "summary toast opens the panel")
# a timer that ran out while the daemon was off
d.settings.update(dnd=True, dnd_until=time.time() - 5)
d._dnd_check()
check(not d.dnd_active(), "stale timer ends at start-up")

# ---------------------------------------------------------------- toasts: progress, middle click
p.close()
d.on_notify(notif(320, app="DL2", summary="Copying", hints={"value": 30}))
spin(0.05)
t = d.toasts.shown[0]
h1 = t.height()
t.grab()
QApplication.sendEvent(t, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(50, 20), QPointF(50, 20),
                                      Qt.MouseButton.MiddleButton, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier))
check(d.toasts.visible_uids() == [] and d.store.entries[-1]["summary"] == "Copying", "toast middle-click hides, keeps")
d.on_notify(notif(321, app="DL3", summary="Copying"))
spin(0.05)
check(d.toasts.shown[0].height() == h1 - 10, "progress bar takes its own room", (h1, d.toasts.shown[0].height()))
d.toasts.hide_all()

# ---------------------------------------------------------------- toast look (2026-11-13 redesign)
import toasts as toasts_mod
d.settings["toast_ms"] = 600
for i in range(5):
    d.on_notify(notif(330 + i, app=f"Q{i}", summary=f"q{i}", actions=["default", "Open", "a", "A", "b", "B"]))
spin(0.05)
ts = d.toasts.shown
check([t.more for t in ts] == [0, 0, 2], "newest toast says how many wait", [t.more for t in ts])
t = ts[0]
check(not t.mask().isEmpty() and not t.mask().contains(QPoint(0, 0)) and t.mask().contains(QPoint(20, 20)),
      "rounded window shape")
t.grab()
def unstick():
    """The offscreen pointer may sit on a toast, which then never expires (by design):
    'move it away'."""
    for x in d.toasts.pool:
        if x.entry and not x.sticky and (x.underMouse() or not x.timer.isActive()):
            x.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
            if not x.timer.isActive():
                x.leaveEvent(None)


unstick()
br = t._btn_rects()
check(len(br) == 2 and br[0].bottom() < t.height() - 10 and br[1].right() <= toasts_mod.WIDTH - toasts_mod.PAD,
      "buttons inside the card")
check(spin(4, lambda: (unstick(), d.toasts.visible_uids() == [] and not d.toasts.queue)[1]), "all expire, queue drained", (d.toasts.visible_uids(), [(t.timer.isActive(), t.underMouse(), t.hover, t.sticky) for t in d.toasts.shown]))
check(not any(t.timer.isActive() for t in d.toasts.pool), "no timers left running")
import xwin
rr = xwin.round_rects(744, 200, 16)
check(rr[0][0] >= 4 and rr[0][2] == 744 - 2 * rr[0][0] and rr[-1] == (0, 16, 744, 168)
      and all(a[0] >= b[0] for a, b in zip(rr[0:30:2], rr[2:32:2])) and rr[30][0] == 0,
      "device-pixel corner rows", rr[:4])
d.settings["toast_ms"] = 3000
check(toasts_mod.popup_timeout() == 5000, "default time on screen is 5 s")

# ---------------------------------------------------------------- stats carry the geometry
reopen()
s = d.stats()
json.dumps(s)
g = s["geom"]
check(set(g["tiles"]) == set(t.id for t in p.shown_tiles()) and g["list_top"] == p.list_top()
      and len(g["cards"]) == len(p.cards()) and g["head_y"] == p.bottom_h(), "STATS geometry")
check(p.hit(QPoint(*g["manage"][:2]) + QPoint(5, 5)) == ("manage",), "gear hit")
# right-click menus don't crash (card, group, tile, gear)
from PyQt6.QtCore import QTimer
for pos in (QPoint(60, p.list_top() + p.cards()[-1].y + 10), QPoint(60, p.list_top() + [r for r in p.rows if r.kind == "group"][-1].y + 10),
            p._tile_rects()[2][1].center()):
    QTimer.singleShot(60, lambda: [m.close() for m in app.topLevelWidgets() if m.inherits("QMenu") and m.isVisible()])
    click(pos, Qt.MouseButton.RightButton)
QTimer.singleShot(60, lambda: [m.close() for m in app.topLevelWidgets() if m.inherits("QMenu") and m.isVisible()])
click(p._manage_rect().center())
check(not p._menu_open and p.isVisible(), "menus open and close", (p._menu_open, p.isVisible(), p.hover))
# 300 entries in stacks stay fast
for i in range(300):
    d.on_notify(notif(1000 + i, app=f"App{i % 12}", summary=f"Message {i}", body="lorem ipsum " * (i % 7)))
t0 = time.perf_counter()
for _ in range(10):
    p.relayout()
    p.grab()
ms = (time.perf_counter() - t0) * 100
check(ms < 60, "relayout + paint fast", ms)
print(f"relayout + paint, 300 entries stacked: {ms:.1f} ms")
d.quit()
testing.qt_exit(common.done("v2"))
