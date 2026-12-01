#!/usr/bin/env python3
"""Draws the Explorer's own icons in code (2026-11-20, the user: "isn't it ours? redraw the rest and
replace"): no proprietary picture is used anywhere.

    python3 draw_icons.py [OUT_DIR]       (offscreen; default: icons/ of this folder)

  file              the base card: top-right corner cut at 45 degrees, thin #8a94a6 outline,
                    near-white body with a faint vertical gradient, a 1 px light rim inside;
                    straight edges on whole pixels at every size
  file_<type>       core.TYPE_ICONS on the card: a coloured band with the label (a white line
                    below 24 px) or a square badge with one letter
  file_exe / msi / txt   a band with the label EXE / MSI / TXT; below 24 px the grid / pilcrow mark
  file_dll / bat / reg / app   the card with a band and a glyph: two linked squares, a ">_" prompt,
                    sliders, the NFUA 3 x 3 grid (app = AppImage / run / deb / rpm)
  error / warning / info / pin / recent   the user's System UI Line art (svg-tintable), coloured and
                    snapped onto whole pixels by nfua_common.assets.snap_svg
  saved_search      a magnifier (the same line style) over the card
  (network: the user's own picture since 2026-11-20, icons/SOURCE-network.txt; not drawn here)
  disc_image        a disc (ring) over the card
  start             Send to > Start menu (pin): the NFUA 3 x 3 grid on a dark tile
Every size of SIZES is drawn on its own (no picture is a rescale of another)."""
import os
import re
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "SESSION_MANAGER"):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from PyQt6.QtCore import QByteArray, QBuffer, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import (QColor, QFont, QGuiApplication, QImage, QImageReader, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPolygonF)

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
OUTLINE, BODY_TOP, BODY_BOTTOM, RIM = QColor("#8a94a6"), QColor("#ffffff"), QColor("#e9edf3"), QColor(255, 255, 255, 200)
ACCENT, CYAN = QColor("#0078d7"), QColor("#00b7c3")
UI_LINE = os.path.join(ROOT, "icons", "ui-line")      # the user's System UI Line svgs (SOURCE.txt there)
GLYPH_ICONS = {"dll": "#5f6b7a", "bat": "#2e3440", "reg": "#1f7a8c", "app": "#0078d7"}
# labelled like the other types, with a mark of their own where no label fits (below 24 px)
LABEL_MARK = {"exe": ("EXE", "#0078d7", "grid"), "msi": ("MSI", "#0063b1", "grid"), "txt": ("TXT", "#3d4852", "pilcrow")}


def card_geometry(s):
    """(left, top, right, bottom, cut) of the card on whole pixels for an s x s icon."""
    left = round(s * 0.16)
    top = 0 if s < 32 else round(s * 0.03)
    return left, top, s - left, s - top, max(3, round(s * 0.25))


def new_image(s):
    im = QImage(s, s, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(Qt.GlobalColor.transparent)
    return im


def card(s):
    """The base card at s x s device pixels."""
    im = new_image(s)
    l, t, r, b, c = card_geometry(s)
    w = max(1, round(s / 64))                     # outline width: 1 px up to 64, then more
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    h = w / 2.0                                    # strokes centred on whole pixels: crisp edges
    shape = QPolygonF([QPointF(l + h, t + h), QPointF(r - c, t + h), QPointF(r - h, t + c),
                       QPointF(r - h, b - h), QPointF(l + h, b - h)])
    g = QLinearGradient(0, t, 0, b)
    g.setColorAt(0.0, BODY_TOP)
    g.setColorAt(1.0, BODY_BOTTOM)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPolygon(shape)
    if s >= 32:                                    # the light rim, 1 px inside the outline
        k = w + 0.5
        rim = QPolygonF([QPointF(l + k, t + k), QPointF(r - c - 0.5, t + k), QPointF(r - k, t + c + 0.5),
                         QPointF(r - k, b - k), QPointF(l + k, b - k)])
        p.setPen(QPen(RIM, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(rim)
    p.setPen(QPen(OUTLINE, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, s >= 24)   # 16 / 20: a hard pixel stair on the cut
    p.drawPolygon(shape)
    p.end()
    return im


def band_rect(s):
    l, t, r, b, c = card_geometry(s)
    top = round(s * 0.50)
    height = max(4, round(s * 0.27))
    return QRectF(l + 1, top, (r - l) - 2, height)


def label_family():
    """The face of the labels on the drawn type icons: the "ui" font role's own free face
    (nfua_common.fonts.resolve("ui", chosen=""): the distribution's default, not this user's
    choice, so the committed pictures come out the same on every machine that has it; wave B2:
    no family named here).  "sans-serif" without the library."""
    try:
        from nfua_common import fonts
        return fonts.resolve("ui", chosen="")["family"] or "sans-serif"
    except Exception:
        return "sans-serif"


def text(p, s_, rect, col):
    """A label as a filled outline, scaled to fit `rect`."""
    f = QFont(label_family())
    f.setBold(True)
    f.setPixelSize(100)
    path = QPainterPath()
    path.addText(0, 0, f, s_)
    bb = path.boundingRect()
    k = min(rect.width() / bb.width(), rect.height() / bb.height())
    p.save()
    p.translate(rect.center().x() - k * bb.center().x(), rect.center().y() - k * bb.center().y())
    p.scale(k, k)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(col)
    p.drawPath(path)
    p.restore()


def band(s, colour, draw, small=None):
    """The card with a coloured band; `draw(p, rect)` puts the label / glyph in it (24 px and up;
    below, `small(p, rect)` when given (a mark that still reads there), else a white line)."""
    im = card(s)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, s >= 32)
    rc = band_rect(s)
    p.fillRect(rc, QColor(colour))
    if s >= 24:
        draw(p, rc.adjusted(rc.width() * .12, rc.height() * .18, -rc.width() * .12, -rc.height() * .18))
    elif small is not None:
        small(p, rc.adjusted(1, 1, -1, -1))
    else:
        p.fillRect(QRectF(rc.x() + 2, rc.y() + (2 if s <= 16 else rc.height() // 2), rc.width() - 4, 1), QColor("#ffffff"))
    p.end()
    return im


def badge(s, label, colour):
    """The card with a square badge carrying one letter, lines to its right."""
    im = card(s)
    l, t, r, b, c = card_geometry(s)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, s >= 32)
    col = QColor(colour)
    side = round((r - l) * 0.55)
    rc = QRectF(l + max(1, round(s * 0.03)), round(s * 0.42), side, side)
    for i in range(4):
        p.fillRect(QRectF(rc.right() + max(1, round(s * 0.04)), round(s * 0.45) + i * max(2, round(s * 0.11)),
                          r - rc.right() - max(2, round(s * 0.08)), max(1, round(s / 26))), col)
    p.fillRect(rc, col)
    if s >= 20:
        text(p, label, rc.adjusted(side * .16, side * .2, -side * .16, -side * .2), QColor("#ffffff"))
    p.end()
    return im


WHITE = QColor("#ffffff")


def glyph_txt(p, rc):
    text(p, "¶", rc, WHITE)


def glyph_exe(p, rc):                 # the NFUA mark: a 3 x 3 grid of squares
    side = min(rc.width(), rc.height())
    cell = side / 3.4
    gap = (side - 3 * cell) / 2.0
    x0 = rc.center().x() - side / 2.0
    y0 = rc.center().y() - side / 2.0
    for i in range(3):
        for j in range(3):
            p.fillRect(QRectF(round(x0 + i * (cell + gap)), round(y0 + j * (cell + gap)),
                              max(1, round(cell)), max(1, round(cell))), WHITE)


def glyph_dll(p, rc):                 # two linked squares
    side = min(rc.height(), rc.width() / 2.6)
    y = rc.center().y() - side / 2.0
    a = QRectF(rc.center().x() - side * 1.25, y, side, side)
    b = QRectF(rc.center().x() + side * 0.25, y, side, side)
    p.fillRect(QRectF(round(a.right()), round(rc.center().y() - side * 0.12), round(b.left() - a.right()),
                      max(1, round(side * 0.24))), WHITE)
    p.fillRect(QRectF(round(a.x()), round(a.y()), round(side), round(side)), WHITE)
    p.fillRect(QRectF(round(b.x()), round(b.y()), round(side), round(side)), WHITE)


def glyph_bat(p, rc):                 # a prompt: ">_"
    text(p, ">_", rc, WHITE)


def glyph_reg(p, rc):                 # sliders: three bars with knobs at different heights
    w = rc.width() / 7.0
    for i, k in enumerate((0.25, 0.7, 0.45)):
        x = rc.x() + (1.5 + i * 2) * w
        p.fillRect(QRectF(round(x + w * 0.35), round(rc.y()), max(1, round(w * 0.3)), round(rc.height())), WHITE)
        kh = max(2, round(rc.height() * 0.28))
        p.fillRect(QRectF(round(x), round(rc.y() + k * (rc.height() - kh)), max(2, round(w)), kh), WHITE)


GLYPHS = {"dll": glyph_dll, "bat": glyph_bat, "reg": glyph_reg, "app": glyph_exe}   # app: AppImage / run / deb / rpm
MARKS = {"grid": glyph_exe, "pilcrow": glyph_txt}


def ui_line(name, colour, s):
    """One of the user's System UI Line pictures, coloured, snapped, at s x s."""
    from nfua_common import assets
    data = open(os.path.join(UI_LINE, name + ".svg"), "rb").read().replace(b"currentColor", colour.encode())
    try:
        data = assets.snap_svg(data, s)
    except Exception:
        pass
    ba = QByteArray(data)                         # kept alive while the reader works
    buf = QBuffer(ba)
    buf.open(QBuffer.OpenModeFlag.ReadOnly)
    r = QImageReader(buf, b"svg")
    r.setScaledSize(QSize(s, s))
    img = r.read()
    if img.isNull():
        raise RuntimeError("could not draw " + name)
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def saved_search(s):
    im = card(s)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    l, t, r, b, c = card_geometry(s)
    w = max(1.0, s / 14.0)
    rad = (r - l) * 0.26
    cx, cy = l + (r - l) * 0.45, t + (b - t) * 0.55
    p.setPen(QPen(QColor("#3d4852"), w))
    p.setBrush(QColor(255, 255, 255, 0))
    p.drawEllipse(QPointF(cx, cy), rad, rad)
    p.setPen(QPen(QColor("#3d4852"), w * 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    d = rad * 0.72
    p.drawLine(QPointF(cx + d, cy + d), QPointF(cx + d * 1.9, cy + d * 1.9))
    p.end()
    return im


def start_pin(s):
    """Send to > Start menu (pin): the NFUA 3 x 3 grid in white on a dark rounded tile."""
    im = new_image(s)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    m = max(1, round(s * 0.06))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#2b2b2b"))
    p.drawRoundedRect(QRectF(m, m, s - 2 * m, s - 2 * m), s * 0.12, s * 0.12)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    inner = s - 2 * m
    cell = max(1, round(inner * 0.2))
    gap = max(1, round(inner * 0.07))
    total = 3 * cell + 2 * gap
    o = (s - total) // 2
    for i in range(3):
        for j in range(3):
            p.fillRect(o + i * (cell + gap), o + j * (cell + gap), cell, cell, QColor("#ffffff"))
    p.end()
    return im


def disc_image(s):
    im = card(s)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    l, t, r, b, c = card_geometry(s)
    rad = (r - l) * 0.36
    cx, cy = (l + r) / 2.0, t + (b - t) * 0.6
    g = QLinearGradient(cx - rad, cy - rad, cx + rad, cy + rad)
    g.setColorAt(0, QColor("#b8c4d6"))
    g.setColorAt(0.5, QColor("#e8eef7"))
    g.setColorAt(1, QColor("#8fa0b8"))
    p.setPen(QPen(QColor("#6b7a90"), max(1.0, s / 64.0)))
    p.setBrush(g)
    p.drawEllipse(QPointF(cx, cy), rad, rad)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QPointF(cx, cy), rad * 0.22, rad * 0.22)
    p.end()
    return im


def all_icons():
    """{name: function(size) -> QImage} of every icon this script draws."""
    import core
    out = {"file": card}
    for name, (label, colour, style, _exts) in core.TYPE_ICONS.items():
        if style == "band":
            out["file_" + name] = (lambda s, l=label, c=colour: band(s, c, lambda p, rc: text(p, l, rc, WHITE)))
        else:
            out["file_" + name] = (lambda s, l=label, c=colour: badge(s, l, c))
    for name, fn in GLYPHS.items():
        out["file_" + name] = (lambda s, c=GLYPH_ICONS[name], f=fn: band(s, c, f))
    for name, (label, colour, mark) in LABEL_MARK.items():
        out["file_" + name] = (lambda s, l=label, c=colour, m=MARKS[mark]:
                               band(s, c, lambda p, rc: text(p, l, rc, WHITE), small=m))
    out.update({
        "error": lambda s: ui_line("stat-error-disc", "#e81123", s),
        "warning": lambda s: ui_line("stat-warn", "#ffb900", s),
        "info": lambda s: ui_line("stat-info-disc", "#0078d7", s),
        "pin": lambda s: ui_line("act-pin", "#0078d7", s),
        "recent": lambda s: ui_line("act-history", "#0078d7", s),
        "saved_search": saved_search, "disc_image": disc_image, "start": start_pin,
    })
    return out


def main(out):
    app = QGuiApplication.instance() or QGuiApplication([])      # kept alive while drawing
    os.makedirs(out, exist_ok=True)
    icons = all_icons()
    for name, fn in icons.items():
        for f in os.listdir(out):                  # this name's old files go (sizes no longer made)
            if re.fullmatch(re.escape(name) + r"_\d+\.png", f):
                os.remove(os.path.join(out, f))
        for s in SIZES:
            fn(s).save(os.path.join(out, "%s_%d.png" % (name, s)))
    del app
    return sorted(icons)


if __name__ == "__main__":
    names = main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "icons"))
    print(len(names), "icons,", len(SIZES), "sizes each")
