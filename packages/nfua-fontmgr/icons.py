"""Pictures drawn by code: the font tile (a sheet with "Abg" in the face, stacked sheets for a
family) and the navigation glyphs; the app icon is the user's set picture carried in icons/app
(appicon.py). Colours come from look.C (dark / light)."""

import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QImage, QPainter, QPen,
                         QPixmap, QRawFont)

import look
import smooth

LATIN_SAMPLE = "Abg"
_samples = {}
_app_fonts = {}            # file -> [qt families] (fonts Qt's own list does not have)
_qt_families = None


def qt_families():
    global _qt_families
    if _qt_families is None:
        _qt_families = set(QFontDatabase.families())
    return _qt_families


def forget_families():
    """After an install: Qt's list was read at start; new families come in through files."""
    global _qt_families
    _qt_families = None


def qt_family_for(face):
    """The family name Qt can draw this face with: the installed family, else the face's file
    loaded as an application font (hidden fonts, fonts installed after the start)."""
    fam = face.family
    if fam in qt_families() and not face.hidden:
        return fam
    if face.file not in _app_fonts:
        fid = QFontDatabase.addApplicationFont(face.file)
        _app_fonts[face.file] = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    names = _app_fonts[face.file]
    if fam in names:
        return fam
    return names[0] if names else fam


def face_font(face, px):
    """A QFont for this exact face at a pixel size, rendered like text on this PC."""
    fam = qt_family_for(face)
    f = QFontDatabase.font(fam, face.style or "Regular", 12)
    if f.family() != fam:
        f = QFont(fam)
        f.setWeight(_qt_weight(face.weight))
        f.setItalic(bool(face.slant))
    f.setPixelSize(max(1, int(px)))
    f.setKerning(True)
    return smooth.qt_font(f)


def _qt_weight(fc_weight):
    w = fc_weight or 80
    table = ((0, 100), (40, 200), (50, 300), (55, 350), (75, 400), (80, 400), (100, 500),
             (180, 600), (200, 700), (205, 800), (210, 900), (215, 900))
    best = min(table, key=lambda x: abs(x[0] - w))[1]
    return QFont.Weight(best)


def sample_for(face, n=3):
    """"Abg" when the face has Latin letters; else the first letters of its own script (Qt's
    writing-system samples); for a symbol font its first n characters."""
    fam = qt_family_for(face)
    key = (fam, face.style, n)
    if key in _samples:
        return _samples[key]
    raw = QRawFont.fromFont(face_font(face, 32))
    text = None
    if raw.isValid() and all(raw.supportsCharacter(ch) for ch in LATIN_SAMPLE):
        text = LATIN_SAMPLE if n == 3 else None
    if text is None:
        for ws in QFontDatabase.writingSystems(fam):
            if ws in (QFontDatabase.WritingSystem.Any, QFontDatabase.WritingSystem.Latin,
                      QFontDatabase.WritingSystem.Symbol):
                continue
            s = "".join(ch for ch in QFontDatabase.writingSystemSample(ws)
                        if not ch.isspace() and (not raw.isValid() or raw.supportsCharacter(ch)))
            if s:
                text = s[:n]
                break
    if text is None and raw.isValid():
        found = []
        for rng in ((0x41, 0x7f), (0x21, 0x41), (0xf021, 0xf100), (0x2190, 0x2800), (0x1f300, 0x1f700),
                    (0xe000, 0xf900)):
            for cp in range(*rng):
                if raw.supportsCharacter(cp):
                    found.append(chr(cp))
                    if len(found) >= n:
                        break
            if len(found) >= n:
                break
        text = "".join(found) or LATIN_SAMPLE[:n]
    _samples[key] = text or LATIN_SAMPLE[:n]
    return _samples[key]


# ------------------------------------------------------------------------------ tiles
def draw_tile(p, rect, face, stacked=False, hidden=False, scale=1.0):
    """A font tile in `rect` (device pixels): one sheet, or three for a family."""
    C = look.C
    s = scale
    r = QRectF(rect)
    sheet_w = min(r.width(), r.height() * 0.80)
    sheet_h = sheet_w * 1.0
    off = round(4 * s) if stacked else 0
    x0 = r.center().x() - sheet_w / 2 - off
    y0 = r.top() + (r.height() - sheet_h) / 2 - off / 2
    p.save()
    if hidden:
        p.setOpacity(0.45)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    pen = QPen(QColor(C["page_edge"]))
    pen.setWidth(max(1, round(s)))
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    for k in ((2, 1, 0) if stacked else (0,)):
        sx, sy = x0 + k * off, y0 + k * off / 2
        sh = QRectF(round(sx), round(sy), round(sheet_w), round(sheet_h))
        p.fillRect(sh.translated(max(1, round(s)), max(1, round(s))), QColor(C["page_shadow"]))
        p.fillRect(sh, QColor(C["page"]))
        p.setPen(pen)
        w = pen.width()
        p.drawRect(sh.adjusted(w / 2, w / 2, -w / 2, -w / 2))
        if k == 0:
            front = sh
    text = sample_for(face)
    size = front.height() * 0.42
    f = face_font(face, size)
    fm = QFontMetricsF(f)
    tw = fm.horizontalAdvance(text)
    if tw > front.width() * 0.84:
        f = face_font(face, size * front.width() * 0.84 / tw)
        fm = QFontMetricsF(f)
    p.setFont(f)
    p.setPen(QColor(C["page_ink"]))
    p.drawText(front.adjusted(round(2 * s), round(2 * s), -round(2 * s), -round(2 * s)),
               int(Qt.AlignmentFlag.AlignCenter), text)
    p.restore()
    return front


def tile_pixmap(face, size, stacked=False, hidden=False, scale=1.0):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    draw_tile(p, QRectF(0, 0, size, size), face, stacked, hidden, scale)
    p.end()
    return QPixmap.fromImage(img)


# ------------------------------------------------------------------------------ glyphs
def glyph(name, size, colour):
    """Thin line glyphs of the navigation bar: back, forward, up, down, refresh, search,
    icons, details, chevron."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    w = max(1.0, size / 16.0)
    pen = QPen(QColor(colour), w)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    S = size
    c = S / 2.0
    if name in ("back", "forward"):
        d = -1 if name == "back" else 1
        p.drawLine(QPointF(c - d * S * 0.36, c), QPointF(c + d * S * 0.36, c))
        p.drawLine(QPointF(c + d * S * 0.36, c), QPointF(c + d * S * 0.05, c - S * 0.31))
        p.drawLine(QPointF(c + d * S * 0.36, c), QPointF(c + d * S * 0.05, c + S * 0.31))
    elif name == "up":
        p.drawLine(QPointF(c, c - S * 0.36), QPointF(c, c + S * 0.36))
        p.drawLine(QPointF(c, c - S * 0.36), QPointF(c - S * 0.31, c - S * 0.05))
        p.drawLine(QPointF(c, c - S * 0.36), QPointF(c + S * 0.31, c - S * 0.05))
    elif name == "down":
        p.drawLine(QPointF(c - S * 0.22, c - S * 0.1), QPointF(c, c + S * 0.12))
        p.drawLine(QPointF(c, c + S * 0.12), QPointF(c + S * 0.22, c - S * 0.1))
    elif name == "chevron":
        p.drawLine(QPointF(c - S * 0.1, c - S * 0.22), QPointF(c + S * 0.12, c))
        p.drawLine(QPointF(c + S * 0.12, c), QPointF(c - S * 0.1, c + S * 0.22))
    elif name == "refresh":
        r = QRectF(c - S * 0.3, c - S * 0.3, S * 0.6, S * 0.6)
        p.drawArc(r, 100 * 16, 300 * 16)
        p.drawLine(QPointF(c + S * 0.05, c - S * 0.3), QPointF(c - S * 0.12, c - S * 0.45))
        p.drawLine(QPointF(c + S * 0.05, c - S * 0.3), QPointF(c - S * 0.12, c - S * 0.15))
    elif name == "search":
        r = QRectF(c - S * 0.05, c - S * 0.38, S * 0.42, S * 0.42)
        p.drawEllipse(r)
        p.drawLine(QPointF(c + S * 0.0, c + S * 0.0), QPointF(c - S * 0.36, c + S * 0.36))
    elif name == "icons":
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for i in (0, 1):
            for j in (0, 1):
                p.drawRect(QRectF(S * 0.14 + i * S * 0.4, S * 0.14 + j * S * 0.4, S * 0.3, S * 0.3))
    elif name == "details":
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for j in range(4):
            y = S * 0.2 + j * S * 0.2
            p.drawLine(QPointF(S * 0.12, y), QPointF(S * 0.2, y))
            p.drawLine(QPointF(S * 0.3, y), QPointF(S * 0.88, y))
    p.end()
    return QPixmap.fromImage(img)


# ------------------------------------------------------------------------------ slots
MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "slots.json")
_manifest = []


def manifest():
    """The app's slot list (assets/slots.json; None when it cannot be read)."""
    if not _manifest:
        try:
            from nfua_common import assets
            _manifest.append(assets.load(MANIFEST))
        except Exception:
            _manifest.append(None)
    return _manifest[0]


def slot_pixmap(slot, size, colour=None):
    """The picture the user assigned to SLOT (nfua_common.assets), or None: then the app draws
    its own picture below (every slot's current picture is drawn by this file)."""
    m = manifest()
    if m is None or slot not in m:
        return None
    try:
        r = m.resolve(slot, size)
        if r.kind == "none":
            return None
        from nfua_common.qt import assets as qassets
        if isinstance(colour, QColor):
            colour = colour.name()
        pm = qassets.pixmap(r, size, colour)
        return None if pm.isNull() else pm
    except Exception:
        return None


def icon(name, size, colour, colour_off=None):
    ic = QIcon()
    pm = slot_pixmap("fontmgr." + name, size, colour)
    ic.addPixmap(pm if pm is not None else glyph(name, size, colour), QIcon.Mode.Normal)
    if colour_off:
        pm = slot_pixmap("fontmgr." + name, size, colour_off)
        ic.addPixmap(pm if pm is not None else glyph(name, size, colour_off), QIcon.Mode.Disabled)
    return ic


# ------------------------------------------------------------------------------ app icon
def app_icon():
    """Fonts and Font Viewer (slot fontmgr.app): the user's set picture carried in icons/app (appicon.py)."""
    import appicon
    return appicon.qicon()
