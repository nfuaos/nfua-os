"""The classic Control Panel > System window ("View basic information about your computer"),
in the dark house style. Read-only: every value comes from
sysinfo.collect(). Opened by `nfua-settings --system` (run.py), its own single instance.

A link is alive only when its target exists on this system; otherwise it is drawn disabled.
"""
import json
import math
import os
import re
import shlex
import subprocess
import sys

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QPolygonF, QRadialGradient)
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                             QSizePolicy, QToolTip, QVBoxLayout, QWidget)

import controls
import store
import sysinfo
import look
import wire
from nfua_common import cli, instance, scale, theme, winstate
from nfua_common import brand as _brand
from nfua_common.qt import leave, widgets
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

HERE = os.path.dirname(os.path.realpath(__file__))
C = look.K                          # the table in force (library table of the mode + look.PAIRS)
NOT_HERE = "Nothing on this system matches this tool"

STYLE = """
* { font-family:'%(font_ui)s'; font-size:12px; color:%(text)s; }
QWidget#sysroot, QWidget#syspage, QScrollArea { background:%(c_page)s; border:none; }
QWidget#sysbar { background:%(c_page)s; }
QFrame#address { background:%(pane)s; border:1px solid %(border)s; }
QLabel#ratingbadge { background:%(pane)s; border:1px solid %(border)s; padding:1px 6px; font-weight:600; }
QFrame#rule { background:%(line)s; border:none; }
QLabel { background:transparent; }
QLabel#systitle { font-size:16px; color:%(text)s; }
QLabel#dim { color:%(text_dim)s; }
QLabel#crumb { color:%(text)s; }
QLabel#sep { color:%(text_dim)s; }
QLineEdit#cpsearch { background:%(pane)s; border:1px solid %(border)s; padding:0 24px 0 6px;
    selection-background-color:%(accent)s; }
QLineEdit#cpsearch:hover { border-color:%(field_border_hover)s; }
QLineEdit#cpsearch:focus { border-color:%(accent)s; }
QToolTip { background:%(bar)s; color:%(text)s; border:1px solid %(tooltip_border)s; padding:2px 4px; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
"""                                 # a template over the table: look.styled(window, STYLE)


# ------------------------------------------------------------------ where the links go
def settings_cmd(page):
    return ["/usr/bin/python3", os.path.join(HERE, "run.py"), "--page", page]


def desktop_exec(name):
    """Command of an installed launcher (user or system applications/), or shutil.which()."""
    return store.desktop_exec(name)


def program(name):
    """[full path] of an installed program (PATH, then ~/.local/bin), or None."""
    exe = store.tool(name)
    return [exe] if exe else None


def targets():
    """key -> command to start, or None (the link is then drawn disabled). With System Properties
    (nfua-sysprop, sysdm.cpl) installed, its tabs; else the Settings pages that stand in for them."""
    sp = program("nfua-sysprop")
    return {
        "home": ["/usr/bin/python3", os.path.join(HERE, "run.py"), "--control", "home"],
        "device": program("nfua-devmgr"),            # the Device Manager clone, when installed
        "remote": sp + ["--tab", "remote"] if sp else None,
        "protection": sp + ["--tab", "protection"] if sp else settings_cmd("storage"),
        "advanced": sp + ["--tab", "advanced"] if sp else settings_cmd("about"),
        "change": sp + ["--tab", "name"] if sp else settings_cmd("about"),
        "security": desktop_exec("nfua-security"),
        "perfinfo": program("nfua-bench") or desktop_exec("nfua-bench"),
        "syscheck": program("nfua-syscheck") or desktop_exec("nfua-syscheck"),
    }


TIPS = {
    "device": "Open Device Manager",
    "home": "Open Control Panel",
    "protection": "Open Settings > Storage (drives and backups)",
    "advanced": "Open Settings > About",
    "change": "Open Settings > About",
    "security": "Open NFUA Security",
    "perfinfo": "Open NFUA Performance Index",
    "syscheck": "Open System Check",
}
TIPS_SYSPROP = {"remote": "Open System Properties (Remote)", "protection": "Open System Properties (System Protection)",
                "advanced": "Open System Properties (Advanced)", "change": "Open System Properties (Computer Name)"}


def tips():
    return dict(TIPS, **TIPS_SYSPROP) if program("nfua-sysprop") else TIPS


_BENCH_TIERS = ((35000, "Apex"), (26000, "Master"), (20000, "Diamond"), (14000, "Platinum"),
                (8500, "Gold"), (4500, "Silver"), (0, "Bronze"))

TIERS_DIR = os.path.join(HERE, "assets", "tiers")
_DEFAULT_TIERS = (
    {"tier": 1, "id": "potato-pc", "name": "Potato PC", "elo_min": 0, "color": "#8B8163", "highlight": "#B5AA88"},
    {"tier": 2, "id": "wooden-pc", "name": "Wooden PC", "elo_min": 1000, "color": "#A45A2A", "highlight": "#D98A4E"},
    {"tier": 3, "id": "toaster", "name": "Toaster", "elo_min": 1500, "color": "#F97316", "highlight": "#FDBA74"},
    {"tier": 4, "id": "office-pc", "name": "Office PC", "elo_min": 1900, "color": "#38BDF8", "highlight": "#BAE6FD"},
    {"tier": 5, "id": "gaming-pc", "name": "Gaming PC", "elo_min": 2300, "color": "#E879F9", "highlight": "#F5D0FE"},
    {"tier": 6, "id": "esports-pc", "name": "Esports PC", "elo_min": 2650, "color": "#FF4D6D", "highlight": "#FF94A8"},
    {"tier": 7, "id": "supercomputer", "name": "Supercomputer", "elo_min": 3000, "color": "#F5B700", "highlight": "#FFE066"},
)
_tiers_cache = None
_tier_pm_cache = {}


def _load_tiers():
    """Return (asc, desc, by_id, by_name) tier dicts from assets/tiers/tiers.json with safe fallback."""
    global _tiers_cache
    if _tiers_cache is not None:
        return _tiers_cache
    rows = None
    try:
        with open(os.path.join(TIERS_DIR, "tiers.json"), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("tiers"), list) and data["tiers"]:
            rows = [t for t in data["tiers"] if isinstance(t, dict) and t.get("id") and t.get("name")]
    except (OSError, ValueError):
        rows = None
    if not rows:
        rows = [dict(t) for t in _DEFAULT_TIERS]
    asc = sorted(rows, key=lambda t: int(t.get("elo_min", 0)))
    desc = list(reversed(asc))
    by_id = {str(t["id"]).lower(): t for t in asc}
    by_name = {str(t["name"]).lower(): t for t in asc}
    _tiers_cache = (asc, desc, by_id, by_name)
    return _tiers_cache


def _tier_for_elo(elo):
    asc, desc, _by_id, _by_name = _load_tiers()
    for t in desc:
        if elo >= int(t.get("elo_min", 0)):
            return t
    return asc[0]


def tier_pixmap(tier_id, px=104, dpr=1.0):
    """Load and smoothly scale assets/tiers/png256/<tier_id>.png for PX logical pixels at DPR."""
    dev = max(1, int(round(px * dpr)))
    key = (str(tier_id or ""), dev)
    if key not in _tier_pm_cache:
        _asc, _desc, by_id, _by_name = _load_tiers()
        meta = by_id.get(str(tier_id or "").lower())
        rel = (meta.get("icons") or {}).get("png256") if meta else None
        path = os.path.join(TIERS_DIR, rel) if rel else os.path.join(TIERS_DIR, "png256", "%s.png" % tier_id)
        if not os.path.isfile(path):
            path = os.path.join(TIERS_DIR, "png256", "%s.png" % tier_id)
        if os.path.isfile(path):
            img = QImage(path)
            if not img.isNull():
                if img.width() != dev or img.height() != dev:
                    img = img.scaled(dev, dev, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                _tier_pm_cache[key] = QPixmap.fromImage(img)
            else:
                _tier_pm_cache[key] = None
        else:
            _tier_pm_cache[key] = None
    cached = _tier_pm_cache[key]
    if cached is None:
        return None
    pm = QPixmap(cached)
    pm.setDevicePixelRatio(dpr)
    return pm


def _estimate_percentile(elo):
    """Estimate top X% world standing from Elo when history.json omits world_percentile."""
    pct = 100.0 / (1.0 + 10.0 ** ((float(elo) - 2320.0) / 400.0))
    return round(max(0.1, min(99.0, pct)), 1)


def _format_top_pct(world_percentile):
    wp = max(0.0, min(100.0, float(world_percentile)))
    if wp <= 0.0:
        return "Top 0.1% in the world"
    if wp < 1.0:
        return "Top %.1f%% in the world" % wp
    if abs(wp - round(wp)) < 1e-6 or wp >= 10.0:
        return "Top %d%% in the world" % max(1, min(100, int(round(wp))))
    return "Top %.1f%% in the world" % wp


def read_bench_summary():
    """Latest run summary dict from ~/.local/share/nfua/bench/history.json, or None.

    Supports both NFUA-IDX v3.0 (`total_elo`) and legacy v2.0 (`total_points`) history entries.
    """
    path = store.data_home("nfua", "bench", "history.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    runs = raw.get("runs") if isinstance(raw, dict) else raw
    if not isinstance(runs, list):
        return None
    _asc, _desc, by_id, by_name = _load_tiers()
    for last in reversed(runs):
        if not isinstance(last, dict):
            continue
        has_elo = last.get("total_elo") is not None
        has_pts = last.get("total_points") is not None
        if not (has_elo or has_pts):
            continue
        try:
            if has_elo:
                elo_f = float(last["total_elo"])
                if not math.isfinite(elo_f):
                    continue
                elo = max(0, int(round(elo_f)))
                if has_pts:
                    pts_f = float(last["total_points"])
                    if not math.isfinite(pts_f):
                        continue
                    points = max(0, int(round(pts_f)))
                else:
                    points = elo
                is_v3 = True
            else:
                pts_f = float(last["total_points"])
                if not math.isfinite(pts_f):
                    continue
                points = max(0, int(round(pts_f)))
                elo = max(0, round(3000.0 + 400.0 * math.log2(points / 60000.0))) if points > 0 else 0
                is_v3 = False
        except (TypeError, ValueError):
            continue
        tier_raw = str(last.get("tier") or "").strip()
        tid_raw = str(last.get("tier_id") or "").strip()
        tier_obj = (by_id.get(tid_raw.lower()) or by_name.get(tier_raw.lower()) or _tier_for_elo(elo))
        if is_v3:
            tier_name = tier_raw or tier_obj["name"]
        else:
            tier_name = tier_raw or next((name for threshold, name in _BENCH_TIERS if points >= threshold), "Bronze")
        tier_id = tid_raw or tier_obj["id"]
        color = str(last.get("color") or last.get("tier_color") or "").strip() or tier_obj["color"]
        highlight = str(last.get("highlight") or last.get("tier_highlight") or "").strip() or tier_obj["highlight"]
        wp_raw = last.get("world_percentile")
        try:
            if wp_raw is not None:
                wp_f = float(wp_raw)
                if not math.isfinite(wp_f):
                    raise ValueError("non-finite percentile")
                world_percentile = max(0.0, min(100.0, wp_f))
            else:
                world_percentile = _estimate_percentile(elo)
        except (TypeError, ValueError):
            world_percentile = _estimate_percentile(elo)
        top_pct_label = (str(last.get("top_pct_label") or last.get("world_label") or "").strip()
                         or _format_top_pct(world_percentile))
        return {
            "elo": elo,
            "points": points,
            "tier": tier_name,
            "tier_id": tier_id,
            "color": color,
            "highlight": highlight,
            "world_percentile": world_percentile,
            "top_pct_label": top_pct_label,
            "is_v3": is_v3,
        }
    return None


def read_bench_rating():
    """Latest (elo_or_points, tier) from ~/.local/share/nfua/bench/history.json, or None."""
    summary = read_bench_summary()
    if summary is None:
        return None
    return (summary["elo"] if summary["is_v3"] else summary["points"]), summary["tier"]


def _blend_hex(fg_hex, bg_hex, alpha):
    fg, bg = QColor(fg_hex), QColor(bg_hex)
    if not fg.isValid() or not bg.isValid():
        return bg_hex
    r = round(bg.red() + alpha * (fg.red() - bg.red()))
    g = round(bg.green() + alpha * (fg.green() - bg.green()))
    b = round(bg.blue() + alpha * (fg.blue() - bg.blue()))
    return "#%02x%02x%02x" % (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def _darken_hex(hex_col, factor):
    c = QColor(hex_col)
    if not c.isValid():
        return "#111827"
    r = max(0, min(255, round(c.red() * factor)))
    g = max(0, min(255, round(c.green() * factor)))
    b = max(0, min(255, round(c.blue() * factor)))
    return "#%02x%02x%02x" % (r, g, b)


def _contrast_ink(bg_hex, preferred_hex, fallback_hex, min_ratio=4.5):
    if QColor(preferred_hex).isValid() and theme.contrast(preferred_hex, bg_hex) >= min_ratio:
        return preferred_hex
    return fallback_hex


def _tier_border_color(tier_hex, light):
    c = QColor(tier_hex)
    if not c.isValid():
        return "#6b7280"
    if light and theme.contrast(tier_hex, "#ffffff") < 2.5:
        return _darken_hex(tier_hex, 0.72)
    return tier_hex


def _rating_badge_sheet(summary):
    light = look.MODE[0] == "light"
    page_bg = look.K.get("c_page", "#ffffff" if light else "#202020")
    tier_col = summary["color"]
    fill = _blend_hex(tier_col, page_bg, 0.13 if light else 0.18)
    border = _tier_border_color(tier_col, light)
    if light:
        ink = _contrast_ink(fill, _darken_hex(tier_col, 0.45), "#111827", min_ratio=7.0)
    else:
        ink = _contrast_ink(fill, summary["highlight"], "#f8fafc", min_ratio=7.0)
    return ("QLabel#ratingbadge { background:%s; border:1px solid %s; color:%s; "
            "border-radius:4px; padding:1px 8px; font-weight:600; }" % (fill, border, ink))


def start(cmd):
    """Start a program with the session's environment (not this window's). True when started."""
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=scale.child_env())
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ drawing
def draw_monitor(p, s):
    """The classic System icon (a monitor with a tick) in an s x s box."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    line = max(1.0, s / 24.0)
    body = QRectF(s * 0.06, s * 0.13, s * 0.88, s * 0.58)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#d9d9d9"))
    p.drawRect(QRectF(s * 0.43, s * 0.71, s * 0.14, s * 0.10))
    p.drawRect(QRectF(s * 0.26, s * 0.81, s * 0.48, max(1.0, s * 0.06)))
    p.setBrush(QColor("#e6e6e6"))
    p.drawRect(body)
    g = QLinearGradient(body.topLeft(), body.bottomRight())
    g.setColorAt(0, QColor("#3aa0f0"))
    g.setColorAt(1, QColor("#0a5cb8"))
    p.setBrush(QBrush(g))
    p.drawRect(body.adjusted(line, line, -line, -line))
    if s >= 24:
        pen = QPen(QColor("#ffffff"), max(1.5, s / 14.0))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        c = body.center()
        p.drawPolyline(QPolygonF([QPointF(c.x() - s * 0.13, c.y()), QPointF(c.x() - s * 0.03, c.y() + s * 0.10),
                                  QPointF(c.x() + s * 0.15, c.y() - s * 0.11)]))


def system_icon():
    """The user's cp-system picture, every carried size (appicon.py, icons/app)."""
    import appicon
    return appicon.qicon(appicon.SYSTEM)


class Shield(QWidget):
    """The administrator shield (16 px): the user's shield p0, drawn from its carried file for the device size."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        import brandart
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(0.35)
        dpr = self.devicePixelRatioF()
        pm = QPixmap(brandart.shield_pixmap(16, dpr))
        pm.setDevicePixelRatio(1.0)
        p.scale(1 / dpr, 1 / dpr)
        p.drawPixmap(0, 0, pm)


class Glyph(controls.Glyph):
    """One symbol (controls.Glyph: the shared slot for an old icon-font code point, drawn whole in the middle
    of its box)."""

    def __init__(self, code, px, colour, box=None):
        super().__init__(code, px, colour, box)


class Link(QWidget):
    """A Control Panel link: underlined under the pointer; without a target it is drawn disabled."""
    clicked = pyqtSignal()

    def __init__(self, key, text, cmd, shield=False, tip=""):
        super().__init__()
        self.key, self.cmd = key, cmd
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(5)
        self.shield = Shield() if shield else None
        if self.shield:
            lay.addWidget(self.shield)
        self.label = QLabel(text)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.label)
        lay.addStretch(1)
        self.setEnabled(bool(cmd))
        if self.shield:
            self.shield.setEnabled(bool(cmd))
        if cmd:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(tip if cmd else NOT_HERE)
        self._hover = False
        look.styled(self.label, self._sheet)

    def alive(self):
        return bool(self.cmd)

    def _sheet(self):
        return "color:%s; text-decoration:%s;" % (
            C["link"] if self.cmd else C["text_disabled"], "underline" if (self._hover and self.cmd) else "none")

    def _paint(self, hover):
        self._hover = hover
        self.label.setStyleSheet(self._sheet())

    def enterEvent(self, e):
        self._paint(True)

    def leaveEvent(self, e):
        self._paint(False)

    def focusInEvent(self, e):
        self._paint(True)

    def focusOutEvent(self, e):
        self._paint(False)

    def mouseReleaseEvent(self, e):
        if self.cmd and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e):
        if self.cmd and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)


class Section(QWidget):
    """Section name with the thin rule running to the right edge."""

    def __init__(self, text):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 6)
        lay.setSpacing(8)
        self.label = QLabel(text)
        lay.addWidget(self.label)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        lay.addWidget(rule, 1, Qt.AlignmentFlag.AlignVCenter)


class NfuaLogo(QWidget):
    """The edition block's logo: the user's NFUA logo (54 px box, the old flag's size) and the system's name after it
    in the logo's own colour, vertically centred on it (brandart.py: exact file per device size)."""
    BOX = 54

    def __init__(self):
        super().__init__()
        self.setFixedSize(262, 58)

    def paintEvent(self, _):
        import brandart
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        pm = QPixmap(brandart.logo_pixmap(self.BOX, dpr))
        pm.setDevicePixelRatio(1.0)
        top = (self.height() - self.BOX) // 2
        p.save()
        p.scale(1 / dpr, 1 / dpr)
        p.drawPixmap(int(round(2 * dpr)), int(round(top * dpr)), pm)
        p.restore()
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        f = QFont(self.font())
        f.setPixelSize(38)
        f.setWeight(QFont.Weight.Light)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        p.setFont(f)
        p.setPen(QColor(brandart.LOGO_INK[brandart.LOGO]))
        p.drawText(QRectF(self.BOX + 16, 0, self.width() - self.BOX - 16, self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), _brand.OS_NAME)


class RatingRow(QWidget):
    """Places the NFUA Performance Index link before the rating pill, wrapping cleanly when narrow."""
    GAP = 8
    VGAP = 4

    def __init__(self, link, badge):
        super().__init__()
        self.link = link
        self.badge = badge
        link.setParent(self)
        badge.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def _sizes(self):
        return self.link.sizeHint(), self.badge.sizeHint()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        ls, bs = self._sizes()
        if width >= ls.width() + self.GAP + bs.width():
            return max(ls.height(), bs.height())
        return ls.height() + self.VGAP + bs.height()

    def sizeHint(self):
        ls, bs = self._sizes()
        return QSize(ls.width() + self.GAP + bs.width(), max(ls.height(), bs.height()))

    def minimumSizeHint(self):
        ls, bs = self._sizes()
        return QSize(max(ls.width(), bs.width()), max(ls.height(), bs.height()))

    def _arrange(self):
        ls, bs = self._sizes()
        w = self.width()
        if w >= ls.width() + self.GAP + bs.width():
            h = max(ls.height(), bs.height(), self.height())
            self.link.setGeometry(0, (h - ls.height()) // 2, ls.width(), ls.height())
            self.badge.setGeometry(ls.width() + self.GAP, (h - bs.height()) // 2, bs.width(), bs.height())
        else:
            self.link.setGeometry(0, 0, min(w, ls.width()) if w > 0 else ls.width(), ls.height())
            self.badge.setGeometry(0, ls.height() + self.VGAP,
                                   min(w, bs.width()) if w > 0 else bs.width(), bs.height())

    def showEvent(self, e):
        super().showEvent(e)
        self._arrange()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange()


class PerfIndexCard(QWidget):
    """Minimal right-hand NFUA Performance Index summary card (pre-run CTA or tier badge)."""
    clicked = pyqtSignal()
    MIN_W = 264
    MAX_W = 316
    MIN_H = 152
    EMBLEM_PX = 104
    HALO_D = 112

    def __init__(self, summary=None, alive=True):
        super().__init__()
        self.summary = summary
        self._alive = bool(alive)
        self._hover = False
        self.setObjectName("perfcard")
        self.setMinimumWidth(self.MIN_W)
        self.setMaximumWidth(self.MAX_W)
        self.setMinimumHeight(self.MIN_H)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        if self._alive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.setToolTip(tips().get("perfinfo", ""))
        else:
            self.setToolTip(NOT_HERE)

    def sizeHint(self):
        return QSize(self.MAX_W, self.MIN_H)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def focusInEvent(self, e):
        self._hover = True
        self.update()

    def focusOutEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self._alive and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e):
        if self._alive and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)

    def _draw_gauge(self, p, cx, cy, col):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(col, 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        arc_r = QRectF(cx - 26, cy - 24, 52, 52)
        p.drawArc(arc_r, -35 * 16, 250 * 16)
        p.drawLine(QPointF(cx, cy + 4), QPointF(cx + 15, cy - 11))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy + 4), 4.0, 4.0)
        p.restore()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        light = look.MODE[0] == "light"
        w, h = float(self.width()), float(self.height())
        s = self.summary
        compact = w < 298.0
        halo_x = 10.0 if compact else 14.0
        halo_d = 98.0 if compact else float(self.HALO_D)
        emblem_px = 90 if compact else self.EMBLEM_PX
        gap = 10.0 if compact else 14.0
        rmargin = 10.0 if compact else 14.0

        card_bg_hex = "#f4f5f9" if light else "#141720"
        card_bg = QColor(card_bg_hex)
        halo_bg = QColor("#e5e8f2") if light else QColor("#1f2332")

        if s is not None:
            tier_col = QColor(s["color"])
            hi_col = QColor(s["highlight"])
            base_border = _tier_border_color(s["color"], light)
            border_col = QColor(hi_col if (self._hover and self._alive and not light) else base_border)
            if self._hover and self._alive and light:
                border_col = border_col.darker(120)
        else:
            tier_col = QColor(C["accent"])
            hi_col = QColor(C["link"])
            border_col = QColor(C["link"] if (self._hover and self._alive) else ("#c5cbd8" if light else "#353b4d"))

        # Card body + border
        card_rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 10.0, 10.0)
        p.fillPath(card_path, card_bg)
        p.strokePath(card_path, QPen(border_col, 1.5 if s is not None else 1.2))

        # Top accent stripe centered along top edge
        stripe_w = w * 0.80
        stripe_rect = QRectF((w - stripe_w) / 2.0, 0.0, stripe_w, 4.0)
        stripe_grad = QLinearGradient(stripe_rect.topLeft(), stripe_rect.topRight())
        stripe_grad.setColorAt(0.0, tier_col if not light else border_col)
        stripe_grad.setColorAt(1.0, hi_col if not light else tier_col)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(stripe_grad))
        p.drawRoundedRect(stripe_rect, 2.0, 2.0)

        # Left circular halo + transparent PNG emblem
        cx = halo_x + halo_d / 2.0
        cy = h / 2.0
        p.setBrush(halo_bg)
        p.drawEllipse(QPointF(cx, cy), halo_d / 2.0, halo_d / 2.0)
        if s is not None:
            glow = QRadialGradient(QPointF(cx, cy), halo_d / 2.0)
            g_in = QColor(tier_col)
            g_in.setAlpha(42 if not light else 26)
            g_out = QColor(tier_col)
            g_out.setAlpha(0)
            glow.setColorAt(0.0, g_in)
            glow.setColorAt(1.0, g_out)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QPointF(cx, cy), halo_d / 2.0, halo_d / 2.0)

            dpr = self.devicePixelRatioF()
            pm = tier_pixmap(s["tier_id"], emblem_px, dpr)
            if pm is not None:
                pm.setDevicePixelRatio(1.0)
                ex = halo_x + (halo_d - emblem_px) / 2.0
                ey = (h - emblem_px) / 2.0
                p.save()
                p.scale(1.0 / dpr, 1.0 / dpr)
                p.drawPixmap(int(round(ex * dpr)), int(round(ey * dpr)), pm)
                p.restore()
            else:
                self._draw_gauge(p, cx, cy, border_col)
        else:
            self._draw_gauge(p, cx, cy, QColor(C["link"] if self._alive else C["text_dim"]))

        # Right column
        rx = halo_x + halo_d + gap
        rw = max(40.0, w - rx - rmargin)
        if s is not None:
            y0 = (h - 102.0) / 2.0 + 2.0
            score_val = s["elo"] if s["is_v3"] else s["points"]
            score_str = "{:,}".format(score_val)
            unit_str = "ELO" if s["is_v3"] else "PTS"

            score_font = QFont(self.font())
            score_font.setPixelSize(26 if compact else 28)
            score_font.setWeight(QFont.Weight.Bold)
            score_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            unit_font = QFont(self.font())
            unit_font.setPixelSize(11)
            unit_font.setWeight(QFont.Weight.DemiBold)
            unit_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)

            p.setFont(score_font)
            sw = QFontMetrics(score_font).horizontalAdvance(score_str)
            p.setPen(QColor("#111827" if light else "#ffffff"))
            p.drawText(QRectF(rx, y0, min(rw, sw + 4.0), 34.0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), score_str)

            p.setFont(unit_font)
            p.setPen(QColor("#4b5563" if light else "#9ca3af"))
            ux = rx + sw + 6.0
            if ux < rx + rw - 16.0:
                p.drawText(QRectF(ux, y0 + 8.0, rx + rw - ux, 22.0),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), unit_str)

            # Uppercase colored tier pill
            y1 = y0 + 38.0
            pill_text = s["tier"].upper()
            pill_font = QFont(self.font())
            pill_font.setPixelSize(10)
            pill_font.setWeight(QFont.Weight.Bold)
            pill_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            fm_p = QFontMetrics(pill_font)
            pill_w = min(rw, fm_p.horizontalAdvance(pill_text) + 18.0)
            pill_rect = QRectF(rx, y1, pill_w, 22.0)
            pill_fill = _blend_hex(s["color"], card_bg_hex, 0.14 if light else 0.22)
            pill_border = _tier_border_color(s["color"], light)
            if light:
                pill_ink = _contrast_ink(pill_fill, _darken_hex(s["color"], 0.45), "#111827", min_ratio=7.0)
            else:
                pill_ink = _contrast_ink(pill_fill, s["highlight"], "#ffffff", min_ratio=7.0)
            p.setPen(QPen(QColor(pill_border), 1.0))
            p.setBrush(QColor(pill_fill))
            p.drawRoundedRect(pill_rect, 6.0, 6.0)
            p.setFont(pill_font)
            p.setPen(QColor(pill_ink))
            p.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter),
                       fm_p.elidedText(pill_text, Qt.TextElideMode.ElideRight, int(pill_w - 8)))

            # Gold "Top X% in the world"
            y2 = y1 + 30.0
            top_label = s["top_pct_label"]
            gold_font = QFont(self.font())
            gold_font.setPixelSize(12)
            gold_font.setWeight(QFont.Weight.Bold)
            gold_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            rest_font = QFont(self.font())
            rest_font.setPixelSize(11)
            rest_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            gold_col = QColor("#8a5a00" if light else "#ffe066")
            rest_col = QColor("#374151" if light else "#d1d5db")

            m = re.match(r"^(Top\s+[\d.]+%)(.*)$", top_label, re.IGNORECASE)
            if m:
                head_txt, tail_txt = m.group(1), m.group(2)
                p.setFont(gold_font)
                hw = QFontMetrics(gold_font).horizontalAdvance(head_txt)
                p.setPen(gold_col)
                p.drawText(QRectF(rx, y2, min(rw, hw + 2.0), 18.0),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), head_txt)
                if tail_txt and rx + hw < rx + rw:
                    p.setFont(rest_font)
                    p.setPen(rest_col)
                    elided_tail = QFontMetrics(rest_font).elidedText(tail_txt, Qt.TextElideMode.ElideRight,
                                                                     int(rw - hw))
                    p.drawText(QRectF(rx + hw, y2, rw - hw, 18.0),
                               int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided_tail)
            else:
                p.setFont(gold_font)
                p.setPen(gold_col)
                p.drawText(QRectF(rx, y2, rw, 18.0),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                           QFontMetrics(gold_font).elidedText(top_label, Qt.TextElideMode.ElideRight, int(rw)))

            # Percentile progress bar: (100 - world_percentile)% filled
            y3 = y2 + 25.0
            bar_rect = QRectF(rx, y3, rw, 6.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#dce0ec" if light else "#282d3d"))
            p.drawRoundedRect(bar_rect, 3.0, 3.0)
            fill_frac = max(0.0, min(100.0, 100.0 - float(s["world_percentile"]))) / 100.0
            if fill_frac > 0.0:
                fw = min(rw, max(6.0, rw * fill_frac))
                fill_rect = QRectF(rx, y3, fw, 6.0)
                bar_grad = QLinearGradient(fill_rect.topLeft(), fill_rect.topRight())
                bar_grad.setColorAt(0.0, border_col if light else tier_col)
                bar_grad.setColorAt(1.0, tier_col if light else hi_col)
                p.setBrush(QBrush(bar_grad))
                p.drawRoundedRect(fill_rect, 3.0, 3.0)
        else:
            # Pre-run CTA state (word-wrapped so narrow widths never clip)
            y0 = (h - 88.0) / 2.0
            title_font = QFont(self.font())
            title_font.setPixelSize(14)
            title_font.setWeight(QFont.Weight.Bold)
            title_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            sub_font = QFont(self.font())
            sub_font.setPixelSize(11)
            sub_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
            cta_font = QFont(self.font())
            cta_font.setPixelSize(11)
            cta_font.setWeight(QFont.Weight.DemiBold)
            cta_font.setUnderline(self._hover and self._alive)
            cta_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)

            p.setFont(title_font)
            p.setPen(QColor("#111827" if light else "#f3f6fc"))
            p.drawText(QRectF(rx, y0, rw, 20.0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "Not yet assessed")

            p.setFont(sub_font)
            p.setPen(QColor("#4b5563" if light else "#9ca3af"))
            p.drawText(QRectF(rx, y0 + 23.0, rw, 28.0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                       "Assess CPU, RAM, GPU & storage")

            p.setFont(cta_font)
            p.setPen(QColor(C["link"] if self._alive else C["text_disabled"]))
            p.drawText(QRectF(rx, y0 + 55.0, rw, 32.0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                       "Run NFUA Performance Index")


class SystemBlock(QWidget):
    """Places System rows on the left and PerfIndexCard on the right, stacking cleanly when narrow."""
    GAP = 12
    VGAP = 10

    def __init__(self, grid_box, card):
        super().__init__()
        self.grid_box = grid_box
        self.card = card
        grid_box.setParent(self)
        card.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def _grid_min_w(self):
        return max(self.grid_box.minimumSizeHint().width(), 344)

    def _split(self, w):
        gmin = self._grid_min_w()
        if w >= gmin + self.GAP + self.card.MIN_W:
            card_w = max(self.card.MIN_W, min(self.card.MAX_W, w - gmin - self.GAP))
            grid_w = max(gmin, w - self.GAP - card_w)
            return True, grid_w, card_w
        card_w = min(self.card.MAX_W, max(self.card.MIN_W, w - 16))
        return False, max(200, w), card_w

    def _grid_h(self, grid_w):
        lay = self.grid_box.layout()
        if lay is not None and lay.hasHeightForWidth():
            return max(lay.heightForWidth(grid_w), self.grid_box.minimumSizeHint().height())
        return self.grid_box.sizeHint().height()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        side, grid_w, _card_w = self._split(width)
        gh = self._grid_h(grid_w)
        if side:
            return max(gh, self.card.MIN_H)
        return gh + self.VGAP + self.card.MIN_H

    def sizeHint(self):
        gw = max(self.grid_box.sizeHint().width(), self._grid_min_w())
        gh = max(self._grid_h(gw), self.card.MIN_H)
        return QSize(gw + self.GAP + self.card.MAX_W, gh)

    def minimumSizeHint(self):
        w = max(self._grid_min_w(), self.card.MIN_W + 16)
        return QSize(w, self.heightForWidth(w))

    def _arrange(self):
        w = self.width()
        if w <= 0:
            return
        side, grid_w, card_w = self._split(w)
        gh = self._grid_h(grid_w)
        if side:
            total_h = max(gh, self.card.MIN_H, self.height())
            card_h = max(self.card.MIN_H, min(total_h, self.card.MIN_H + 14))
            self.grid_box.setGeometry(0, 0, grid_w, total_h)
            self.card.setGeometry(grid_w + self.GAP, (total_h - card_h) // 2, card_w, card_h)
        else:
            self.grid_box.setGeometry(0, 0, w, gh)
            self.card.setGeometry(16, gh + self.VGAP, card_w, self.card.MIN_H)

    def showEvent(self, e):
        super().showEvent(e)
        self._arrange()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange()


# ------------------------------------------------------------------ the window
class SystemWindow(QWidget):
    CRUMBS = ("Control Panel", "System and Security", "System")

    def __init__(self):
        super().__init__()
        self.setObjectName("sysroot")
        self.setWindowTitle("System")
        self.setWindowIcon(system_icon())
        look.styled(self, lambda: STYLE % look.K + look.menus())      # + popup menus (the edit menu of the search box)
        self.setMinimumSize(720, 420)
        self.links, self.values, self.info, self.started = {}, {}, {}, []
        self.targets = targets()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._bar())
        line = QFrame()
        line.setObjectName("rule")
        line.setFixedHeight(1)
        root.addWidget(line)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._left())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body.addWidget(self.scroll, 1)
        root.addLayout(body, 1)
        self.reload()
        self._restore_geometry()

    # ---- the Explorer-like bar: arrows (inactive), address with the breadcrumb, search box
    def _bar(self):
        bar = QWidget()
        bar.setObjectName("sysbar")
        bar.setFixedHeight(38)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 10, 6)
        lay.setSpacing(0)
        off = "text_disabled"                      # roles of the table: read when painted
        self.arrows = [Glyph(0xE72B, 14, off, (26, 26)), Glyph(0xE72A, 14, off, (26, 26)),
                       Glyph(0xE70D, 8, off, (16, 26)), Glyph(0xE74A, 14, off, (26, 26))]
        for g in self.arrows:
            g.setEnabled(False)
            lay.addWidget(g)
        lay.addSpacing(6)
        addr = QFrame()
        addr.setObjectName("address")
        addr.setFixedHeight(24)
        al = QHBoxLayout(addr)
        al.setContentsMargins(4, 0, 0, 0)
        al.setSpacing(0)
        pic = QLabel()
        pic.setPixmap(system_icon().pixmap(16, 16))
        pic.setFixedSize(20, 16)
        al.addWidget(pic)
        self.crumbs = []
        for name in self.CRUMBS:
            sep = Glyph(0xE76C, 8, "text_dim", (18, 22))
            al.addWidget(sep)
            lab = QLabel(name)
            lab.setObjectName("crumb")
            al.addWidget(lab)
            self.crumbs.append(lab)
        al.addStretch(1)
        al.addWidget(Glyph(0xE70D, 8, off, (20, 22)))
        al.addWidget(Glyph(0xE72C, 11, off, (24, 22)))
        lay.addWidget(addr, 1)
        lay.addSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("cpsearch")
        self.search.setPlaceholderText("Search Control Panel")
        self.search.setFixedSize(236, 24)
        self.search.setToolTip("Type and press Enter: opens the first matching Settings page")
        self.search.returnPressed.connect(self.do_search)
        mag = Glyph(0xE721, 11, "text_dim", (22, 22))
        mag.setParent(self.search)
        mag.move(236 - 23, 1)
        mag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.search)
        return bar

    # ---- left pane
    def _link(self, key, text, shield=False):
        ln = Link(key, text, self.targets.get(key), shield, tips().get(key, ""))
        ln.clicked.connect(lambda key=key: self.follow(key))
        self.links[key] = ln
        return ln

    def _left(self):
        pane = QWidget()
        pane.setObjectName("syspage")
        pane.setFixedWidth(208)
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(16, 16, 8, 14)
        lay.setSpacing(7)
        lay.addWidget(self._link("home", "Control Panel Home"))
        lay.addSpacing(10)
        lay.addWidget(self._link("device", "Device Manager", True))
        lay.addWidget(self._link("remote", "Remote settings", True))
        lay.addWidget(self._link("protection", "System protection", True))
        lay.addWidget(self._link("advanced", "Advanced system settings", True))
        lay.addStretch(1)
        see = QLabel("See also")
        see.setObjectName("dim")
        lay.addWidget(see)
        lay.addWidget(self._link("security", "Security and Maintenance"))
        lay.addWidget(self._link("perfinfo", "Performance Information and Tools"))
        lay.addWidget(self._link("syscheck", "System Check"))
        return pane

    # ---- main area
    def _rows(self, lay, rows):
        grid = QGridLayout()
        grid.setContentsMargins(16, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        grid.setColumnMinimumWidth(0, 164)
        grid.setColumnStretch(1, 1)
        for r, (key, label, text) in enumerate(rows):
            grid.addWidget(QLabel(label), r, 0, Qt.AlignmentFlag.AlignTop)
            val = QLabel(text)
            controls.selectable(val)
            val.setWordWrap(True)
            grid.addWidget(val, r, 1)
            self.values[key] = val
        lay.addLayout(grid)
        return grid

    def reload(self):
        """Read the system again and draw the page."""
        self.targets = targets()
        d = self.info = sysinfo.collect()
        self.values = {}
        for k in ("change", "rating_link"):
            self.links.pop(k, None)
        page = QWidget()
        page.setObjectName("syspage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(22, 14, 22, 18)
        lay.setSpacing(0)
        title = QLabel("View basic information about your computer")
        title.setObjectName("systitle")
        lay.addWidget(title)
        self.title = title

        lay.addWidget(Section("%s edition" % _brand.OS_NAME))
        row = QHBoxLayout()
        row.setContentsMargins(16, 0, 0, 0)
        col = QVBoxLayout()
        col.setSpacing(7)
        ed = QLabel(d["edition"])
        col.addWidget(ed)
        real = QLabel("Based on " + d["real"])
        real.setObjectName("dim")
        real.setWordWrap(True)
        controls.selectable(real)
        col.addWidget(real)
        col.addStretch(1)
        self.values["edition"], self.values["real"] = ed, real
        row.addLayout(col, 1)
        self.logo = NfuaLogo()
        row.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(row)

        lay.addWidget(Section("System"))
        grid_box = QWidget()
        sys_grid = QGridLayout(grid_box)
        sys_grid.setContentsMargins(16, 0, 0, 0)
        sys_grid.setHorizontalSpacing(12)
        sys_grid.setVerticalSpacing(7)
        sys_grid.setColumnMinimumWidth(0, 164)
        sys_grid.setColumnStretch(1, 1)
        sys_grid.addWidget(QLabel("Rating:"), 0, 0, Qt.AlignmentFlag.AlignTop)
        summary = read_bench_summary()
        if summary is not None:
            score_val = summary["elo"] if summary["is_v3"] else summary["points"]
            badge = QLabel("%s · %s" % ("{:,}".format(score_val), summary["tier"]))
            badge.setObjectName("ratingbadge")
            controls.selectable(badge)
            look.styled(badge, lambda s=summary: _rating_badge_sheet(s))
        else:
            badge = QLabel("System rating is not available")
            badge.setObjectName("dim")
        self.values["rating"] = badge
        rlink = Link("rating_link", "NFUA Performance Index", self.targets.get("perfinfo"), False,
                     tips().get("perfinfo", ""))
        rlink.setFixedWidth(rlink.sizeHint().width())
        rlink.clicked.connect(lambda: self.follow("perfinfo"))
        self.links["rating_link"] = rlink
        rating_box = RatingRow(rlink, badge)
        sys_grid.addWidget(rating_box, 0, 1)
        sys_rows = [("processor", "Processor:", d["processor"]),
                    ("memory", "Installed memory (RAM):", d["memory"])]
        if d["graphics"]:
            sys_rows.append(("graphics", "Graphics:", d["graphics"]))
        sys_rows += [("type", "System type:", d["type"]),
                     ("pen", "Pen and Touch:", d["pen"])]
        for r_idx, (key, label, text) in enumerate(sys_rows, start=1):
            sys_grid.addWidget(QLabel(label), r_idx, 0, Qt.AlignmentFlag.AlignTop)
            val = QLabel(text)
            controls.selectable(val)
            val.setWordWrap(True)
            sys_grid.addWidget(val, r_idx, 1)
            self.values[key] = val
        self.perf_card = PerfIndexCard(summary, alive=bool(self.targets.get("perfinfo")))
        self.perf_card.clicked.connect(lambda: self.follow("perfinfo"))
        lay.addWidget(SystemBlock(grid_box, self.perf_card))

        lay.addWidget(Section("Computer name, domain, and workgroup settings"))
        grid = self._rows(lay, [("name", "Computer name:", d["name"]),
                                ("full_name", "Full computer name:", d["full_name"]),
                                ("description", "Computer description:", d["description"]),
                                ("workgroup", "Workgroup:", d["workgroup"])])
        change = self._link("change", "Change settings", True)
        change.setFixedWidth(change.sizeHint().width())
        grid.addWidget(change, 0, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        lay.addWidget(Section("Licence"))
        act = QLabel("Free to use, change and share: the code under the Unlicense, the art under CC0 1.0. "
                     "No licence key, nothing to activate.")
        act.setWordWrap(True)
        act.setContentsMargins(16, 0, 0, 7)
        lay.addWidget(act)
        self.values["activation"] = act
        rows = []
        if d["machine_id"]:
            rows.append(("machine_id", "Machine ID:", d["machine_id"]))
        if d["installed"]:
            rows.append(("installed", "Installed on:", d["installed"]))
        self._rows(lay, rows)
        lay.addStretch(1)
        self.scroll.setWidget(page)

    # ---- actions
    def follow(self, key):
        cmd = self.targets.get(key)
        if not cmd:
            return False
        self.started.append(cmd)
        return start(cmd)

    def do_search(self):
        text = self.search.text().strip()
        if not text:
            return None
        import pages
        hits = pages.registry().search(text, limit=1)
        if not hits:
            QToolTip.showText(self.search.mapToGlobal(self.search.rect().bottomLeft()),
                              "No Settings page matches \"%s\"" % text, self.search)
            return None
        cmd = settings_cmd(hits[0][0].id)
        self.started.append(cmd)
        start(cmd)
        return hits[0][0].id

    # ---- window place (own keys in the Settings file)
    def _restore_geometry(self):
        self.track = qws.NormalTracker(self)
        g = store.own_get("system_geometry")
        if winstate.parse(g):
            qws.restore(self, g, maximize=False)
        else:
            self.resize(self.sizeHint())
        self._was_max = bool(store.own_get("system_maximized", False))

    def show_first(self):
        if self._was_max:
            self.showMaximized()
        else:
            self.show()

    def save_geometry(self):
        g = qws.save(self, self.track)
        try:
            store.own_set("system_maximized", g["max"])
            store.own_set("system_geometry", winstate.to_list(g))
        except OSError:
            pass

    def closeEvent(self, e):
        self.save_geometry()
        super().closeEvent(e)

    def sizeHint(self):
        return QSize(1090, 600)


def make_app():
    from nfua_common.qt import crash
    QApplication.setDesktopFileName(wire.SYS_APP)
    with widgets.plain_platform_theme():
        app = QApplication([wire.SYS_APP])
    crash.install(app, "nfua-settings")
    app.setApplicationName(wire.SYS_APP)
    app.setStyle("Fusion")
    look.start(app, palette=True)             # palette of the mode in force, now and on a change
    app.setFont(QFont(look.font("ui")))           # by role (nfua_common.fonts), H-39
    app.setWindowIcon(system_icon())
    return app


def main():
    sock = wire.SYS_SOCK
    lock = instance.lock(wire.SYS_APP)            # two starts at once: only one serves
    if lock is None:
        return 0 if instance.hand_over(sock, "SHOW", wait=8) else 1
    app = make_app()
    win = SystemWindow()

    def quit_():
        win.save_geometry()
        app.quit()

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=dict, apply=lambda k, v: None,
                           state=lambda: {**look.status_fields(), "visible": win.isVisible(), "page": "system-classic"})
        if r is not None:
            return r
        word = line.strip()
        if word == "QUIT":
            return "OK", quit_
        if word == "SHOW":
            win.reload()
            widgets.raise_window(win)
        return "OK"

    server = QtLineServer(sock, command, parent=app)
    if not server.listen():
        return 0 if instance.hand_over(sock, "SHOW", wait=3) else 1
    win.show_first()
    rc = app.exec()
    server.close()
    return leave.leave(rc)             # never returns: Qt is not taken apart (the lock goes with the process)


if __name__ == "__main__":
    sys.exit(main())
