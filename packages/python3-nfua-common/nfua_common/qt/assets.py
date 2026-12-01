"""Qt face of nfua_common.assets (0.2.0): a slot as a QPixmap / QIcon.

    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(m.resolve("taskbar.start", 32), 32, ratio=2)          # device pixels 64
    pm = qassets.pixmap(assets.resolve("symbol.back", 16), 16, colour="#ffffff")
    ic = qassets.icon(m, "taskbar.start")                                     # every listed size
    qassets.draw_slot(p, "symbol.chevron-down", cx, cy, 8, "#ffffff")         # 0.2.13: in place of a
    ic = qassets.slot_icon("symbol.refresh", 16, "text", "disabled")          # symbol-font glyph

Kinds: "file" (PNG / SVG; a tinted one-colour picture is recoloured), "glyph" (drawn with the
symbol font in COLOUR, the font file loaded once when the slot names one), "theme"
(QIcon.fromTheme), "none" (a null pixmap: the caller keeps its own drawing).
"""
import os
import re

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImageReader, QPainter, QPixmap

_loaded = {}


def _font_family(r):
    if r.font_file:
        if r.font_file not in _loaded:
            fid = QFontDatabase.addApplicationFont(r.font_file)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            _loaded[r.font_file] = fams[0] if fams else r.family
        return _loaded[r.font_file]
    return r.family


def _tinted(pm, colour):
    out = QPixmap(pm.size())
    out.setDevicePixelRatio(pm.devicePixelRatio())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pm)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(colour))
    p.end()
    return out


def _svg_bytes(data, dev):
    """A DEV x DEV pixmap of SVG bytes: painted by nfua_common.qt.svgpaint (0.2.18: no image-plugin
    loader, so no lock shared with decode threads; see svgpaint), Qt's svg reader only for a
    picture that painter does not understand."""
    from nfua_common.qt import svgpaint
    img = svgpaint.render(data, dev)
    if img is not None:
        return QPixmap.fromImage(img)
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf, b"svg")
    reader.setScaledSize(QSize(dev, dev))
    img = reader.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


_file_cache = {}
_FILE_CACHE_MAX = 512


def pixmap(r, size, colour=None, ratio=1.0, which="apps"):
    """QPixmap of SIZE logical pixels at device pixel RATIO for a Resolved slot (null for "none").
    COLOUR (tinted slots and glyphs): a look colour of nfua_common.assets.look_colour: a theme
    role name ("text", "accent" ...; None = text) or "#rrggbb". Pictures from files are cached
    per (file, its change time, device size, ratio, colour, tint) (0.2.18: the GUI thread renders
    each one once)."""
    from nfua_common import assets as _a
    dev = max(1, int(round(size * ratio)))
    if r.tint or r.kind == "glyph":
        colour = _a.look_colour(colour, which)
    if r.kind == "file":
        try:
            st = os.stat(r.path)
            key = (r.path, st.st_mtime_ns, st.st_size, dev, round(float(ratio), 3), colour if r.tint else None, bool(r.tint))
        except OSError:
            key = None
        hit = _file_cache.get(key) if key else None
        if hit is not None:
            return QPixmap(hit)                           # a copy (implicitly shared): callers may change it
        pm = _file_pixmap(r, size, colour, ratio, dev)
        if key:
            if len(_file_cache) >= _FILE_CACHE_MAX:
                _file_cache.clear()
            _file_cache[key] = QPixmap(pm)
        return pm
    return _other_pixmap(r, size, colour, ratio, dev)


def _file_pixmap(r, size, colour, ratio, dev):
    from nfua_common import assets as _a
    if r.path.endswith(".svg") and r.tint:
        pm = _svg_bytes(_a.tinted_svg(r.path, colour), dev)
        if pm.isNull():
            return QPixmap()
        pm.setDevicePixelRatio(ratio)
        return pm
    if r.path.endswith(".svg"):
        with open(r.path, "rb") as f:                 # 0.2.18: svgpaint first (see _svg_bytes)
            pm = _svg_bytes(f.read(), dev)
        if pm.isNull():
            pm = QIcon(r.path).pixmap(QSize(size, size), float(ratio))
        else:
            pm.setDevicePixelRatio(ratio)
    else:
        pm = QPixmap(r.path)
        if not pm.isNull() and (pm.width() != dev or pm.height() != dev):
            pm = pm.scaled(dev, dev, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    if pm.isNull():
        return QPixmap()
    if not r.path.endswith(".svg"):
        pm.setDevicePixelRatio(ratio)
    return _tinted(pm, colour) if (r.tint and colour) else pm


def _other_pixmap(r, size, colour, ratio, dev):
    if r.kind == "glyph":
        pm = QPixmap(dev, dev)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        f = QFont(_font_family(r))
        f.setPixelSize(dev)
        p.setFont(f)
        p.setPen(QColor(colour or "#000000"))
        p.drawText(QRectF(0, 0, dev, dev), int(Qt.AlignmentFlag.AlignCenter), r.glyph)
        p.end()
        pm.setDevicePixelRatio(ratio)
        return pm
    if r.kind == "theme":
        return QIcon.fromTheme(r.name).pixmap(QSize(size, size), float(ratio))
    return QPixmap()


def icon(manifest, slot, colour=None, ratio=1.0):
    """QIcon with a pixmap for every size the slot lists (empty QIcon when nothing resolves)."""
    ic = QIcon()
    for z in manifest.slot(slot)["sizes"]:
        pm = pixmap(manifest.resolve(slot, z), z, colour, ratio)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


def admin_shield_icon(sizes=None):
    """QIcon of the "needs admin rights" marker (shared slot symbol.admin-shield, 0.2.11): the
    exact hand-snapped PNG of every listed size added as its own pixmap (Qt picks the one that
    matches the device size, never a rescaled one; the SVG is not added: its own 32 x 32 size
    would compete with the hand-made 32 px file; above 256, `assets.resolve()` gives the SVG). For
    buttons such as "Change settings": `button.setIcon(admin_shield_icon())`."""
    from nfua_common import assets as _a
    m = _a.shared()
    slot = m.slot("symbol.admin-shield")
    ic = QIcon()
    seen = set()
    for z in sizes or slot["sizes"]:
        r = m.resolve("symbol.admin-shield", z)
        if r.kind == "file" and r.path.endswith(".png") and r.path not in seen:
            ic.addFile(r.path, QSize(z, z))
            seen.add(r.path)
    return ic


# ----------------------------------------------------------------------------- drop-in for glyphs (0.2.13)
_slot_cache = {}
_SLOT_CACHE_MAX = 512
RATIOS = (1.0, 1.25, 1.5, 1.75, 2.0)


def _colour(colour):
    """(look colour text, opacity) of COLOUR: a QColor, "#rrggbb", a role name or None (= text)."""
    if isinstance(colour, QColor):
        return colour.name(QColor.NameFormat.HexRgb), colour.alphaF()
    return colour, 1.0


_STROKE = re.compile(rb'stroke-width="([0-9.]+)"')
_VIEWBOX = re.compile(rb'viewBox="[-0-9.]+ [-0-9.]+ ([0-9.]+) [0-9.]+"')
SNAP = True              # 0.2.14: the user's "snap them crisp" (assets.snap_svg, below SNAP_BELOW)
MIN_STROKE_PX = 1.2      # measured 2026-11-20: 1.0 leaves a 7.5 px chevron at 200 % grey (alpha 135), 1.2 solid


def min_stroke(svg, dev, minimum=None):
    """SVG bytes whose strokes are widened (all in the same proportion) so the widest one covers
    at least MINIMUM device pixels at DEV pixels: a 1.85 / 32 line is 0.9 px at 16 device pixels
    and fades to grey (widened below about 21 device pixels). Larger sizes are left exactly as drawn."""
    minimum = MIN_STROKE_PX if minimum is None else minimum
    vb = _VIEWBOX.search(svg)
    widths = [float(w) for w in _STROKE.findall(svg)]
    if not vb or not widths:
        return svg
    unit = dev / float(vb.group(1))
    k = minimum / (max(widths) * unit)
    if k <= 1.0:
        return svg
    return _STROKE.sub(lambda m: b'stroke-width="%.3f"' % (float(m.group(1)) * k), svg)


def slot_pixmap(slot, size, colour=None, ratio=1.0, manifest=None):
    """The slot's picture as a QPixmap of SIZE logical pixels at RATIO, tinted with COLOUR,
    rendered straight at the device size (an SVG is never resampled from a PNG). Cached per
    slot / device size / colour / the user's icon choices; null when nothing resolves."""
    from nfua_common import assets as _a
    m = manifest or _a.shared()
    hexc = _a.look_colour(colour) if colour is None or not str(colour).startswith("#") else colour
    dev = max(1, int(round(size * ratio)))
    key = (m.path, slot, dev, round(float(ratio), 3), hexc, _a._user_state()[0])
    pm = _slot_cache.get(key)
    if pm is None:
        if len(_slot_cache) >= _SLOT_CACHE_MAX:
            _slot_cache.clear()
        r = m.resolve(slot, max(1, int(round(size))))
        if r.kind == "file" and r.tint and r.path.endswith(".svg"):
            svg = min_stroke(_a.tinted_svg(r.path, hexc), dev)
            if SNAP:
                svg = _a.snap_svg(svg, dev)               # 0.2.14: straight strokes on whole pixels below 24
            pm = _svg_bytes(svg, dev)
            if not pm.isNull():
                pm.setDevicePixelRatio(ratio)
        else:
            pm = pixmap(r, dev / ratio, hexc, ratio) if r.kind != "none" else QPixmap()
        _slot_cache[key] = pm
    return pm


def draw_slot(painter, slot, cx, cy, size, colour=None, ratio=None, manifest=None):
    """Draw SLOT centred on (CX, CY), SIZE logical pixels (7.5 ... 48), in COLOUR (QColor,
    "#rrggbb" or a look colour role), the 1:1 replacement of an app's own
    `draw_glyph(p, code, cx, cy, size, colour)` (`assets.slot_for_code(code)` gives the slot).
    RATIO: the painter's device ratio by default. Snapped to whole device pixels so thin
    strokes stay sharp. Returns False (nothing drawn) when the slot resolves to no picture."""
    if ratio is None:
        dev = painter.device()
        ratio = dev.devicePixelRatioF() if dev is not None else 1.0
    hexc, alpha = _colour(colour)
    pm = slot_pixmap(slot, size, hexc, ratio, manifest)
    if pm.isNull():
        return False
    w = pm.width() / pm.devicePixelRatio()
    h = pm.height() / pm.devicePixelRatio()
    x = round((cx - w / 2) * ratio) / ratio
    y = round((cy - h / 2) * ratio) / ratio
    if alpha < 1.0:
        painter.save()
        painter.setOpacity(painter.opacity() * alpha)
    painter.drawPixmap(QPointF(x, y), pm)
    if alpha < 1.0:
        painter.restore()
    return True


def slot_icon(slot, size, colour=None, disabled_colour=None, manifest=None, ratios=RATIOS):
    """QIcon of SLOT for buttons: Normal pixmaps in COLOUR and Disabled ones in DISABLED_COLOUR
    (default the look's "disabled" role) at every device ratio in RATIOS (Qt picks the one that
    matches the screen). Empty QIcon when nothing resolves."""
    ic = QIcon()
    for mode, c in ((QIcon.Mode.Normal, colour), (QIcon.Mode.Disabled, disabled_colour or "disabled")):
        hexc, _alpha = _colour(c)
        for r in ratios:
            pm = slot_pixmap(slot, size, hexc, r, manifest)
            if not pm.isNull():
                ic.addPixmap(pm, mode)
    return ic
