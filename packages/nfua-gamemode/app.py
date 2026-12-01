"""The window: Game Mode left-sidebar UI, hero status card, 24x24 runtime app icons, visual CPU
core-split grid, background jobs, and frame-time benchmark (Qt scaling off, model B)."""

import os
import shutil
import subprocess
import sys
import time

from PyQt6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QStackedWidget, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common import instance, scale, theme, fmt
from nfua_common.qt import accesskeys, crash, crisp, marks, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import appicon
import core
import mangolog
import run as front

APP = core.APP
TITLE = "Game Mode"
SOCK = instance.socket_path(APP)
MODE = {"now": "dark"}
C = {}

PAGES = (
    ("overview", "Overview"),
    ("cpus", "CPU Split"),
    ("jobs", "Background Jobs"),
    ("bench", "Benchmark"),
)


def table(mode):
    light = mode == "light"
    base = dict(theme.LIGHT if light else theme.DARK)
    if light:
        extra = {
            "card": "#ffffff", "card_alt": "#f3f5f8", "card_border": "#d0d7e2",
            "nav_bg": "#eaeff5", "nav_active": "#dde5f0", "chip_bg": "#e4e9f0",
            "game_fill": "#e3f7ee", "game_border": "#16a34a", "game_fg": "#15803d",
            "bg_fill": "#edf1f7", "bg_border": "#94a3b8", "bg_fg": "#334155",
            "low_fill": "#fef3c7", "low_border": "#d97706", "low_fg": "#b45309",
            "ok_fg": "#15803d", "ok_bg": "#dcfce7", "track_off": "#cbd5e1",
        }
    else:
        extra = {
            "card": "#1b2028", "card_alt": "#151920", "card_border": "#2a313d",
            "nav_bg": "#14181f", "nav_active": "#222936", "chip_bg": "#232a35",
            "game_fill": "#133529", "game_border": "#2ea877", "game_fg": "#6ee7b7",
            "bg_fill": "#1f2530", "bg_border": "#445066", "bg_fg": "#b8c4d9",
            "low_fill": "#332517", "low_border": "#b5762c", "low_fg": "#fbbf24",
            "ok_fg": "#4ade80", "ok_bg": "#123222", "track_off": "#3a4250",
        }
    base.update(extra)
    return theme.with_accent(base, "light" if light else "dark")


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))


use("dark")

HERE = os.path.dirname(os.path.realpath(__file__))


def icon_image(size):
    """Slot gamemode.app: the user's set picture carried in icons/app (appicon.py), exact PNG for SIZE."""
    return appicon.image(size)


def app_icon():
    return appicon.qicon()


def mangohud_installed():
    if shutil.which("mangohud"):
        return True
    for d in ("/usr/share/vulkan/implicit_layer.d", os.path.expanduser("~/.local/share/vulkan/implicit_layer.d")):
        try:
            if any(n.lower().startswith("mangohud") for n in os.listdir(d)):
                return True
        except OSError:
            pass
    return False


_RT_ICON_CACHE = {}


def _find_icon_file(name):
    if not name:
        return ""
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    base_dirs = [
        os.path.expanduser("~/.local/share/icons"),
        "/usr/local/share/icons",
        "/usr/share/icons",
        "/usr/share/pixmaps",
    ]
    for root in base_dirs:
        if not os.path.isdir(root):
            continue
        for ext in ("", ".png", ".svg", ".xpm"):
            cand = os.path.join(root, name + ext)
            if os.path.isfile(cand):
                return cand
        for sub in ("hicolor/48x48/apps", "hicolor/32x32/apps", "hicolor/64x64/apps", "hicolor/scalable/apps"):
            for ext in ("", ".png", ".svg"):
                cand = os.path.join(root, sub, name + ext)
                if os.path.isfile(cand):
                    return cand
    return ""


def _fallback_monogram_pixmap(label, size, lk):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = QRectF(0.5, 0.5, size - 1, size - 1)
    p.setPen(QPen(QColor(C["card_border"]), max(1.0, size * 0.04)))
    p.setBrush(QColor(C["chip_bg"]))
    p.drawRoundedRect(r, max(4.0, size * 0.24), max(4.0, size * 0.24))
    ch = "".join(c for c in (label or "?") if c.isalnum())[:1].upper() or "?"
    p.setPen(QColor(C["text"]))
    f = lk.font(11, bold=True)
    f.setPixelSize(max(9, int(round(size * 0.48))))
    p.setFont(f)
    p.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, ch)
    p.end()
    pm.setDevicePixelRatio(1.0)
    return pm


def app_pixmap(entry, size, lk):
    """Real runtime 24x24 app icon from .desktop Icon= / icon theme, with clean monogram fallback."""
    icon_name = entry.get("icon_name") or ""
    desktop_id = entry.get("desktop_id") or ""
    key = entry.get("key") or ""
    name = entry.get("name") or key
    ck = (icon_name, desktop_id, key, size, MODE["now"])
    if ck in _RT_ICON_CACHE:
        return _RT_ICON_CACHE[ck]

    pm = None
    cands = []
    for raw in (icon_name, desktop_id, key, key.lower(), name.lower().replace(" ", "-")):
        if raw and raw not in cands:
            cands.append(raw)

    for cand in cands:
        if os.path.isabs(cand) and os.path.isfile(cand):
            loaded = QPixmap(cand)
            if not loaded.isNull():
                pm = loaded.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                break
        qi = QIcon.fromTheme(cand)
        if not qi.isNull():
            got = qi.pixmap(size, size)
            if not got.isNull():
                if got.size() != QSize(size, size):
                    got = got.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                pm = got
                break
        f = _find_icon_file(cand)
        if f:
            loaded = QPixmap(f)
            if not loaded.isNull():
                pm = loaded.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                break

    if pm is None or pm.isNull():
        pm = _fallback_monogram_pixmap(name, size, lk)
    pm.setDevicePixelRatio(1.0)
    if len(_RT_ICON_CACHE) > 250:
        _RT_ICON_CACHE.clear()
    _RT_ICON_CACHE[ck] = pm
    return pm


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 14}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(
            C,
            px1=max(1, px(1)),
            pad="%dpx %dpx" % (px(4), px(8)),
            bpad="%dpx %dpx" % (px(6), px(14)),
            rad=px(8),
            hrad=px(10),
            chiprad=px(10),
            big=px(22),
            sub=px(14),
            small=px(11),
            tb=px(4),
        )
        return base + """
QWidget#central, QScrollArea#pageScroll, QWidget#pageBody { background:%(window)s; border:none; }
QWidget#sidebar { background:%(nav_bg)s; border-right:%(px1)dpx solid %(card_border)s; }
QFrame#card, QFrame#heroCard { background:%(card)s; border:%(px1)dpx solid %(card_border)s; border-radius:%(rad)dpx; }
QFrame#heroCard { border-radius:%(hrad)dpx; }
QFrame#warnBanner { background:%(low_fill)s; border:%(px1)dpx solid %(low_border)s; border-radius:%(rad)dpx; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { font-size:%(big)dpx; font-weight:bold; }
QLabel#h2 { font-size:%(sub)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; font-size:%(small)dpx; }
QLabel#warn { color:%(critical)s; font-weight:bold; }
QLabel#chip { background:%(chip_bg)s; color:%(text_dim)s; border:%(px1)dpx solid %(card_border)s;
    border-radius:%(chiprad)dpx; padding:%(tb)dpx %(rad)dpx; font-size:%(small)dpx; }
QLabel#chipGameOn { background:%(ok_bg)s; color:%(ok_fg)s; border:%(px1)dpx solid %(game_border)s;
    border-radius:%(chiprad)dpx; padding:%(tb)dpx %(rad)dpx; font-size:%(small)dpx; font-weight:bold; }
QPushButton#chipBtn { background:%(chip_bg)s; color:%(text)s; border:%(px1)dpx solid %(card_border)s;
    border-radius:%(chiprad)dpx; padding:%(tb)dpx %(rad)dpx; font-size:%(small)dpx; }
QPushButton#chipBtn:hover { border-color:%(accent)s; }
QCheckBox { color:%(text)s; background:transparent; }
QPushButton { background:%(card_alt)s; color:%(text)s; border:%(px1)dpx solid %(card_border)s;
    border-radius:%(tb)dpx; padding:%(bpad)s; }
QPushButton:hover { border-color:%(accent)s; }
QPushButton:pressed { background:%(nav_active)s; }
QComboBox { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    border-radius:%(tb)dpx; padding:%(pad)s; }
QListWidget, QTableWidget { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    border-radius:%(tb)dpx; outline:0; }
QTableWidget#appList { background:%(card)s; border:%(px1)dpx solid %(card_border)s; }
QTableWidget#appList::item { border-bottom:%(px1)dpx solid %(card_border)s; }
QListWidget::item { padding:%(pad)s; }
QTableWidget::item:selected, QListWidget::item:selected { background:%(selected)s; color:%(text)s; }
QHeaderView::section { background:%(card_alt)s; color:%(text_dim)s; border:none;
    border-bottom:%(px1)dpx solid %(line)s; border-right:%(px1)dpx solid %(line)s; padding:%(pad)s; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    border-radius:%(tb)dpx; padding:%(pad)s; }
""" % d


def fmt_num(v, dec=1):
    if v is None:
        return "–"
    try:
        return fmt.num(v, dec)
    except Exception:
        return ("%." + str(dec) + "f") % v


def fmt_change(v, higher_better=True):
    if v is None:
        return "–"
    sign = "+" if v > 0 else ""
    return "%s%s %%" % (sign, fmt_num(v))


def _proc_count_text(n):
    return "1 process" if n == 1 else "%d processes" % n


class AccentToggle(QAbstractButton):
    """Modern pill toggle switch (checkable QAbstractButton compatible with click/isChecked/toggled)."""

    def __init__(self, look, text="", large=False, parent=None):
        super().__init__(parent)
        self.look = look
        self.large = large
        self.setCheckable(True)
        self._hover = False
        if text:
            self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        px = self.look.px
        return QSize(px(56), px(28)) if self.large else QSize(px(44), px(22))

    def minimumSizeHint(self):
        return self.sizeHint()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = h / 2.0
        on = self.isChecked()
        enabled = self.isEnabled()
        if on:
            track = QColor(C["accent_hover"] if self._hover and enabled else C["accent"])
        else:
            track = QColor(C["track_off"])
        if not enabled:
            track.setAlphaF(0.45)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), r, r)
        if not on:
            p.setPen(QPen(QColor(C["accent"] if self._hover and enabled else C["card_border"]), max(1.0, self.look.s)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), r, r)
        margin = max(2.5, h * 0.14)
        knob_d = h - 2.0 * margin
        kx = (w - margin - knob_d) if on else margin
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff" if on or MODE["now"] == "dark" else "#ffffff"))
        p.drawEllipse(QRectF(kx, margin, knob_d, knob_d))
        if self.hasFocus():
            p.setPen(QPen(QColor(C["field_border_focus"]), max(1.0, self.look.s), Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), r, r)
        p.end()


class SidebarButton(QAbstractButton):
    """Left-sidebar navigation item with active accent pill."""

    def __init__(self, look, title, parent=None):
        super().__init__(parent)
        self.look = look
        self.setText(title)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        px = self.look.px
        fm = QFontMetrics(self.look.font(13, bold=True))
        return QSize(max(px(176), fm.horizontalAdvance(self.text()) + px(36)), px(38))

    def minimumSizeHint(self):
        return self.sizeHint()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        px = self.look.px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(px(6), px(2), -px(6), -px(2))
        on = self.isChecked()
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C["nav_active"]))
            p.drawRoundedRect(r, px(6), px(6))
            p.setBrush(QColor(C["accent"]))
            p.drawRoundedRect(QRectF(r.left() + px(2), r.top() + px(7), px(3), r.height() - px(14)), 1.5, 1.5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C["hover"]))
            p.drawRoundedRect(r, px(6), px(6))
        p.setFont(self.look.font(12, bold=on))
        p.setPen(QColor(C["text"] if on else C["text_dim"]))
        p.drawText(QRect(int(r.left()) + px(14), 0, int(r.width()) - px(18), self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class AppDelegate(QStyledItemDelegate):
    """Paints 24x24 real runtime app icon, bold friendly name, process count + category, and status pills."""

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look

    def sizeHint(self, option, index):
        px = self.look.px
        return QSize(max(px(240), option.rect.width()), px(46))

    def paint(self, painter, option, index):
        px = self.look.px
        meta = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            return
        painter.save()
        r = option.rect
        painter.fillRect(r, QColor(C["card"]))
        line_pen = QPen(QColor(C["card_border"]), max(1, px(1)))
        painter.setPen(line_pen)
        painter.drawLine(r.left(), r.bottom(), r.right(), r.bottom())

        icon_sz = px(24)
        ix = r.left() + px(12)
        iy = r.top() + (r.height() - icon_sz) // 2
        ic = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(ic, QIcon) and not ic.isNull():
            ic.paint(painter, QRect(ix, iy, icon_sz, icon_sz))

        # Status pills on the right
        pills = meta.get("pills") or []
        pill_x = r.right() - px(10)
        f_pill = self.look.font(10, bold=True)
        fm_p = QFontMetrics(f_pill)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for text, fg_key, bg_key, bd_key in reversed(pills):
            pw = fm_p.horizontalAdvance(text) + px(14)
            ph = px(20)
            px0 = pill_x - pw
            py0 = r.top() + (r.height() - ph) // 2
            if px0 < ix + icon_sz + px(80):
                break
            painter.setPen(QPen(QColor(C[bd_key]), max(1, px(1))))
            painter.setBrush(QColor(C[bg_key]))
            painter.drawRoundedRect(QRectF(px0, py0, pw, ph), px(9), px(9))
            painter.setFont(f_pill)
            painter.setPen(QColor(C[fg_key]))
            painter.drawText(QRect(px0, py0, pw, ph), Qt.AlignmentFlag.AlignCenter, text)
            pill_x = px0 - px(6)

        tx = ix + icon_sz + px(12)
        tw = max(px(40), pill_x - tx - px(8))
        title = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        sub = str(meta.get("subtitle") or "")

        f_title = self.look.font(12, bold=True)
        f_sub = self.look.font(10, bold=False)
        fm_t = QFontMetrics(f_title)
        fm_s = QFontMetrics(f_sub)
        elided_title = fm_t.elidedText(title, Qt.TextElideMode.ElideRight, tw)
        elided_sub = fm_s.elidedText(sub, Qt.TextElideMode.ElideRight, tw)

        painter.setFont(f_title)
        painter.setPen(QColor(C["text"]))
        painter.drawText(QRect(tx, r.top() + px(5), tw, px(20)),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_title)
        painter.setFont(f_sub)
        painter.setPen(QColor(C["text_dim"]))
        painter.drawText(QRect(tx, r.top() + px(24), tw, px(17)),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_sub)
        painter.restore()


class CoreTile(QCheckBox):
    """Visual color-coded CPU core tile (subclasses QCheckBox so alignment and tests stay compatible)."""

    def __init__(self, text, role="shared", px_fn=None, parent=None):
        super().__init__(text, parent)
        self._role = role       # "game" | "rest" | "low" | "shared"
        self._px = px_fn or (lambda v: int(v))
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_role(self, role):
        if role != self._role:
            self._role = role
            self.update()

    def sizeHint(self):
        px = self._px
        fm = QFontMetrics(self.font())
        return QSize(max(px(74), fm.horizontalAdvance(self.text()) + px(26)), px(46))

    def minimumSizeHint(self):
        return self.sizeHint()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        px = self._px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        role = self._role
        if self.isChecked() and role == "shared":
            role = "game"
        if role == "game":
            fill, border, fg, tag = C["game_fill"], C["game_border"], C["game_fg"], "GAME"
        elif role == "low":
            fill, border, fg, tag = C["low_fill"], C["low_border"], C["low_fg"], "LOW"
        elif role == "rest":
            fill, border, fg, tag = C["bg_fill"], C["bg_border"], C["bg_fg"], "BG"
        else:
            fill, border, fg, tag = C["card_alt"], C["card_border"], C["text_dim"], "SHARED"
        if self._hover and self.isEnabled():
            border = C["accent"]
        p.setPen(QPen(QColor(border), max(1.0, px(1.5 if role == "game" else 1))))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, px(6), px(6))

        f_tag = QFont(self.font())
        f_tag.setPixelSize(max(8, px(9)))
        f_tag.setBold(True)
        p.setFont(f_tag)
        p.setPen(QColor(fg))
        p.drawText(QRect(int(r.left()) + px(6), int(r.top()) + px(4), int(r.width()) - px(12), px(14)),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, tag)

        if self.isEnabled():
            dot_r = px(5)
            dx = int(r.right()) - px(8) - dot_r * 2
            dy = int(r.top()) + px(6)
            p.setPen(QPen(QColor(border), max(1, px(1))))
            p.setBrush(QColor(C["accent"] if self.isChecked() else C["card"]))
            p.drawEllipse(QRect(dx, dy, dot_r * 2, dot_r * 2))

        f_num = QFont(self.font())
        f_num.setPixelSize(max(10, px(12)))
        f_num.setBold(True)
        p.setFont(f_num)
        p.setPen(QColor(C["text"]))
        p.drawText(QRect(int(r.left()) + px(6), int(r.top()) + px(19), int(r.width()) - px(12), px(22)),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.hasFocus():
            p.setPen(QPen(QColor(C["field_border_focus"]), max(1, px(1)), Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(2, 2, -2, -2), px(5), px(5))
        p.end()


class Manual(QDialog):
    def __init__(self, parent, look, mode_now, games=None, labels=None):
        super().__init__(parent)
        self.setWindowTitle("Add a result")
        f = QFormLayout(self)
        self.mode = QComboBox()
        self.mode.addItems(["Game Mode", "Normal"])
        self.mode.setCurrentIndex(0 if mode_now == "game" else 1)
        self.avg = QDoubleSpinBox()
        self.avg.setRange(1, 5000)
        self.avg.setDecimals(1)
        self.avg.setValue(300)
        self.low = QDoubleSpinBox()
        self.low.setRange(0, 5000)
        self.low.setDecimals(1)
        self.low.setSpecialValueText("–")
        self.note = QLineEdit()
        self.note.setPlaceholderText("for example: the benchmark map's result")
        self.game = QComboBox()
        self.game.setEditable(True)
        self.game.addItems(games or [])
        f.addRow("Game:", self.game)
        f.addRow("Mode:", self.mode)
        self.label = QComboBox()
        self.label.setEditable(True)
        self.label.addItems([""] + list(labels or []))
        self.label.lineEdit().setPlaceholderText("optional, for example: cap 156")
        f.addRow("Label:", self.label)
        f.addRow("Average FPS:", self.avg)
        f.addRow("1% low FPS:", self.low)
        f.addRow("Note:", self.note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def label_text(self):
        return self.label.currentText().strip() or None

    def values(self):
        return ("game" if self.mode.currentIndex() == 0 else "normal", self.avg.value(),
                self.low.value() or None, self.note.text().strip(), self.game.currentText().strip())


COLS = ["Time", "Game", "Label", "Avg FPS", "1% low", "0.1% low", "Worst ms", "Stutters", "Length", "Source"]
PER_ROW = 8


def cpu_grid(lay, px, on_toggle):
    """Visual color-coded CPU core map: headings span the row, tiles sit in PER_ROW columns of
    equal width so every column aligns across CCDs / P-core & E-core groups."""
    w = QWidget()
    w.setObjectName("cpu_grid")
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(px(8))
    g.setVerticalSpacing(px(8))
    boxes, row = {}, 0
    for title, cores in (lay.map() if lay else []):
        h = QLabel(title)
        h.setObjectName("h2")
        g.addWidget(h, row, 0, 1, PER_ROW + 1)
        row += 1
        for i, c in enumerate(cores):
            cb = CoreTile("%s" % core.topo.span(c), "shared", px)
            cb.setToolTip("Physical core with CPU(s) %s" % core.topo.span(c))
            cb.toggled.connect(on_toggle)
            boxes[frozenset(c)] = cb
            g.addWidget(cb, row + i // PER_ROW, i % PER_ROW)
        row += (len(cores) + PER_ROW - 1) // PER_ROW
    widest = max((cb.sizeHint().width() for cb in boxes.values()), default=0)
    for cb in boxes.values():
        cb.setFixedWidth(widest)
    g.setColumnStretch(PER_ROW, 1)
    return w, boxes


class FrameChart(QWidget):
    """Frame times of the selected run over time: each frame a column, the median line and the
    stutter line (2x the median)."""

    def __init__(self, look):
        super().__init__()
        self.look = look
        self.frames = []
        self.title = "Select a recorded run to see its frame times."
        self.setMinimumHeight(look.px(110))

    def set_run(self, run, frames):
        self.frames = frames
        if not run:
            self.title = "Select a recorded run to see its frame times."
        elif not frames:
            self.title = "A typed result has no frame times."
        else:
            self.title = "%s, %s: %d frames" % (run["game"], "Game Mode" if run["mode"] == "game" else "Normal", len(frames))
        self.update()

    def paintEvent(self, _e):
        px = self.look.px
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(C["list"]))
        p.setPen(QColor(C["text_dim"]))
        p.setFont(self.look.font(11))
        p.drawText(px(8), px(15), self.title)
        fr = self.frames
        if fr:
            top, bottom, left, right = px(22), r.height() - px(4), px(6), r.width() - px(6)
            h, w = max(1, bottom - top), max(1, right - left)
            med = sorted(fr)[len(fr) // 2]
            hi = max(min(max(fr), med * 4), med * 2.5)
            p.setPen(QColor(C["accent"]))
            step = len(fr) / float(w)
            for x in range(w):
                chunk = fr[int(x * step):max(int((x + 1) * step), int(x * step) + 1)]
                if not chunk:
                    continue
                v = min(max(chunk), hi)
                y = bottom - int(v / hi * h)
                p.drawLine(left + x, bottom, left + x, y)
            for val, col in ((med, C["text"]), (2 * med, C["critical"])):
                y = bottom - int(min(val, hi) / hi * h)
                pen = QPen(QColor(col))
                pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawLine(left, y, right, y)
            p.setPen(QColor(C["text_dim"]))
            p.drawText(right - px(180), px(15), "median %s ms · stutter line %s ms" % (fmt_num(med, 2), fmt_num(2 * med, 2)))
        p.end()


def _wrap_scroll(page_widget):
    sc = QScrollArea()
    sc.setObjectName("pageScroll")
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.setWidget(page_widget)
    return sc


class Win(QWidget):
    def __init__(self, look):
        super().__init__()
        self.look = look
        px = look.px
        self.setObjectName("central")
        self.setWindowTitle(TITLE)
        self.resize(px(980), px(740))
        self.setMinimumSize(px(760), px(540))
        self.settings = core.read_settings()
        self.plan = None
        self._runs_sig = None

        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ---- Left Sidebar ----
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(px(208))
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(px(8), px(16), px(8), px(14))
        sb.setSpacing(px(6))

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(px(10), 0, px(8), px(8))
        brand_row.setSpacing(px(10))
        ico_lbl = QLabel()
        ico_pm = app_icon().pixmap(px(24), px(24))
        if not ico_pm.isNull():
            ico_lbl.setPixmap(ico_pm)
        ico_lbl.setFixedSize(px(24), px(24))
        brand_row.addWidget(ico_lbl)
        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(px(1))
        btitle = QLabel("Game Mode")
        btitle.setObjectName("h2")
        bsub = QLabel("Performance & Focus")
        bsub.setObjectName("dim")
        brand_col.addWidget(btitle)
        brand_col.addWidget(bsub)
        brand_row.addLayout(brand_col, 1)
        sb.addLayout(brand_row)

        self.nav_btns = []
        self.stack = QStackedWidget()
        for idx, (_key, title) in enumerate(PAGES):
            btn = SidebarButton(look, title)
            btn.clicked.connect(lambda _c=False, i=idx: self.select_page(i))
            self.nav_btns.append(btn)
            sb.addWidget(btn)
        self.nav_btns[0].setChecked(True)
        sb.addStretch(1)

        hint_chip = QLabel("Shortcut: Win+G")
        hint_chip.setObjectName("chip")
        hint_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_chip.setToolTip("Press Win+G anytime to toggle Game Mode")
        sb.addWidget(hint_chip)
        shell.addWidget(sidebar)

        # ---- Right Stacked Pages ----
        shell.addWidget(self.stack, 1)
        self._build_overview_page(look)
        self._build_cpu_page(look)
        self._build_jobs_page(look)
        self._build_bench_page(look)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(2000)
        self.refresh_plan()
        QTimer.singleShot(0, self.poll)

    def select_page(self, idx):
        idx = max(0, min(len(self.nav_btns) - 1, int(idx)))
        self.stack.setCurrentIndex(idx)
        self.nav_btns[idx].setChecked(True)

    # ---------------------------------------------------------------- Overview
    def _build_overview_page(self, look):
        px = look.px
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(px(22), px(18), px(22), px(18))
        v.setSpacing(px(14))

        # Hero Status Card
        hero = QFrame()
        hero.setObjectName("heroCard")
        hv = QVBoxLayout(hero)
        hv.setContentsMargins(px(18), px(16), px(18), px(14))
        hv.setSpacing(px(10))

        top_row = QHBoxLayout()
        top_row.setSpacing(px(12))
        title_col = QVBoxLayout()
        title_col.setSpacing(px(4))
        self.hero_title = QLabel("Game Mode is Off")
        self.hero_title.setObjectName("h1")
        title_col.addWidget(self.hero_title)
        self.state_text = QLabel("")
        self.state_text.setObjectName("dim")
        self.state_text.setWordWrap(True)
        title_col.addWidget(self.state_text)
        top_row.addLayout(title_col, 1)

        sw_col = QHBoxLayout()
        sw_col.setSpacing(px(8))
        self.switch_lbl = QLabel("Off")
        self.switch_lbl.setObjectName("h2")
        self.switch = AccentToggle(look, "Off", large=True)
        self.switch.setObjectName("switch")
        self.switch.clicked.connect(self.flip)
        sw_col.addWidget(self.switch_lbl)
        sw_col.addWidget(self.switch)
        top_row.addLayout(sw_col)
        hv.addLayout(top_row)

        chips = QHBoxLayout()
        chips.setSpacing(px(8))
        self.game_chip = QLabel("No game running")
        self.game_chip.setObjectName("chip")
        chips.addWidget(self.game_chip)
        self.cpu_line = QPushButton("CPUs: Automatic")
        self.cpu_line.setObjectName("chipBtn")
        self.cpu_line.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cpu_line.setToolTip("Open CPU Split settings")
        self.cpu_line.clicked.connect(lambda: self.select_page(1))
        chips.addWidget(self.cpu_line)
        self.hotkey_chip = QLabel("Win+G to toggle")
        self.hotkey_chip.setObjectName("chip")
        chips.addWidget(self.hotkey_chip)
        chips.addStretch(1)
        hv.addLayout(chips)
        v.addWidget(hero)

        self.guard = QLabel("")
        self.guard.setObjectName("warn")
        self.guard.setWordWrap(True)
        self.guard.setVisible(False)
        v.addWidget(self.guard)

        self.preflight_banner = QFrame()
        self.preflight_banner.setObjectName("warnBanner")
        pbl = QHBoxLayout(self.preflight_banner)
        pbl.setContentsMargins(px(12), px(8), px(12), px(8))
        pbl.setSpacing(px(8))
        self.preflight_lbl = QLabel("")
        self.preflight_lbl.setWordWrap(True)
        pbl.addWidget(self.preflight_lbl, 1)
        self.preflight_btn = QPushButton("Open System Check")
        self.preflight_btn.clicked.connect(self._open_syscheck)
        pbl.addWidget(self.preflight_btn)
        self.preflight_banner.setVisible(False)
        v.addWidget(self.preflight_banner)

        # Apps while gaming card
        apps_card = QFrame()
        apps_card.setObjectName("card")
        av = QVBoxLayout(apps_card)
        av.setContentsMargins(px(16), px(14), px(16), px(14))
        av.setSpacing(px(8))

        arow = QHBoxLayout()
        ah = QLabel("Apps while gaming")
        ah.setObjectName("h2")
        arow.addWidget(ah)
        arow.addStretch(1)
        self.refresh_btn = QPushButton("Refresh list")
        self.refresh_btn.clicked.connect(self.refresh_plan)
        arow.addWidget(self.refresh_btn)
        av.addLayout(arow)

        note = QLabel("Freeze pauses the app until gaming ends. Lower priority moves it to background cores. "
                      "Apps playing sound, using your mic, holding the clipboard, or part of the shell are left running.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        av.addWidget(note)

        self.list = QTableWidget(0, 2)
        self.list.setObjectName("appList")
        self.list.setHorizontalHeaderLabels(["App", "While gaming"])
        self.list.horizontalHeader().setVisible(False)
        self.list.verticalHeader().setVisible(False)
        self.list.verticalHeader().setDefaultSectionSize(px(46))
        self.list.setShowGrid(False)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setItemDelegateForColumn(0, AppDelegate(look, self.list))
        hh = self.list.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.list.setMinimumHeight(px(210))
        self.list.setMaximumHeight(px(340))
        av.addWidget(self.list)
        v.addWidget(apps_card)

        # Automation & safety toggles card
        opt_card = QFrame()
        opt_card.setObjectName("card")
        ov = QVBoxLayout(opt_card)
        ov.setContentsMargins(px(16), px(14), px(16), px(14))
        ov.setSpacing(px(10))
        oh = QLabel("Automation & safety")
        oh.setObjectName("h2")
        ov.addWidget(oh)

        self.stop_with_game = self._toggle_row(
            ov, look, "Turn Game Mode off when the game quits",
            "Automatically restores apps and CPU cores once your game closes",
            bool(self.settings.get("stop_with_game", True)),
            lambda on: self.save(stop_with_game=on),
        )
        self.auto = self._toggle_row(
            ov, look, "Turn Game Mode on by itself when a game starts",
            "Watches for launched games in the background",
            bool(self.settings.get("auto_on")),
            self.set_auto,
        )
        self.osd = self._toggle_row(
            ov, look, "Show on screen when Game Mode turns on or off",
            "Displays a brief status banner when switching",
            bool(self.settings.get("osd", True)),
            lambda on: self.save(osd=on),
        )
        self.focus = self._toggle_row(
            ov, look, "Turn on focus assist while Game Mode is on",
            "Holds desktop notifications while gaming",
            bool(self.settings.get("focus_assist", True)),
            lambda on: self.save(focus_assist=on),
        )
        self.off_on_lock = self._toggle_row(
            ov, look, "Turn Game Mode off when the screen is locked",
            "Thaws paused apps if you lock the session",
            bool(self.settings.get("off_on_lock", True)),
            lambda on: self.save(off_on_lock=on),
        )
        v.addWidget(opt_card)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    def _toggle_row(self, parent_layout, look, title, desc, checked, on_toggled):
        px = look.px
        row = QHBoxLayout()
        row.setSpacing(px(12))
        col = QVBoxLayout()
        col.setSpacing(px(1))
        lbl = QLabel(title)
        col.addWidget(lbl)
        if desc:
            sub = QLabel(desc)
            sub.setObjectName("dim")
            sub.setWordWrap(True)
            col.addWidget(sub)
        row.addLayout(col, 1)
        sw = AccentToggle(look, large=False)
        sw.setChecked(bool(checked))
        sw.toggled.connect(on_toggled)
        row.addWidget(sw)
        parent_layout.addLayout(row)
        return sw

    # ---------------------------------------------------------------- CPU Split
    def _build_cpu_page(self, look):
        px = look.px
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(px(22), px(18), px(22), px(18))
        v.setSpacing(px(14))

        head = QLabel("CPU Split")
        head.setObjectName("h1")
        v.addWidget(head)

        top_card = QFrame()
        top_card.setObjectName("card")
        tv = QVBoxLayout(top_card)
        tv.setContentsMargins(px(16), px(14), px(16), px(14))
        tv.setSpacing(px(10))

        r = QHBoxLayout()
        r.addWidget(QLabel("CPUs for the game:"))
        self.cpu_mode = QComboBox()
        for m, label in (("auto", "Automatic"), ("manual", "Manual (choose below)"),
                         ("off", "Off (the game shares all CPUs)")):
            self.cpu_mode.addItem(label, m)
        self.cpu_mode.setCurrentIndex(max(0, self.cpu_mode.findData(self.settings.get("cpu_mode") or "auto")))
        self.cpu_mode.setMinimumWidth(self.cpu_mode.sizeHint().width() + px(8))
        self.cpu_mode.currentIndexChanged.connect(lambda _i: self.set_cpu_mode(self.cpu_mode.currentData()))
        r.addWidget(self.cpu_mode)
        r.addStretch(1)
        tv.addLayout(r)

        self.cpu_reason = QLabel("")
        self.cpu_reason.setWordWrap(True)
        tv.addWidget(self.cpu_reason)

        note = QLabel("Game cores run the game; background cores handle everything else (Lower priority apps use "
                      "the last two background cores). Both SMT threads of a core always move together.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        tv.addWidget(note)

        legend = QHBoxLayout()
        legend.setSpacing(px(10))
        for text, fg, bg, bd in (
            ("Game cores", "game_fg", "game_fill", "game_border"),
            ("Background cores", "bg_fg", "bg_fill", "bg_border"),
            ("Lower-priority cores", "low_fg", "low_fill", "low_border"),
        ):
            chip = QLabel(text)
            chip.setStyleSheet(
                "background:%s; color:%s; border:%dpx solid %s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:bold;"
                % (C[bg], C[fg], max(1, px(1)), C[bd], px(8), px(3), px(10), px(10))
            )
            legend.addWidget(chip)
        legend.addStretch(1)
        tv.addLayout(legend)
        v.addWidget(top_card)

        map_card = QFrame()
        map_card.setObjectName("card")
        mv = QVBoxLayout(map_card)
        mv.setContentsMargins(px(16), px(14), px(16), px(14))
        lay = core.cpu_choice(self.settings).layout
        self.layout_info = lay
        grid, self.cpu_boxes = cpu_grid(lay, px, lambda _on: self.manual_changed())
        mv.addWidget(grid)
        v.addWidget(map_card)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))
        self.show_cpu_choice()

    # ---------------------------------------------------------------- Background Jobs
    def _build_jobs_page(self, look):
        import jobs
        px = look.px
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(px(22), px(18), px(22), px(18))
        v.setSpacing(px(14))

        head = QLabel("Background Jobs")
        head.setObjectName("h1")
        v.addWidget(head)

        jcard = QFrame()
        jcard.setObjectName("card")
        jv = QVBoxLayout(jcard)
        jv.setContentsMargins(px(16), px(14), px(16), px(14))
        jv.setSpacing(px(10))
        note = QLabel("While Game Mode is on, pause these background tasks. Only tasks running at that moment are "
                      "paused, and they are resumed automatically when Game Mode turns off. All off by default.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        jv.addWidget(note)

        j = dict(self.settings.get("jobs") or {})
        self.job_search = self._toggle_row(
            jv, look, "Search indexing",
            "Pauses background file indexing (left alone if you already paused it yourself)",
            bool(j.get("search")),
            lambda on: self.set_job(search=on),
        )
        self.job_qbt = self._toggle_row(
            jv, look, "Running torrents in qBittorrent",
            "Requires Web UI on localhost with \"Bypass authentication for clients on localhost\"",
            bool(j.get("qbittorrent")),
            lambda on: self.set_job(qbittorrent=on),
        )
        v.addWidget(jcard)

        tcard = QFrame()
        tcard.setObjectName("card")
        tv = QVBoxLayout(tcard)
        tv.setContentsMargins(px(16), px(14), px(16), px(14))
        tv.setSpacing(px(8))
        h = QLabel("Scheduled user timers")
        h.setObjectName("h2")
        tv.addWidget(h)
        self.job_timers = {}
        timers = jobs.list_timers()
        if not timers:
            empty = QLabel("No user timers found.")
            empty.setObjectName("dim")
            tv.addWidget(empty)
        for tm in timers:
            sw = self._toggle_row(
                tv, look, tm["unit"],
                "Runs %s" % (tm["activates"] or "?"),
                tm["unit"] in (j.get("timers") or []),
                lambda _on: self.set_job(timers=sorted(u for u, c in self.job_timers.items() if c.isChecked())),
            )
            self.job_timers[tm["unit"]] = sw
        v.addWidget(tcard)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Benchmark
    def _build_bench_page(self, look):
        px = look.px
        page = QWidget()
        page.setObjectName("pageBody")
        v = QVBoxLayout(page)
        v.setContentsMargins(px(22), px(18), px(22), px(18))
        v.setSpacing(px(10))

        head = QLabel("Benchmark")
        head.setObjectName("h1")
        v.addWidget(head)

        lcard = QFrame()
        lcard.setObjectName("card")
        lv = QVBoxLayout(lcard)
        lv.setContentsMargins(px(14), px(12), px(14), px(12))
        lv.setSpacing(px(8))
        self.mh = QLabel("")
        self.mh.setWordWrap(True)
        self.mh.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lv.addWidget(self.mh)
        r3 = QHBoxLayout()
        self.opt = QLineEdit(mangolog.launch_option(core.logs_dir(), wrapper=core.launcher_path() + " --run"))
        self.opt.setReadOnly(True)
        r3.addWidget(self.opt, 1)
        b = QPushButton("Copy")
        b.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.opt.text()))
        r3.addWidget(b)
        b = QPushButton("Open logs folder")
        b.clicked.connect(lambda: subprocess.Popen(["xdg-open", core.logs_dir()], start_new_session=True))
        r3.addWidget(b)
        lv.addLayout(r3)
        v.addWidget(lcard)

        r5 = QHBoxLayout()
        r5.addWidget(QLabel("Game:"))
        self.game_pick = QComboBox()
        self.game_pick.currentIndexChanged.connect(lambda _i: self.show_compare())
        r5.addWidget(self.game_pick, 1)
        r5.addWidget(QLabel("Compare:"))
        self.cmp_b = QComboBox()
        self.cmp_b.setMinimumContentsLength(10)
        self.cmp_b.currentIndexChanged.connect(lambda _i: self.show_compare())
        r5.addWidget(self.cmp_b)
        r5.addWidget(QLabel("against"))
        self.cmp_a = QComboBox()
        self.cmp_a.setMinimumContentsLength(10)
        self.cmp_a.currentIndexChanged.connect(lambda _i: self.show_compare())
        r5.addWidget(self.cmp_a)
        self.guide_btn = QPushButton("Guided comparison…")
        self.guide_btn.clicked.connect(self.guide_start)
        r5.addWidget(self.guide_btn)
        v.addLayout(r5)

        r6 = QHBoxLayout()
        self.guide = QLabel("")
        self.guide.setWordWrap(True)
        r6.addWidget(self.guide, 1)
        self.guide_next = QPushButton("Set up the next run")
        self.guide_next.clicked.connect(self.guide_setup)
        r6.addWidget(self.guide_next)
        self.guide_end = QPushButton("End")
        self.guide_end.clicked.connect(self.guide_stop)
        r6.addWidget(self.guide_end)
        v.addLayout(r6)

        self.cmp = QLabel("")
        self.cmp.setWordWrap(True)
        self.cmp.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.cmp)

        self.tbl = QTableWidget(0, len(COLS))
        self.tbl.setHorizontalHeaderLabels(COLS)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self.menu)
        self.tbl.itemSelectionChanged.connect(self.show_chart)
        v.addWidget(self.tbl, 1)

        self.chart = FrameChart(look)
        v.addWidget(self.chart)

        r4 = QHBoxLayout()
        b = QPushButton("Add a result…")
        b.clicked.connect(self.add_manual)
        r4.addWidget(b)
        b = QPushButton("Remove")
        b.clicked.connect(self.remove_sel)
        r4.addWidget(b)
        r4.addStretch(1)
        hint = QLabel("Right-click a run to mark it Game Mode or Normal (* = marked by hand)")
        hint.setObjectName("dim")
        r4.addWidget(hint)
        v.addLayout(r4)
        self.stack.addWidget(page)

    def set_job(self, **kw):
        j = dict(self.settings.get("jobs") or {})
        j.update(kw)
        self.save(jobs=j)

    def set_cpu_mode(self, mode):
        if mode == "manual" and not (self.settings.get("manual_game") or {}).get(self.layout_info.machine_key()):
            mg = dict(self.settings.get("manual_game") or {})
            mg[self.layout_info.machine_key()] = sorted(core.topo.auto(self.layout_info).game)
            self.settings["manual_game"] = mg
        self.save(cpu_mode=mode, manual_game=self.settings.get("manual_game") or {})
        self.show_cpu_choice()

    def manual_changed(self):
        if getattr(self, "_cpu_sync", False) or self.settings.get("cpu_mode") != "manual":
            return
        game = set()
        for c, cb in self.cpu_boxes.items():
            if cb.isChecked():
                game |= c
        mg = dict(self.settings.get("manual_game") or {})
        mg[self.layout_info.machine_key()] = sorted(game)
        self.save(manual_game=mg)
        self.show_cpu_choice()

    def show_cpu_choice(self):
        t = core.cpu_choice(self.settings)
        if self.settings.get("cpu_mode") == "manual" and t.layout:
            shown = core.topo.manual_game(self.settings, t.layout)
        else:
            shown = t.game if t.game != t.cpus else set()
        self._cpu_sync = True
        for c, cb in self.cpu_boxes.items():
            cb.setChecked(bool(c & shown))
            cb.setEnabled(self.settings.get("cpu_mode") == "manual")
            if not t.split:
                cb.set_role("shared")
            elif c <= t.game:
                cb.set_role("game")
            elif c <= t.low:
                cb.set_role("low")
            else:
                cb.set_role("rest")
        self._cpu_sync = False
        line = t.reason
        if t.split:
            line += ". Lower priority apps: CPUs %s." % core.topo.span(t.low)
        if t.layout and t.layout.x3d_mode and t.kind != "x3d":
            line += " V-cache driver mode: %s (read only)." % t.layout.x3d_mode
        self.cpu_reason.setText(line)
        if t.split:
            self.cpu_line.setText("CPUs: %s / %s" % (core.topo.span(t.game), core.topo.span(t.rest)))
        else:
            self.cpu_line.setText("CPUs: " + ("Off" if t.kind == "off" else "Shared"))
        self.cpu_line.setMinimumWidth(self.cpu_line.sizeHint().width())

    @staticmethod
    def span(cpus):
        s = sorted(cpus)
        return "%d–%d" % (s[0], s[-1]) if s else "–"

    # ---------------------------------------------------------------- settings / plan
    def save(self, **kw):
        cur = core.read_settings()
        cur.update(kw)
        self.settings = cur
        core.write_settings(self.settings)

    def sync_outside(self):
        """A setting changed from outside (--set): show it."""
        mode = core.read_settings().get("cpu_mode")
        if mode != self.settings.get("cpu_mode") and hasattr(self, "cpu_mode"):
            self.settings["cpu_mode"] = mode
            self.cpu_mode.blockSignals(True)
            self.cpu_mode.setCurrentIndex(max(0, self.cpu_mode.findData(mode)))
            self.cpu_mode.blockSignals(False)
            self.show_cpu_choice()

    def _app_pills(self, a, frozen_keys, lowered_keys):
        pills = []
        if a["key"] in frozen_keys:
            pills.append(("Frozen", "game_fg", "game_fill", "game_border"))
        elif a["key"] in lowered_keys:
            pills.append(("Lowered", "low_fg", "low_fill", "low_border"))
        busy = a.get("busy") or ""
        if busy:
            tag = "Audio active" if "sound" in busy else (
                "Using mic" if "microphone" in busy else (
                    "Clipboard" if "clipboard" in busy else busy.capitalize()))
            pills.append((tag, "ok_fg", "ok_bg", "game_border"))
        elif a.get("note") == "downloads":
            pills.append(("Downloading", "bg_fg", "bg_fill", "bg_border"))
        elif a.get("note"):
            pills.append(("Protected", "bg_fg", "bg_fill", "bg_border"))
        if a.get("background"):
            pills.append(("Background", "bg_fg", "bg_fill", "bg_border"))
        return pills

    def refresh_plan(self):
        self.plan = core.plan(self.settings)
        st = core.read_state()
        frozen_keys = set(st.get("apps", [])) if st.get("on") else set()
        lowered_keys = set(st.get("lowered", [])) if st.get("on") else set()
        self.list.setRowCount(0)
        self.combos = {}
        rows = self.plan["apps"]
        if not rows:
            self.list.setRowCount(1)
            it = QTableWidgetItem("No other apps are open.")
            it.setData(Qt.ItemDataRole.UserRole, None)
            self.list.setItem(0, 0, it)
            return
        self.list.setRowCount(len(rows))
        icon_px = self.look.px(24)
        for i, a in enumerate(rows):
            pm = app_pixmap(a, icon_px, self.look)
            it = QTableWidgetItem(QIcon(pm), a["name"])
            it.setToolTip(a["title"] or a["name"])
            sub_parts = [_proc_count_text(len(a["pids"]))]
            if a.get("busy"):
                sub_parts.append("left running: " + a["busy"])
            elif a.get("note"):
                sub_parts.append(a["note"])
            elif a.get("background"):
                sub_parts.append("running in background")
            it.setData(Qt.ItemDataRole.UserRole, {
                "subtitle": " · ".join(sub_parts),
                "pills": self._app_pills(a, frozen_keys, lowered_keys),
            })
            self.list.setItem(i, 0, it)
            cb = QComboBox()
            for t in core.tiers.TIERS:
                cb.addItem(core.tiers.LABEL[t], t)
            cb.setCurrentIndex(core.tiers.TIERS.index(self.plan["tiers"][a["key"]]))
            cb.setMinimumWidth(cb.sizeHint().width() + self.look.px(10))
            cb.currentIndexChanged.connect(lambda _i, k=a["key"], c=cb: self.set_tier(k, c.currentData()))
            self.list.setCellWidget(i, 1, cb)
            self.combos[a["key"]] = cb

    def set_auto(self, on):
        import auto
        r = auto.enable(on)
        if r.get("dry_run"):
            self.auto.blockSignals(True)
            self.auto.setChecked(not on)
            self.auto.blockSignals(False)
            self.guard.setVisible(True)
            self.guard.setText(r.get("say", ""))
            return
        self.settings["auto_on"] = bool(on)

    def set_tier(self, key, tier):
        t = dict(self.settings.get("tiers") or {})
        default = next((a["default_tier"] for a in self.plan["apps"] if a["key"] == key), None)
        if tier == default:
            t.pop(key, None)
        else:
            t[key] = tier
        self.save(tiers=t)
        self.plan["tiers"][key] = tier

    # ---------------------------------------------------------------- switch
    def _open_syscheck(self):
        if not core.may_act():
            return
        cmd = core._syscheck_cmd()
        if cmd:
            try:
                subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

    def _show_preflight(self, pf):
        items = ((pf or {}).get("critical") or []) + ((pf or {}).get("advisories") or [])
        if not items:
            self.preflight_banner.setVisible(False)
            return
        msg = "System Check pre-flight advisory: " + "; ".join(it.get("title", "") for it in items[:2] if it.get("title"))
        self.preflight_lbl.setText(msg)
        self.preflight_btn.setVisible(bool(core._syscheck_cmd()))
        self.preflight_banner.setVisible(True)

    def flip(self):
        if core.read_state().get("on"):
            r = core.off()
            self.preflight_banner.setVisible(False)
        else:
            self.refresh_plan()
            r = core.on(self.settings)
            if r.get("on"):
                front.start_watcher()
            self._show_preflight(r.get("preflight"))
        self.guard.setVisible(bool(r.get("dry_run")))
        self.guard.setText(r.get("say", "") if r.get("dry_run") else "")
        self.poll()
        self.refresh_plan()

    def poll(self):
        if not self.isVisible() or self.isMinimized():
            return
        st = core.read_state()
        self.sync_outside()
        on = bool(st.get("on"))
        self.switch.setChecked(on)
        self.switch.setText("On" if on else "Off")
        self.switch_lbl.setText("On" if on else "Off")
        self.hero_title.setText("Game Mode is On" if on else "Game Mode is Off")
        game = bool(core.game_pids())
        self.game_chip.setText("Game running" if game else "No game running")
        self.game_chip.setObjectName("chipGameOn" if game else "chip")
        self.game_chip.style().unpolish(self.game_chip)
        self.game_chip.style().polish(self.game_chip)
        self.game_chip.setMinimumWidth(self.game_chip.sizeHint().width())

        if on:
            since = time.strftime("%H:%M", time.localtime(st.get("since") or time.time()))
            nfrozen = len(st.get("apps", []))
            parts = [
                "On since %s" % since,
                "%d %s frozen" % (nfrozen, "app" if nfrozen == 1 else "apps"),
            ]
            if st.get("lowered"):
                parts.append("%d lowered" % len(st["lowered"]))
            if st.get("split"):
                parts.append("game on CPUs %s" % core.topo.span(st.get("game_cpus") or []))
            if st.get("kept"):
                parts.append("left running: " + ", ".join("%s (%s)" % kv for kv in sorted(st["kept"].items())))
            if not core.watcher_alive(st) and time.time() - (st.get("since") or 0) > 5 and core.may_act():
                front.start_watcher()
        else:
            parts = ["Off · everything runs normally"]
        parts.append("game running" if game else "no game running")
        self.state_text.setText(" · ".join(parts))

        if not core.may_act():
            self.guard.setVisible(True)
            self.guard.setText(f"Started from an {core.automation.label()}: the switch only plans, nothing is frozen or moved.")
        self.mh.setText(
            ("MangoHud is installed. " if mangohud_installed() else
             "MangoHud is NOT installed yet (sudo apt install --no-install-recommends mangohud): without it no frame log is written. ")
            + "Put this in a game's Steam launch options (Properties > General): Game Mode turns on "
              "with the game and off when it ends. In the game, Shift+F2 records 60 s of frame "
              "times into the logs folder; each run is marked with the mode that was on when it "
              "started.")
        self.load_runs()

    # ---------------------------------------------------------------- runs
    def load_runs(self, force=False):
        folder = core.logs_dir()
        try:
            sig = tuple(sorted((n, os.path.getmtime(os.path.join(folder, n))) for n in os.listdir(folder)))
        except OSError:
            sig = ()
        if sig == self._runs_sig and not force:
            return
        self._runs_sig = sig
        rs = mangolog.runs(folder, core.mode_at)
        self.runs = rs
        self.tbl.setRowCount(len(rs))
        for i, r in enumerate(rs):
            vals = [time.strftime("%d.%m %H:%M:%S", time.localtime(r["t"])), r["game"],
                    mangolog.label_title(r.get("label") or r["mode"]) + ("" if r["auto"] else " *"),
                    fmt_num(r["avg_fps"]), fmt_num(r["low1_fps"]), fmt_num(r["low01_fps"]),
                    fmt_num(r["worst_ms"]), "–" if r["stutters"] is None else str(r["stutters"]),
                    "–" if r["seconds"] is None else "%s s" % fmt_num(r["seconds"], 0),
                    r["source"] + (": " + r["note"] if r.get("note") else "")]
            for j, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if 3 <= j <= 8:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if j == 0:
                    it.setData(Qt.ItemDataRole.UserRole, r["id"])
                self.tbl.setItem(i, j, it)
        cur = self.game_pick.currentData()
        self.game_pick.blockSignals(True)
        self.game_pick.clear()
        gl = mangolog.games(rs)
        for g, n in gl:
            self.game_pick.addItem("%s (%d runs)" % (g, n), g)
        self.game_pick.addItem("All games together", "*")
        idx = self.game_pick.findData(cur) if cur else -1
        self.game_pick.setCurrentIndex(idx if idx >= 0 else 0)
        self.game_pick.blockSignals(False)
        self.fill_label_pickers()
        self.show_compare()

    def fill_label_pickers(self):
        g = self.game_pick.currentData()
        labs = mangolog.labels(self.runs, None if g in (None, "*") else g)
        for box, default in ((self.cmp_a, "normal"), (self.cmp_b, "game")):
            cur = box.currentData() or default
            box.blockSignals(True)
            box.clear()
            for lab, n in labs:
                box.addItem("%s (%d)" % (mangolog.label_title(lab), n), lab)
            i = box.findData(cur)
            box.setCurrentIndex(i if i >= 0 else max(0, box.findData(default)))
            box.blockSignals(False)

    VERDICT = {"better": "better", "worse": "worse", "noise": "within noise",
               "more runs": "needs 2+ runs of each"}
    NAMES = (("avg_fps", "Average FPS"), ("low1_fps", "1 % low"), ("low01_fps", "0.1 % low"),
             ("worst_ms", "Worst frame (ms)"), ("stutters", "Stutters"))

    def show_compare(self):
        g = self.game_pick.currentData()
        a = self.cmp_a.currentData() or "normal"
        b = self.cmp_b.currentData() or "game"
        c = mangolog.compare(self.runs, None if g in (None, "*") else g, a, b)
        n = c["counts"]
        ta, tb = mangolog.label_title(a), mangolog.label_title(b)
        self.update_guide()
        if a == b:
            self.cmp.setText("<b>Runs</b>: pick two different labels to compare.")
            return
        if not (n[a] and n[b]):
            self.cmp.setText("<b>Runs</b>: a comparison needs %s runs and %s runs of the same "
                             "game (now %d %s, %d %s)." % (tb, ta, n[b], tb, n[a], ta))
            return
        rows = []
        for f, label in self.NAMES:
            sp = c["spread"]

            def cell(lab):
                m = c["groups"][lab][f]
                if m is None:
                    return "–"
                return fmt_num(m) + ("" if sp[lab][f] is None else " ± %s" % fmt_num(sp[lab][f]))

            rows.append("<tr><td>%s</td><td align=right>%s</td><td align=right>%s</td><td align=right>%s</td>"
                        "<td>&nbsp;%s</td></tr>" % (label, cell(a), cell(b),
                                                   fmt_change(c["change"][f]), self.VERDICT[c["verdict"][f]]))
        esc = lambda x: x.replace("&", "&amp;").replace("<", "&lt;")
        self.cmp.setText(
            "<b>%s against %s</b>%s: %d %s and %d %s runs (mean ± spread)"
            "<table cellspacing=6><tr><th></th><th>%s</th><th>%s</th><th>Change</th><th></th></tr>%s</table>"
            "\"within noise\": the difference is smaller than the runs' own scatter; more runs make it clearer."
            % (esc(tb), esc(ta), "" if g in (None, "*") else " in " + esc(g), n[b], esc(tb), n[a], esc(ta),
               esc(ta), esc(tb), "".join(rows)))

    # ---------------------------------------------------------------- guided comparison
    def guide_start(self):
        games = [g for g, _n in mangolog.games(self.runs)]
        d = QDialog(self)
        d.setWindowTitle("Guided comparison")
        f = QFormLayout(d)
        game = QComboBox()
        game.setEditable(True)
        game.addItems(games)
        per = QSpinBox()
        per.setRange(2, 10)
        per.setValue(3)
        f.addRow(QLabel("Runs alternate between Normal and Game Mode. Play the same scene or benchmark "
                        "each time and record each run with Shift+F2."))
        f.addRow("Game (as in the log names):", game)
        f.addRow("Runs of each mode:", per)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        self._guide_dialog = d
        if d.exec() and game.currentText().strip():
            self.guide_begin(game.currentText().strip(), per.value())

    def guide_begin(self, game, per_mode):
        self.save(bench={"game": game, "per_mode": int(per_mode), "since": time.time()})
        self.update_guide()

    def guide_stop(self):
        self.save(bench=None)
        self.update_guide()

    def guide_setup(self):
        """Puts Game Mode in the mode the next run needs."""
        nxt = core.bench_next(self.runs)
        if nxt is None:
            return
        on = bool(core.read_state().get("on"))
        if nxt == "game" and not on:
            r = core.on(self.settings)
            if r.get("on"):
                front.start_watcher()
        elif nxt == "normal" and on:
            core.off("guided comparison: a Normal run")
        self.poll()

    def update_guide(self):
        b = self.settings.get("bench")
        active = bool(b)
        self.guide_next.setVisible(active)
        self.guide_end.setVisible(active)
        self.guide.setVisible(active)
        if not active:
            self.guide.setText("")
            return
        nxt = core.bench_next(self.runs)
        rs = [r for r in self.runs if r["game"] == b["game"] and r["t"] >= b["since"] and r["source"] == "log"]
        done = {m: sum(1 for r in rs if (r.get("label") or r["mode"]) == m) for m in ("normal", "game")}
        if nxt is None:
            self.guide.setText("<b>Guided comparison of %s done</b>: %d Normal and %d Game Mode runs. "
                               "The result is below." % (b["game"], done["normal"], done["game"]))
            self.guide_next.setVisible(False)
            i = self.game_pick.findData(b["game"])
            if i >= 0 and self.game_pick.currentIndex() != i:
                self.game_pick.setCurrentIndex(i)
            return
        self.guide.setText("<b>Guided comparison of %s</b>: next run <b>%s</b> (Normal %d of %d, Game Mode %d of %d). "
                           "Set it up, play the same scene, press Shift+F2." % (
                               b["game"], "Game Mode" if nxt == "game" else "Normal",
                               done["normal"], b["per_mode"], done["game"], b["per_mode"]))

    def show_chart(self):
        rid = self.selected_id()
        run = next((r for r in self.runs if r["id"] == rid), None)
        self.chart.set_run(run, mangolog.frames_of(run) if run else [])

    def selected_id(self):
        r = self.tbl.currentRow()
        if r < 0:
            return None
        it = self.tbl.item(r, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def menu(self, pos):
        rid = self.selected_id()
        if not rid:
            return
        m = QMenu(self)
        m.addAction("Mark as Game Mode", lambda: self.relabel(rid, "game"))
        m.addAction("Mark as Normal", lambda: self.relabel(rid, "normal"))
        m.addAction("Label…", lambda: self.ask_label(rid))
        if not rid.startswith("manual-"):
            m.addAction("Back to automatic", lambda: self.relabel(rid, None))
        m.addSeparator()
        m.addAction("Remove", self.remove_sel)
        m.exec(self.tbl.viewport().mapToGlobal(pos))

    def free_labels(self):
        return [lab for lab, _n in mangolog.labels(self.runs) if lab not in mangolog.BUILTIN]

    def ask_label(self, rid):
        run = next((r for r in self.runs if r["id"] == rid), None)
        cur = mangolog.label_title(run.get("label")) if run else ""
        items = [cur] + [x for x in self.free_labels() if x != cur]
        text, ok = QInputDialog.getItem(self, "Label the run",
                                        "Label (for example: cap 156, V-Sync on, power 200 W):", items, 0, True)
        if ok and mangolog.clean_label(text):
            self.relabel(rid, text)

    def relabel(self, rid, mode):
        if rid.startswith("manual-"):
            if mode:
                mangolog.set_manual_label(core.logs_dir(), rid, mode)
        else:
            mangolog.set_label(core.logs_dir(), rid, mode)
        self.load_runs(force=True)

    def remove_sel(self):
        rid = self.selected_id()
        if rid:
            mangolog.remove(core.logs_dir(), rid)
            self.load_runs(force=True)

    def add_manual(self):
        d = Manual(self, self.look, "game" if core.read_state().get("on") else "normal",
                   [g for g, _n in mangolog.games(self.runs)], self.free_labels())
        if d.exec():
            mode, avg, low, note, game = d.values()
            mangolog.add_manual(core.logs_dir(), mode, avg, low, note, game, label=d.label_text())
            self.load_runs(force=True)

    def status(self):
        st = core.status()
        st.update({"visible": self.isVisible(), "rows": self.tbl.rowCount(),
                   "listed_apps": [a["key"] for a in (self.plan or {}).get("apps", [])]})
        return st


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())

    def restyle(c, m):
        use(m)
        app.setStyleSheet(look.qss())

    app._gm_follow = qmode.follow(app, restyle, which="apps", colours=table)
    app.setWindowIcon(app_icon())
    return app, open_window(look)


PLACE_APP = "nfua/" + core.ID            # ~/.config/nfua/gamemode (core.config_dir()), as config.path takes it


def open_window(look):
    """The Game Mode window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/gamemode/windows.json, key "main"; the first time centred on the pointer's screen)."""
    from nfua_common.qt import winstate as qws
    win = Win(look)
    win.saver = qws.remember(win, PLACE_APP, "main", default=(win.width(), win.height()))
    return win


def main():
    import json
    scale.qt_scaling_off(APP)
    if instance.ask(SOCK, "SHOW"):
        return 0
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1
    app, win = build()

    def command(line, pid):
        if line == "SHOW":
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line == "STATUS":
            return json.dumps(win.status())
        if line == "QUIT":
            return "OK", app.quit
        return None

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    rc = app.exec()
    os._exit(rc)
