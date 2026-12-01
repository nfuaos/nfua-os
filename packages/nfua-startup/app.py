"""NFUA Startup window: dark/light look, hard-pixel fonts, real PSS memory, profiles & live actions."""

import contextlib
import os
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLineEdit, QPushButton,
                             QScrollArea, QSizePolicy, QSplitter, QVBoxLayout, QWidget)

import wire  # noqa: F401  (finds the library)
import catalog
from crisp import CrispLabel, draw_text, text_width

HERE = os.path.dirname(os.path.abspath(__file__))

# Every interface colour, one pair per role: (dark, light). Dark = the look before the
# shell-wide switch existed; light = the shell's light app look. The C_* QColors below are
# changed IN PLACE by restyle(), so code that holds them (paint code, label lists) follows.
PAIRS = {
    "bg":            ("#202020", "#ffffff"),   # list area
    "pane":          ("#191919", "#f3f3f3"),   # details pane & top bars
    "title":         ("#2b2b2b", "#f0f0f0"),   # header strip
    "bar":           ("#2b2b2b", "#f0f0f0"),   # bottom button bar
    "dialog":        ("#2b2b2b", "#f0f0f0"),
    "window":        ("#202020", "#f0f0f0"),   # plain widgets
    "text":          ("#ffffff", "#000000"),
    "dim":           ("#a6a6a6", "#575757"),
    "dim2":          ("#8a8a8a", "#5f5f5f"),
    "line":          ("#3a3a3a", "#d7d7d7"),
    "hover":         ("#2d2d2d", "#e5f3ff"),
    "sel":           ("#3a3a3a", "#cce8ff"),
    "sel_unfocused": ("#303030", "#d9d9d9"),
    "accent":        ("#0078d7", "#0078d7"),
    "green":         ("#6ccb5f", "#107c10"),
    "amber":         ("#f2c94c", "#8a5100"),
    "red":           ("#ff6b6b", "#c42b1c"),
    "heading":       ("#5fb2f2", "#0063b1"),   # group headings, "pending" tags
    "other_desktop": ("#8a8a8a", "#5f5f5f"),
    "not_running":   ("#6d6d6d", "#8a8a8a"),   # status dot only
    # check box / toggle switch
    "check_off":        ("#c8c8c8", "#333333"),
    "check_off_hover":  ("#ffffff", "#000000"),
    "check_disabled":   ("#5a5a5a", "#c6c6c6"),
    "check_fill_dis":   ("#4d4d4d", "#cccccc"),
    "check_tick":       ("#ffffff", "#ffffff"),
    "check_tick_dis":   ("#9a9a9a", "#ffffff"),
    "toggle_knob":      ("#ffffff", "#ffffff"),
    "toggle_off_knob":  ("#c8c8c8", "#444444"),
    # buttons
    "button":           ("#333333", "#e1e1e1"),
    "button_hover":     ("#3d3d3d", "#e5f1fb"),
    "button_down":      ("#666666", "#cce4f7"),
    "button_border":    ("#9b9b9b", "#adadad"),
    "button_border_hover": ("#d6d6d6", "#0078d7"),
    "button_border_dis": ("#555555", "#bfbfbf"),
    "button_focus":     ("#ffffff", "#000000"),
    "button_text_dis":  ("#6d6d6d", "#838383"),
    "primary_text":     ("#ffffff", "#ffffff"),
    "primary_hover":    ("#1a86d9", "#1a86d9"),
    "primary_down":     ("#005a9e", "#005a9e"),
    "primary_border_hover": ("#5aa9e6", "#005a9e"),
    # pills, inputs, badges
    "input_bg":         ("#181818", "#ffffff"),
    "input_border":     ("#4a4a4a", "#adadad"),
    "pill_bg":          ("#2b2b2b", "#e6e6e6"),
    "pill_hover":       ("#383838", "#d8e9f9"),
    "pill_border":      ("#484848", "#bdbdbd"),
    "badge_low_bg":     ("#1b3524", "#e3f4e6"),
    "badge_low_fg":     ("#7ce374", "#0e6b0e"),
    "badge_med_bg":     ("#392e15", "#fff1d0"),
    "badge_med_fg":     ("#f5cf58", "#7a4900"),
    "badge_high_bg":    ("#3f1d1d", "#fde3e1"),
    "badge_high_fg":    ("#ff8585", "#a92014"),
    "badge_info_bg":    ("#1c2e40", "#e3effb"),
    "badge_info_fg":    ("#75bdf8", "#00559b"),
    # style sheet
    "tooltip":          ("#2b2b2b", "#ffffff"),
    "tooltip_border":   ("#767676", "#767676"),
    "scroll_track":     ("#171717", "#f0f0f0"),
    "scroll_handle":    ("#4d4d4d", "#cdcdcd"),
    "scroll_handle_hover": ("#7a7a7a", "#a6a6a6"),
    "splitter":         ("#2b2b2b", "#d7d7d7"),
    # login-check banner
    "banner":           ("#3b3420", "#fff4ce"),
    "banner_text":      ("#ffffff", "#000000"),
}
MODE = {"now": "dark"}


def colours(mode="dark"):
    """{role: '#rrggbb'} of one mode."""
    i = 1 if mode == "light" else 0
    return {k: v[i] for k, v in PAIRS.items()}


C = {k: QColor(v[0]) for k, v in PAIRS.items()}      # the table in force (QColors, changed in place)
C_BG, C_PANE, C_TITLE, C_TEXT = C["bg"], C["pane"], C["title"], C["text"]
C_DIM, C_DIM2, C_LINE, C_HOVER, C_SEL = C["dim"], C["dim2"], C["line"], C["hover"], C["sel"]
C_ACCENT, C_GREEN, C_AMBER, C_RED = C["accent"], C["green"], C["amber"], C["red"]

STYLE_T = """
QWidget { background:%(window)s; color:%(text)s; }
QToolTip { background:%(tooltip)s; color:%(text)s; border:1px solid %(tooltip_border)s; padding:2px 4px; }
QScrollArea { border:none; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
QSplitter::handle { background:%(splitter)s; }
QDialog { background:%(dialog)s; }
QLineEdit { background:%(input_bg)s; color:%(text)s; border:1px solid %(input_border)s; border-radius:4px; padding:3px 8px; }
QLineEdit:focus { border:1px solid %(accent)s; }
QComboBox { background:%(pill_bg)s; color:%(text)s; border:1px solid %(pill_border)s; border-radius:4px; padding:3px 8px; }
QComboBox:hover { border:1px solid %(button_border_hover)s; }
QComboBox QAbstractItemView { background:%(dialog)s; color:%(text)s; border:1px solid %(line)s; selection-background-color:%(sel)s; selection-color:%(text)s; }
"""


def style_sheet(mode="dark"):
    return STYLE_T % colours(mode)


STYLE = style_sheet("dark")

_styled = []          # (weakref to a label, role QColor) whose style sheet carries a colour


def style_label(lb, color):
    """A transparent label in a table colour; restyle() sets it again after a mode change."""
    import weakref
    lb.setStyleSheet(f"background:transparent; color:{QColor(color).name()};")
    if any(color is v for v in C.values()):
        _styled.append((weakref.ref(lb), color))


def restyle(_lib_colours=None, mode="dark"):
    """THE one place that applies a mode: table, style sheet, labels, open windows."""
    MODE["now"] = mode
    for k, v in colours(mode).items():
        C[k].setRgb(QColor(v).rgb())
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(style_sheet(mode))
    alive = []
    for ref, col in _styled:
        lb = ref()
        try:
            if lb is not None:
                lb.setStyleSheet(f"background:transparent; color:{col.name()};")
                alive.append((ref, col))
        except RuntimeError:          # the C++ widget is gone
            pass
    _styled[:] = alive
    if app is not None:
        for w in app.topLevelWidgets():
            if hasattr(w, "on_theme"):
                w.on_theme()
            w.update()
            for ch in w.findChildren(QWidget):
                ch.update()


def follow_theme(app):
    """Follow the shell-wide app mode (the shell's theme.json, key "apps"), live."""
    from nfua_common.qt import mode as qmode
    return qmode.follow(app, restyle, which="apps")


# ------------------------------------------------------------------ symbols (the shared System UI Line slots)
G_INFO = 0xE946                     # an old icon-font code point: assets.slot_for_code() names its slot


def admin_shield_pixmap(size, dpr=1.0):
    """The "needs admin rights" marker at SIZE logical px for a device of DPR: the library's shared
    slot symbol.admin-shield (nfua_common 0.2.11, the user's NFUA shield), the exact PNG of the device
    size when the set has it."""
    from nfua_common.qt import assets as qassets
    return qassets.admin_shield_icon().pixmap(QSize(size, size), dpr)


def draw_admin_shield(p, cx, cy, size):
    """The admin shield centred on (cx, cy), SIZE logical px."""
    dev = p.device()
    pm = admin_shield_pixmap(size, dev.devicePixelRatioF() if dev is not None else 1.0)
    p.drawPixmap(QRect(int(round(cx - size / 2)), int(round(cy - size / 2)), size, size), pm)


def draw_glyph(p, code, cx, cy, size, color):
    """The symbol that replaces icon-font glyph CODE (nfua_common 0.2.13: the user's System UI Line set as
    shared slots, a modern stand-in for a gap), SIZE logical px centred on (cx, cy), tinted COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


def draw_toggle(p, rc, checked, enabled=True, hover=False):
    """Modern pill toggle switch matching Settings / Game Mode."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = rc.height() / 2.0
    rf = QRectF(rc.x() + 0.5, rc.y() + 0.5, rc.width() - 1.0, rc.height() - 1.0)
    if checked:
        fill = C["primary_hover"] if (hover and enabled) else (C_ACCENT if enabled else C["check_fill_dis"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(rf, r, r)
        knob_d = rc.height() - 6
        kx = rc.right() - knob_d - 2.5
        ky = rc.y() + 3.0
        p.setBrush(C["toggle_knob"] if enabled else C["check_tick_dis"])
        p.drawEllipse(QRectF(kx, ky, knob_d, knob_d))
    else:
        border = C["check_off_hover"] if (hover and enabled) else (C["check_off"] if enabled else C["check_disabled"])
        p.setPen(QPen(border, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rf, r, r)
        knob_d = rc.height() - 6
        kx = rc.x() + 3.5
        ky = rc.y() + 3.0
        knob_col = C["check_off_hover"] if (hover and enabled) else (C["toggle_off_knob"] if enabled else C["check_disabled"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob_col)
        p.drawEllipse(QRectF(kx, ky, knob_d, knob_d))
    p.restore()


# Backwards-compatible alias
draw_check = draw_toggle


def fmt_mem(b):
    if b is None:
        return ""
    if b >= 1024 ** 3:
        return f"{b / 1024 ** 3:.1f} GB"
    return f"{b / 1024 ** 2:.0f} MB"


def fmt_ms(ms):
    if ms is None:
        return ""
    return f"{ms / 1000:.2f} s" if ms >= 1000 else f"{ms:.0f} ms"


def app_icon():
    """The app icon (slot autorunstuner.app): the user's set picture carried in icons/app (appicon.py)."""
    import appicon
    return appicon.qicon()


# ======================================================================================= buttons
class CrispButton(QPushButton):
    def __init__(self, text, parent=None, primary=False, compact=False):
        super().__init__(text, parent)
        self.primary = primary
        self.compact = compact
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setMinimumHeight(24 if compact else 26)

    def sizeHint(self):
        pad = 22 if self.compact else 30
        min_w = 56 if self.compact else 80
        w = int(text_width(self.text(), self.font(), self)) + pad
        return QSize(max(min_w, w), 24 if self.compact else 26)

    def paintEvent(self, ev):
        p = QPainter(self)
        r = self.rect()
        en = self.isEnabled()
        down = self.isDown()
        hover = self.underMouse() and en
        bg = C["button_down"] if down else C["button_hover"] if hover else C["button"]
        if self.primary and en:
            bg = C["primary_down"] if down else C["primary_hover"] if hover else C_ACCENT
        p.fillRect(r, bg)
        border = C["button_border_dis"] if not en else C["button_border_hover"] if hover else C["button_border"]
        if self.primary and en:
            border = C["primary_border_hover"] if hover else C_ACCENT
        if self.hasFocus() and en:
            border = C["button_focus"]
        for (x, y, w, h) in ((0, 0, r.width(), 1), (0, r.height() - 1, r.width(), 1),
                             (0, 0, 1, r.height()), (r.width() - 1, 0, 1, r.height())):
            p.fillRect(x, y, w, h, border)
        draw_text(p, r, Qt.AlignmentFlag.AlignCenter, self.text(),
                  (C["primary_text"] if self.primary else C_TEXT) if en else C["button_text_dis"], self.font())
        p.end()


class PillButton(QPushButton):
    """Compact rounded pill button for segmented Profile bar and Filter bar."""

    def __init__(self, text, parent=None, checkable=True):
        super().__init__(text, parent)
        self.setCheckable(checkable)
        self.recommended = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(24)

    def sizeHint(self):
        extra = 10 if self.recommended else 0
        w = int(text_width(self.text(), self.font(), self)) + 20 + extra
        return QSize(max(38, w), 24)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        en = self.isEnabled()
        checked = self.isChecked()
        down = self.isDown()
        hover = self.underMouse() and en
        if checked and en:
            bg = C["primary_down"] if down else C["primary_hover"] if hover else C_ACCENT
            border = bg
            fg = C["primary_text"]
        else:
            bg = C["button_down"] if down else C["pill_hover"] if hover else C["pill_bg"]
            border = C["button_border_hover"] if hover else C["pill_border"]
            fg = C_TEXT if en else C["button_text_dis"]
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 11.5, 11.5)
        txt_r = self.rect()
        if self.recommended:
            dot_col = C["primary_text"] if checked and en else C_GREEN
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_col)
            p.drawEllipse(QPointF(self.rect().right() - 9, self.rect().center().y() + 0.5), 2.5, 2.5)
            txt_r = txt_r.adjusted(0, 0, -8, 0)
        draw_text(p, txt_r, Qt.AlignmentFlag.AlignCenter, self.text(), fg, self.font())
        p.end()


# ======================================================================================= list
class ItemList(QWidget):
    """Collapsible groups of rows: pill toggle, name, description; status and PSS RAM badge on the right."""
    selected = pyqtSignal(str)
    toggled = pyqtSignal(str, bool)
    ROW = 48
    HEAD = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.items = []
        self.status = {}
        self.state = {}          # id -> checked in the UI
        self.saved = {}          # id -> state on disk
        self.search_query = ""
        self.filter_mode = "all"   # all | enabled | running | heaviest
        self.sort_mode = "category"  # category | ram | name
        self.collapsed = set()     # collapsed group names
        self.visible_items = []
        self.layout_rows = []    # (kind, y, h, payload)
        self.sel = None
        self.hover = None
        self.hover_head = None
        self.small = QFont(self.font())
        self.small.setPointSizeF(8.5)
        self.bold = QFont(self.font())
        self.bold.setBold(True)
        self.headf = QFont(self.font())
        self.headf.setPointSizeF(10)
        self.badgef = QFont(self.font())
        self.badgef.setPointSizeF(8.2)
        self.badgef.setBold(True)

    def set_data(self, items, status, state, saved):
        self.items, self.status, self.state, self.saved = items, status, state, saved
        self._relayout()
        self._ensure_valid_selection()
        self.update()

    def set_filters(self, search_query=None, filter_mode=None, sort_mode=None):
        if search_query is not None:
            self.search_query = search_query.strip().lower()
        if filter_mode is not None:
            self.filter_mode = filter_mode
        if sort_mode is not None:
            self.sort_mode = sort_mode
        self._relayout()
        self._ensure_valid_selection()
        self.update()

    def _ensure_valid_selection(self):
        row_ids = [p["id"] for k, _y, _h, p in self.layout_rows if k == "row"]
        if not row_ids:
            return
        if self.sel not in row_ids:
            self.sel = row_ids[0]
            self.selected.emit(self.sel)

    def item_pss(self, iid):
        st = self.status.get(iid, {})
        return sum(pi.get("pss", pi.get("rss", 0)) for pi in st.get("pids", []))

    def group_pss(self, group_name):
        return sum(self.item_pss(it["id"]) for it in self.items if it["group"] == group_name)

    def is_collapsed(self, group_name):
        return group_name in self.collapsed

    def toggle_group(self, group_name):
        if group_name in self.collapsed:
            self.collapsed.remove(group_name)
        else:
            self.collapsed.add(group_name)
        self._relayout()
        self._ensure_valid_selection()
        self.update()

    def _matches(self, it):
        st = self.status.get(it["id"], {})
        if self.filter_mode == "enabled" and not self.state.get(it["id"]):
            return False
        if self.filter_mode == "running" and not (st.get("pids") or st.get("active") == "active"):
            return False
        if self.filter_mode == "heaviest" and self.item_pss(it["id"]) <= 0:
            return False
        if self.search_query:
            hay = " ".join((
                it.get("name", ""),
                it.get("id", ""),
                it.get("desc", ""),
                it.get("group", ""),
                it.get("owner", ""),
                it.get("unit", ""),
                os.path.basename(it.get("file", "")),
            )).lower()
            if self.search_query not in hay:
                return False
        return True

    def _relayout(self):
        filtered = [it for it in self.items if self._matches(it)]
        if self.filter_mode == "heaviest" and not filtered and not self.search_query:
            # If nothing is running yet (e.g. cold test), keep empty list cleanly
            filtered = []
        self.visible_items = filtered
        rows = []
        y = 4
        eff_sort = "ram" if (self.filter_mode == "heaviest" and self.sort_mode == "category") else self.sort_mode
        if eff_sort == "category":
            auto_expand = bool(self.search_query) or self.filter_mode != "all"
            for g in catalog.groups_for(filtered):
                its = [it for it in filtered if it["group"] == g]
                if not its:
                    continue
                rows.append(("head", y, self.HEAD, g))
                y += self.HEAD
                if auto_expand or g not in self.collapsed:
                    for it in its:
                        rows.append(("row", y, self.ROW, it))
                        y += self.ROW
        elif eff_sort == "ram":
            ordered = sorted(
                filtered,
                key=lambda it: (
                    -self.item_pss(it["id"]),
                    -((self.status.get(it["id"], {}).get("cost") or {}).get("mem") or 0),
                    it["name"].lower(),
                ),
            )
            if ordered:
                rows.append(("flat_head", y, self.HEAD, f"Sorted by RAM ↓ · {len(ordered)} items"))
                y += self.HEAD
                for it in ordered:
                    rows.append(("row", y, self.ROW, it))
                    y += self.ROW
        else:  # name
            ordered = sorted(filtered, key=lambda it: it["name"].lower())
            if ordered:
                rows.append(("flat_head", y, self.HEAD, f"Sorted by Name · {len(ordered)} items"))
                y += self.HEAD
                for it in ordered:
                    rows.append(("row", y, self.ROW, it))
                    y += self.ROW
        self.layout_rows = rows
        self.setMinimumHeight(max(160, y + 8))
        self.updateGeometry()

    def sizeHint(self):
        return QSize(560, (self.layout_rows[-1][1] + self.ROW + 8) if self.layout_rows else 400)

    def row_at(self, y):
        for k, ry, h, payload in self.layout_rows:
            if k == "row" and ry <= y < ry + h:
                return payload
        return None

    def head_at(self, y):
        for k, ry, h, payload in self.layout_rows:
            if k == "head" and ry <= y < ry + h:
                return payload
        return None

    def head_rect(self, group_name):
        for k, ry, h, payload in self.layout_rows:
            if k == "head" and payload == group_name:
                return QRect(0, ry, self.width(), h)
        return QRect()

    def row_rect(self, iid):
        for k, ry, h, payload in self.layout_rows:
            if k == "row" and payload["id"] == iid:
                return QRect(0, ry, self.width(), h)
        return QRect()

    def check_rect(self, ry):
        return QRect(14, ry + 15, 36, 18)

    toggle_rect = check_rect

    def enabled(self, it):
        return bool(self.status.get(it["id"], {}).get("installed", True))

    def _ram_badge_colors(self, pss_bytes):
        mb = pss_bytes / 1048576.0
        if mb >= 100.0:
            return C["badge_high_bg"], C["badge_high_fg"]
        if mb >= 30.0:
            return C["badge_med_bg"], C["badge_med_fg"]
        return C["badge_low_bg"], C["badge_low_fg"]

    # ---- painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(ev.rect(), C_BG)
        w = self.width()
        status_w = min(280, max(195, w // 3))
        if not self.layout_rows:
            msg = "No matching startup items" if self.items else ""
            if msg:
                draw_text(p, self.rect(), Qt.AlignmentFlag.AlignCenter, msg, C_DIM, self.font())
            p.end()
            return
        for k, y, h, payload in self.layout_rows:
            if y > ev.rect().bottom() or y + h < ev.rect().top():
                continue
            if k in ("head", "flat_head"):
                if k == "head":
                    if payload == self.hover_head:
                        p.fillRect(QRect(0, y, w, h), C_HOVER)
                    g_all = [it for it in self.items if it["group"] == payload]
                    n = len(g_all)
                    on = len([it for it in g_all if self.state.get(it["id"])])
                    g_pss = self.group_pss(payload)
                    auto_expand = bool(self.search_query) or self.filter_mode != "all"
                    collapsed = (payload in self.collapsed) and not auto_expand
                    chev = "▸" if collapsed else "▾"
                    draw_text(p, QRect(12, y + 7, 16, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                              chev, C["heading"], self.headf)
                    txt = payload
                    tw = text_width(txt, self.headf, self)
                    draw_text(p, QRect(28, y + 7, w - 42, 20),
                              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt, C["heading"], self.headf)
                    cnt = f"{on} of {n} on" + (f" · {fmt_mem(g_pss)} PSS" if g_pss > 0 else "")
                    cw = text_width(cnt, self.small, self)
                    draw_text(p, QRect(int(36 + tw), y + 7, int(cw) + 6, 20),
                              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, cnt, C_DIM2, self.small)
                    lx = int(46 + tw + cw)
                    p.fillRect(lx, y + 17, max(0, w - lx - 14), 1, C_LINE)
                else:
                    total_pss = sum(self.item_pss(it["id"]) for it in self.visible_items)
                    txt = payload + (f" · {fmt_mem(total_pss)} PSS" if total_pss > 0 else "")
                    tw = text_width(txt, self.headf, self)
                    draw_text(p, QRect(14, y + 7, w - 28, 20),
                              Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt, C["heading"], self.headf)
                    lx = int(26 + tw)
                    p.fillRect(lx, y + 17, max(0, w - lx - 14), 1, C_LINE)
                continue
            it = payload
            iid = it["id"]
            en = self.enabled(it)
            st = self.status.get(iid, {})
            r = QRect(0, y, w, h)
            if iid == self.sel:
                p.fillRect(r, C_SEL if self.hasFocus() else C["sel_unfocused"])
            elif iid == self.hover:
                p.fillRect(r, C_HOVER)
            changed = self.state.get(iid) != self.saved.get(iid)
            if changed:
                p.fillRect(0, y + 4, 3, h - 8, C_ACCENT)
            draw_toggle(p, self.check_rect(y), bool(self.state.get(iid)), en, iid == self.hover)
            x = 60
            name_w = max(80, w - x - status_w - 16)
            col = C_TEXT if en else C_DIM2
            name = it["name"] + ("  (not installed)" if not en else "")
            nw = min(name_w, text_width(name, self.bold, self) + 2)
            draw_text(p, QRect(x, y + 5, int(nw) + 2, 19), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      name, col, self.bold)
            gx = x + int(nw) + 10
            if it.get("essential"):
                draw_admin_shield(p, gx + 6, y + 15, 12)   # essential item: the library's admin shield
                gx += 18
            if changed:
                tag = "pending: on" if self.state.get(iid) else "pending: off"
                draw_text(p, QRect(gx, y + 5, 120, 19), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                          tag, C["heading"], self.small)
            draw_text(p, QRect(x, y + 25, name_w, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._elide(it.get("desc", ""), name_w), C_DIM if en else C_DIM2, self.small)
            # ---- status column + color-coded PSS badge
            sx = w - status_w - 12
            pids = st.get("pids") or []
            badge_reserve = 0
            if pids:
                pss = sum(pi.get("pss", pi.get("rss", 0)) for pi in pids)
                btxt = fmt_mem(pss)
                bw = max(54, int(text_width(btxt, self.badgef, self)) + 16)
                bx = w - 12 - bw
                by = y + 14
                badge_reserve = bw + 8
                bg_b, fg_b = self._ram_badge_colors(pss)
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg_b)
                p.drawRoundedRect(QRectF(bx, by, bw, 20), 9.5, 9.5)
                p.restore()
                draw_text(p, QRect(bx, by, bw, 20), Qt.AlignmentFlag.AlignCenter, btxt, fg_b, self.badgef)
            line1, dot = self.status_line(it, st, include_mem=False)
            text_w = max(40, status_w - 14 - badge_reserve)
            if dot is not None:
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot)
                p.drawEllipse(QPointF(sx + 4, y + 15), 3.5, 3.5)
                p.restore()
            draw_text(p, QRect(sx + 14, y + 5, text_w, 19),
                      Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._elide(line1, text_w, self.small), C_TEXT if en else C_DIM2, self.small)
            sub = self.cost_line(it, st)
            if sub:
                draw_text(p, QRect(sx + 14, y + 25, text_w, 17),
                          Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                          self._elide(sub, text_w, self.small), C_DIM2, self.small)
        p.end()

    def _elide(self, text, width, font=None):
        font = font or self.small
        if width <= 8:
            return ""
        if text_width(text, font, self) <= width:
            return text
        while text and text_width(text + "…", font, self) > width:
            text = text[:-1]
        return text.rstrip() + "…"

    @staticmethod
    def status_line(it, st, include_mem=True):
        if not st:
            return "…", None
        if not st.get("installed", True):
            return "Not installed", None
        if st.get("only"):           # belongs to another desktop ("<desktop> only")
            on = st.get("on_disk")
            if it["kind"] == "kept-off":
                tail = "runs at its login" if on else "kept off"
            else:
                tail = "starts at its login" if on else "off"
            return f"{st['only']} only · {tail}", C["other_desktop"]
        pids = st.get("pids") or []
        if pids:
            pid = ", ".join(str(pi["pid"]) for pi in pids[:2]) + ("…" if len(pids) > 2 else "")
            if include_mem:
                pss = sum(pi.get("pss", pi.get("rss", 0)) for pi in pids)
                src = "PSS" if any(pi.get("mem_source", "PSS") == "PSS" for pi in pids) else "RSS"
                return f"Running · PID {pid} · {fmt_mem(pss)} {src}", C_GREEN
            return f"Running · PID {pid}", C_GREEN
        if it.get("scheduled"):
            if st.get("active") == "active":
                nxt = (st.get("next") or "").split(" ")
                when = " ".join(nxt[:3]) if len(nxt) >= 3 else ""
                return ("Scheduled · next " + when[:-3] if when else "Scheduled"), C_GREEN
            return ("Off (not scheduled)" if not st.get("on_disk") else "Enabled, timer not running"), None
        if it["kind"] == "user-unit" and st.get("active") == "active":
            return ("Waiting (timer)" if st.get("sub") == "waiting" else "Active"), C_GREEN
        if it.get("oneshot") or it["kind"] == "dropin":
            if it["kind"] == "dropin":
                return ("Active" if st.get("on_disk") else "Off"), (C_GREEN if st.get("on_disk") else None)
            if it.get("proof_unit"):
                ok = st.get("active") == "active"
                return ("Ran at login" if ok else "Did not run this session"), (C_GREEN if ok else None)
            if it["kind"] in ("xdg", "xdg-gen") and st.get("desktop") and not st.get("unit_loaded"):
                return ("Starts at login" if st.get("on_disk") else "Off"), None
            if st.get("active") in ("active", "inactive") and st.get("run_ms") is not None:
                ok = st.get("exit") in ("0", None) and st.get("result") in ("success", None)
                return ("Ran at login" if ok else f"Ran at login (exit {st.get('exit')})"), (C_GREEN if ok else C_RED)
            return "Did not run this session", None
        if it["kind"] == "kept-off":
            return ("Runs at login" if st.get("on_disk") else "Kept off"), None
        return "Not running", C["not_running"]

    @staticmethod
    def cost_line(it, st):
        parts = []
        c = st.get("cost") or {}
        if c.get("cpu_ms") is not None and not it.get("oneshot"):
            parts.append(f"start {fmt_ms(c['cpu_ms'])} CPU")
        elif c.get("run_ms") is not None:
            parts.append(f"took {fmt_ms(c['run_ms'])}")
        elif st.get("run_ms") is not None and it.get("oneshot"):
            parts.append(f"took {fmt_ms(st['run_ms'])}")
        owner = (it.get("owner") or "").strip()
        if owner and owner != "NFUA OS":
            parts.append(owner)
        return " · ".join(x for x in parts if x)

    # ---- input
    def mouseMoveEvent(self, ev):
        y = int(ev.position().y())
        it = self.row_at(y)
        h = it["id"] if it else None
        hh = self.head_at(y) if it is None else None
        if h != self.hover or hh != self.hover_head:
            self.hover = h
            self.hover_head = hh
            self.update()

    def leaveEvent(self, ev):
        self.hover = None
        self.hover_head = None
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        y = int(ev.position().y())
        g = self.head_at(y)
        if g is not None:
            if not (self.search_query or self.filter_mode != "all"):
                self.toggle_group(g)
            return
        it = self.row_at(y)
        if not it:
            return
        self.select(it["id"])
        x = ev.position().x()
        if x < 56 and self.enabled(it):
            self.toggled.emit(it["id"], not self.state.get(it["id"]))

    def mouseDoubleClickEvent(self, ev):
        y = int(ev.position().y())
        if self.head_at(y) is not None:
            return
        it = self.row_at(y)
        if it and ev.position().x() >= 56 and self.enabled(it):
            self.toggled.emit(it["id"], not self.state.get(it["id"]))

    def select(self, iid):
        if iid != self.sel:
            self.sel = iid
            self.selected.emit(iid)
            self.update()
            r = self.row_rect(iid)
            sa = self.parent().parent() if self.parent() else None
            if isinstance(sa, QScrollArea):
                sa.ensureVisible(0, r.center().y(), 0, r.height())

    def keyPressEvent(self, ev):
        ids = [p["id"] for k, _y, _h, p in self.layout_rows if k == "row"]
        if not ids:
            return
        i = ids.index(self.sel) if self.sel in ids else -1
        key = ev.key()
        if key in (Qt.Key.Key_Down, Qt.Key.Key_J):
            self.select(ids[min(len(ids) - 1, i + 1)])
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_K):
            self.select(ids[max(0, i - 1)])
        elif key == Qt.Key.Key_Home:
            self.select(ids[0])
        elif key == Qt.Key.Key_End:
            self.select(ids[-1])
        elif key == Qt.Key.Key_Space and self.sel:
            it = next((p for k, _y, _h, p in self.layout_rows if k == "row" and p["id"] == self.sel), None)
            if it is not None and self.enabled(it):
                self.toggled.emit(self.sel, not self.state.get(self.sel))
        else:
            super().keyPressEvent(ev)

    def focusInEvent(self, ev):
        self.update()

    def focusOutEvent(self, ev):
        self.update()


# ======================================================================================= details
KIND_TEXT = {
    "xdg": "Autostart entry (XDG). Off = Hidden=true is added to the file; the file itself stays.",
    "xdg-gen": "Autostart entry written by the project itself. Off = the file is kept in NFUA Startup's stash.",
    "kept-off": "A system autostart entry that is kept off by a user override (Hidden=true). "
               "On = the override is moved to NFUA Startup's stash.",
    "user-unit": "systemd user unit. Off = systemctl --user disable (the unit file stays).",
    "system-unit": "systemd system unit. Off = disabled through systemd itself, after the administrator password (the unit file stays).",
    "dropin": "systemd drop-in. Off = renamed to *.disabled (systemd reads only *.conf).",
}
SCHEDULED_TEXT = ("systemd timer. Off = the timer is disabled and stopped at once (disable --now); "
                  "the service it runs is never touched, so running it by hand still works.")


def impact_info(it):
    """(badge_text, bg_role, fg_role) describing how safe it is to disable this item."""
    if it.get("essential"):
        return "Core shell · Required for desktop", "badge_med_bg", "badge_med_fg"
    if it["kind"] == "kept-off":
        return "Kept off · Compatibility override", "badge_info_bg", "badge_info_fg"
    if it.get("scheduled"):
        return "Scheduled · Background timer", "badge_info_bg", "badge_info_fg"
    if it.get("confirm") or it.get("warn") or it.get("warn_on"):
        return "Important · Review before disabling", "badge_info_bg", "badge_info_fg"
    return "Optional · Safe to disable", "badge_low_bg", "badge_low_fg"


class Details(QWidget):
    action_requested = pyqtSignal(str, str)       # (item_id, "start"|"stop"|"restart")
    open_file_requested = pyqtSignal(str)         # (path)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 14)
        self.lay.setSpacing(4)
        self.labels = []
        self.impact_badge = None
        self.b_start = None
        self.b_stop = None
        self.b_restart = None
        self.b_open_file = None
        self._busy = False
        self._current_item = None
        self._current_status = None
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(self.backgroundRole(), C_PANE)
        self.setPalette(pal)
        self.big = QFont(self.font())
        self.big.setPointSizeF(12)
        self.small = QFont(self.font())
        self.small.setPointSizeF(8.5)
        self.headf = QFont(self.font())
        self.headf.setBold(True)
        self.badgef = QFont(self.font())
        self.badgef.setPointSizeF(8.3)
        self.badgef.setBold(True)

    def _add(self, text, color=C_TEXT, font=None, top=0):
        if top:
            self.lay.addSpacing(top)
        lb = CrispLabel(text)
        lb.setWordWrap(True)
        lb.setFont(font or self.font())
        style_label(lb, color)
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.lay.addWidget(lb)
        self.labels.append(lb)
        return lb

    def set_busy(self, busy):
        self._busy = busy
        self._refresh_action_states()

    def _refresh_action_states(self):
        it = self._current_item
        st = self._current_status or {}
        if not it or not self.b_start:
            return
        installed = bool(st.get("installed", True))
        running = bool(st.get("pids") or st.get("active") == "active")
        oneshot = bool(it.get("oneshot"))
        kind = it.get("kind")
        can_run = installed and not oneshot and kind not in ("kept-off", "dropin")
        can_stop = can_run and (kind != "system-unit" or bool(it.get("scheduled")))
        can_restart = can_run and kind != "system-unit"
        self.b_start.setEnabled(not self._busy and can_run and not running)
        self.b_stop.setEnabled(not self._busy and can_stop and running)
        self.b_restart.setEnabled(not self._busy and can_restart and running)

    def show_item(self, eng, it, st, checked):
        while self.lay.count():
            item = self.lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()                 # gone at once, not only when the deferred delete runs
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    cw = sub.takeAt(0).widget()
                    if cw is not None:
                        cw.hide()
                        cw.setParent(None)
                        cw.deleteLater()
        self.labels = []
        self._current_item = it
        self._current_status = st or {}
        self.b_start = self.b_stop = self.b_restart = self.b_open_file = None

        self._add(it["name"], C_TEXT, self.big)
        self._add(f"{it['group']} · {it.get('owner', '')}" + (" · essential" if it.get("essential") else ""),
                  C_DIM, self.small)

        # Impact badge
        b_txt, b_bg, b_fg = impact_info(it)
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 4, 0, 2)
        badge_row.setSpacing(6)
        badge = CrispLabel(b_txt)
        badge.setFont(self.badgef)
        badge.setContentsMargins(8, 3, 8, 3)
        badge.setStyleSheet(
            f"background:{C[b_bg].name()}; color:{C[b_fg].name()}; border-radius:4px; padding:2px 8px;"
        )
        badge_row.addWidget(badge)
        badge_row.addStretch(1)
        self.impact_badge = badge
        self.lay.addLayout(badge_row)

        self._add(it.get("desc", ""), C_DIM, top=4)

        # Live Actions row (Start / Stop / Restart)
        self._add("Actions", C_TEXT, self.headf, top=10)
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 2, 0, 2)
        act_row.setSpacing(6)
        iid = it["id"]
        self.b_start = CrispButton("Start", compact=True)
        self.b_stop = CrispButton("Stop", compact=True)
        self.b_restart = CrispButton("Restart", compact=True)
        self.b_start.clicked.connect(lambda: self.action_requested.emit(iid, "start"))
        self.b_stop.clicked.connect(lambda: self.action_requested.emit(iid, "stop"))
        self.b_restart.clicked.connect(lambda: self.action_requested.emit(iid, "restart"))
        for btn in (self.b_start, self.b_stop, self.b_restart):
            act_row.addWidget(btn)
        act_row.addStretch(1)
        self.lay.addLayout(act_row)
        self._refresh_action_states()

        line, _dot = ItemList.status_line(it, st or {})
        self._add("Status", C_TEXT, self.headf, top=10)
        self._add(line, C_DIM)
        cost = (st or {}).get("cost")
        if cost:
            bits = []
            if cost.get("cpu_ms") is not None:
                bits.append(f"{fmt_ms(cost['cpu_ms'])} CPU")
            if cost.get("mem"):
                bits.append(f"{fmt_mem(cost['mem'])} memory")
            if cost.get("run_ms") is not None:
                bits.append(f"ran {fmt_ms(cost['run_ms'])}")
            self._add("Start cost (measured ~30 s after login, " + (st.get("cost_time") or "") + "): " + ", ".join(bits),
                      C_DIM, self.small)
        for pi in (st or {}).get("pids", [])[:4]:
            age = pi.get("age")
            pss_val = pi.get("pss")
            rss_val = pi.get("rss")
            parts = []
            if pss_val is not None:
                mem_part = f"{fmt_mem(pss_val)} {pi.get('mem_source', 'PSS')}"
                if rss_val is not None and rss_val != pss_val:
                    mem_part += f" ({fmt_mem(rss_val)} RSS)"
                parts.append(mem_part)
            elif rss_val is not None:
                parts.append(f"{fmt_mem(rss_val)} RSS")
            parts.append(f"{pi.get('cpu', 0):.2f} s CPU")
            if age:
                parts.append(f"up {age / 3600:.1f} h")
            self._add(f"PID {pi['pid']}: " + ", ".join(parts), C_DIM2, self.small)

        self._add("How it starts", C_TEXT, self.headf, top=10)
        self._add(SCHEDULED_TEXT if it.get("scheduled") else KIND_TEXT.get(it["kind"], it["kind"]), C_DIM)
        if it.get("scheduled") and st:
            self._add("Next run: " + (st.get("next") or "none") + (" · last: " + st["last"] if st.get("last") else ""),
                      C_DIM2, self.small)
        if it.get("file"):
            disp_path = it["file"].replace(eng.p.home, "~")
            self._add(disp_path, C_DIM2, self.small)
            open_target = it["file"] if os.path.isfile(it["file"]) else (it.get("sys_file") or "")
            if open_target and os.path.isfile(open_target):
                frow = QHBoxLayout()
                frow.setContentsMargins(0, 2, 0, 2)
                open_label = "Open .conf" if it["kind"] == "dropin" else "Open .desktop"
                self.b_open_file = CrispButton(open_label, compact=True)
                self.b_open_file.clicked.connect(lambda _=False, p=open_target: self.open_file_requested.emit(p))
                frow.addWidget(self.b_open_file)
                frow.addStretch(1)
                self.lay.addLayout(frow)
        if it.get("unit"):
            self._add(("system " if it["kind"] == "system-unit" else "user ") + ("timer " if it.get("scheduled") else "unit ")
                      + it["unit"], C_DIM2, self.small)
        argv = eng.exec_argv(it)
        if argv:
            self._add("Command", C_TEXT, self.headf, top=10)
            self._add(" ".join(argv).replace(eng.p.home, "~"), C_DIM2, self.small)
        if it.get("quit"):
            self._add("Stopped with: " + " ".join(it["quit"]).replace(eng.p.home, "~"), C_DIM2, self.small)
        self._add("Turning it off" if checked or it["kind"] != "kept-off" else "Turning it on", C_TEXT, self.headf, top=10)
        self._add(it.get("off_means", ""), C_DIM)
        for key in ("confirm", "warn", "warn_on"):
            if it.get(key):
                self._add("⚠ " + it[key], C_AMBER, top=6)
        self.lay.addStretch(1)


# ======================================================================================= dialog
class Confirm(QDialog):
    def __init__(self, parent, title, lines, buttons, default=0):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.choice = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(4)
        body = QWidget()
        body.setObjectName("confirmBody")
        body.setStyleSheet("QWidget#confirmBody { background:transparent; }")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        width = 500
        prev_bold = None
        for text, color, bold in lines:
            if not text:
                continue
            lb = CrispLabel(text)
            lb.setWordWrap(True)
            f = QFont(self.font())
            f.setBold(bold)
            lb.setFont(f)
            style_label(lb, color)
            lb.setFixedWidth(width)
            lb.setFixedHeight(lb.heightForWidth(width))
            if bold and prev_bold is not None:
                lay.addSpacing(10)          # a gap before each new item
            prev_bold = bold
            lay.addWidget(lb)
        need = body.sizeHint().height()
        room = self.room_for_lines(parent)
        if need > room:
            self.scroll = QScrollArea()
            self.scroll.setObjectName("confirmScroll")
            self.scroll.setWidget(body)
            self.scroll.setWidgetResizable(True)
            self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroll.setStyleSheet("QScrollArea#confirmScroll { background:transparent; }")
            self.scroll.viewport().setAutoFillBackground(False)
            sb = self.scroll.verticalScrollBar().sizeHint().width()
            self.scroll.setFixedSize(width + sb + 4, room)
            outer.addWidget(self.scroll)
        else:
            self.scroll = None
            outer.addWidget(body)
        lay = outer
        lay.addSpacing(12)
        row = QHBoxLayout()
        row.addStretch(1)
        self.buttons = []
        for i, b in enumerate(buttons):
            btn = CrispButton(b, self, primary=(i == default))
            btn.clicked.connect(lambda _=False, i=i: self._pick(i))
            row.addWidget(btn)
            self.buttons.append(btn)
            if i == default:
                btn.setDefault(True)
                btn.setFocus()
        lay.addLayout(row)

    @staticmethod
    def room_for_lines(parent=None):
        """Height the text may take: the work area of the screen the dialog opens on, less the
        buttons, margins and the window frame."""
        from PyQt6.QtGui import QGuiApplication
        scr = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
        h = scr.availableGeometry().height() if scr is not None else 768
        return max(160, h - 170)

    def _pick(self, i):
        self.choice = i
        self.accept()

    @staticmethod
    def ask(parent, title, lines, buttons, default=0):
        d = Confirm(parent, title, lines, buttons, default)
        d.exec()
        return d.choice


# ======================================================================================= window
class Window(QWidget):
    loaded = pyqtSignal(object)
    applied = pyqtSignal(object)
    action_done = pyqtSignal(object)

    def __init__(self, engine_future):
        super().__init__()
        self.setWindowTitle("NFUA Startup")
        self.setWindowIcon(app_icon())
        self.eng = None
        self.status = {}
        self.ui_state = {}
        self.disk = {}
        self.busy = False
        self.resize(1080, 700)
        self._future = engine_future
        self._gen = 0
        self._scan_lock = threading.Lock()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = Header(self)
        outer.addWidget(self.header)
        self.banner = Banner(self)
        self.banner.hide()
        outer.addWidget(self.banner)

        # Promoted top segmented Profile Bar
        self.pbar = ProfileBar(self)
        outer.addWidget(self.pbar)

        # Main split: left (FilterBar + ItemList), right (Details Inspector)
        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.setHandleWidth(1)

        left_box = QWidget(self)
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(0)
        self.fbar = FilterBar(self)
        left_lay.addWidget(self.fbar)
        self.listw = ItemList()
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.listw)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_lay.addWidget(self.scroll, 1)
        split.addWidget(left_box)

        self.details = Details()
        dscroll = QScrollArea()
        dscroll.setWidget(self.details)
        dscroll.setWidgetResizable(True)
        self.dscroll = dscroll
        split.addWidget(dscroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([650, 430])
        outer.addWidget(split, 1)

        # Single clean bottom footer
        self.bar = bar = QWidget(self)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 9, 12, 9)
        bl.setSpacing(8)
        self.b_defaults = CrispButton("Restore defaults")
        self.b_history = CrispButton("History")
        self.msg = CrispLabel("")
        self.msg.setMinimumWidth(10)
        self.msg.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        style_label(self.msg, C_DIM)
        self.b_revert = CrispButton("Discard")
        self.b_save = CrispButton("Save", primary=True)
        self.b_apply = CrispButton("Save & Apply")
        self.b_close = CrispButton("Close")
        for b in (self.b_defaults, self.b_history):
            bl.addWidget(b)
        bl.addWidget(self.msg, 1)
        for b in (self.b_revert, self.b_save, self.b_apply, self.b_close):
            bl.addWidget(b)
        outer.addWidget(bar)

        self.on_theme()

        self.listw.selected.connect(self.on_select)
        self.listw.toggled.connect(self.on_toggle)
        self.details.action_requested.connect(self.run_item_action)
        self.details.open_file_requested.connect(lambda p: self.open_desktop_file(p))
        self.b_save.clicked.connect(lambda: self.save(live=False))
        self.b_apply.clicked.connect(lambda: self.save(live=True))
        self.b_revert.clicked.connect(self.revert)
        self.b_close.clicked.connect(self.close)
        self.b_defaults.clicked.connect(self.restore_defaults)
        self.b_history.clicked.connect(self.show_history)
        self.loaded.connect(self.on_loaded)
        self.applied.connect(self.on_applied)
        self.action_done.connect(self.on_action_done)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save(live=False))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.fbar.focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Esc"), self, activated=self._on_escape)
        self._update_buttons()
        self.msg.setText("Reading…")
        self.listw.setFocus()

    def _on_escape(self):
        if self.fbar.search.hasFocus() and self.fbar.search.text():
            self.fbar.search.clear()
            return
        self.close()

    def on_theme(self):
        """Colours that live in style sheets / palettes of this window (called by restyle)."""
        c = colours(MODE["now"])
        self.dscroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background:%s; }" % c["pane"])
        self.bar.setStyleSheet("background:%s; border-top:1px solid %s;" % (c["bar"], c["line"]))
        self.pbar.setStyleSheet("ProfileBar { background:%s; border-bottom:1px solid %s; }" % (c["pane"], c["line"]))
        self.fbar.setStyleSheet("FilterBar { background:%s; border-bottom:1px solid %s; }" % (c["pane"], c["line"]))
        pal = self.details.palette()
        pal.setColor(self.details.backgroundRole(), C_PANE)
        self.details.setPalette(pal)
        if self.eng and self.listw.sel:
            self.on_select(self.listw.sel)          # details labels rebuilt in the new colours

    # ---- loading
    def start_loading(self):
        self._gen += 1
        gen, future = self._gen, self._future

        def wait():
            res = future()
            self.loaded.emit((gen, res))
        threading.Thread(target=wait, daemon=True).start()

    def on_loaded(self, r):
        gen, res = r
        if gen != self._gen:
            return              # started before a newer read or a save: its state is older, dropped
        if isinstance(res, Exception):
            self.msg.setText(f"Could not read the autostart state: {res}")
            return
        self.eng, self.status = res
        self.eng.interactive = True     # the user's clicks: a system unit asks for the administrator password
        self.disk = {it["id"]: self.status[it["id"]]["on_disk"] for it in self.eng.items}
        if not self.ui_state:
            self.ui_state = dict(self.disk)
        else:
            for k, v in self.disk.items():
                self.ui_state.setdefault(k, v)
        self.fbar.set_count(len(self.eng.items))
        self.listw.set_data(self.eng.items, self.status, self.ui_state, self.disk)
        if self.listw.sel:
            self.on_select(self.listw.sel)
        self.header.set_summary(self.eng, self.status, self.ui_state)
        self._show_banner()
        self._update_buttons()
        self.pbar.refresh()
        lc = self.eng.cfg.get("last_check")
        if lc:
            self.msg.setText(f"Login check ran {lc['time'][5:16]}: " +
                             ("all saved choices held." if not lc.get("fixed") else
                              f"re-applied {len(lc['fixed'])} choice(s)."))
        else:
            self.msg.setText("Changes apply at the next login. “Save & Apply” also stops/starts them.")
        if os.environ.get("NFUA_STARTUP_TIMING"):
            print(f"loaded {(time.monotonic() - T0) * 1000:.0f} ms at {time.monotonic():.4f}", flush=True)

    def refresh(self):
        if self.busy or self.eng is None:
            return
        eng = self.eng

        def work():
            try:
                with self._scan_lock:
                    eng._units = {}
                    eng.refresh_units()
                    return eng, eng.status()
            except Exception as e:       # noqa: BLE001
                return e
        self._future = work
        self.start_loading()

    def _show_banner(self):
        lc = self.eng.cfg.get("last_check") or {}
        if lc.get("fixed") and self.eng.cfg.get("seen_check") != lc.get("time"):
            evs = [e["text"] for e in self.eng.cfg["events"] if e["text"].startswith("Login check") and
                   e["time"] >= lc["time"][:16]]
            self.banner.set_text("At login the saved choice won again: " + "; ".join(
                e.split(": ", 1)[1].split(" was switched")[0] for e in evs if " was switched" in e) or
                "At login some saved choices were re-applied.")
            self.banner.show()

    def dismiss_banner(self):
        self.banner.hide()
        if self.eng:
            self.eng.cfg["seen_check"] = (self.eng.cfg.get("last_check") or {}).get("time")
            try:
                self.eng.save_config()
            except OSError:
                pass

    # ---- selection / toggles / live actions
    def on_select(self, iid):
        if not self.eng:
            return
        it = self.eng.item(iid)
        self.details.show_item(self.eng, it, self.status.get(iid), self.ui_state.get(iid))
        self.details.set_busy(self.busy)

    def on_toggle(self, iid, on):
        if self.busy or not self.eng:
            return
        it = self.eng.item(iid)
        if not on and (it.get("essential") or it.get("confirm")) and self.disk.get(iid):
            first = (it["confirm"] if it.get("confirm") else f"{it['name']} is marked essential.")
            c = Confirm.ask(self, "Turn off an essential item?" if it.get("essential") else f"Turn off {it['name']}?", [
                (first, C_TEXT, True),
                (it.get("off_means", ""), C_DIM, False),
                ("Turn it off anyway?", C_TEXT, False)], ["Turn off", "Keep it on"], default=1)
            if c != 0:
                return
        self.ui_state[iid] = on
        self.listw.set_data(self.eng.items, self.status, self.ui_state, self.disk)
        self.header.set_summary(self.eng, self.status, self.ui_state)
        self.on_select(iid)
        self._update_buttons()

    def open_desktop_file(self, path):
        """Safely inspect a .desktop/.conf file in nfua-notepad (never execute .desktop via xdg-open)."""
        if not path or not os.path.isfile(path):
            return
        from nfua_common import apps as libapps
        from nfua_common import automation, paths as libpaths
        import sysunits
        in_sandbox = bool(
            os.environ.get("NFUA_STARTUP_SANDBOX")
            and libpaths.allow_test_switches()
            and self.eng and getattr(getattr(self.eng, "p", None), "fake_bin", None)
        )
        if in_sandbox:
            self.msg.setText(f"Opened {os.path.basename(path)} (sandbox).")
            return
        guard = self.eng._agent_readonly_guard() if (self.eng and hasattr(self.eng, "_agent_readonly_guard")) else None
        if guard or sysunits.agent_in_tree():
            self.msg.setText(guard or f"refused: read-only in an {automation.label()} (cannot launch editor)")
            return
        argv = libapps.run_args("nfua-notepad", path)
        if argv:
            env = self.eng.run.env() if (self.eng and hasattr(self.eng, "run")) else {
                k: v for k, v in os.environ.items() if not automation.is_marker(k)
            }
            subprocess.Popen(argv, env=env, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = [(ln, C_DIM, False) for ln in fh.read().splitlines()[:40]]
        except OSError as e:
            lines = [(str(e), C_RED, False)]
        Confirm.ask(self, os.path.basename(path), lines or [("(empty file)", C_DIM, False)], ["Close"])

    def run_item_action(self, iid, action):
        """Start, Stop, or Restart an item live from the right-hand inspector."""
        if self.busy or not self.eng:
            return
        it = self.eng.item(iid)
        if action in ("stop", "restart") and (
            it.get("essential") or it.get("confirm") or it.get("closes_windows") or it.get("warn")
        ):
            lines = [(f"{action.title()} {it['name']} now?", C_TEXT, True)]
            if it.get("essential") or it.get("confirm"):
                lines.append((
                    it["confirm"] if isinstance(it.get("confirm"), str) and it["confirm"]
                    else f"{it['name']} is marked essential.", C_AMBER, False
                ))
            if it.get("closes_windows"):
                lines.append(("Stopping it now closes its open windows.", C_AMBER, False))
            if it.get("warn"):
                lines.append(("⚠ " + it["warn"], C_AMBER, False))
            if Confirm.ask(self, f"{action.title()} {it['name']}", lines, [action.title(), "Cancel"], default=1) != 0:
                return
        self.busy = True
        self._update_buttons()
        self.msg.setText(f"{action.title()}ing {it['name']}…")
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        eng = self.eng
        self._gen += 1
        gen = self._gen

        def work():
            try:
                with self._scan_lock:
                    if action == "start":
                        res_msg = eng.start_now(it)
                    elif action == "stop":
                        res_msg = eng.stop_now(it, standalone=True)
                    else:
                        res_msg = eng.restart_now(it)
                    eng._units = {}
                    eng.refresh_units()
                    return it["name"], action, res_msg, eng.status()
            except Exception as e:       # noqa: BLE001
                return e
        threading.Thread(target=lambda: self.action_done.emit((gen, work())), daemon=True).start()

    def on_action_done(self, r):
        _gen, res = r
        QApplication.restoreOverrideCursor()
        self.busy = False
        if isinstance(res, Exception):
            self.msg.setText(f"Action failed: {res}")
            self._update_buttons()
            return
        name, _action, msg, status = res
        self.status = status
        self.listw.set_data(self.eng.items, self.status, self.ui_state, self.disk)
        if self.listw.sel:
            self.on_select(self.listw.sel)
        self.header.set_summary(self.eng, self.status, self.ui_state)
        self.msg.setText(f"{name}: {msg}.")
        self._update_buttons()

    def pending(self):
        return {k: v for k, v in self.ui_state.items() if self.disk.get(k) != v}

    def _update_buttons(self):
        n = len(self.pending()) if self.eng else 0
        for b in (self.b_save, self.b_apply, self.b_revert):
            b.setEnabled(n > 0 and not self.busy)
        self.b_defaults.setEnabled(bool(self.eng) and not self.busy)
        self.b_history.setEnabled(bool(self.eng))
        if hasattr(self, "pbar"):
            self.pbar.update_buttons()
        if hasattr(self, "details"):
            self.details.set_busy(self.busy)
        self.b_save.setText(f"Save ({n})" if n else "Save")

    def revert(self):
        self.ui_state = dict(self.disk)
        self.listw.state = self.ui_state
        self.listw.set_data(self.eng.items, self.status, self.ui_state, self.disk)
        self.header.set_summary(self.eng, self.status, self.ui_state)
        if self.listw.sel:
            self.on_select(self.listw.sel)
        self._update_buttons()

    # ---- saving
    def _change_lines(self, changes, live):
        lines = []
        clip = False
        for iid, on in changes.items():
            it = self.eng.item(iid)
            verb = "Start at login" if on else "Don't start at login"
            lines.append((f"{verb}: {it['name']}", C_TEXT, True))
            if not on and it["kind"] != "kept-off":
                lines.append((it.get("off_means", ""), C_DIM, False))
            if not on and it.get("warn"):
                lines.append(("⚠ " + it["warn"], C_AMBER, False))
            if on and it.get("warn_on"):
                lines.append(("⚠ " + it["warn_on"], C_AMBER, False))
            if live and not on and it.get("closes_windows"):
                lines.append(("Stopping it now closes its open windows.", C_AMBER, False))
        return lines, clip

    def save(self, live=False, changes=None, defaults=False):
        if self.busy or not self.eng:
            return
        changes = self.pending() if changes is None else changes
        if not changes and not defaults:
            return
        lines, clip = self._change_lines(changes, live)
        needs_ask = defaults or clip or any(l[1] == C_AMBER for l in lines) or (live and changes)
        if needs_ask:
            title = "Restore defaults" if defaults else ("Save & Apply" if live else "Save")
            if defaults:
                lines.insert(0, ("Back to how the projects installed them:" if changes else
                                 "Everything is already as the projects installed it. Saved choices will be "
                                 "forgotten, so later project installs decide again.", C_TEXT, False))
            btns = ["Restore", "Restore and apply now", "Cancel"] if defaults else [
                "Apply now" if live else "Save", "Cancel"]
            c = Confirm.ask(self, title, lines, btns, default=0)
            if c is None or c == len(btns) - 1:
                return
            if defaults and c == 1:
                live = True
        self.busy = True
        self._update_buttons()
        self.msg.setText("Applying…" + (" (the panel reloads once)" if clip else ""))
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        eng = self.eng
        self._gen += 1                  # a read still running started before this save: dropped when it lands
        gen = self._gen

        def work():
            try:
                with self._scan_lock:   # after a read still running, never beside it (shared eng._units)
                    if defaults:
                        rep = eng.restore_defaults(live=live)
                    else:
                        rep = eng.apply(changes, live=live)
                    eng._units = {}
                    eng.refresh_units()
                    return rep, eng.status()
            except Exception as e:       # noqa: BLE001
                return e
        threading.Thread(target=lambda: self.applied.emit((gen, work())), daemon=True).start()

    def on_applied(self, r):
        _gen, res = r                   # always the newest: no read or save starts while busy
        QApplication.restoreOverrideCursor()
        self.busy = False
        if isinstance(res, Exception):
            self.msg.setText(f"Failed: {res}")
            self._update_buttons()
            return
        rep, status = res
        self.status = status
        self.disk = {it["id"]: status[it["id"]]["on_disk"] for it in self.eng.items}
        self.ui_state = dict(self.disk)
        self.listw.set_data(self.eng.items, self.status, self.ui_state, self.disk)
        if self.listw.sel:
            self.on_select(self.listw.sel)
        self.header.set_summary(self.eng, self.status, self.ui_state)
        self.pbar.refresh()
        failed = [(i, m) for i, m in rep if m.startswith("failed")]
        if failed:
            Confirm.ask(self, "Some changes failed", [
                (f"{self.eng.name_of(i)}: {m}", C_RED, False) for i, m in failed], ["OK"])
        self.msg.setText(f"Saved {len(rep) - len(failed)} change(s)." + (f" {len(failed)} failed." if failed else "")
                         + " Backups in " + self.eng.p.backups.replace(self.eng.p.home, "~") + ".")
        self._update_buttons()
        if getattr(self, "_quit_after_apply", False):
            QApplication.instance().quit()

    # ---- session profiles (profiles.py): never applied by themselves, always backed up first
    def apply_profile(self, name):
        """Apply profile NAME from the top segmented bar after confirming exact changes."""
        import profiles
        if self.busy or not self.eng:
            return
        if self.pending():
            Confirm.ask(self, "Session profile", [("Save or discard your unsaved changes first.", C_TEXT, False)], ["OK"])
            self.pbar.refresh()
            return
        eng = self.eng
        changes = profiles.changes_for(eng, name)
        if not changes:
            Confirm.ask(self, "Session profile", [(f"{profiles.title(name)} is already in place: nothing to change.",
                                                   C_TEXT, False)], ["OK"])
            self.pbar.refresh()
            return
        fp = profiles.footprints(eng, self.status)
        est = profiles.estimate(eng, name, fp=fp)
        lines, _clip = self._change_lines(changes, False)
        tgt = (f" (target under {est['target_mb']} MB: " + ("met" if est["mb"] < est["target_mb"] else "not met") +
               ")") if est.get("target_mb") else ""
        lines.insert(0, (f"Switch to {profiles.title(name)} (~{est['mb']} MB PSS idle shell{tgt}). "
                         "The current choices are backed up first; “Undo profile” goes back to exactly them. "
                         "Takes effect at the next login.", C_TEXT, False))
        for note in profiles.PROFILES[name]["notes"]:
            lines.append((note, C_DIM2, False))
        for iid, ls in profiles.asks(eng, changes):
            if eng.item(iid).get("essential") or eng.item(iid).get("confirm"):
                lines.append(("⚠ " + " ".join(ls), C_AMBER, False))
        if Confirm.ask(self, f"Apply {profiles.title(name)}", lines, ["Apply", "Cancel"], default=1) != 0:
            self.pbar.refresh()
            return
        self._profile_job(lambda: profiles.apply(eng, name)[0])

    def undo_profile(self):
        import profiles
        if self.busy or not self.eng:
            return
        if self.pending():
            Confirm.ask(self, "Undo profile", [("Save or discard your unsaved changes first.", C_TEXT, False)], ["OK"])
            return
        eng = self.eng
        try:
            last, changes = profiles.plan_undo(eng)
        except profiles.ProfileError as e:
            Confirm.ask(self, "Undo profile", [(str(e), C_TEXT, False)], ["OK"])
            return
        lines, _clip = self._change_lines(changes, False)
        lines.insert(0, (f"Back to the choices from before {profiles.title(last.get('profile'))} "
                         f"({last.get('time')}): {len(changes)} change(s).", C_TEXT, False))
        for iid, ls in profiles.asks(eng, changes):
            if eng.item(iid).get("essential") or eng.item(iid).get("confirm"):
                lines.append(("⚠ " + " ".join(ls), C_AMBER, False))
        if Confirm.ask(self, "Undo profile", lines, ["Undo", "Cancel"], default=0) != 0:
            return
        self._profile_job(lambda: profiles.undo(eng)[0])

    def _profile_job(self, job):
        """Run a profile apply / undo like a Save (busy, after a read still running, newest answer wins)."""
        self.busy = True
        self._update_buttons()
        self.msg.setText("Applying the profile…")
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        eng = self.eng
        self._gen += 1
        gen = self._gen

        def work():
            try:
                with self._scan_lock:
                    rep = job()
                    eng._units = {}
                    eng.refresh_units()
                    return rep, eng.status()
            except Exception as e:       # noqa: BLE001
                return e
        threading.Thread(target=lambda: self.applied.emit((gen, work())), daemon=True).start()

    def restore_defaults(self):
        if not self.eng:
            return
        self.save(live=False, changes=self.eng.restore_defaults_changes(), defaults=True)

    def show_history(self):
        evs = self.eng.cfg.get("events", [])[-25:]
        lines = [(f"{e['time'][5:16]}  {e['text']}", C_DIM, False) for e in reversed(evs)] or [
            ("Nothing changed through NFUA Startup yet.", C_DIM, False)]
        lines.append((f"Every changed file is backed up first: {self.eng.p.backups.replace(self.eng.p.home, '~')} "
                      f"(first copies in originals/).", C_DIM2, False))
        Confirm.ask(self, "History", lines, ["Close"])

    def request_quit(self):
        """Signal or session end: unsaved changes are dropped, a running apply is finished first."""
        if self.busy:
            self._quit_after_apply = True
            return
        QApplication.instance().quit()

    def closeEvent(self, ev):
        if self.busy:
            ev.ignore()
            return
        if self.eng and self.pending():
            c = Confirm.ask(self, "Unsaved changes", [
                (f"{len(self.pending())} change(s) are not saved.", C_TEXT, False)], ["Save", "Don't save", "Cancel"])
            if c == 0:
                self.save(live=False)
                ev.ignore()
                QTimer.singleShot(100, self._close_when_idle)
                return
            if c != 1:
                ev.ignore()
                return
        ev.accept()

    def _close_when_idle(self):
        if self.busy:
            QTimer.singleShot(100, self._close_when_idle)
        elif not self.pending():
            self.close()


class Header(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(64)
        self.summary = "Reading what starts at login…"
        self.big = QFont(self.font())
        self.big.setPointSizeF(15)

    def set_summary(self, eng, status, state):
        on = sum(1 for it in eng.items if state.get(it["id"]) and status[it["id"]]["installed"])
        n = sum(1 for it in eng.items if status[it["id"]]["installed"])
        running = [pi for st in status.values() for pi in st.get("pids", [])]
        pss = sum(pi.get("pss", pi.get("rss", 0)) for pi in running)
        src = "PSS" if not running or any(pi.get("mem_source", "PSS") == "PSS" for pi in running) else "RSS"
        self.summary = (f"{on} of {n} items start at login  ·  {len(running)} processes running now, "
                        f"{fmt_mem(pss)} {src}")
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), C_TITLE)
        app_icon().paint(p, QRect(16, 14, 36, 36))
        draw_text(p, QRect(62, 8, self.width() - 80, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                  "NFUA Startup", C_TEXT, self.big)
        draw_text(p, QRect(63, 36, self.width() - 80, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                  "Custom things that start when you log in  ·  " + self.summary, C_DIM, self.font())
        p.end()


class ProfileBar(QWidget):
    """Top segmented pill bar for Session Profiles (Full / Balanced / Lite / Headless + Undo)."""

    LABELS = {"full": "Full", "balanced": "Balanced", "low-ram": "Lite", "headless": "Headless"}

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(6)
        self.title_lb = CrispLabel("Profile:")
        style_label(self.title_lb, C_DIM)
        lay.addWidget(self.title_lb)

        import profiles
        self.buttons = {}
        for name in profiles.ORDER:
            btn = PillButton(self.LABELS.get(name, profiles.title(name)), self, checkable=True)
            btn.setToolTip(profiles.PROFILES[name]["desc"])
            btn.clicked.connect(lambda _=False, n=name: win.apply_profile(n))
            lay.addWidget(btn)
            self.buttons[name] = btn

        self.lb = CrispLabel("Session profile: …")
        self.lb.setMinimumWidth(10)
        self.lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        style_label(self.lb, C_DIM)
        lay.addWidget(self.lb, 1)

        self.b_undo = CrispButton("Undo profile", compact=True)
        self.b_undo.clicked.connect(win.undo_profile)
        lay.addWidget(self.b_undo)
        self.info = {}
        self.update_buttons()

    def refresh(self):
        import profiles
        eng = self.win.eng
        if eng is None:
            return
        try:
            self.info = profiles.status(eng)
        except Exception as e:           # noqa: BLE001
            self.info = {}
            self.lb.setText(f"Could not read profile ({e})")
            self.update_buttons()
            return
        st = self.info
        cur = st["current"]
        rec = st["recommended"]
        for name, btn in self.buttons.items():
            btn.setChecked(name == cur)
            btn.recommended = (name == rec)
            tip = profiles.PROFILES[name]["desc"]
            if name == rec:
                tip += " (Recommended for this computer)"
            btn.setToolTip(tip)
            btn.update()

        bits = []
        if cur == "custom":
            bits.append("Custom")
        bits.append(f"Recommended: {self.LABELS.get(rec, profiles.title(rec))}")
        if st.get("outdated"):
            od = st["outdated"]
            bits.append(f"Outdated: click {self.LABELS.get(od['profile'], profiles.title(od['profile']))} to update")
        if st.get("undo"):
            bits.append(f"Undo → {self.LABELS.get(st['undo']['to'], profiles.title(st['undo']['to']))}")
        self.lb.setText("  ·  ".join(bits))
        self.update_buttons()

    def update_buttons(self):
        ready = bool(self.win.eng) and not self.win.busy
        for btn in self.buttons.values():
            btn.setEnabled(ready)
        self.b_undo.setEnabled(ready and bool(self.info.get("undo")))


class FilterBar(QWidget):
    """Search + Filter pills (All / Enabled / Running / Heaviest) + Sort selector."""

    FILTERS = [("all", "All"), ("enabled", "Enabled"), ("running", "Running"), ("heaviest", "Heaviest")]
    SORTS = [("category", "Sort: Category"), ("ram", "Sort: RAM ↓"), ("name", "Sort: Name")]

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search items…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(110)
        self.search.textChanged.connect(self._apply_filters)
        lay.addWidget(self.search, 1)

        self.filter_buttons = {}
        for fid, label in self.FILTERS:
            btn = PillButton(label, self, checkable=True)
            btn.setChecked(fid == "all")
            btn.clicked.connect(lambda _=False, k=fid: self._pick_filter(k))
            lay.addWidget(btn)
            self.filter_buttons[fid] = btn

        self.sort_box = QComboBox(self)
        for sid, label in self.SORTS:
            self.sort_box.addItem(label, sid)
        self.sort_box.currentIndexChanged.connect(self._apply_filters)
        lay.addWidget(self.sort_box)

    def set_count(self, n):
        self.search.setPlaceholderText(f"Search {n} items…")

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _pick_filter(self, fid):
        for k, btn in self.filter_buttons.items():
            btn.setChecked(k == fid)
        self._apply_filters()

    def active_filter(self):
        for k, btn in self.filter_buttons.items():
            if btn.isChecked():
                return k
        return "all"

    def active_sort(self):
        return self.sort_box.currentData() or "category"

    def _apply_filters(self):
        self.win.listw.set_filters(
            search_query=self.search.text(),
            filter_mode=self.active_filter(),
            sort_mode=self.active_sort(),
        )


class Banner(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.text = ""
        lay = QHBoxLayout(self)
        lay.setContentsMargins(46, 6, 12, 6)
        self.lb = CrispLabel("")
        self.lb.setWordWrap(True)
        style_label(self.lb, C["banner_text"])
        lay.addWidget(self.lb, 1)
        b = CrispButton("Dismiss")
        b.clicked.connect(win.dismiss_banner)
        lay.addWidget(b)

    def set_text(self, t):
        self.lb.setText(t)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), C["banner"])
        draw_glyph(p, G_INFO, 24, self.height() / 2, 16, C_AMBER)
        p.end()


T0 = time.monotonic()


def open_window(engine_future):
    """The main window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/startup/windows.json, key "main"; the first time 1080 x 700 centred on the
    pointer's screen; a place off every screen comes back inside the work area). Before show()."""
    from nfua_common.qt import winstate as qws
    w = Window(engine_future)
    w.saver = qws.remember(w, "nfua/startup", "main", default=(1080, 700))
    return w


def app_font():
    """The window font: the shell's ui font role (nfua_common.fonts), 9 pt, hard pixels."""
    from nfua_common import fonts
    f = QFont(fonts.family("ui"))
    f.setPointSizeF(9)
    f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    return f


def main(argv, engine_future, t0=None):
    global T0
    if t0:
        T0 = t0
    from nfua_common.qt import widgets
    # no GL stack and Qt's generic theme (fast start); NFUA_STARTUP_NATIVE_THEME=1 keeps qt6ct
    if os.environ.get("NFUA_STARTUP_NATIVE_THEME"):
        os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
        plain = contextlib.nullcontext()
    else:
        plain = widgets.plain_platform_theme(drop_gl="QT_XCB_GL_INTEGRATION" not in os.environ)
    with plain:
        app = QApplication(argv)
    app.setApplicationName("nfua-startup")
    app.setDesktopFileName("nfua-startup")
    app.setFont(app_font())
    app.setStyleSheet(STYLE)
    follow_theme(app)
    w = open_window(engine_future)
    w.show()
    # SIGTERM / SIGINT / SIGHUP: quit cleanly, but never in the middle of an apply
    import signal

    def on_signal(*_a):
        QTimer.singleShot(0, w.request_quit)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)
    tick = QTimer(w)            # lets Python run its signal handlers while Qt waits
    tick.timeout.connect(lambda: None)
    tick.start(200)
    if os.environ.get("NFUA_STARTUP_TIMING"):
        def painted():
            print(f"window shown {(time.monotonic() - T0) * 1000:.0f} ms at {time.monotonic():.4f}", flush=True)
        QTimer.singleShot(0, painted)
    w.start_loading()
    if os.environ.get("NFUA_STARTUP_QUIT_AFTER"):
        QTimer.singleShot(int(os.environ["NFUA_STARTUP_QUIT_AFTER"]), app.quit)
    rc = app.exec()
    try:
        w.saver()       # a quit by signal / session end hides nothing: keep the last place too
    except Exception:
        pass
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)      # skip PyQt's teardown (it segfaults at exit in other apps here)
