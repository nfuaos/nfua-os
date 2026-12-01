"""Pictures by slot only (assets/slots.json + shared symbol.* slots) with crisp QPainter fallbacks."""
import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from nfua_common import assets
from nfua_common.qt import assets as qassets

from . import look

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
_manifest = []

TILE_SLOTS = {
    "replay": "overlay.nav.replay",
    "record": "overlay.nav.recording",
    "fps_cap": "overlay.nav.fps",
    "vsync": "symbol.refresh",
    "hud": "overlay.nav.perf",
    "clips": "symbol.folder",
    "settings": "overlay.settings",
    "chevron": "symbol.chevron-down",
}


def slot_pixmap(slot, size, colour=None):
    c = colour or look.C.get("text")
    try:
        if slot.startswith("symbol."):
            pm = qassets.slot_pixmap(slot, size, colour=c)
            return pm if pm is not None and not pm.isNull() else None
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size)
        pm = qassets.pixmap(r, size, colour=c)
        return pm if pm is not None and not pm.isNull() else None
    except Exception:                                    # noqa: BLE001
        return None


def _draw_fallback(kind, size, colour):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fg = QColor(colour or look.C.get("text", "#e8edf6"))
    w = max(1.4, size / 11.0)
    pen = QPen(fg, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = float(size)
    if kind == "mic" or kind == "mic_off":
        # Capsule + cradle arc + stand (+ diagonal slash when muted)
        cw, ch = s * 0.28, s * 0.42
        cx = s * 0.5
        p.drawRoundedRect(QRectF(cx - cw / 2, s * 0.14, cw, ch), cw / 2, cw / 2)
        p.drawArc(QRectF(cx - s * 0.24, s * 0.24, s * 0.48, s * 0.42), 180 * 16, 180 * 16)
        p.drawLine(QPointF(cx, s * 0.66), QPointF(cx, s * 0.84))
        p.drawLine(QPointF(cx - s * 0.16, s * 0.84), QPointF(cx + s * 0.16, s * 0.84))
        if kind == "mic_off":
            slash = QPen(QColor(look.C.get("warn", "#ff4d5e")), max(1.8, w * 1.15),
                         Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(slash)
            p.drawLine(QPointF(s * 0.2, s * 0.2), QPointF(s * 0.8, s * 0.8))
    elif kind == "shot":
        # Camera / screenshot viewfinder
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.26, s * 0.72, s * 0.52), s * 0.09, s * 0.09)
        p.drawEllipse(QPointF(s * 0.5, s * 0.53), s * 0.15, s * 0.15)
        p.drawLine(QPointF(s * 0.34, s * 0.26), QPointF(s * 0.40, s * 0.17))
        p.drawLine(QPointF(s * 0.40, s * 0.17), QPointF(s * 0.60, s * 0.17))
        p.drawLine(QPointF(s * 0.60, s * 0.17), QPointF(s * 0.66, s * 0.26))
    elif kind == "vsync":
        # Display frame + sync wave
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.20, s * 0.72, s * 0.50), s * 0.06, s * 0.06)
        p.drawLine(QPointF(s * 0.36, s * 0.82), QPointF(s * 0.64, s * 0.82))
        p.drawLine(QPointF(s * 0.50, s * 0.70), QPointF(s * 0.50, s * 0.82))
        p.drawLine(QPointF(s * 0.28, s * 0.45), QPointF(s * 0.44, s * 0.35))
        p.drawLine(QPointF(s * 0.44, s * 0.35), QPointF(s * 0.56, s * 0.55))
        p.drawLine(QPointF(s * 0.56, s * 0.55), QPointF(s * 0.72, s * 0.45))
    elif kind == "chevron":
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.38)
        path.lineTo(s * 0.50, s * 0.62)
        path.lineTo(s * 0.72, s * 0.38)
        p.drawPath(path)
    elif kind == "replay":
        p.drawArc(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 45 * 16, 270 * 16)
        p.drawLine(QPointF(s * 0.22, s * 0.20), QPointF(s * 0.22, s * 0.42))
        p.drawLine(QPointF(s * 0.22, s * 0.42), QPointF(s * 0.42, s * 0.42))
    elif kind == "record":
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.34, s * 0.34)
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.18, s * 0.18)
    elif kind == "fps_cap":
        p.drawArc(QRectF(s * 0.15, s * 0.22, s * 0.70, s * 0.70), 0, 180 * 16)
        p.drawLine(QPointF(s * 0.50, s * 0.58), QPointF(s * 0.68, s * 0.36))
    elif kind == "hud":
        p.drawRoundedRect(QRectF(s * 0.15, s * 0.20, s * 0.70, s * 0.60), s * 0.08, s * 0.08)
        p.drawLine(QPointF(s * 0.26, s * 0.62), QPointF(s * 0.42, s * 0.46))
        p.drawLine(QPointF(s * 0.42, s * 0.46), QPointF(s * 0.56, s * 0.54))
        p.drawLine(QPointF(s * 0.56, s * 0.54), QPointF(s * 0.74, s * 0.34))
    elif kind == "clips":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.28, s * 0.72, s * 0.50), s * 0.07, s * 0.07)
        p.drawLine(QPointF(s * 0.18, s * 0.28), QPointF(s * 0.24, s * 0.19))
        p.drawLine(QPointF(s * 0.24, s * 0.19), QPointF(s * 0.46, s * 0.19))
        p.drawLine(QPointF(s * 0.46, s * 0.19), QPointF(s * 0.52, s * 0.28))
    elif kind == "settings":
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.22, s * 0.22)
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.35, s * 0.35)
    p.end()
    return pm


def tile_pixmap(kind, size, colour=None):
    """Crisp slot pixmap when available, else QPainter geometric fallback."""
    c = colour or look.C.get("text")
    slot = TILE_SLOTS.get(kind)
    if slot:
        pm = slot_pixmap(slot, size, colour=c)
        if pm is not None and not pm.isNull():
            return pm
    return _draw_fallback(kind, max(12, int(size)), c)


def tile_icon(kind, size, colour=None):
    return QIcon(tile_pixmap(kind, size, colour=colour))


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("overlay.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic
