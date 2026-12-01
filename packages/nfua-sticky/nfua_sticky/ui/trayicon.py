"""Sticky Notes tray icon: unified 16 px monochrome line glyph (M-116), with user-override
support via nfua_common.assets (`sticky.tray` in icons.json).

Follows the shell theme (`which="shell"`): #ffffff on dark bar, #1a1a1a on light bar, 1.5 px
logical stroke weight in a 16 px logical box, H/V snapped lines and rounded joins/caps.
"""
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from nfua_common import assets, theme
from nfua_common.qt import assets as qassets

SIZES = (16, 20, 22, 24, 28, 32, 44, 48, 64)
INK_DARK = "#ffffff"
INK_LIGHT = "#1a1a1a"


def tray_ink(mode=None):
    m = mode or theme.mode("shell")
    return INK_LIGHT if m == "light" else INK_DARK


def _user_override(size, colour):
    try:
        choice = assets.user_choices().get("sticky.tray")
        if not choice:
            return None
        tint = bool(choice.get("tint", True))
        for cand in assets.source_candidates(choice["source"]):
            fp = assets.find_in_source(cand, size, tint)
            if fp:
                r = assets.Resolved("sticky.tray", "file", "user", path=fp, tint=tint, size=size)
                pm = qassets.pixmap(r, size, colour=colour, ratio=1.0, which="shell")
                if not pm.isNull():
                    return pm
    except Exception:
        pass
    return None


def tray_pixmap(size, colour=None, mode=None):
    """Render one size x size tray icon pixmap."""
    ink = colour or tray_ink(mode)
    custom = _user_override(size, ink)
    if custom is not None:
        return custom
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sc = size / 16.0
    p.scale(sc, sc)
    pen = QPen(QColor(ink), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    # Outer folded-corner note in 16x16 logical box
    note = QPainterPath()
    note.moveTo(2.25, 2.25)
    note.lineTo(13.75, 2.25)
    note.lineTo(13.75, 9.75)
    note.lineTo(9.75, 13.75)
    note.lineTo(2.25, 13.75)
    note.closeSubpath()
    p.drawPath(note)
    # Dog-ear fold crease
    fold = QPainterPath()
    fold.moveTo(9.75, 13.75)
    fold.lineTo(9.75, 9.75)
    fold.lineTo(13.75, 9.75)
    p.drawPath(fold)
    # Two clean interior text lines
    p.drawLine(QPointF(4.75, 5.75), QPointF(11.25, 5.75))
    p.drawLine(QPointF(4.75, 8.5), QPointF(8.0, 8.5))
    p.end()
    return pm


def icon(mode=None, colour=None):
    """QIcon with unified monochrome tray pixmaps for every tray size."""
    ic = QIcon()
    for s in SIZES:
        ic.addPixmap(tray_pixmap(s, colour=colour, mode=mode))
    return ic
