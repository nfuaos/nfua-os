"""Own line icons (drawn with QPainter, original vector primitives).

    draw(painter, name, cx, cy, size, color, on=False)

`size` is the logical box; strokes are ~1/12 of it.  Names: night, network, network_off,
dnd, snip, mic, mic_off, sun, layers, screen_off, fan, folder, settings, speaker,
speaker_off, close, chevron_up, chevron_down, bell, bell_dot, bluetooth, bluetooth_off, connect,
headset, gamepad, speaker_box, keyboard, mouse, phone, computer, device (= bluetooth), wifi, wifi_off,
airplane, battery_saver."""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush


def _pen(color, w):
    p = QPen(QColor(color), w)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def draw(p, name, cx, cy, size, color, on=False):
    fn = _ICONS.get(name)
    if fn is None:
        return False
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.translate(cx, cy)
    k = size / 24.0
    p.scale(k, k)                          # draw in a 24x24 box centred on 0,0
    w = 1.7 if size >= 14 else 2.0
    p.setPen(_pen(color, w))
    p.setBrush(Qt.BrushStyle.NoBrush)
    fn(p, QColor(color))
    p.restore()
    return True


def _night(p, c):                          # crescent moon
    path = QPainterPath()
    path.addEllipse(QPointF(0, 0), 9, 9)
    cut = QPainterPath()
    cut.addEllipse(QPointF(5.5, -4.5), 8, 8)
    p.drawPath(path.subtracted(cut))


def _network(p, c):                        # three linked boxes
    p.drawRoundedRect(QRectF(-4, -10, 8, 6), 1, 1)
    p.drawRoundedRect(QRectF(-11, 4, 8, 6), 1, 1)
    p.drawRoundedRect(QRectF(3, 4, 8, 6), 1, 1)
    p.drawLine(QPointF(0, -4), QPointF(0, 0))
    p.drawLine(QPointF(-7, 0), QPointF(7, 0))
    p.drawLine(QPointF(-7, 0), QPointF(-7, 4))
    p.drawLine(QPointF(7, 0), QPointF(7, 4))


def _network_off(p, c):
    _network(p, c)
    p.drawLine(QPointF(-10, -10), QPointF(10, 10))


def _dnd(p, c):                            # circle with a bar
    p.drawEllipse(QPointF(0, 0), 9.5, 9.5)
    p.drawLine(QPointF(-5, 0), QPointF(5, 0))


def _snip(p, c):                           # dashed frame with a corner cursor
    pen = p.pen()
    pen.setDashPattern([2.0, 1.6])
    p.setPen(pen)
    p.drawRect(QRectF(-10, -8, 16, 13))
    pen.setStyle(Qt.PenStyle.SolidLine)
    p.setPen(pen)
    path = QPainterPath(QPointF(2, 1))
    path.lineTo(10, 7)
    path.lineTo(6.5, 7.5)
    path.lineTo(8.5, 11)
    path.lineTo(6.5, 12)
    path.lineTo(4.5, 8.5)
    path.lineTo(2, 11)
    path.closeSubpath()
    p.setBrush(QBrush(c))
    p.drawPath(path)


def _mic(p, c):
    p.drawRoundedRect(QRectF(-3.5, -11, 7, 13), 3.5, 3.5)
    path = QPainterPath(QPointF(-7.5, -2))
    path.cubicTo(-7.5, 8, 7.5, 8, 7.5, -2)
    p.drawPath(path)
    p.drawLine(QPointF(0, 5.5), QPointF(0, 10.5))
    p.drawLine(QPointF(-4, 10.5), QPointF(4, 10.5))


def _mic_off(p, c):
    _mic(p, c)
    p.drawLine(QPointF(-10, -10), QPointF(10, 10))


def _sun(p, c):
    p.drawEllipse(QPointF(0, 0), 4.5, 4.5)
    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(QPointF(7.5 * math.cos(a), 7.5 * math.sin(a)),
                   QPointF(10.5 * math.cos(a), 10.5 * math.sin(a)))


def _layers(p, c):                         # two overlapping windows
    p.drawRect(QRectF(-10, -9, 13, 10))
    p.drawLine(QPointF(-10, -6), QPointF(3, -6))
    p.setBrush(QBrush(QColor(0, 0, 0, 0)))
    p.drawRect(QRectF(-3, -2, 13, 10))
    p.drawLine(QPointF(-3, 1), QPointF(10, 1))


def _screen_off(p, c):                     # monitor with a power sign
    p.drawRoundedRect(QRectF(-11, -9, 22, 15), 1.5, 1.5)
    p.drawLine(QPointF(-4, 10), QPointF(4, 10))
    p.drawLine(QPointF(0, 6), QPointF(0, 10))
    path = QPainterPath()
    path.arcMoveTo(QRectF(-4.5, -6.5, 9, 9), 125)
    path.arcTo(QRectF(-4.5, -6.5, 9, 9), 125, 290)
    p.drawPath(path)
    p.drawLine(QPointF(0, -7.5), QPointF(0, -2))


def _fan(p, c):                            # three blades round a hub
    p.drawEllipse(QPointF(0, 0), 2.2, 2.2)
    for i in range(3):
        p.save()
        p.rotate(i * 120)
        path = QPainterPath(QPointF(0, -2.5))
        path.cubicTo(-6, -6, -4, -12, 1.5, -11)
        path.cubicTo(5, -10, 4, -5, 0.5, -2.5)
        p.drawPath(path)
        p.restore()
    p.drawEllipse(QPointF(0, 0), 11, 11)


def _folder(p, c):
    path = QPainterPath(QPointF(-11, -7))
    path.lineTo(-4, -7)
    path.lineTo(-2, -4.5)
    path.lineTo(11, -4.5)
    path.lineTo(11, 8)
    path.lineTo(-11, 8)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(-11, -1.5), QPointF(11, -1.5))


def _settings(p, c):                       # gear
    path = QPainterPath()
    n = 8
    for i in range(n * 2):
        a0 = (i / (n * 2)) * 2 * math.pi
        r = 10.5 if i % 2 == 0 else 8
        for da in (-0.17, 0.17):
            pt = QPointF(r * math.cos(a0 + da), r * math.sin(a0 + da))
            if path.elementCount() == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
    path.closeSubpath()
    p.drawPath(path)
    p.drawEllipse(QPointF(0, 0), 3.5, 3.5)


def _speaker_body(p):
    path = QPainterPath(QPointF(-11, -4))
    path.lineTo(-6, -4)
    path.lineTo(0, -10)
    path.lineTo(0, 10)
    path.lineTo(-6, 4)
    path.lineTo(-11, 4)
    path.closeSubpath()
    p.drawPath(path)


def _speaker(p, c):
    _speaker_body(p)
    for r in (5, 9):
        path = QPainterPath()
        path.arcMoveTo(QRectF(-r + 1, -r, 2 * r, 2 * r), -50)
        path.arcTo(QRectF(-r + 1, -r, 2 * r, 2 * r), -50, 100)
        p.drawPath(path)


def _speaker_off(p, c):
    _speaker_body(p)
    p.drawLine(QPointF(4, -4), QPointF(11, 3))
    p.drawLine(QPointF(11, -4), QPointF(4, 3))


def _close(p, c):
    p.drawLine(QPointF(-7, -7), QPointF(7, 7))
    p.drawLine(QPointF(7, -7), QPointF(-7, 7))


def _chevron_up(p, c):
    p.drawPolyline([QPointF(-8, 4), QPointF(0, -4), QPointF(8, 4)])


def _chevron_down(p, c):
    p.drawPolyline([QPointF(-8, -4), QPointF(0, 4), QPointF(8, -4)])


def _bubble_path():
    path = QPainterPath(QPointF(-9, -10))
    path.lineTo(9, -10)
    path.quadTo(11, -10, 11, -8)
    path.lineTo(11, 4)
    path.quadTo(11, 6, 9, 6)
    path.lineTo(-1, 6)
    path.lineTo(-7, 11)
    path.lineTo(-7, 6)
    path.lineTo(-9, 6)
    path.quadTo(-11, 6, -11, 4)
    path.lineTo(-11, -8)
    path.quadTo(-11, -10, -9, -10)
    return path


def _bell(p, c):                           # tray icon, nothing new: empty speech bubble
    p.drawPath(_bubble_path())


def _bell_dot(p, c):                       # tray icon, new notifications: lines inside
    p.drawPath(_bubble_path())
    p.drawLine(QPointF(-6, -5), QPointF(6, -5))
    p.drawLine(QPointF(-6, -1), QPointF(6, -1))
    p.drawLine(QPointF(-6, 3), QPointF(2, 3))


def _clipboard(p, c):
    p.drawRect(QRectF(-8, -8, 16, 19))
    p.setBrush(QBrush(c))
    p.drawRect(QRectF(-4, -11, 8, 5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for y in (-1, 3, 7):
        p.drawLine(QPointF(-4.5, y), QPointF(4.5, y))


def _play(p, c):
    p.setBrush(QBrush(c))
    p.drawPolygon([QPointF(-6, -9), QPointF(9, 0), QPointF(-6, 9)])


def _pause(p, c):
    p.setBrush(QBrush(c))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRect(QRectF(-7, -9, 5, 18))
    p.drawRect(QRectF(2, -9, 5, 18))


def _next(p, c):
    p.setBrush(QBrush(c))
    p.drawPolygon([QPointF(-8, -8), QPointF(4, 0), QPointF(-8, 8)])
    p.drawLine(QPointF(7.5, -8), QPointF(7.5, 8))


def _prev(p, c):
    p.setBrush(QBrush(c))
    p.drawPolygon([QPointF(8, -8), QPointF(-4, 0), QPointF(8, 8)])
    p.drawLine(QPointF(-7.5, -8), QPointF(-7.5, 8))


def _note(p, c):                           # music note (cover placeholder)
    p.drawLine(QPointF(-3, 7), QPointF(-3, -9))
    p.drawLine(QPointF(-3, -9), QPointF(8, -11))
    p.drawLine(QPointF(8, -11), QPointF(8, 5))
    p.setBrush(QBrush(c))
    p.drawEllipse(QPointF(-6, 7), 3.5, 2.8)
    p.drawEllipse(QPointF(5, 5), 3.5, 2.8)


def _clock(p, c):
    p.drawEllipse(QPointF(0, 0), 9.5, 9.5)
    p.drawPolyline([QPointF(0, -5.5), QPointF(0, 0), QPointF(4, 2.5)])


def _undo(p, c):
    path = QPainterPath()
    path.arcMoveTo(QRectF(-8, -6, 16, 14), 160)
    path.arcTo(QRectF(-8, -6, 16, 14), 160, -250)
    p.drawPath(path)
    p.drawPolyline([QPointF(-10.5, -6.5), QPointF(-7.5, -1.5), QPointF(-2.5, -4.5)])


def _search(p, c):
    p.drawEllipse(QPointF(-2, -2), 6.5, 6.5)
    p.drawLine(QPointF(3, 3), QPointF(9.5, 9.5))


def _pulse(p, c):
    """Task Manager: a frame with a load curve."""
    p.drawRect(QRectF(-10, -8, 20, 16))
    p.drawPolyline([QPointF(-10, 3), QPointF(-5, 3), QPointF(-2, -4), QPointF(2, 5), QPointF(5, -1), QPointF(10, -1)])


def _bluetooth(p, c):                      # the Bluetooth rune
    p.drawPolyline([QPointF(-5.5, -5), QPointF(5, 5), QPointF(0, 10), QPointF(0, -10), QPointF(5, -5),
                    QPointF(-5.5, 5)])


def _bluetooth_off(p, c):
    _bluetooth(p, c)
    p.drawLine(QPointF(-9, -9), QPointF(9, 9))


def _connect(p, c):                        # a screen with cast waves at its lower left
    path = QPainterPath()
    path.moveTo(-10, -1)
    path.lineTo(-10, -8)
    path.lineTo(10, -8)
    path.lineTo(10, 7)
    path.lineTo(2, 7)
    p.drawPath(path)
    p.drawArc(QRectF(-16, 1, 12, 12), 0, 90 * 16)
    p.drawArc(QRectF(-20, -3, 20, 20), 0, 90 * 16)
    p.setBrush(QBrush(c))
    p.drawEllipse(QPointF(-10, 7), 1.2, 1.2)


def _headset(p, c):
    path = QPainterPath()
    path.arcMoveTo(QRectF(-9, -10, 18, 18), 180)
    path.arcTo(QRectF(-9, -10, 18, 18), 180, -180)
    p.drawPath(path)
    p.drawRoundedRect(QRectF(-10, -1, 5, 9), 1.5, 1.5)
    p.drawRoundedRect(QRectF(5, -1, 5, 9), 1.5, 1.5)


def _gamepad(p, c):
    path = QPainterPath()
    path.moveTo(-6, -5)
    path.lineTo(6, -5)
    path.cubicTo(11, -5, 12, 2, 11, 6)
    path.cubicTo(10, 9, 7, 8, 5, 4)
    path.lineTo(-5, 4)
    path.cubicTo(-7, 8, -10, 9, -11, 6)
    path.cubicTo(-12, 2, -11, -5, -6, -5)
    p.drawPath(path)
    p.drawLine(QPointF(-7, -1.5), QPointF(-3, -1.5))
    p.drawLine(QPointF(-5, -3.5), QPointF(-5, 0.5))
    p.setBrush(QBrush(c))
    p.drawEllipse(QPointF(5, -2), 1, 1)
    p.drawEllipse(QPointF(7.5, 0.5), 1, 1)


def _speaker_box(p, c):
    p.drawRoundedRect(QRectF(-7, -10, 14, 20), 2, 2)
    p.drawEllipse(QPointF(0, 3), 3.5, 3.5)
    p.drawEllipse(QPointF(0, -5), 1.5, 1.5)


def _keyboard(p, c):
    p.drawRoundedRect(QRectF(-11, -6, 22, 12), 1.5, 1.5)
    p.drawLine(QPointF(-6, 2.5), QPointF(6, 2.5))
    p.setBrush(QBrush(c))
    for x in (-7, -3.5, 0, 3.5, 7):
        p.drawEllipse(QPointF(x, -2), 0.8, 0.8)


def _mouse(p, c):
    p.drawRoundedRect(QRectF(-6, -10, 12, 20), 6, 6)
    p.drawLine(QPointF(0, -10), QPointF(0, -4))


def _phone(p, c):
    p.drawRoundedRect(QRectF(-6, -10, 12, 20), 2, 2)
    p.drawLine(QPointF(-2, 7), QPointF(2, 7))


def _computer(p, c):
    p.drawRect(QRectF(-10, -8, 20, 13))
    p.drawLine(QPointF(-4, 9), QPointF(4, 9))
    p.drawLine(QPointF(0, 5), QPointF(0, 9))


def _wifi(p, c):                           # three arcs over a dot
    for r in (4.5, 9, 13.5):
        p.drawArc(QRectF(-r, 7 - r, 2 * r, 2 * r), 50 * 16, 80 * 16)
    p.setBrush(QBrush(c))
    p.drawEllipse(QPointF(0, 7), 1.3, 1.3)


def _wifi_off(p, c):
    _wifi(p, c)
    p.drawLine(QPointF(-9, -9), QPointF(9, 9))


def _airplane(p, c):
    path = QPainterPath()
    path.moveTo(0, -10)
    path.cubicTo(1.5, -10, 1.5, -7, 1.5, -4)
    path.lineTo(10, 1.5)
    path.lineTo(10, 4)
    path.lineTo(1.5, 1)
    path.lineTo(1.5, 6.5)
    path.lineTo(4, 8.5)
    path.lineTo(4, 10.5)
    path.lineTo(0, 9)
    path.lineTo(-4, 10.5)
    path.lineTo(-4, 8.5)
    path.lineTo(-1.5, 6.5)
    path.lineTo(-1.5, 1)
    path.lineTo(-10, 4)
    path.lineTo(-10, 1.5)
    path.lineTo(-1.5, -4)
    path.cubicTo(-1.5, -7, -1.5, -10, 0, -10)
    p.drawPath(path)


def _battery_saver(p, c):                  # a battery with a leaf-like heart line
    p.drawRoundedRect(QRectF(-11, -5.5, 19, 11), 1.5, 1.5)
    p.drawLine(QPointF(10.5, -2), QPointF(10.5, 2))
    p.drawPolyline([QPointF(-7, 0), QPointF(-3, 0), QPointF(-1, -3), QPointF(1, 3), QPointF(3, 0), QPointF(5, 0)])


def _pencil(p, c):                         # Edit link: a pencil at 45 degrees
    p.drawPolygon([QPointF(-8, 8), QPointF(-7, 3), QPointF(5, -9), QPointF(9, -5), QPointF(-3, 7)])
    p.drawLine(QPointF(2, -6), QPointF(6, -2))


def _coffee(p, c):                         # Keep Awake (Caffeine) cup + steam
    p.drawRoundedRect(QRectF(-8, -2, 13, 11), 2.5, 2.5)
    path = QPainterPath(QPointF(5, 0))
    path.cubicTo(10, 0, 10, 6.5, 5, 6.5)
    p.drawPath(path)
    p.drawLine(QPointF(-9, 10), QPointF(6, 10))
    p.drawLine(QPointF(-4, -9), QPointF(-4, -5.5))
    p.drawLine(QPointF(1, -10), QPointF(1, -5.5))


_ICONS = {
    "pencil": _pencil, "coffee": _coffee,
    "wifi": _wifi, "wifi_off": _wifi_off, "airplane": _airplane, "battery_saver": _battery_saver,
    "bluetooth": _bluetooth, "bluetooth_off": _bluetooth_off, "connect": _connect,
    "headset": _headset, "gamepad": _gamepad, "speaker_box": _speaker_box, "keyboard": _keyboard,
    "mouse": _mouse, "phone": _phone, "computer": _computer, "device": _bluetooth,
    "pulse": _pulse,
    "clipboard": _clipboard, "play": _play, "pause": _pause, "next": _next, "prev": _prev,
    "note": _note, "clock": _clock, "undo": _undo, "search": _search,
    "night": _night, "network": _network, "network_off": _network_off, "dnd": _dnd,
    "snip": _snip, "mic": _mic, "mic_off": _mic_off, "sun": _sun, "layers": _layers,
    "screen_off": _screen_off, "fan": _fan, "folder": _folder, "settings": _settings,
    "speaker": _speaker, "speaker_off": _speaker_off, "close": _close,
    "chevron_up": _chevron_up, "chevron_down": _chevron_down, "bell": _bell, "bell_dot": _bell_dot,
}
NAMES = sorted(_ICONS)

# quick action tiles that show the user's own pictures (the library's shared slots, System UI Line,
# tinted); every other tile keeps its drawn icon until the user has a picture for it (2026-11-20)
TILE_SLOTS = {"layers": "symbol.tile-compositor", "fan": "symbol.tile-ventilation"}
OWN_STEPS = ("user", "source", "current")    # never the library's Fluent stand-in
counts = {"slot": 0, "drawn": 0}
_ok = {}


def _slot_usable(slot):
    """The slot resolves to the user's / our picture (not a stand-in, not nothing); checked once
    per minute (the user may set another picture)."""
    import time
    t, ok = _ok.get(slot, (0.0, False))
    if time.time() - t < 60:
        return ok
    try:
        from nfua_common import assets
        ok = assets.resolve(slot, 24).step in OWN_STEPS
    except Exception:
        ok = False
    _ok[slot] = (time.time(), ok)
    return ok


_app_manifest = None


def app_manifest():
    """This app's own slots (assets/slots.json): the Network tile's Tray-Net pictures."""
    global _app_manifest
    if _app_manifest is None:
        import os
        from nfua_common import assets
        _app_manifest = assets.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "slots.json"))
    return _app_manifest


def draw_tile(p, name, cx, cy, size, color):
    """A quick action tile's icon: the user's picture from the library slot when the tile has one
    (tinted COLOR, whole device pixels), else the drawn icon NAME.  "net:<state>" = the Network
    tile's picture of the user's Tray-Net set (this app's slot actioncenter.net.<state>; the drawn
    network / network_off icon if it does not resolve)."""
    if name.startswith("net:"):
        state = name[4:]
        try:
            from nfua_common.qt import assets as qassets
            if qassets.draw_slot(p, "actioncenter.net." + state, cx, cy, size, QColor(color).name(),
                                 manifest=app_manifest()):
                counts["slot"] += 1
                counts["net"] = state
                return True
        except Exception:
            pass
        counts["drawn"] += 1
        return draw(p, "network_off" if state in ("disconnected", "airplane") else "network", cx, cy, size, color)
    slot = TILE_SLOTS.get(name)
    if slot and _slot_usable(slot):
        try:
            from nfua_common.qt import assets as qassets
            if qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name()):
                counts["slot"] += 1
                return True
        except Exception:
            pass
    counts["drawn"] += 1
    return draw(p, name, cx, cy, size, color)
