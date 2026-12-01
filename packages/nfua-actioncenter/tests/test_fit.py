"""Short screens (1366x768 and 1280x800 at 100 %): the fixed blocks of the panel never overlap.

Volume + mixer + media at the top, the Connect pane + Collapse + brightness + tiles at the bottom:
on a short panel the longer list loses rows ("Apps (2 of 5)"), then the media card steps aside while
a pane is open, and opening the mixer closes the Connect pane (and back) when both do not fit.  The
tall panel (1080p, 4K at 200 %: 1040 logical px) keeps every place.  Greyed sliders (no brightness
control, no output device) take no click, drag, wheel or hover.
    python3 tests/test_fit.py"""
import common
from common import check
from nfua_common import testing
import json
import os
import sys

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

STUB = os.environ["NFUA_AC_STUB"]
SINKS = [{"name": "s%d" % i, "label": "Output %d" % i, "default": i == 0} for i in range(4)]
APPS = [{"id": i + 1, "name": "Player %d" % i, "icon": "", "volume": 0.5, "muted": False} for i in range(5)]
DEVS = [{"path": "/dev%d" % i, "name": "Device %d" % i, "kind": "headset", "connected": i == 0} for i in range(5)]
MEDIA = {"bus": "org.mpris.MediaPlayer2.test", "name": "Player", "status": "Playing", "title": "Song",
         "artist": "Band", "art": "", "can_next": True, "can_prev": True, "can_play": True}
json.dump([MEDIA], open(os.path.join(STUB, "media.json"), "w"))
json.dump({"sinks": SINKS, "apps": APPS}, open(os.path.join(STUB, "mixer.json"), "w"))

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import panel as P  # noqa: E402

d = actioncenter.Daemon(app)
p = d.panel


def boxes():
    """(name, QRect) of every fixed block that is drawn."""
    W = p.width()
    L, B = p.top(), p.bottom()
    out = [("header", QRect(0, 0, W, P.HEADER_H)), ("volume", QRect(0, L["vol"], W, P.SL_H))]
    ar = p._awake_rect()
    if not QRect(0, 0, W, P.HEADER_H).contains(ar) or ar.intersects(QRect(P.TILE_SIDE + 2, 6, 150, 34)) or ar.intersects(QRect(P.TILE_SIDE + 2, 38, 220, 18)):
        out.append(("awake_bad", QRect(-10, -10, 5, 5)))
    out += [("mixer:%s" % k, r) for k, _d, r in p._mixer_rects()]
    if p.media_on():
        out.append(("media", p._media_rect()))
    out.append(("notifications", QRect(0, p.bottom_h(), W, P.HEAD_H)))
    out += [("connect:%s" % k, r) for k, _d, r in p._connect_rects()]
    out.append(("collapse", QRect(0, B["coll"], W, P.COLL_H)))
    out.append(("brightness", QRect(0, B["bri"], W, P.SL_H)))
    out += [("tile:%s" % (t.id if t else "add"), r) for t, r in p._tile_rects()]
    return out


def overlaps():
    bad = []
    bx = boxes()
    full = QRect(0, 0, p.width(), p.height())
    for i, (a, ra) in enumerate(bx):
        if not full.contains(ra):
            bad.append((a, "outside"))
        for b, rb in bx[i + 1:]:
            if ra.intersects(rb):
                bad.append((a, b))
    return bad


def state(h, mixer, connect, media, collapsed, sinks=4, apps=5, devs=5):
    p.resize(P.WIDTH, h)
    p.mixer = {"sinks": SINKS[:sinks], "apps": APPS[:apps]}
    p.mixer_open = mixer
    p.bt = {"present": True, "powered": True, "devices": DEVS[:devs]}
    p.connect_open = connect
    p.media = dict(MEDIA) if media else None
    p.collapsed = collapsed
    p.relayout()


# ---------------------------------------------------------------- nothing overlaps
import itertools  # noqa: E402
for h in (728, 760, 680, 1040):           # 1366x768 / 1280x800 / 1280x720 minus a 40 px taskbar; 4K at 200 %
    bad = []
    for mixer, connect, media, collapsed, sinks, apps, devs in itertools.product(
            (False, True), (False, True), (False, True), (False, True), (1, 4), (0, 2, 5), (0, 5)):
        state(h, mixer, connect, media, collapsed, sinks, apps, devs)
        o = overlaps()
        if o:
            bad.append(((mixer, connect, media, collapsed, sinks, apps, devs), o[:2]))
    check(not bad, "panel %d px high: no block overlaps another (mixer, Connect, media, tiles, 192 states)" % h, bad[:3])

# 1366x768: what is left out says so, the list area is never negative
state(728, True, False, True, False)
labels = [dd for k, dd, _r in p._mixer_rects() if k == "label"]
apps_shown = sum(1 for k, _d, _r in p._mixer_rects() if k == "app")
check(apps_shown < 5 and labels[-1] == "Apps (%d of 5)" % apps_shown, "short panel: fewer apps, the label says so",
      (labels, apps_shown))
check(p.view_rect().height() >= 0 and p.bottom_h() + P.HEAD_H <= p.bottom()["start"], "the list keeps its header row")

# opening the mixer closes the Connect pane when both do not fit (and back)
state(728, False, True, True, False)
closed = []
p.mixerToggled.connect(lambda on: closed.append(("mixer", on)))
p.connectToggled.connect(lambda on: closed.append(("connect", on)))
p.mixer_open = True
p.make_room("mixer")
check(p.mixer_open and not p.connect_open and ("connect", False) in closed, "short: the mixer opens, Connect closes",
      closed)
p.connect_open = True
p.make_room("connect")
check(p.connect_open and not p.mixer_open and ("mixer", False) in closed, "short: Connect opens, the mixer closes")
state(1040, True, True, False, False, sinks=1, apps=2, devs=2)
p.make_room("mixer")
check(p.mixer_open and p.connect_open, "tall panel: both panes stay open when they fit")

# ---------------------------------------------------------------- the tall panel keeps every place
state(1040, True, False, True, False, sinks=2, apps=1)
check(p.fit() is P.Panel.FULL, "1040 px (4K at 200 %): full caps, nothing trimmed")
L, B = p.top(), p.bottom()
check((L, B["tiles"], B["bri"], B["coll"], [r.y() for _k, _d, r in p._mixer_rects()], p._media_rect().y())
      == ({"vol": 84, "mix": 124, "media": 268, "end": 344}, 914, 868, 836,
          [124, 146, 174, 202, 224], 268), "1040 px: the classic places, unchanged (values of the code before)",
      (L, B, [r.y() for _k, _d, r in p._mixer_rects()]))

# ---------------------------------------------------------------- greyed sliders take no input
sent = []
p.volumeChanged.connect(lambda v: sent.append(("vol", v)))
p.brightnessChanged.connect(lambda b: sent.append(("bri", b)))
p.muteToggled.connect(lambda: sent.append(("mute",)))
p.brightnessToggled.connect(lambda: sent.append(("sun",)))
state(1040, False, False, False, False)


def press(pos):
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
        btn = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        QApplication.sendEvent(p, QMouseEvent(kind, QPointF(pos), QPointF(p.mapToGlobal(pos)), btn,
                                              Qt.MouseButton.LeftButton if kind == QEvent.Type.MouseMove else btn,
                                              Qt.KeyboardModifier.NoModifier))
    app.processEvents()


p.volume, p.brightness = None, None
for name, r in (("volume", p._track_rect()), ("brightness", p._bri_track()), ("speaker", p._speaker_rect()),
                ("sun", p._sun_rect())):
    sent.clear()
    press(QPoint(r.x() + r.width() // 3, r.center().y()))
    check(not sent and p._drag is None and p.hover is None, "greyed %s: a click does nothing" % name, sent)
p.volume, p.brightness = (0.5, False), 50
for name, r, want in (("volume", p._track_rect(), "vol"), ("brightness", p._bri_track(), "bri")):
    sent.clear()
    press(QPoint(r.x() + r.width() // 3, r.center().y()))
    check(sent and sent[-1][0] == want, "live %s slider: a click sets it" % name, sent)

testing.qt_exit(common.done("fit"))
