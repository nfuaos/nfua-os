"""Simple SVG pictures painted with QPainter (0.2.18), without Qt's image-plugin loader.

Why: QImageReader(svg) on the GUI thread takes Qt's image-plugin lock while holding Python's
GIL (PyQt keeps the GIL across read()). A decode thread that emits a Qt warning while holding
that lock (the TIFF handler does, on a damaged file) calls the app's Python message handler,
which needs the GIL: both wait forever (Photo Viewer's fuzz run froze this way, 2026-11-20).
QPainter drawing needs neither the plugin lock nor a message handler, and QtSvg is not
installed everywhere, so the shell's own glyph pictures (the System UI Line set, the admin
shield's SVG, slot pictures) are painted here.

    img = svgpaint.render(data, 32)          # QImage 32 x 32 (ARGB32 premultiplied) or None

Understood: <svg> (viewBox / width / height, aspect kept and centred), <g>, line, polyline,
polygon, rect (rx / ry), circle, ellipse, path (M L H V C S Q T A Z, both cases); fill, stroke,
stroke-width, stroke-linecap, stroke-linejoin, stroke-miterlimit, fill-rule, opacity,
fill-opacity, stroke-opacity, inherited from groups; colours #rgb / #rrggbb / names / none.
Anything else that draws (gradients, transforms, text, images, use, clip paths, a style
attribute) returns None: the caller falls back to its old way. <title>, <desc>, <metadata> and
an empty <defs> are ignored.
"""
import math
import re
import xml.etree.ElementTree as ET

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen

SHAPES = ("line", "polyline", "polygon", "rect", "circle", "ellipse", "path")
IGNORED = ("title", "desc", "metadata")
STYLE = ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
         "fill-rule", "opacity", "fill-opacity", "stroke-opacity")
GEOMETRY = {"line": ("x1", "y1", "x2", "y2"), "polyline": ("points",), "polygon": ("points",),
            "rect": ("x", "y", "width", "height", "rx", "ry"), "circle": ("cx", "cy", "r"),
            "ellipse": ("cx", "cy", "rx", "ry"), "path": ("d",), "svg": ("viewBox", "width", "height",
            "version", "preserveAspectRatio", "x", "y"), "g": ()}
HARMLESS = ("id", "class", "version", "fill-opacity", "shape-rendering", "vector-effect")
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_CAP = {"butt": Qt.PenCapStyle.FlatCap, "round": Qt.PenCapStyle.RoundCap, "square": Qt.PenCapStyle.SquareCap}
_JOIN = {"miter": Qt.PenJoinStyle.SvgMiterJoin, "round": Qt.PenJoinStyle.RoundJoin,
         "bevel": Qt.PenJoinStyle.BevelJoin}


class Unsupported(Exception):
    pass


def _tag(el):
    return el.tag.split("}")[-1]


def _colour(v):
    v = (v or "").strip()
    if v in ("", "none", "transparent"):
        return None
    c = QColor(v)
    if not c.isValid():
        raise Unsupported("colour %r" % v)
    return c


def _f(el, name, default=0.0):
    v = el.get(name)
    if v is None:
        return default
    m = _NUM.match(v.strip())
    if not m or v.strip()[m.end():].strip() not in ("", "px"):
        raise Unsupported("%s=%r" % (name, v))
    return float(m.group(0))


def _points(text):
    nums = [float(x) for x in _NUM.findall(text or "")]
    return [QPointF(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _arc(path, x0, y0, rx, ry, phi, large, sweep, x, y):
    """SVG elliptical arc from the current point (x0, y0) to (x, y), as cubic Beziers."""
    if (x0, y0) == (x, y):
        return
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        path.lineTo(x, y)
        return
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x0 - x) / 2.0, (y0 - y) / 2.0
    x1 = cp * dx + sp * dy
    y1 = -sp * dx + cp * dy
    lam = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cx1 - sp * cy1 + (x0 + x) / 2.0
    cy = sp * cx1 + cp * cy1 + (y0 + y) / 2.0

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    step = dt / n
    k = 4.0 / 3.0 * math.tan(step / 4)

    def pt(t):
        ct, st = math.cos(t), math.sin(t)
        return (cx + rx * ct * cp - ry * st * sp, cy + rx * ct * sp + ry * st * cp)

    def dpt(t):
        ct, st = math.cos(t), math.sin(t)
        return (-rx * st * cp - ry * ct * sp, -rx * st * sp + ry * ct * cp)

    t = t1
    for _ in range(n):
        p0, p3 = pt(t), pt(t + step)
        d0, d3 = dpt(t), dpt(t + step)
        path.cubicTo(p0[0] + k * d0[0], p0[1] + k * d0[1], p3[0] - k * d3[0], p3[1] - k * d3[1], p3[0], p3[1])
        t += step


def path_from_d(d):
    """A QPainterPath of an SVG path's `d` text."""
    toks = _TOK.findall(d or "")
    path = QPainterPath()
    i, cmd = 0, None
    cx = cy = sx = sy = 0.0
    last_c = last_q = None

    def num():
        nonlocal i
        if i >= len(toks) or toks[i].isalpha():
            raise Unsupported("path data")
        i += 1
        return float(toks[i - 1])

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
        elif cmd is None:
            raise Unsupported("path data")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = (cx, cy) if rel else (0.0, 0.0)
        if c == "Z":
            path.closeSubpath()
            cx, cy = sx, sy
            last_c = last_q = None
            continue
        if c == "M":
            cx, cy = ox + num(), oy + num()
            sx, sy = cx, cy
            path.moveTo(cx, cy)
            cmd = "l" if rel else "L"
            last_c = last_q = None
        elif c == "L":
            cx, cy = ox + num(), oy + num()
            path.lineTo(cx, cy)
            last_c = last_q = None
        elif c == "H":
            cx = ox + num()
            path.lineTo(cx, cy)
            last_c = last_q = None
        elif c == "V":
            cy = (cy if rel else 0.0) + num()
            path.lineTo(cx, cy)
            last_c = last_q = None
        elif c == "C":
            x1, y1, x2, y2 = ox + num(), oy + num(), ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.cubicTo(x1, y1, x2, y2, cx, cy)
            last_c, last_q = (x2, y2), None
        elif c == "S":
            x1, y1 = (2 * cx - last_c[0], 2 * cy - last_c[1]) if last_c else (cx, cy)
            x2, y2 = ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.cubicTo(x1, y1, x2, y2, cx, cy)
            last_c, last_q = (x2, y2), None
        elif c == "Q":
            x1, y1 = ox + num(), oy + num()
            cx, cy = ox + num(), oy + num()
            path.quadTo(x1, y1, cx, cy)
            last_q, last_c = (x1, y1), None
        elif c == "T":
            x1, y1 = (2 * cx - last_q[0], 2 * cy - last_q[1]) if last_q else (cx, cy)
            cx, cy = ox + num(), oy + num()
            path.quadTo(x1, y1, cx, cy)
            last_q, last_c = (x1, y1), None
        elif c == "A":
            rx, ry, phi, large, sweep = num(), num(), num(), num(), num()
            x, y = ox + num(), oy + num()
            _arc(path, cx, cy, rx, ry, phi, int(large) != 0, int(sweep) != 0, x, y)
            cx, cy = x, y
            last_c = last_q = None
        else:
            raise Unsupported("path command %r" % cmd)
    return path


def _shape(el, tag):
    p = QPainterPath()
    if tag == "line":
        p.moveTo(_f(el, "x1"), _f(el, "y1"))
        p.lineTo(_f(el, "x2"), _f(el, "y2"))
    elif tag in ("polyline", "polygon"):
        pts = _points(el.get("points"))
        if not pts:
            return p
        p.moveTo(pts[0])
        for q in pts[1:]:
            p.lineTo(q)
        if tag == "polygon":
            p.closeSubpath()
    elif tag == "rect":
        x, y, w, h = _f(el, "x"), _f(el, "y"), _f(el, "width"), _f(el, "height")
        rx = el.get("rx")
        ry = el.get("ry")
        rxv = _f(el, "rx") if rx is not None else (_f(el, "ry") if ry is not None else 0.0)
        ryv = _f(el, "ry") if ry is not None else rxv
        if rxv or ryv:
            p.addRoundedRect(QRectF(x, y, w, h), min(rxv, w / 2), min(ryv, h / 2))
        else:
            p.addRect(QRectF(x, y, w, h))
    elif tag == "circle":
        r = _f(el, "r")
        p.addEllipse(QPointF(_f(el, "cx"), _f(el, "cy")), r, r)
    elif tag == "ellipse":
        p.addEllipse(QPointF(_f(el, "cx"), _f(el, "cy")), _f(el, "rx"), _f(el, "ry"))
    elif tag == "path":
        p = path_from_d(el.get("d"))
    return p


def _check_attrs(el, tag):
    allowed = set(STYLE) | set(GEOMETRY.get(tag, ())) | set(HARMLESS)
    for a in el.attrib:
        name = a.split("}")[-1]
        if a.startswith("{") and not a.startswith("{http://www.w3.org/2000/svg}"):
            continue                                   # editor namespaces (inkscape:, sodipodi:)
        if name not in allowed:
            raise Unsupported("%s %s" % (tag, name))


def _draw(painter, el, style):
    tag = _tag(el)
    if tag in IGNORED:
        return
    if tag == "defs":
        if len(el):
            raise Unsupported("defs")
        return
    if tag not in ("svg", "g") + SHAPES:
        raise Unsupported(tag)
    _check_attrs(el, tag)
    st = dict(style)
    for k in STYLE:
        if el.get(k) is not None:
            st[k] = el.get(k)
    if tag in ("svg", "g"):
        op = float(st.pop("opacity", 1.0) or 1.0) if el.get("opacity") is not None else None
        if op is not None and op < 1.0:
            painter.save()
            painter.setOpacity(painter.opacity() * op)
        for child in el:
            _draw(painter, child, st)
        if op is not None and op < 1.0:
            painter.restore()
        return
    path = _shape(el, tag)
    op = float(st.get("opacity", 1.0)) if el.get("opacity") is not None else 1.0
    fill = _colour(st.get("fill", "black")) if tag != "line" else None
    if fill is not None:
        fill.setAlphaF(fill.alphaF() * float(st.get("fill-opacity", 1.0)) * op)
        path.setFillRule(Qt.FillRule.OddEvenFill if st.get("fill-rule") == "evenodd" else Qt.FillRule.WindingFill)
        painter.fillPath(path, QBrush(fill))
    stroke = _colour(st.get("stroke", "none"))
    if stroke is not None:
        stroke.setAlphaF(stroke.alphaF() * float(st.get("stroke-opacity", 1.0)) * op)
        pen = QPen(stroke)
        pen.setWidthF(float(st.get("stroke-width", 1.0)))
        pen.setCapStyle(_CAP.get(st.get("stroke-linecap", "butt"), Qt.PenCapStyle.FlatCap))
        pen.setJoinStyle(_JOIN.get(st.get("stroke-linejoin", "miter"), Qt.PenJoinStyle.SvgMiterJoin))
        pen.setMiterLimit(float(st.get("stroke-miterlimit", 4.0)))
        painter.strokePath(path, pen)


def render(data, width, height=None):
    """QImage WIDTH x HEIGHT (default square) of SVG bytes / text, or None when the picture uses
    something not understood here (see the module text)."""
    height = height or width
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    if _tag(root) != "svg":
        return None
    try:
        vb = [float(x) for x in _NUM.findall(root.get("viewBox") or "")]
        if len(vb) != 4:
            vb = [0.0, 0.0, _f(root, "width", 0.0), _f(root, "height", 0.0)]
        if vb[2] <= 0 or vb[3] <= 0:
            return None
        img = QImage(int(width), int(height), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            k = min(width / vb[2], height / vb[3])
            p.translate((width - vb[2] * k) / 2.0, (height - vb[3] * k) / 2.0)
            p.scale(k, k)
            p.translate(-vb[0], -vb[1])
            _draw(p, root, {})
        finally:
            p.end()
        return img
    except (Unsupported, ValueError, TypeError, ZeroDivisionError):
        return None
