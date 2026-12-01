"""The clipboard's tray icon: harmonized 16 px logical monochrome 1.0 px-stroke
line-icon language with integer-snapped H/V walls and ANTIALIAS_BEST on curved
corners (M-124), while preserving nfua_common.assets overrides when configured;
and the app icon.

    icon(color)          -> QIcon with a crisp pixmap for every tray size
    tray_pixmap(s, color) -> one of them
"""
import math
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wire  # noqa: E402,F401  (finds the library)

SIZES = (16, 22, 24, 32, 44, 48, 64, 128, 256)
SLOT = "symbol.clipboard"


def _r(v):
    return int(math.floor(v + 0.5))


def stroke_width(s):
    """Snapped device-pixel stroke width for a 1.0 px logical stroke on a 16 px box."""
    return max(1, _r(float(s) / 16.0))


def _has_asset_override(size):
    """True when nfua_common.assets has an explicit override (user / source / current) for SLOT."""
    try:
        from nfua_common import assets
        r = assets.resolve(SLOT, max(1, int(round(size))))
        return r.step in ("user", "source", "current") and r.kind != "none"
    except Exception:
        return False


def _builtin_tray_pixmap(s, color="#ffffff"):
    """Draw the unified 16 px logical monochrome 1.0 px-stroke clipboard line icon
    with integer-snapped H/V walls (ANTIALIAS_NONE) and ANTIALIAS_BEST on curved body corners."""
    import cairo
    qc = QColor(color)
    r, g, b, a = qc.redF(), qc.greenF(), qc.blueF(), qc.alphaF()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, s, s)
    cr = cairo.Context(surf)
    sc = s / 16.0
    t = stroke_width(s)

    # 14 px optical height centered in 16 px box; body and clip keep equal L/R margins
    h = _r(14.0 * sc)
    top = (s - h) // 2
    bot = top + h

    bw = _r(10.0 * sc)
    if (s - bw) % 2:
        bw += 1 if bw <= 10.0 * sc else -1
    bx = (s - bw) // 2

    cw = max(3 * t, _r(4.0 * sc))
    if (s - cw) % 2:
        cw += 1 if cw <= 4.0 * sc else -1
    cx = (s - cw) // 2
    ch = max(3 * t, _r(3.0 * sc))
    cy = top

    by = cy + t
    bh = bot - by
    gap = t
    gx0 = cx - gap
    gx1 = cx + cw + gap
    max_r = gx0 - bx
    R = min(max_r - max(1, t // 2), max(t, _r(1.2 * sc)))

    cr.set_source_rgba(r, g, b, a)

    # 1. Rectilinear H/V walls (clip tab, body sides/top/bottom, document lines): ANTIALIAS_NONE
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.rectangle(cx, cy, cw, ch)
    cr.rectangle(cx + t, cy + t, cw - 2 * t, ch - 2 * t)
    cr.fill()
    cr.set_fill_rule(cairo.FILL_RULE_WINDING)

    cr.rectangle(bx, by + R, t, bh - 2 * R)                  # left wall
    cr.rectangle(bx + bw - t, by + R, t, bh - 2 * R)         # right wall
    cr.rectangle(bx + R, by + bh - t, bw - 2 * R, t)         # bottom wall
    cr.rectangle(bx + R, by, gx0 - (bx + R), t)              # top-left wall
    cr.rectangle(gx1, by, (bx + bw - R) - gx1, t)            # top-right wall

    lx0 = bx + 2 * t
    lx1_full = bx + bw - 2 * t
    lx1_short = lx0 + max(2 * t, _r((lx1_full - lx0) * 0.67))
    ly1 = _r(7.0 * sc)
    ly2 = _r(10.0 * sc)
    cr.rectangle(lx0, ly1, lx1_full - lx0, t)
    cr.rectangle(lx0, ly2, lx1_short - lx0, t)
    cr.fill()

    # 2. Four curved outer body corners strictly inside R x R corner boxes: ANTIALIAS_BEST
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.set_line_width(t)
    cr.set_line_cap(cairo.LINE_CAP_BUTT)
    r_arc = R - t / 2.0
    for ax, ay, a0, a1 in (
        (bx + R, by + R, math.pi, 3 * math.pi / 2),
        (bx + bw - R, by + R, -math.pi / 2, 0),
        (bx + bw - R, by + bh - R, 0, math.pi / 2),
        (bx + R, by + bh - R, math.pi / 2, math.pi),
    ):
        cr.new_path()
        cr.arc(ax, ay, r_arc, a0, a1)
        cr.stroke()

    surf.flush()
    buf = bytes(surf.get_data())
    img = QImage(buf, s, s, surf.get_stride(), QImage.Format.Format_ARGB32_Premultiplied).copy()
    return QPixmap.fromImage(img)


def tray_pixmap(s, color="#ffffff"):
    if _has_asset_override(s):
        from nfua_common.qt import assets as qassets
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        qassets.draw_slot(p, SLOT, s / 2, s / 2, s, color, 1.0)
        p.end()
        return pm
    return _builtin_tray_pixmap(s, color)


def icon(color="#ffffff"):
    """Tray icon: the shared clipboard symbol in COLOR on transparent, like the other tray icons."""
    ic = QIcon()
    for s in SIZES:
        ic.addPixmap(tray_pixmap(s, color))
    return ic


def app_pixmap(s):
    """App icon (launcher, menus; slot clipboard.app): the user's set picture carried in icons/app."""
    import appicon
    pm = QPixmap(appicon.path(s))
    if pm.width() != s:
        pm = pm.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return pm


# hicolor folders of the app icon: hicolor only reads the folders listed in its index.theme; on
# this 200 % desktop the @2 folders (2x pixels) are the ones Qt actually picks (measured 2026-11-12)
APP_ICON_SPECS = [f"{s}{k}" for s in (16, 22, 24, 32, 48, 64, 128, 256) for k in ("", "@2")]


if __name__ == "__main__":
    # --install: the app icon into hicolor (nothing is written into this folder).
    # --write-tray [DIR]: re-render the tray PNGs into DIR (default icons/ here), only when asked: they
    # are tracked reference renders, and a render in a live session differs in edge pixels.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtGui import QGuiApplication
    from nfua_common.qt import crash
    app = QGuiApplication(sys.argv[:1])
    crash.install(app, "nfua-clipboard")
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
    did = []
    if "--write-tray" in sys.argv:
        rest = sys.argv[sys.argv.index("--write-tray") + 1:]
        out = rest[0] if rest and not rest[0].startswith("--") else here
        os.makedirs(out, exist_ok=True)
        for s in SIZES:
            tray_pixmap(s).save(os.path.join(out, f"tray-{s}.png"))
        did.append("tray icons written")
    if "--install" in sys.argv:          # the user's set picture (icons/app), byte for byte
        sys.path.insert(0, os.path.dirname(here))
        import appicon
        appicon.install_files("nfua-clipboard", APP_ICON_SPECS)
        theme = appicon._hicolor()
        stale = os.path.join(theme, "44x44", "apps", "nfua-clipboard.png")   # a folder hicolor doesn't list
        if os.path.exists(stale):
            os.remove(stale)
        did.append("installed")
    print(" and ".join(did) or "usage: trayicon.py [--install] [--write-tray [DIR]]")
