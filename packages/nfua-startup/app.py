"""NFUA Startup window: dark look (File Explorer's colours), hard-pixel fonts."""

import math
import os
import sys
import threading
import time

import contextlib

from PyQt6.QtCore import QPointF, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QPolygonF, QShortcut
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QPushButton, QScrollArea, QSplitter,
                             QVBoxLayout, QWidget)

import wire  # noqa: F401  (finds the library)
import catalog
from crisp import CrispLabel, draw_text, text_width

HERE = os.path.dirname(os.path.abspath(__file__))

# Every interface colour, one pair per role: (dark, light). Dark = the look before the
# shell-wide switch existed; light = the shell's light app look. The C_* QColors below are
# changed IN PLACE by restyle(), so code that holds them (paint code, label lists) follows.
PAIRS = {
    "bg":            ("#202020", "#ffffff"),   # list area
    "pane":          ("#191919", "#f3f3f3"),   # details pane
    "title":         ("#2b2b2b", "#f0f0f0"),   # header strip
    "bar":           ("#2b2b2b", "#f0f0f0"),   # bottom button bar
    "dialog":        ("#2b2b2b", "#f0f0f0"),
    "window":        ("#202020", "#f0f0f0"),   # plain widgets
    "text":          ("#ffffff", "#000000"),
    "dim":           ("#a6a6a6", "#575757"),
    "dim2":          ("#7a7a7a", "#5f5f5f"),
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
    # check box
    "check_off":        ("#c8c8c8", "#333333"),
    "check_off_hover":  ("#ffffff", "#000000"),
    "check_disabled":   ("#5a5a5a", "#c6c6c6"),
    "check_fill_dis":   ("#4d4d4d", "#cccccc"),
    "check_tick":       ("#ffffff", "#ffffff"),
    "check_tick_dis":   ("#9a9a9a", "#ffffff"),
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
    shared slots, a Fluent stand-in for a gap), SIZE logical px centred on (cx, cy), tinted COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


def draw_check(p, rc, checked, enabled=True, hover=False):
    """Dark check box: white frame, accent fill with a white tick when checked."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    if checked:
        p.fillRect(rc, C_ACCENT if enabled else C["check_fill_dis"])
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(C["check_tick"] if enabled else C["check_tick_dis"], 1.6)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        x, y, w, h = rc.x(), rc.y(), rc.width(), rc.height()
        p.drawPolyline(QPolygonF([QPointF(x + w * 0.2, y + h * 0.52), QPointF(x + w * 0.42, y + h * 0.74),
                                  QPointF(x + w * 0.82, y + h * 0.3)]))
    else:
        col = C["check_off_hover"] if hover else C["check_off"]
        if not enabled:
            col = C["check_disabled"]
        p.fillRect(rc.x(), rc.y(), rc.width(), 1, col)
        p.fillRect(rc.x(), rc.bottom(), rc.width(), 1, col)
        p.fillRect(rc.x(), rc.y(), 1, rc.height(), col)
        p.fillRect(rc.right(), rc.y(), 1, rc.height(), col)
    p.restore()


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
    def __init__(self, text, parent=None, primary=False):
        super().__init__(text, parent)
        self.primary = primary
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setMinimumHeight(26)

    def sizeHint(self):
        w = int(text_width(self.text(), self.font(), self)) + 34
        return QSize(max(84, w), 26)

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


# ======================================================================================= list
class ItemList(QWidget):
    """Groups of rows: check box, name, description; status and cost on the right."""
    selected = pyqtSignal(str)
    toggled = pyqtSignal(str, bool)
    ROW = 46
    HEAD = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.items = []
        self.status = {}
        self.state = {}          # id -> checked in the UI
        self.saved = {}          # id -> state on disk
        self.layout_rows = []    # (kind, y, h, payload)
        self.sel = None
        self.hover = None
        self.small = QFont(self.font())
        self.small.setPointSizeF(8.5)
        self.bold = QFont(self.font())
        self.bold.setBold(True)
        self.headf = QFont(self.font())
        self.headf.setPointSizeF(10)

    def set_data(self, items, status, state, saved):
        self.items, self.status, self.state, self.saved = items, status, state, saved
        self._relayout()
        if self.sel is None:
            for k, _y, _h, it in self.layout_rows:
                if k == "row":
                    self.sel = it["id"]
                    self.selected.emit(self.sel)
                    break
        self.update()

    def _relayout(self):
        rows = []
        y = 4
        for g in catalog.groups_for(self.items):
            its = [it for it in self.items if it["group"] == g]
            if not its:
                continue
            rows.append(("head", y, self.HEAD, g))
            y += self.HEAD
            for it in its:
                rows.append(("row", y, self.ROW, it))
                y += self.ROW
        self.layout_rows = rows
        self.setMinimumHeight(y + 8)
        self.updateGeometry()

    def sizeHint(self):
        return QSize(560, (self.layout_rows[-1][1] + self.ROW + 8) if self.layout_rows else 400)

    def row_at(self, y):
        for k, ry, h, payload in self.layout_rows:
            if k == "row" and ry <= y < ry + h:
                return payload
        return None

    def row_rect(self, iid):
        for k, ry, h, payload in self.layout_rows:
            if k == "row" and payload["id"] == iid:
                return QRect(0, ry, self.width(), h)
        return QRect()

    def check_rect(self, ry):
        return QRect(16, ry + 15, 15, 15)

    def enabled(self, it):
        return bool(self.status.get(it["id"], {}).get("installed", True))

    # ---- painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(ev.rect(), C_BG)
        w = self.width()
        f = self.font()
        status_w = min(250, max(170, w // 3))
        for k, y, h, payload in self.layout_rows:
            if y > ev.rect().bottom() or y + h < ev.rect().top():
                continue
            if k == "head":
                n = len([it for it in self.items if it["group"] == payload])
                on = len([it for it in self.items if it["group"] == payload and self.state.get(it["id"])])
                txt = payload
                tw = text_width(txt, self.headf, self)
                draw_text(p, QRect(14, y + 8, w - 28, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                          txt, C["heading"], self.headf)
                cnt = f"{on} of {n} on"
                cw = text_width(cnt, self.small, self)
                draw_text(p, QRect(int(22 + tw), y + 8, int(cw) + 4, 20),
                          Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, cnt, C_DIM2, self.small)
                p.fillRect(int(32 + tw + cw), y + 18, max(0, w - int(46 + tw + cw)), 1, C_LINE)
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
            draw_check(p, self.check_rect(y), bool(self.state.get(iid)), en, iid == self.hover)
            x = 42
            name_w = w - x - status_w - 16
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
            draw_text(p, QRect(x, y + 24, name_w, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._elide(it.get("desc", ""), name_w), C_DIM if en else C_DIM2, self.small)
            # ---- status column
            sx = w - status_w - 12
            line1, dot = self.status_line(it, st)
            if dot is not None:
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot)
                p.drawEllipse(QPointF(sx + 4, y + 15), 3.5, 3.5)
                p.restore()
            draw_text(p, QRect(sx + 14, y + 5, status_w - 14, 19), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._elide(line1, status_w - 14, self.small), C_TEXT if en else C_DIM2, self.small)
            draw_text(p, QRect(sx + 14, y + 24, status_w - 14, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._elide(self.cost_line(it, st), status_w - 14, self.small), C_DIM2, self.small)
        p.end()

    def _elide(self, text, width, font=None):
        font = font or self.small
        if text_width(text, font, self) <= width:
            return text
        while text and text_width(text + "…", font, self) > width:
            text = text[:-1]
        return text.rstrip() + "…"

    @staticmethod
    def status_line(it, st):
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
            rss = sum(pi.get("rss", 0) for pi in pids)
            pid = ", ".join(str(pi["pid"]) for pi in pids[:2]) + ("…" if len(pids) > 2 else "")
            return f"Running · PID {pid} · {fmt_mem(rss)}", C_GREEN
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
                # Xfce starts autostart apps itself (no app-…@autostart unit), so there is no run record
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
        parts.append(it.get("owner", ""))
        return " · ".join(x for x in parts if x)

    # ---- input
    def mouseMoveEvent(self, ev):
        it = self.row_at(int(ev.position().y()))
        h = it["id"] if it else None
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        it = self.row_at(int(ev.position().y()))
        if not it:
            return
        self.select(it["id"])
        x = ev.position().x()
        if x < 40 and self.enabled(it):
            self.toggled.emit(it["id"], not self.state.get(it["id"]))

    def mouseDoubleClickEvent(self, ev):
        it = self.row_at(int(ev.position().y()))
        if it and ev.position().x() >= 40 and self.enabled(it):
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
            it = next(p for k, _y, _h, p in self.layout_rows if k == "row" and p["id"] == self.sel)
            if self.enabled(it):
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


class Details(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 14)
        self.lay.setSpacing(4)
        self.labels = []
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

    def show_item(self, eng, it, st, checked):
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.hide()                 # gone at once, not only when the deferred delete runs
                w.setParent(None)
                w.deleteLater()
        self.labels = []
        self._add(it["name"], C_TEXT, self.big)
        self._add(f"{it['group']} · {it.get('owner', '')}" + (" · essential" if it.get("essential") else ""),
                  C_DIM, self.small)
        self._add(it.get("desc", ""), C_DIM, top=6)
        line, _dot = ItemList.status_line(it, st or {})
        self._add("Status", C_TEXT, self.headf, top=12)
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
            self._add(f"PID {pi['pid']}: {fmt_mem(pi.get('rss'))} RSS, {pi.get('cpu', 0):.2f} s CPU"
                      + (f", up {age / 3600:.1f} h" if age else ""), C_DIM2, self.small)
        self._add("How it starts", C_TEXT, self.headf, top=12)
        self._add(SCHEDULED_TEXT if it.get("scheduled") else KIND_TEXT.get(it["kind"], it["kind"]), C_DIM)
        if it.get("scheduled") and st:
            self._add("Next run: " + (st.get("next") or "none") + (" · last: " + st["last"] if st.get("last") else ""),
                      C_DIM2, self.small)
        if it.get("file"):
            self._add(it["file"].replace(eng.p.home, "~"), C_DIM2, self.small)
        if it.get("unit"):
            self._add(("system " if it["kind"] == "system-unit" else "user ") + ("timer " if it.get("scheduled") else "unit ")
                      + it["unit"], C_DIM2, self.small)
        argv = eng.exec_argv(it)
        if argv:
            self._add("Command", C_TEXT, self.headf, top=12)
            self._add(" ".join(argv).replace(eng.p.home, "~"), C_DIM2, self.small)
        if it.get("quit"):
            self._add("Stopped with: " + " ".join(it["quit"]).replace(eng.p.home, "~"), C_DIM2, self.small)
        self._add("Turning it off" if checked or it["kind"] != "kept-off" else "Turning it on", C_TEXT, self.headf, top=12)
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
        # a long list (a profile with many changes) scrolls inside the dialog, so the buttons stay on a
        # 1366x768 screen (X5); a short one is shown whole, as before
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
        # Every read of the state (first load, F5) and every save gets a number when it starts; only the
        # answer of the newest one is shown. A slow F5 read that started before a Save must not land after
        # it and put the state from before the Save back (self.disk old again: pending() inverted, Save /
        # Undo enabled against the old state). The scans themselves share the engine (eng._units), so they
        # run one at a time: a Save waits for a read still running instead of racing it.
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

        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.setHandleWidth(1)
        self.listw = ItemList()
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.listw)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        split.addWidget(self.scroll)
        self.details = Details()
        dscroll = QScrollArea()
        dscroll.setWidget(self.details)
        dscroll.setWidgetResizable(True)
        self.dscroll = dscroll
        self.bar = bar = QWidget(self)
        split.addWidget(dscroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([650, 430])
        outer.addWidget(split, 1)
        self.pbar = ProfileBar(self)
        outer.addWidget(self.pbar)

        self.on_theme()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 9, 12, 9)
        bl.setSpacing(8)
        self.b_defaults = CrispButton("Restore defaults")
        self.b_history = CrispButton("History")
        self.msg = CrispLabel("")
        style_label(self.msg, C_DIM)
        self.b_revert = CrispButton("Undo changes")
        self.b_save = CrispButton("Save", primary=True)
        self.b_apply = CrispButton("Save and apply now")
        self.b_close = CrispButton("Close")
        for b in (self.b_defaults, self.b_history):
            bl.addWidget(b)
        bl.addWidget(self.msg, 1)
        for b in (self.b_revert, self.b_save, self.b_apply, self.b_close):
            bl.addWidget(b)
        outer.addWidget(bar)

        self.listw.selected.connect(self.on_select)
        self.listw.toggled.connect(self.on_toggle)
        self.b_save.clicked.connect(lambda: self.save(live=False))
        self.b_apply.clicked.connect(lambda: self.save(live=True))
        self.b_revert.clicked.connect(self.revert)
        self.b_close.clicked.connect(self.close)
        self.b_defaults.clicked.connect(self.restore_defaults)
        self.b_history.clicked.connect(self.show_history)
        self.loaded.connect(self.on_loaded)
        self.applied.connect(self.on_applied)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save(live=False))
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)
        self._update_buttons()
        self.msg.setText("Reading…")
        self.listw.setFocus()

    def on_theme(self):
        """Colours that live in style sheets / palettes of this window (called by restyle)."""
        c = colours(MODE["now"])
        self.dscroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background:%s; }" % c["pane"])
        self.bar.setStyleSheet("background:%s;" % c["bar"])
        self.pbar.setStyleSheet("ProfileBar { background:%s; border-top:1px solid %s; }" % (c["pane"], c["line"]))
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
            self.msg.setText("Changes apply at the next login. “Save and apply now” also stops/starts them.")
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

    # ---- selection / toggles
    def on_select(self, iid):
        if not self.eng:
            return
        it = self.eng.item(iid)
        self.details.show_item(self.eng, it, self.status.get(iid), self.ui_state.get(iid))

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
        self.listw.update()
        self.header.set_summary(self.eng, self.status, self.ui_state)
        self.on_select(iid)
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
        self.b_save.setText(f"Save ({n})" if n else "Save")

    def revert(self):
        self.ui_state = dict(self.disk)
        self.listw.state = self.ui_state
        self.listw.update()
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
            title = "Restore defaults" if defaults else ("Save and apply now" if live else "Save")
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
    def choose_profile(self):
        """Change profile…: the three profiles with what each changes here and the memory estimate
        (measured now, read-only), then a confirmation that lists every change; the apply backs up
        the current choices first (Undo profile goes back to exactly them)."""
        import profiles
        if self.busy or not self.eng:
            return
        if self.pending():
            Confirm.ask(self, "Session profile", [("Save or undo your unsaved changes first.", C_TEXT, False)], ["OK"])
            return
        eng = self.eng
        fp = profiles.footprints(eng, self.status)
        st = profiles.status(eng, fp=fp)
        lines = [(f"Now: {profiles.title(st['current'])}. Recommended for this computer: "
                  f"{profiles.title(st['recommended'])} ({'; '.join(st['reasons']) or 'no hints'}). "
                  "A profile is only applied when you choose it here.", C_TEXT, False)]
        for n in profiles.ORDER:
            est = st["estimates"][n]
            n_ch = len(profiles.changes_for(eng, n))
            lines.append((f"{profiles.title(n)}" + ("  (now)" if n == st["current"] else "") +
                          ("  (recommended)" if n == st["recommended"] else ""), C_TEXT, True))
            lines.append((profiles.PROFILES[n]["desc"], C_DIM, False))
            tgt = (f"; target under {est['target_mb']} MB: " + ("met" if est["mb"] < est["target_mb"] else "not met") +
                   " on this computer at its screen scale; a 100 % laptop should need less (not measured)"
                   ) if est["target_mb"] else ""
            lines.append((f"Idle shell about {est['mb']} MB (measured now: {est['now_mb']} MB{tgt}); "
                          f"{n_ch} change(s) here.", C_DIM2, False))
            for note in profiles.PROFILES[n]["notes"]:
                lines.append((note, C_DIM2, False))
        btns = [profiles.title(n) for n in profiles.ORDER] + ["Cancel"]
        c = Confirm.ask(self, "Session profile", lines, btns, default=len(btns) - 1)
        if c is None or c >= len(profiles.ORDER):
            return
        name = profiles.ORDER[c]
        changes = profiles.changes_for(eng, name)
        if not changes:
            Confirm.ask(self, "Session profile", [(f"{profiles.title(name)} is already in place: nothing to change.",
                                                   C_TEXT, False)], ["OK"])
            return
        lines, _clip = self._change_lines(changes, False)
        lines.insert(0, (f"Switch to {profiles.title(name)}. The current choices are backed up first; "
                         "“Undo profile” goes back to exactly them. Takes effect at the next login.", C_TEXT, False))
        for iid, ls in profiles.asks(eng, changes):
            if eng.item(iid).get("essential") or eng.item(iid).get("confirm"):
                lines.append(("⚠ " + " ".join(ls), C_AMBER, False))
        if Confirm.ask(self, f"Apply {profiles.title(name)}", lines, ["Apply", "Cancel"], default=1) != 0:
            return
        self._profile_job(lambda: profiles.apply(eng, name)[0])

    def undo_profile(self):
        import profiles
        if self.busy or not self.eng:
            return
        if self.pending():
            Confirm.ask(self, "Undo profile", [("Save or undo your unsaved changes first.", C_TEXT, False)], ["OK"])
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
        rss = sum(pi.get("rss", 0) for pi in running)
        self.summary = (f"{on} of {n} items start at login  ·  {len(running)} processes running now, "
                        f"{fmt_mem(rss)} RSS")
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
    """The window's session-profile section: the profile now, the hardware recommendation (shown
    only), "Change profile…" and "Undo profile"."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(8)
        self.lb = CrispLabel("Session profile: …")
        style_label(self.lb, C_DIM)
        lay.addWidget(self.lb, 1)
        self.b_choose = CrispButton("Change profile…")
        self.b_undo = CrispButton("Undo profile")
        self.b_choose.clicked.connect(win.choose_profile)
        self.b_undo.clicked.connect(win.undo_profile)
        lay.addWidget(self.b_choose)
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
        except Exception as e:           # noqa: BLE001  (a broken profile read never breaks the window)
            self.info = {}
            self.lb.setText(f"Session profile: could not be read ({e})")
            self.update_buttons()
            return
        st = self.info
        text = f"Session profile: {profiles.title(st['current'])}"
        if st["recommended"] != st["current"]:
            text += f"  ·  recommended for this computer: {profiles.title(st['recommended'])} ({'; '.join(st['reasons'])})"
        else:
            text += "  ·  the one recommended for this computer"
        if st.get("outdated"):
            text += (f"  ·  {profiles.title(st['outdated']['profile'])} changed since it was applied: choose it "
                     "again to turn back on " + ", ".join(eng.name_of(i) for i in st["outdated"]["items"]))
        if st["undo"]:
            text += f"  ·  undo goes back to {profiles.title(st['undo']['to'])}"
        self.lb.setText(text)
        self.update_buttons()

    def update_buttons(self):
        ready = bool(self.win.eng) and not self.win.busy
        self.b_choose.setEnabled(ready)
        self.b_undo.setEnabled(ready and bool(self.info.get("undo")))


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
