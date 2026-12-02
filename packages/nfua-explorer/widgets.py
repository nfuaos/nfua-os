"""Visual building blocks of the file explorer."""

import hashlib
import itertools
import os
from collections import OrderedDict
import pwd
import selectors
import shutil
import subprocess
import sys
import stat as statmod
import threading
import time
import weakref

from PyQt6.QtCore import (QBuffer, QByteArray, QElapsedTimer, QObject, QAbstractTableModel, QEvent, QIODevice,
                          QItemSelection, QItemSelectionModel, QMimeData, QModelIndex, QPoint, QPointF, QRect, QSizeF,
                          QRectF, QSize, QStringListModel, Qt, QTimer, QUrl, pyqtSignal)
from PyQt6.QtGui import (QCursor, QColor, QDrag, QLinearGradient, QFontMetrics, QPainterPath, QIcon, QImage, QImageReader, QPainter, QPen, QPixmap,
                         QPolygonF, QTextLayout, QTextOption)
from PyQt6.QtWidgets import (QMenu, QAbstractItemView, QApplication, QCheckBox, QCompleter, QDialog, QFrame,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView,
                             QProgressBar, QPushButton, QRubberBand, QScrollArea, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QTabBar, QToolButton, QTreeView,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import core
import devices as DV
from core import icon

import look
from look import K

# Every colour is in look.PAIRS (a dark and a light value) and is read from `K` when painting.
# Outside code that still asks for `widgets.C_TEXT` or `widgets.STYLE` gets the value of the
# look in force (module __getattr__ at the end of this file).
_OLD_NAMES = {"C_TITLE": "title", "C_BLACK": "tabrow", "C_NAV": "nav", "C_BG": "bg", "C_SEL": "sel",
              "C_SELF": "selfocus", "C_HOVER": "hover", "C_BORDER": "border", "C_TEXT": "text",
              "C_DIM": "dim", "C_GREY": "disabled", "C_FILE": "file", "C_MANAGE": "manage",
              "C_BAR": "bar", "C_BAR_FULL": "bar_full"}

STYLE_TEMPLATE = """
* { font-family:'%(ui_font)s'; font-size:9pt; }
QToolTip { background:%(tip_bg)s; color:%(text)s; border:1px solid %(tip_border)s; padding:2px 4px; }
QMenu { background:%(menu_bg)s; color:%(text)s; border:1px solid %(menu_border)s; padding:2px 0; }
QMenu::item { padding:3px 34px 3px 12px; min-height:16px; background:transparent; }
QMenu::item:selected { background:%(menu_hover)s; }
QMenu::item:disabled { color:%(disabled)s; }
QMenu::separator { height:1px; background:%(menu_sep)s; margin:3px 0 3px 30px; }
QMenu::icon { padding-left:6px; }
QMenu::indicator { width:14px; height:14px; left:9px; }
QMenu::right-arrow { margin-right:8px; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar:horizontal { background:%(scroll_track)s; height:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:horizontal { background:%(scroll_handle)s; min-width:24px; margin:1px 0; }
QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
QAbstractScrollArea::corner { background:%(scroll_track)s; }
QTreeView, QListView { background:%(bg)s; color:%(text)s; border:none; outline:0;
    selection-background-color:%(selfocus)s; selection-color:%(text)s; }
QTreeView::item { height:22px; border:none; padding-left:2px; }
QListView::item { border:1px solid transparent; padding:1px; color:%(text)s; }
QTreeView::item:hover, QListView::item:hover { background:%(hover)s; }
QTreeView::item:selected, QListView::item:selected { background:%(selfocus)s; color:%(text)s; }
QTreeView::item:selected:!active, QListView::item:selected:!active { background:%(sel)s; }
QHeaderView { background:%(bg)s; border:none; }
QHeaderView::section { background:%(bg)s; color:%(head_text)s; border:none;
    border-right:1px solid %(head_line)s; padding:3px 6px 4px 6px; }
QHeaderView::section:hover { background:%(head_hover)s; }
QHeaderView::section:pressed { background:%(head_pressed)s; }
QSplitter::handle { background:%(splitter)s; }
QDialog, QMessageBox, QInputDialog { background:%(dialog)s; color:%(text)s; }
QLabel { color:%(text)s; }
QPushButton { background:%(button)s; color:%(text)s; border:1px solid %(button_border)s; padding:3px 16px; min-width:52px; min-height:15px; }
QPushButton:hover { border-color:%(button_border_hover)s; background:%(button_hover)s; }
QPushButton:default { border:2px solid %(accent)s; }
QPushButton:pressed { background:%(button_pressed)s; }
QPushButton:disabled { color:%(disabled)s; border-color:%(button_border_off)s; }
QProgressBar { background:%(progress_track)s; border:1px solid %(progress_border)s; height:14px; }
QProgressBar::chunk { background:%(progress_chunk)s; }
"""


def ui_family():
    """The interface font: the shell's "ui" role (nfua_common.fonts), never a family named here
    (audit H-39).  "sans-serif" when the library has no answer."""
    try:
        from nfua_common import fonts
        return fonts.family("ui") or "sans-serif"
    except Exception:
        return "sans-serif"


def ui_font(pt=9):
    """QFont of the "ui" role at PT points: the application font of the Explorer and the desktop."""
    from PyQt6.QtGui import QFont
    f = QFont(ui_family())
    f.setPointSizeF(pt)
    return f


class _SheetFields:
    """`STYLE_TEMPLATE %` fields: the look's colours (K) plus the ui role's family."""

    def __getitem__(self, name):
        if name == "ui_font":
            return ui_family().replace("'", "").replace("\\", "")
        return K[name]


def style_sheet():
    """The application style sheet of the look in force."""
    return STYLE_TEMPLATE % _SheetFields() + indicator_sheet()


def indicator_sheet():
    """Check boxes, radio buttons and the ticks of checkable rows: the shell's shared
    accent form (nfua_common 0.1.21, user decision "Blue everywhere" 2026-11-16): accent fill with
    a white tick, accent ring with a dot, grey when disabled, 13 logical px (Qt scales).  The
    library's box colours and accent; text in the Explorer's own colours."""
    from nfua_common import theme
    from nfua_common.qt import marks
    c = dict(theme.colours(K.mode == "light"), text="%(text)s" % K, text_disabled="%(disabled)s" % K)
    return theme.indicator_qss(c, **marks.for_sheet(c, theme.METRICS["indicator"]))


def menu_point(menu, pos):
    """Where a context menu opens at `pos` (global, logical): its top-left 1 px right of
    and below the point; a side without room flips (the menu ends at the point on that side)
    instead of sliding along the edge, and only that side; what still does not fit is kept
    inside the work area (the screen without the taskbar)."""
    from PyQt6.QtGui import QGuiApplication
    screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
    area = screen.availableGeometry()
    menu.ensurePolished()
    size = menu.sizeHint()
    w, h = size.width(), size.height()
    x = pos.x() + 1 if pos.x() + 1 + w <= area.right() + 1 else pos.x() - w
    y = pos.y() + 1 if pos.y() + 1 + h <= area.bottom() + 1 else pos.y() - h
    x = max(area.left(), min(x, area.right() + 1 - w))
    y = max(area.top(), min(y, area.bottom() + 1 - h))
    return QPoint(x, y)


class ContextMenu(QMenu):
    """A QMenu that opens at menu_point.  Qt alone puts the corner exactly
    on the point and SLIDES a menu along a screen edge (e.g. 29 px left of the pointer at the
    right edge) where menu_point flips it to the pointer's other side.  The Explorer's menu() gives
    these; the Desktop's DesktopMenu should derive from it too (it imports this module)."""

    def exec(self, *args):
        import menuglyphs                  # Cut, Copy, Paste, Delete, Rename, Properties ... symbols
        menuglyphs.decorate(self)
        if args and isinstance(args[0], QPoint):
            args = (menu_point(self, args[0]),) + tuple(args[1:])
        return super().exec(*args)


def pen(color, width=1.0):
    p = QPen(QColor(color), width)
    p.setCapStyle(Qt.PenCapStyle.SquareCap)
    p.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    return p


def draw_chevron(p, cx, cy, direction, size=4.0, color=None, width=1.2):
    """Small open arrow head: direction is one of r, l, d, u (color None = the text colour)."""
    if color is None:
        color = K.text
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(pen(color, width))
    s, h = size, size / 2.0
    if direction == "r":
        pts = [(cx - h, cy - s), (cx + h, cy), (cx - h, cy + s)]
    elif direction == "l":
        pts = [(cx + h, cy - s), (cx - h, cy), (cx + h, cy + s)]
    elif direction == "d":
        pts = [(cx - s, cy - h), (cx, cy + h), (cx + s, cy - h)]
    else:
        pts = [(cx - s, cy + h), (cx, cy - h), (cx + s, cy + h)]
    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))
    p.restore()


def elided(fm, text, width):
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, max(int(width), 0))


# ==========================================================================
# Title bar + ribbon tab row
# ==========================================================================

def _is_light_color(col):
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(col.red()) + 0.7152 * lin(col.green()) + 0.0722 * lin(col.blue()) > 0.35


class Header(QWidget):
    tabClicked = pyqtSignal(str, QPoint)
    qatClicked = pyqtSignal(str)

    def __init__(self, native, parent=None):
        super().__init__(parent)
        self.title_h = 0 if native else 27
        self.tab_h = 24
        self.setFixedHeight(self.title_h + self.tab_h)
        self.setMouseTracking(True)
        self.tabs, self.ctx, self.title = [], None, ""
        self.can_new = False
        self.hover = None
        self.open_tab = None
        self.icon_name = "this_pc"
        self.edition = ""          # "Simple" / "Full" / "Custom": the edition switch, when shown

    def set_state(self, tabs, ctx, title, can_new, icon_name):
        self.tabs, self.ctx, self.title = tabs, ctx, title
        self.can_new, self.icon_name = can_new, icon_name
        self.update()

    def _rects(self):
        r = {}
        fm = self.fontMetrics()
        x, y = 0, self.title_h
        for t in self.tabs + ([self.ctx[1]] if self.ctx else []):
            w = 55 if t == "File" else fm.horizontalAdvance(t) + 23
            if self.ctx and t == self.ctx[1] and self.title_h:
                # the coloured group label above it ("Search Tools", "Drive Tools") must fit:
                # widen the tab under it instead of cutting the label
                w = max(w, fm.horizontalAdvance(self.ctx[0]) + 16)
            r["tab:" + t] = QRect(x, y, w, self.tab_h)
            x += w
        r["tab:?"] = QRect(self.width() - 24, y, 24, self.tab_h)
        if self.edition:
            w = fm.horizontalAdvance(self.edition) + 20
            r["tab:edition"] = QRect(self.width() - 30 - w, y + 3, w, self.tab_h - 6)
        if self.title_h:
            w = self.width()
            fs = look.frames_settings()
            if fs["button_side"] == "left":
                for i, b in enumerate(("close", "min", "max")):
                    r["btn:" + b] = QRect(46 * i, 0, 46, self.title_h)
                qx = max(142, w - 102)
            else:
                for i, b in enumerate(("close", "max", "min")):
                    r["btn:" + b] = QRect(w - 46 * (i + 1), 0, 46, self.title_h)
                qx = 0
            r["qat:props"] = QRect(qx + 33, 3, 22, 21)
            r["qat:newfolder"] = QRect(qx + 55, 3, 22, 21)
        return r

    def _hit(self, pos):
        for k, rc in self._rects().items():
            if rc.contains(pos):
                return k
        return None

    def paintEvent(self, _):
        p = QPainter(self)
        fm = self.fontMetrics()
        rects = self._rects()
        active = self.window().isActiveWindow()
        th = self.title_h
        fs = look.frames_settings() if th else look.DEFAULT_FRAMES
        left_btns = fs["button_side"] == "left"
        qx = max(142, self.width() - 102) if (th and left_btns) else 0
        title_bg = K.title
        custom_title = False
        if th and active:
            if fs["title_follow_accent"]:
                title_bg = K.accent
                custom_title = True
            elif fs["title_active"]:
                title_bg = QColor(fs["title_active"])
                custom_title = True
        if custom_title:
            light_bar = _is_light_color(title_bg)
            fg_active = QColor("#000000") if light_bar else QColor("#ffffff")
            qat_line = QColor(0, 0, 0, 90) if light_bar else QColor(255, 255, 255, 110)
            qat_hover = QColor(0, 0, 0, 26) if light_bar else QColor(255, 255, 255, 40)
            cap_hover = QColor(0, 0, 0, 26) if light_bar else QColor(255, 255, 255, 36)
            cap_down = QColor(0, 0, 0, 51) if light_bar else QColor(255, 255, 255, 60)
        else:
            fg_active = K.text
            qat_line = K.qat_line
            qat_hover = K.qat_hover
            cap_hover = K.caption_hover
            cap_down = K.caption_down
        if th:
            p.fillRect(0, 0, self.width(), th, title_bg)
        p.fillRect(0, th, self.width(), self.tab_h, K.tabrow)
        p.fillRect(0, th + self.tab_h - 1, self.width(), 1, K.tabrow_line)

        title_x = 8
        if th:
            icon(self.icon_name).paint(p, QRect(qx + 4, 6, 16, 16))
            p.setPen(pen(qat_line))
            p.drawLine(qx + 25, 7, qx + 25, 20)
            for key in ("qat:props", "qat:newfolder"):
                if self.hover == key and (key != "qat:newfolder" or self.can_new):
                    p.fillRect(rects[key], qat_hover)
            # properties glyph: a sheet with a red tick
            p.fillRect(QRect(qx + 38, 7, 11, 13), K.qat_sheet)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(pen(K.qat_tick, 1.8))
            p.drawPolyline(QPolygonF([QPointF(qx + 40.5, 13.5), QPointF(qx + 43, 16.5), QPointF(qx + 47.5, 10)]))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setOpacity(1.0 if self.can_new else 0.35)
            icon("folder").paint(p, QRect(qx + 58, 6, 16, 16))
            p.setOpacity(1.0)
            qfg = fg_active if active else K.title_inactive
            p.setPen(pen(qfg))
            p.drawLine(qx + 81, 11, qx + 87, 11)
            draw_chevron(p, qx + 84, 15, "d", 2.5, qfg, 1.0)
            p.setPen(pen(qat_line))
            if left_btns:
                p.drawLine(qx - 2, 7, qx - 2, 20)
                title_x = 46 * 3 + 8
            else:
                p.drawLine(98, 7, 98, 20)
                title_x = 106

        # tabs
        for t in self.tabs:
            rc = rects["tab:" + t]
            if t == "File":
                p.fillRect(rc, K.file if self.hover != "tab:File" else K.file_hover)
            elif self.hover == "tab:" + t or self.open_tab == t:
                p.fillRect(rc, K.tab_hover)
            p.setPen(K.on_accent if t == "File" else K.text)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, t)
        if self.ctx:
            rc = rects["tab:" + self.ctx[1]]
            if self.hover == "tab:" + self.ctx[1] or self.open_tab == self.ctx[1]:
                p.fillRect(rc, K.tab_hover)
            if th:
                top = QRect(rc.x(), 0, rc.width(), th)
                p.fillRect(top, K.manage)
                p.setPen(K.manage_text)
                p.drawText(top, Qt.AlignmentFlag.AlignCenter, self.ctx[0])
                title_x = max(title_x, rc.right() + 15)
            else:
                p.fillRect(rc.x(), rc.y(), rc.width(), 3, K.manage)
            p.setPen(K.text)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, self.ctx[1])

        # edition switch: Simple / Full
        if self.edition:
            rc = rects["tab:edition"]
            on = self.hover == "tab:edition" or self.open_tab == "edition"
            p.fillRect(rc, K.edition_hover if on else K.edition_bg)
            frame_rect(p, rc, K.accent if self.edition != "Simple" else K.edition_off)
            p.setPen(K.text if self.edition != "Simple" else K.dim)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, self.edition)

        # help button on the tab row: the user's "H" of a 3 x 3 grid in the accent colour
        rc = rects["tab:?"]
        colour = K.accent
        if self.hover == "tab:?":
            colour = K.help_hover
        if getattr(self, "pressed", None) == "tab:?":
            colour = QColor(colour).darker(130)
        draw_help_h(p, QRect(rc.center().x() - 7, rc.center().y() - 7, 16, 16), colour)

        if th:
            right = (qx - 8) if left_btns else (self.width() - 46 * 3 - 8)
            align = Qt.AlignmentFlag.AlignVCenter | (
                Qt.AlignmentFlag.AlignHCenter if left_btns else Qt.AlignmentFlag.AlignLeft
            )
            if right > title_x:
                p.setPen(fg_active if active else K.title_inactive)
                p.drawText(QRect(title_x, 0, right - title_x, th), align,
                           elided(fm, self.title, right - title_x))
            # caption buttons
            for b in ("min", "max", "close"):
                rc = rects["btn:" + b]
                hov = self.hover == "btn:" + b
                down = getattr(self, "pressed", None) == "btn:" + b
                if down and hov:            # held down over it (acts on release)
                    p.fillRect(rc, K.close_down if b == "close" else cap_down)
                elif hov or down:
                    p.fillRect(rc, K.close_hover if b == "close" else cap_hover)
                cx, cy = rc.center().x(), rc.center().y() + 1
                col = fg_active if (active or hov) else K.title_inactive
                if b == "close" and hov:
                    col = K.on_accent            # on the red, in both looks
                p.setPen(pen(col))
                if b == "min":
                    p.drawLine(cx - 5, cy, cx + 5, cy)
                elif b == "max":
                    if self.window().isMaximized():
                        p.drawRect(cx - 5, cy - 3, 8, 8)
                        p.drawLine(cx - 3, cy - 5, cx + 5, cy - 5)
                        p.drawLine(cx + 5, cy - 5, cx + 5, cy + 3)
                        p.drawLine(cx - 3, cy - 5, cx - 3, cy - 4)
                        p.drawLine(cx + 4, cy + 3, cx + 5, cy + 3)
                    else:
                        p.drawRect(cx - 5, cy - 5, 10, 10)
                else:
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    p.setPen(pen(col, 1.1))
                    p.drawLine(QPointF(cx - 5, cy - 5), QPointF(cx + 5.5, cy + 5.5))
                    p.drawLine(QPointF(cx + 5.5, cy - 5), QPointF(cx - 5, cy + 5.5))
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hit(e.position().toPoint())
        win = self.window()
        if h is None:
            if e.position().y() < self.title_h and win.windowHandle():
                win.windowHandle().startSystemMove()
        elif h.startswith("tab:"):
            rc = self._rects()[h]
            self.tabClicked.emit(h[4:], self.mapToGlobal(rc.bottomLeft() + QPoint(0, 1)))
        elif h.startswith("btn:"):
            self.pressed = h          # min / max / close act on release over the same button
            self.hover = h
            self.update()
            return
        elif h.startswith("qat:"):
            self.qatClicked.emit(h[4:])
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        pressed, self.pressed = getattr(self, "pressed", None), None
        if e.button() != Qt.MouseButton.LeftButton or not pressed:
            return
        h = self._hit(e.position().toPoint())
        self.hover = h
        self.update()
        if h != pressed:                 # dragged off the button: nothing
            return
        win = self.window()
        if h == "btn:min":
            win.showMinimized()
        elif h == "btn:max":
            win.toggle_maximize()
        elif h == "btn:close":
            win.close()

    def mouseDoubleClickEvent(self, e):
        if self._hit(e.position().toPoint()) is None and e.position().y() < self.title_h:
            self.window().toggle_maximize()


# ==========================================================================
# Back / forward / recent / up buttons
# ==========================================================================

# ---- symbols: the library's shared slots for the old icon-font code points (nfua_common 0.2.13:
# the user's System UI Line set, a Fluent stand-in for a gap), snapped to whole device pixels
G_BACK, G_FWD, G_UP, G_DOWN, G_RIGHT = 0xE72B, 0xE72A, 0xE74A, 0xE70D, 0xE76C
G_REFRESH, G_SEARCH, G_CANCEL = 0xE72C, 0xE721, 0xE711


def draw_glyph(p, code, cx, cy, size, color):
    """Draw the symbol for old icon-font code CODE, `size` px large, centred on (cx, cy), tinted COLOR.
    False when the code has no slot or the slot draws nothing: the caller draws its own shape then."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color))


def frame_rect(p, rc, color):
    """A 1 px frame just inside rc, drawn as four filled bars (exact at any scale)."""
    c = QColor(color)
    x, y, w, h = rc.x(), rc.y(), rc.width(), rc.height()
    p.fillRect(x, y, w, 1, c)
    p.fillRect(x, y + h - 1, w, 1, c)
    p.fillRect(x, y, 1, h, c)
    p.fillRect(x + w - 1, y, 1, h, c)


class ChromeBar(QWidget):
    """The address row: the chrome colour around the fields and a 1 px line under it."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), K.chrome)
        p.fillRect(0, self.height() - 1, self.width(), 1, K.chrome_line)


class NavButton(QWidget):
    clicked = pyqtSignal()

    def __init__(self, kind, width, tip, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(width, 37)
        self.setToolTip(tip)
        self.hover = False

    def enterEvent(self, _):
        self.hover = True
        self.update()

    def leaveEvent(self, _):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = K.disabled if not self.isEnabled() else (K.arrow_hover if self.hover else K.text)
        cx, cy = self.width() / 2.0, 18.5
        code, size = {"back": (G_BACK, 15), "fwd": (G_FWD, 15), "up": (G_UP, 15)}.get(self.kind, (G_DOWN, 7.5))
        if draw_glyph(p, code, cx, cy, size, col):
            return
        p.setPen(pen(col, 1.3))
        if self.kind == "back":
            p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
            p.drawPolyline(QPolygonF([QPointF(cx - 1, cy - 5), QPointF(cx - 6, cy), QPointF(cx - 1, cy + 5)]))
        elif self.kind == "fwd":
            p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
            p.drawPolyline(QPolygonF([QPointF(cx + 1, cy - 5), QPointF(cx + 6, cy), QPointF(cx + 1, cy + 5)]))
        elif self.kind == "up":
            p.drawLine(QPointF(cx, cy - 6), QPointF(cx, cy + 6))
            p.drawPolyline(QPolygonF([QPointF(cx - 5, cy - 1), QPointF(cx, cy - 6), QPointF(cx + 5, cy - 1)]))
        else:
            draw_chevron(p, cx, cy, "d", 3.0, col, 1.2)


# ==========================================================================
# Address bar with breadcrumbs
# ==========================================================================

class AddressBar(QWidget):
    navigate = pyqtSignal(object)
    typed = pyqtSignal(str)
    refresh = pyqtSignal()
    historyMenu = pyqtSignal(QPoint)
    crumbMenu = pyqtSignal(object, QPoint)   # loc (None = root), global position
    dropped = pyqtSignal(list, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.icon_name = "this_pc"
        self.crumbs = []          # [(label, loc)]
        self.edit_text = ""
        self.hover = None
        self._drop_crumb = None
        self._geo = []
        self._drop = QRect()
        self._refresh = QRect()
        self._cut = False
        self.line = QLineEdit(self)
        self.line.setFrame(False)
        look.styled(self.line, "QLineEdit{background:%(nav)s;color:%(text)s;border:none;"
                               "selection-background-color:%(accent)s;selection-color:%(on_accent)s;}")
        self.line.hide()
        self.line.returnPressed.connect(self._commit)
        self.line.installEventFilter(self)
        self.comp_model = QStringListModel(self)
        comp = QCompleter(self.comp_model, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        look.styled(comp.popup(), "QListView{background:%(menu_bg)s;color:%(text)s;border:1px solid %(menu_border)s;}"
                                  "QListView::item{padding:2px 4px;}QListView::item:selected{background:%(menu_hover)s;}")
        self.line.setCompleter(comp)
        self.line.textEdited.connect(self._complete)
        self._comp_dir = None

    def set_location(self, icon_name, crumbs, edit_text):
        self.icon_name, self.crumbs, self.edit_text = icon_name, crumbs, edit_text
        self.line.hide()
        self.update()

    # ---- edit mode
    def start_edit(self):
        self.line.setGeometry(24, 1, self.width() - 24 - 41, self.height() - 2)
        self.line.setText(self.edit_text)
        self.line.show()
        self.line.setFocus()
        self.line.selectAll()
        self.update()

    def _commit(self):
        text = self.line.text().strip()
        self.line.hide()
        self.update()
        if text:
            self.typed.emit(text)

    def _complete(self, text):
        folder = os.path.dirname(os.path.expanduser(text)) if text.startswith(("/", "~")) else None
        if not folder or folder == self._comp_dir:
            return
        self._comp_dir = folder
        prefix = text[:text.rfind("/") + 1]

        def got(dirs, folder=folder, prefix=prefix):
            if folder == self._comp_dir and isinstance(dirs, list):
                self.comp_model.setStringList([prefix + os.path.basename(d) for d in dirs])
        core.run_async(lambda: core.list_subdirs(folder, True), got)

    def eventFilter(self, obj, e):
        if obj is self.line:
            if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
                self.line.hide()
                self.update()
                return True
            if e.type() == QEvent.Type.FocusOut and e.reason() != Qt.FocusReason.PopupFocusReason:
                self.line.hide()
                self.update()
        return False

    # ---- geometry: [(kind, index, rect)] kind = label | chev
    def _layout(self):
        fm = self.fontMetrics()
        avail = self.width() - 41 - 26
        items = [("chev", -1, 15)]
        for i, (label, _) in enumerate(self.crumbs):
            items.append(("label", i, fm.horizontalAdvance(label) + 8))
            items.append(("chev", i, 15))
        # drop leading folders when the path does not fit
        self._cut = False
        while sum(w for _, _, w in items) > avail and len(items) > 3:
            del items[1:3]
            self._cut = True
        x, geo = 24, []
        for kind, i, w in items:
            geo.append((kind, i, QRect(x, 1, w, self.height() - 2)))
            x += w
        self._geo = geo
        w = self.width()
        self._drop = QRect(w - 41, 1, 18, self.height() - 2)
        self._refresh = QRect(w - 22, 1, 21, self.height() - 2)
        return geo

    def _hit(self, pos):
        if self._drop.contains(pos):
            return ("drop", 0)
        if self._refresh.contains(pos):
            return ("refresh", 0)
        for kind, i, rc in self._geo:
            if rc.contains(pos):
                return (kind, i)
        return None

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), K.nav)
        geo = self._layout()
        frame_rect(p, self.rect(), K.border)
        p.fillRect(self.width() - 23, 0, 1, self.height(), K.border)
        icon(self.icon_name).paint(p, QRect(4, 3, 16, 16))
        if not self.line.isVisible():
            for kind, i, rc in geo:
                hov = self.hover in (("label", i), ("chev", i)) or (kind == "label" and self._drop_crumb == i)
                if hov:
                    p.fillRect(rc, K.crumb_hover if (self.hover == (kind, i) or self._drop_crumb == i) else K.crumb_near)
                if kind == "label":
                    p.setPen(K.text)
                    p.drawText(rc, Qt.AlignmentFlag.AlignCenter, self.crumbs[i][0])
                elif i == -1 and self._cut:
                    p.setPen(K.text)
                    p.drawText(rc, Qt.AlignmentFlag.AlignCenter, "«")
                elif not draw_glyph(p, G_RIGHT, rc.x() + rc.width() / 2.0, rc.y() + rc.height() / 2.0 + 0.5,
                                    7.5, K.text):
                    draw_chevron(p, rc.center().x() + 0.5, rc.center().y() + 1, "r", 3.0, K.text, 1.1)
        for key, rc in (("drop", self._drop), ("refresh", self._refresh)):
            if self.hover == (key, 0):
                p.fillRect(rc, K.crumb_near)
        dc = QPointF(self._drop.x() + self._drop.width() / 2.0, self._drop.y() + self._drop.height() / 2.0)
        if not draw_glyph(p, G_DOWN, dc.x(), dc.y() + 0.5, 8.5, K.text):
            draw_chevron(p, self._drop.center().x() + 0.5, self._drop.center().y() + 0.5, "d", 3.0, K.text, 1.1)
        rc_ = QPointF(self._refresh.x() + self._refresh.width() / 2.0,
                      self._refresh.y() + self._refresh.height() / 2.0)
        if draw_glyph(p, G_REFRESH, rc_.x(), rc_.y(), 12.5, K.text):
            return
        # refresh shape when the symbol draws nothing
        c = QPointF(self._refresh.center().x() + 0.5, self._refresh.center().y() + 1.0)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(pen(K.text, 1.2))
        p.drawArc(QRectF(c.x() - 4.5, c.y() - 4.5, 9, 9), 60 * 16, 290 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(K.text)
        p.drawPolygon(QPolygonF([QPointF(c.x() + 1.2, c.y() - 7), QPointF(c.x() + 5.2, c.y() - 4.2),
                                 QPointF(c.x() + 0.8, c.y() - 2.2)]))

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hit(e.position().toPoint())
        if h is None:
            self.start_edit()
        elif h[0] == "drop":
            self.historyMenu.emit(self.mapToGlobal(QPoint(0, self.height())))
        elif h[0] == "refresh":
            self.refresh.emit()
        elif h[0] == "label":
            self.navigate.emit(self.crumbs[h[1]][1])
        elif h[0] == "chev":
            rc = next(rc for kind, i, rc in self._geo if (kind, i) == h)
            loc = None if h[1] < 0 else self.crumbs[h[1]][1]
            self.crumbMenu.emit(loc, self.mapToGlobal(QPoint(rc.x(), self.height())))

    def _drop_target_at(self, pos):
        h = self._hit(pos)
        if h and h[0] == "label":
            i = h[1]
            if 0 <= i < len(self.crumbs):
                loc = self.crumbs[i][1]
                if isinstance(loc, (list, tuple)) and len(loc) >= 2 and loc[0] == "dir":
                    return i, loc[1]
        return None, None

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            i, _d = self._drop_target_at(e.position().toPoint())
            self._drop_crumb = i
            self.update()
            e.acceptProposedAction()
            return
        e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            i, dest = self._drop_target_at(e.position().toPoint())
            if i != self._drop_crumb:
                self._drop_crumb = i
                self.update()
            if dest:
                e.acceptProposedAction()
                return
        e.ignore()

    def dragLeaveEvent(self, _):
        self._drop_crumb = None
        self.update()

    def dropEvent(self, e):
        _i, dest = self._drop_target_at(e.position().toPoint())
        self._drop_crumb = None
        self.update()
        if dest and e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            if paths:
                e.acceptProposedAction()
                self.dropped.emit(paths, dest)
                return
        e.ignore()


class SearchBox(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        # the frame is painted in paintEvent, exactly like the address bar's
        look.styled(self, "QLineEdit{background:%(nav)s;color:%(text)s;border:none;"
                          "padding:0 24px 0 6px;selection-background-color:%(accent)s;}")
        self.setTextMargins(0, 0, 0, 0)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        frame_rect(p, self.rect(), K.field_focus if self.hasFocus() else K.border)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        x, y = self.width() - 15.0, self.height() / 2.0
        if draw_glyph(p, G_CANCEL if self.text() else G_SEARCH, self.width() - 13.0, y,
                      9.5 if self.text() else 12.5, K.text if self.text() else K.search_glyph):
            return
        if self.text():
            p.setPen(pen(K.text, 1.1))
            p.drawLine(QPointF(x - 3.5, y - 3.5), QPointF(x + 3.5, y + 3.5))
            p.drawLine(QPointF(x + 3.5, y - 3.5), QPointF(x - 3.5, y + 3.5))
        else:
            p.setPen(pen(K.search_glyph, 1.2))
            p.drawEllipse(QPointF(x + 1.5, y - 1.5), 3.6, 3.6)
            p.drawLine(QPointF(x - 1.2, y + 1.2), QPointF(x - 5, y + 5))

    def mousePressEvent(self, e):
        if self.text() and e.position().x() > self.width() - 22:
            self.clear()
            self.returnPressed.emit()
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            had = bool(self.text())
            self.clear()
            if had:
                self.returnPressed.emit()
            return
        super().keyPressEvent(e)


# ==========================================================================
# Navigation pane
# ==========================================================================

ROLE = Qt.ItemDataRole.UserRole
# Optional hook, called as DRAG_HOOK(view, mime, paths) before a file drag starts; it may
# return an object whose drag_ended(accepted, inside) runs after the drag.  Unused now.
DRAG_HOOK = None


SEPARATOR = "---"          # a separator line among the pinned folders


class NavPane(QTreeWidget):
    activated_loc = pyqtSignal(object)
    contextRequested = pyqtSignal(object, QPoint)   # node dict, global pos
    dropped = pyqtSignal(list, str)
    pinDropped = pyqtSignal(list, int)              # paths, position (-1 = at the end)
    unpinRequested = pyqtSignal(str)
    PIN_MIME = "application/x-nfua-explorer-pin"

    ROW_H = 24

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.extra = {}            # optional nodes: recent, trash, network, saved searches
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        look.styled(self, "QTreeWidget{background:%(nav)s;border:none;}")
        self.setMinimumWidth(60)
        self.hover_item = None
        self.inside = False
        self.current = None
        self.drop_item = None
        self.drop_line = None      # position in the pinned list where a drop would land
        self.hover_pin = False     # pointer is over the pin of the hovered row
        self.press = None          # (item, pos) of a possible drag of a pinned folder
        self.itemExpanded.connect(self._expanded)
        self.verticalScrollBar().setSingleStep(24)

    # ---- building
    def _item(self, parent, node, expandable=True):
        it = QTreeWidgetItem(parent)
        it.setData(0, ROLE, node)
        it.setSizeHint(0, QSize(10, self.ROW_H))
        if expandable:
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return it

    def rebuild(self, pins, local, network):
        expanded = set()
        current_node = self.current.data(0, ROLE) if self._alive(self.current) else None

        def collect(it):
            n = it.data(0, ROLE)
            if it.isExpanded() and n:
                expanded.add((n["kind"], n.get("path"), n.get("pinned", False)))
            for i in range(it.childCount()):
                collect(it.child(i))
        first = self.topLevelItemCount() == 0
        for i in range(self.topLevelItemCount()):
            collect(self.topLevelItem(i))
        scroll = self.verticalScrollBar().value()
        self.blockSignals(True)
        self.clear()
        self.hover_item = self.current = self.drop_item = self.press = None
        self.drop_line = None
        self.hover_pin = False

        ex = self.extra
        names = self.cfg.get("pin_names", {}) if ex.get("sidebar_edit") else {}
        qa = self._item(self.invisibleRootItem(), {"kind": "qa", "label": "Quick access", "icon": "quick_access"})
        for i, path in enumerate(pins):
            if path == SEPARATOR:
                if ex.get("sidebar_edit"):
                    it = self._item(qa, {"kind": "sep", "index": i, "label": "", "icon": ""}, expandable=False)
                    it.setSizeHint(0, QSize(10, 9))
                continue
            self._item(qa, {"kind": "dir", "path": path, "pinned": True,
                            "label": names.get(path) or os.path.basename(path.rstrip("/")) or path,
                            "icon": core.qa_icon_name(path)})
        if ex.get("recent"):
            self._item(self.invisibleRootItem(), {"kind": "loc", "loc": ["recent"], "label": "Recent files",
                                                  "icon": "qa_recent"}, expandable=False)
        searches = ex.get("searches") or []
        if searches:
            ss = self._item(self.invisibleRootItem(), {"kind": "loc", "loc": ["searches"],
                                                       "label": "Saved searches", "icon": "saved_search"})
            for i, sv in enumerate(searches):
                self._item(ss, {"kind": "saved", "index": i, "loc": ["search", sv.get("base"), sv.get("query", "")],
                                "label": sv.get("name") or sv.get("query", ""), "icon": "saved_search"},
                           expandable=False)
        sp = QTreeWidgetItem(self.invisibleRootItem())
        sp.setSizeHint(0, QSize(10, 12))
        sp.setFlags(Qt.ItemFlag.NoItemFlags)
        pc = self._item(self.invisibleRootItem(), {"kind": "pc", "label": "This PC", "icon": "this_pc"})
        hidden = set(self.cfg.get("hidden_drives", [])) if ex.get("sidebar_edit") and \
            not self.cfg.get("show_hidden_drives") else set()
        for d in local + network:
            if d.get("key") in hidden:
                continue
            self._item(pc, {"kind": "drive", "path": d["mount"], "label": d["name"],
                            "icon": core.drive_icon_name(d),
                            "drive": d}, expandable=bool(d["mount"]))
        net = trash = None
        if ex.get("network"):
            net = self._item(self.invisibleRootItem(), {"kind": "loc", "loc": ["net"], "label": "Network",
                                                        "icon": "network"})
            for h in ex.get("hosts", []):
                self._item(net, {"kind": "loc", "loc": ["net", h], "label": self.cfg.get("hosts", {}).get(h, h),
                                 "icon": "this_pc"}, expandable=False)
        if ex.get("trash"):
            trash = self._item(self.invisibleRootItem(), {"kind": "loc", "loc": ["trash"], "label": "Recycle Bin",
                                                          "icon": "trash_full" if ex.get("trash_full")
                                                          else "trash_empty"}, expandable=False)
        self.blockSignals(False)
        if first:
            qa.setExpanded(True)
            pc.setExpanded(True)
        else:
            self._restore(self.invisibleRootItem(), expanded)
        if current_node:
            self.select_loc(self._loc_of(current_node))
        self.verticalScrollBar().setValue(scroll)

    def _restore(self, parent, expanded):
        for i in range(parent.childCount()):
            it = parent.child(i)
            n = it.data(0, ROLE)
            if n and (n["kind"], n.get("path"), n.get("pinned", False)) in expanded:
                it.setExpanded(True)

    @staticmethod
    def _alive(it):
        try:
            return it is not None and it.treeWidget() is not None
        except RuntimeError:
            return False

    def _expanded(self, it):
        n = it.data(0, ROLE)
        if not n or n["kind"] not in ("dir", "drive") or n.get("loaded") or not n.get("path"):
            return
        n["loaded"] = True
        it.setData(0, ROLE, n)
        path, hidden = n["path"], self.cfg["show_hidden"]

        def got(dirs):
            if not self._alive(it) or not isinstance(dirs, list):
                return
            for d in dirs:
                self._item(it, {"kind": "dir", "path": d, "label": os.path.basename(d),
                                "icon": core.icon_name_for(d, True)})
            if not dirs:
                it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
            self.viewport().update()
        core.run_async(lambda: core.list_subdirs(path, hidden), got)

    def reload_children(self, path):
        """Refresh the already loaded sub-folders of every node showing this folder."""
        def walk(it):
            n = it.data(0, ROLE)
            if n and n.get("path") == path and n.get("loaded") and n["kind"] in ("dir", "drive"):
                was = it.isExpanded()
                it.takeChildren()
                n["loaded"] = False
                it.setData(0, ROLE, n)
                it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                if was:
                    self._expanded(it)
                return
            for i in range(it.childCount()):
                walk(it.child(i))
        walk(self.invisibleRootItem())

    # ---- selection follows the current location
    @staticmethod
    def _loc_of(node):
        if node.get("loc"):
            return tuple(node["loc"])
        if node["kind"] == "qa":
            return ("qa",)
        if node["kind"] == "pc":
            return ("pc",)
        return ("dir", node.get("path"))

    def select_loc(self, loc):
        if self._alive(self.current):
            n = self.current.data(0, ROLE)
            if n and self._loc_of(n) == loc:
                return
        found = None

        def walk(it):
            nonlocal found
            n = it.data(0, ROLE)
            if n and found is None and self._loc_of(n) == loc and (n["kind"] != "dir" or n.get("path")):
                found = it
            for i in range(it.childCount()):
                walk(it.child(i))
        walk(self.invisibleRootItem())
        self.current = found
        self.viewport().update()

    # ---- painting
    def _depth(self, it):
        d = 0
        while it.parent():
            d += 1
            it = it.parent()
        return d

    def _icon_x(self, depth):
        return 26 + (6 if depth >= 1 else 0) + 10 * max(depth - 1, 0)

    def drawRow(self, p, option, index):
        it = self.itemFromIndex(index)
        n = it.data(0, ROLE)
        rc = option.rect
        if not n:
            return
        if it is self.drop_item:
            p.fillRect(rc, K.nav_current_hover)
        elif it is self.current:
            p.fillRect(rc, K.nav_current_hover if it is self.hover_item else K.nav_current)
        elif it is self.hover_item:
            p.fillRect(rc, K.nav_hover)
        if n["kind"] == "sep":
            p.fillRect(QRect(rc.x() + 30, rc.center().y(), max(rc.width() - 44, 10), 1), K.nav_sep)
            return
        depth = self._depth(it)
        ix = self._icon_x(depth)
        cy = rc.center().y()
        expandable = it.childCount() > 0 or \
            it.childIndicatorPolicy() == QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
        if expandable and self.inside:
            draw_chevron(p, ix - 9.5, cy + 0.5, "d" if it.isExpanded() else "r", 3.0,
                         K.text if it.isExpanded() else K.chevron_closed, 1.1)
        icon(n["icon"]).paint(p, QRect(ix, cy - 7, 16, 16))
        right = rc.right() - 4
        if n.get("pinned"):
            if it is self.hover_item and self.hover_pin:
                # the pin turns into a "remove" button under the pointer
                box = QRect(rc.right() - 25, rc.y() + 2, 20, rc.height() - 4)
                p.fillRect(box, K.unpin)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(pen(K.on_accent, 1.3))
                c = QPointF(box.center().x() + 0.5, box.center().y() + 0.5)
                p.drawLine(QPointF(c.x() - 3.5, c.y() - 3.5), QPointF(c.x() + 3.5, c.y() + 3.5))
                p.drawLine(QPointF(c.x() - 3.5, c.y() + 3.5), QPointF(c.x() + 3.5, c.y() - 3.5))
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            else:
                p.setOpacity(1.0 if it is self.hover_item else 0.75)
                icon("pin").paint(p, QRect(rc.right() - 21, cy - 5, 12, 12))
                p.setOpacity(1.0)
            right = rc.right() - 28
        p.setPen(K.text)
        tx = ix + 17 + (1 if depth else 0)
        p.drawText(QRect(tx, rc.y(), right - tx, rc.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   elided(option.fontMetrics, n["label"], right - tx))

    # ---- mouse
    def enterEvent(self, e):
        self.inside = True
        self.viewport().update()

    def leaveEvent(self, e):
        self.inside = False
        self.hover_item = None
        self.hover_pin = False
        self.viewport().update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.drop_line is None:
            return
        qa = self.topLevelItem(0)
        if qa is None:
            return
        n = qa.childCount()
        if n and qa.isExpanded():
            if self.drop_line < n:
                y = self.visualItemRect(qa.child(self.drop_line)).top()
            else:
                y = self.visualItemRect(qa.child(n - 1)).bottom() + 1
        else:
            y = self.visualItemRect(qa).bottom() + 1
        p = QPainter(self.viewport())
        p.fillRect(QRect(22, y - 1, self.viewport().width() - 28, 2), K.bar)

    def _on_pin(self, it, pos):
        n = it.data(0, ROLE) if it else None
        return bool(n and n.get("pinned") and pos.x() >= self.visualItemRect(it).right() - 26)

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.press and e.buttons() & Qt.MouseButton.LeftButton:
            it, start = self.press
            if (pos - start).manhattanLength() >= QApplication.startDragDistance():
                self.press = None
                if self._alive(it):
                    self._drag_pin(it)
                return
        it = self.itemAt(pos)
        on_pin = self._on_pin(it, pos)
        if it is not self.hover_item or on_pin != self.hover_pin:
            self.hover_item, self.hover_pin = it, on_pin
            self.setToolTip("Unpin from Quick access" if on_pin else "")
            self.viewport().update()

    def _drag_pin(self, it):
        from PyQt6.QtGui import QDrag
        n = it.data(0, ROLE)
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(n["path"])])
        md.setData(self.PIN_MIME, n["path"].encode("utf-8", "surrogateescape"))
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(icon(n["icon"]).pixmap(32, 32))
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
                  Qt.DropAction.MoveAction)
        self.drop_item = self.drop_line = None
        self.viewport().update()

    def _on_chevron(self, it, pos):
        ix = self._icon_x(self._depth(it))
        return ix - 18 <= pos.x() < ix - 1

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        it = self.itemAt(pos)
        n = it.data(0, ROLE) if it else None
        self.press = None
        if not n:
            return
        if e.button() == Qt.MouseButton.LeftButton:
            if self._on_pin(it, pos):
                path = n["path"]
                QTimer.singleShot(0, lambda: self.unpinRequested.emit(path))
            elif self._on_chevron(it, pos):
                it.setExpanded(not it.isExpanded())
            else:
                if n.get("pinned"):
                    self.press = (it, pos)
                self.current = it
                self.viewport().update()
                self.activated_loc.emit(n)
        elif e.button() == Qt.MouseButton.RightButton:
            gpos = e.globalPosition().toPoint()
            # after the click is over: the menu may rebuild this tree
            QTimer.singleShot(0, lambda: self.contextRequested.emit(n, gpos))

    def mouseDoubleClickEvent(self, e):
        pos = e.position().toPoint()
        it = self.itemAt(pos)
        if it and it.data(0, ROLE) and e.button() == Qt.MouseButton.LeftButton and not self._on_chevron(it, pos):
            it.setExpanded(not it.isExpanded())

    def mouseReleaseEvent(self, e):
        self.press = None

    # ---- drops
    def _drop_target(self, e):
        """Where a drop would go: (item, node, position).

        position is a place in the pinned list (pin / reorder there), or None
        when the files are to be put into the folder under the pointer."""
        md = e.mimeData()
        if not md.hasUrls():
            return None, None, None
        pos = e.position().toPoint()
        it = self.itemAt(pos)
        qa = self.topLevelItem(0)
        reorder = md.hasFormat(self.PIN_MIME)
        if it is None or qa is None:
            return None, None, None
        n = it.data(0, ROLE)
        if n is None:
            # the gap under the pinned folders
            return (it, None, qa.childCount()) if self.indexOfTopLevelItem(it) == 1 else (None, None, None)
        if n["kind"] == "qa":
            return it, n, qa.childCount()
        if n.get("pinned") and it.parent() is qa:
            rc = self.visualItemRect(it)
            row = qa.indexOfChild(it)
            edge = rc.height() // 2 if reorder else max(rc.height() // 4, 5)
            if pos.y() < rc.top() + edge:
                return it, n, row
            if pos.y() >= rc.bottom() + 1 - edge:
                return it, n, row + 1
        if n["kind"] in ("dir", "drive") and n.get("path") and not reorder:
            return it, n, None
        if n.get("loc") == ["trash"] and not reorder:
            return it, dict(n, path="::trash"), None
        return None, None, None

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        it, n, line = self._drop_target(e)
        into = it if (it is not None and line is None) else None
        if into is not self.drop_item or line != self.drop_line:
            self.drop_item, self.drop_line = into, line
            self.viewport().update()
        if it is None:
            e.ignore()
        elif line is not None:
            self._accept_pin(e)
        else:
            e.acceptProposedAction()

    @staticmethod
    def _accept_pin(e):
        # pinning never moves the folder itself
        for a in (Qt.DropAction.LinkAction, Qt.DropAction.CopyAction):
            if e.possibleActions() & a:
                e.setDropAction(a)
                e.accept()
                return
        e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.drop_item = self.drop_line = None
        self.viewport().update()

    def dropEvent(self, e):
        it, n, line = self._drop_target(e)
        self.drop_item = self.drop_line = None
        self.viewport().update()
        if it is None:
            return
        paths = DV.paths_of_mime(e.mimeData())
        if line is not None:
            paths = [p for p in paths if not DV.is_uri(p)]
            self._accept_pin(e)
            QTimer.singleShot(0, lambda: self.pinDropped.emit(paths, line))
        else:
            e.acceptProposedAction()
            self.dropped.emit(paths, n["path"])


# ==========================================================================
# "This PC" view: groups of drive tiles
# ==========================================================================

class NoticeBar(QFrame):
    """The yellow info bar above the file list (an unclean/hibernated NTFS drive): a text, a
    link at its end, an optional button, and a close cross."""
    linkClicked = pyqtSignal()
    buttonClicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("notice")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 6, 5)
        lay.setSpacing(10)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.linkActivated.connect(lambda _h: self.linkClicked.emit())
        lay.addWidget(self.text, 1)
        self.button = QPushButton()
        self.button.clicked.connect(self.buttonClicked.emit)
        lay.addWidget(self.button)
        self.close_btn = QToolButton()
        self.close_btn.setText("\u2715")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setToolTip("Close")
        self.close_btn.clicked.connect(self._close)
        lay.addWidget(self.close_btn)
        look.styled(self, "QFrame#notice{background:%(notice_bg)s;border-bottom:1px solid %(notice_line)s;}"
                          "QFrame#notice QLabel{color:%(text)s;background:transparent;}")
        self.key = None
        self.hide()

    def _close(self):
        self.setProperty("closed_for", self.key)      # stays closed while on that drive
        self.hide()

    def show_note(self, key, message, link="", button=""):
        import html
        self.key = key
        t = html.escape(message)
        if link:
            t += f' <a href="#how">{html.escape(link)}</a>'
        self.text.setText(t)
        self.button.setText(button)
        self.button.setVisible(bool(button))
        self.show()


# The help button's "H" (user, 2026-11-20; slot explorer.help, nfua-art/help-h): 3 x 3 squares, the
# top and bottom middle ones left out; square / gap on whole device pixels per size (the art's own
# table), centred; drawn in the live accent colour, so it follows the accent picker.
HELP_GRID = {16: (4, 1), 20: (5, 2), 24: (6, 2), 32: (8, 2), 40: (10, 3), 48: (12, 4), 64: (16, 5)}
HELP_CELLS = ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (0, 2), (2, 2))


def help_h_cells(px):
    """[(x, y, side)] of the H's squares in a px x px device box."""
    sq, gap = HELP_GRID.get(px) or (max(int(px * 0.25), 1), max(int(round(px * 0.075)), 1))
    total = 3 * sq + 2 * gap
    off = (px - total) // 2
    return [(off + c * (sq + gap), off + r * (sq + gap), sq) for c, r in HELP_CELLS]


def draw_help_h(p, rect, colour):
    """The H in the logical square `rect`, on whole device pixels."""
    t = p.deviceTransform()
    dpr = t.m11() if t.m11() > 0 else 1.0
    px = int(round(rect.width() * dpr))
    o = t.map(QPointF(rect.topLeft()))
    ox, oy = int(round(o.x())), int(round(o.y()))
    back, _ok = t.inverted()             # device pixels -> this painter's coordinates (the
    p.save()                             # high-DPI scale stays in force whatever we reset)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(Qt.PenStyle.NoPen)
    for x, y, side in help_h_cells(px):
        a = back.map(QPointF(ox + x, oy + y))
        b = back.map(QPointF(ox + x + side, oy + y + side))
        p.fillRect(QRectF(a, b), colour)
    p.restore()


DEVICE_KINDS = {"phone": "Portable device", "iphone": "Phone", "camera": "Camera"}     # no vendor names (wave B2)


class PCCanvas(QWidget):
    opened = pyqtSignal(object)
    selectionChanged = pyqtSignal()
    contextRequested = pyqtSignal(object, QPoint)
    backgroundKey = pyqtSignal(object)

    TILE_W, TILE_H, PITCH_X, PITCH_Y, HEAD_H = 249, 53, 252, 58, 28

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.groups = [("Devices and drives", []), ("Network locations", [])]
        self.filter = ""
        self.hide_drives = False  # sidebar_edit feature: leave out drives the user hid
        self.selected = None      # drive key
        self.hover = None
        self.items = []           # (kind, key, rect, data)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_drives(self, local, network):
        hidden = set(self.cfg.get("hidden_drives", [])) if self.hide_drives and \
            not self.cfg.get("show_hidden_drives") else set()
        if hidden:
            local = [d for d in local if d.get("key") not in hidden]
            network = [d for d in network if d.get("key") not in hidden]
        self.groups = [("Devices and drives", local), ("Network locations", network)]
        self.relayout()

    def set_filter(self, text):
        self.filter = text.strip().lower()
        self.relayout()

    def drives(self):
        return [d for _, ds in self.groups for d in ds if not self.filter or self.filter in d["name"].lower()]

    def selected_drive(self):
        return next((d for d in self.drives() if d["key"] == self.selected), None)

    def relayout(self):
        w = max(self.width(), 100)
        cols = max(1, (w - 18 - 8) // self.PITCH_X)
        y, items = 0, []
        for title, drives in self.groups:
            drives = [d for d in drives if not self.filter or self.filter in d["name"].lower()]
            if not drives:
                continue
            items.append(("head", title, QRect(0, y, w, self.HEAD_H), len(drives)))
            y += self.HEAD_H
            if title in self.cfg["collapsed"]:
                continue
            for i, d in enumerate(drives):
                items.append(("tile", d["key"], QRect(18 + (i % cols) * self.PITCH_X,
                                                      y + (i // cols) * self.PITCH_Y,
                                                      self.TILE_W, self.TILE_H), d))
            rows = (len(drives) + cols - 1) // cols
            y += rows * self.PITCH_Y - (self.PITCH_Y - self.TILE_H)
        self.items = items
        self.cols = cols
        self.setMinimumHeight(y + 20)
        self.update()

    def resizeEvent(self, _):
        self.relayout()

    def paintEvent(self, _):
        p = QPainter(self)
        fm = self.fontMetrics()
        focused = self.hasFocus()
        p.fillRect(self.rect(), K.pc_bg)       # painted here: a palette set on a child of a styled widget is lost
        for kind, key, rc, data in self.items:
            if kind == "head":
                collapsed = key in self.cfg["collapsed"]
                cy = rc.y() + 15
                draw_chevron(p, 14.5, cy + 0.5, "r" if collapsed else "d", 3.0, K.group_chevron, 1.1)
                text = f"{key} ({data})"
                p.setPen(K.group_hover if self.hover == ("head", key) else K.text)
                p.drawText(QRect(25, rc.y() + 3, rc.width(), 24),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
                x0 = 25 + fm.horizontalAdvance(text) + 8
                p.fillRect(x0, cy, max(rc.width() - x0 - 6, 0), 1, K.group_line)
                continue
            d = data
            if key == self.selected:
                p.fillRect(rc, K.selfocus if focused else K.sel)
                if self.hover == ("tile", key):
                    p.fillRect(rc, K.selfocus)
            elif self.hover == ("tile", key):
                p.fillRect(rc, K.hover)
            name = core.drive_icon_name(d)
            icon(name).paint(p, QRect(rc.x() + 3, rc.y() + 3, 48, 48))
            p.setPen(K.text)
            tx = rc.x() + 56
            has_bar = d.get("free") is not None and d.get("total")
            if has_bar:
                p.drawText(QRect(tx, rc.y() + 1, 190, 18),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           elided(fm, d["name"], 190))
                bar = QRect(rc.x() + 55, rc.y() + 19, 190, 15)
                p.fillRect(bar, K.progress_border)
                inner = bar.adjusted(1, 1, -1, -1)
                p.fillRect(inner, K.progress_track)
                used = 1.0 - d["free"] / d["total"]
                fill = int(round(inner.width() * min(max(used, 0.0), 1.0)))
                if fill:
                    p.fillRect(inner.x(), inner.y(), fill, inner.height(),
                               K.bar_full if d["free"] / d["total"] < 0.10 else K.bar)
                p.setPen(K.dim)
                p.drawText(QRect(tx, rc.y() + 35, 190, 17),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           f"{core.fmt_size(d['free'])} free of {core.fmt_size(d['total'])}")
            else:
                p.drawText(QRect(tx, rc.y() + 1, 190, 18),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           elided(fm, d["name"], 190))
                if d.get("locked"):
                    import encrypted_drives as _ed
                    sub1, sub2 = _ed.subtitle_lines(d, core.fmt_size)
                    p.setPen(K.dim)
                    p.drawText(QRect(tx, rc.y() + 18, 190, 17),
                               Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                               elided(fm, sub1, 190))
                    p.setPen(K.note)
                    p.drawText(QRect(tx, rc.y() + 35, 190, 17),
                               Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                               elided(fm, sub2, 190))
                else:
                    sub = ("Disconnected" if d["kind"] == "disconnected" else
                           "Empty optical drive" if d.get("optical_empty") else
                           DEVICE_KINDS.get(d["kind"]) if d.get("device") else None)
                    if sub:
                        p.setPen(K.dim)
                        p.drawText(QRect(tx, rc.y() + 18, 190, 17),
                                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sub)

    def _hit(self, pos):
        for kind, key, rc, data in self.items:
            if kind == "tile" and rc.contains(pos):
                return ("tile", key)
            if kind == "head" and rc.contains(pos):
                return ("head", key)
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def focusInEvent(self, _):
        self.update()

    def focusOutEvent(self, _):
        self.update()

    def select(self, key):
        if key != self.selected:
            self.selected = key
            self.selectionChanged.emit()
        self.update()

    def mousePressEvent(self, e):
        self.setFocus()
        h = self._hit(e.position().toPoint())
        if h and h[0] == "head":
            if e.button() == Qt.MouseButton.LeftButton:
                c = self.cfg["collapsed"]
                c.remove(h[1]) if h[1] in c else c.append(h[1])
                self.relayout()
            return
        self.select(h[1] if h else None)
        if e.button() == Qt.MouseButton.RightButton:
            self.contextRequested.emit(self.selected_drive(), e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h and h[0] == "tile" and e.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(self.selected_drive())

    def keyPressEvent(self, e):
        tiles = [(key, rc) for kind, key, rc, _ in self.items if kind == "tile"]
        keys = [k for k, _ in tiles]
        k = e.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.selected in keys \
                and not e.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.opened.emit(self.selected_drive())
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End) and keys:
            if self.selected not in keys:
                self.select(keys[0])
                return
            i = keys.index(self.selected)
            step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -self.cols,
                    Qt.Key.Key_Down: self.cols, Qt.Key.Key_Home: -len(keys), Qt.Key.Key_End: len(keys)}[k]
            self.select(keys[min(max(i + step, 0), len(keys) - 1)])
        elif e.text() and e.text().isprintable() and not e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            ch = e.text().lower()
            names = {d["key"]: d["name"].lower() for d in self.drives()}
            order = keys[keys.index(self.selected) + 1:] + keys if self.selected in keys else keys
            for key in order:
                if names.get(key, "").startswith(ch):
                    self.select(key)
                    break
        else:
            self.backgroundKey.emit(e)


def _fill_bg(w):
    """The widget's own background = the content colour of the look in force."""
    pal = w.palette()
    pal.setColor(w.backgroundRole(), K.bg)
    w.setPalette(pal)


class PCView(QScrollArea):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.canvas = PCCanvas(cfg)
        self.setWidget(self.canvas)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        look.styled(self, "QScrollArea{background:%(bg)s;border:none;}")
        self.canvas.setAutoFillBackground(True)
        _fill_bg(self.canvas)


# ==========================================================================
# Folder contents: model + details / icon views
# ==========================================================================

import exwire as _EW                                   # noqa: E402
THUMB_DIR = _EW.cache_path("thumbs")
THUMB_DISK_MAX_BYTES = 256 * 1024 * 1024
_DISK_PRUNE_EVERY = 64
_DISK_WRITES = 0
_DISK_PRUNE_LOCK = threading.Lock()
THUMB_MAX_BYTES = 128 * 1024 * 1024
THUMB_MAX_SVG_BYTES = 16 * 1024 * 1024
THUMB_MAX_PDF_BYTES = 128 * 1024 * 1024
THUMB_MAX_DIM = 16384
THUMB_MAX_PIXELS = 100_000_000
THUMB_FFMPEG_MAX_STDOUT = 8 * 1024 * 1024
THUMB_PDF_MAX_STDOUT = 8 * 1024 * 1024
THUMB_PDF_TIMEOUT = 8
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
PDFTOPPM = shutil.which("pdftoppm")
MEDIA_EXT = core.VIDEO_EXT | core.AUDIO_EXT


def can_thumb(ext):
    """True when EXT has a thumbnailer available."""
    return bool(ext and (ext in core.THUMB_EXT or (FFMPEG and ext in MEDIA_EXT) or (PDFTOPPM and ext == "pdf")))


def _film_strip(img):
    """Add sprocket-hole strips left and right, like a piece of film."""
    w, h = img.width(), img.height()
    sw = max(int(max(w, h) * 0.075), 6)
    out = QImage(w + 2 * sw, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QColor("#000000"))
    p = QPainter(out)
    p.drawImage(sw, 0, img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#e8e8e8"))
    hw, hh = sw * 0.5, sw * 0.42
    pitch = hh * 2.3
    n = max(int(h / pitch), 1)
    y0 = (h - (n - 1) * pitch - hh) / 2.0
    for i in range(n):
        y = y0 + i * pitch
        for x in ((sw - hw) / 2.0, w + sw + (sw - hw) / 2.0):
            p.drawRoundedRect(QRectF(x, y, hw, hh), hh * 0.25, hh * 0.25)
    p.end()
    return out


def _ensure_thumb_dir():
    os.makedirs(THUMB_DIR, mode=0o700, exist_ok=True)
    os.chmod(THUMB_DIR, 0o700)


def _touch_thumb_cache(path):
    """Refresh mtime on cache hits (at most once a minute) so LRU eviction drops cold entries."""
    try:
        st = os.stat(path)
        if time.time() - st.st_mtime > 60.0:
            os.utime(path, None)
    except OSError:
        pass


def prune_disk_thumb_cache(thumb_dir=None, max_bytes=None, blocking=True):
    """Enforce a size cap on the disk thumbnail cache via mtime LRU eviction.
    Returns (removed_count, freed_bytes)."""
    d = thumb_dir or THUMB_DIR
    cap = THUMB_DISK_MAX_BYTES if max_bytes is None else int(max_bytes)
    if cap <= 0 or not os.path.isdir(d):
        return 0, 0
    if not _DISK_PRUNE_LOCK.acquire(blocking=blocking):
        return 0, 0
    removed = freed = 0
    try:
        core.set_idle_io_priority(19)
        entries = []
        total = 0
        now = time.time()
        try:
            with os.scandir(d) as it:
                for de in it:
                    name = de.name
                    try:
                        st = de.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not statmod.S_ISREG(st.st_mode):
                        continue
                    if name.endswith(".tmp"):
                        if now - st.st_mtime > 3600:
                            try:
                                os.unlink(de.path)
                            except OSError:
                                pass
                        continue
                    if not (name.endswith(".png") or name.endswith(".none")):
                        continue
                    total += st.st_size
                    entries.append((st.st_mtime_ns, st.st_size, de.path))
        except OSError:
            return 0, 0
        if total <= cap:
            return 0, 0
        target = int(cap * 0.85)
        entries.sort(key=lambda item: item[0])
        for _mt, sz, path in entries:
            if total <= target:
                break
            try:
                os.unlink(path)
                total -= sz
                removed += 1
                freed += sz
            except OSError:
                pass
    finally:
        _DISK_PRUNE_LOCK.release()
    return removed, freed


def _note_disk_cache_write():
    global _DISK_WRITES
    _DISK_WRITES += 1
    if _DISK_WRITES >= _DISK_PRUNE_EVERY:
        _DISK_WRITES = 0
        threading.Thread(
            target=prune_disk_thumb_cache, args=(THUMB_DIR, THUMB_DISK_MAX_BYTES, False),
            daemon=True, name="nfx-thumb-prune",
        ).start()


def _save_thumb_png(img, cache):
    _ensure_thumb_dir()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, "PNG"):
        return
    part = "%s.%d.%d.tmp" % (cache, os.getpid(), threading.get_ident())
    try:
        os.unlink(part)
    except OSError:
        pass
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(bytes(ba))
        os.chmod(part, 0o600)
        os.replace(part, cache)
        _note_disk_cache_write()
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise


def _ffmpeg_frame(path, seek, square=False, side=320):
    # keyframes only and two threads: about a fifth of the CPU time and a third of the
    # memory of a full decode (4K HEVC: 0.4 instead of 2.1 CPU-seconds, 280 instead of 890 MB)
    abs_path = os.path.abspath(path)
    if not os.path.isfile(abs_path):
        return None
    cmd = [FFMPEG, "-v", "error", "-nostdin", "-threads", "2"]
    if seek:
        cmd += ["-ss", f"{seek:.2f}"]
    cmd += ["-skip_frame", "nokey", "-protocol_whitelist", "file"]
    vf = f"scale={side}:{side}:force_original_aspect_ratio=decrease"
    if square:
        # the middle of the picture, no wider than it is tall (and at most 5:4 upright)
        vf = "scale='trunc(iw*sar/2)*2':ih,setsar=1,crop='min(iw,ih)':'min(ih,iw*1.25)'," + vf
    cmd += ["-i", "file:" + abs_path, "-frames:v", "1", "-an", "-sn",
            "-vf", vf,
            "-f", "image2pipe", "-c:v", "png", "pipe:1"]
    proc = None
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        data = _read_bounded_stdout(proc, 25, THUMB_FFMPEG_MAX_STDOUT)
    except Exception:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=1)
        return None
    if not data or proc.returncode != 0:
        return None
    img = QImage.fromData(data)
    return None if img.isNull() else img


def _read_bounded_stdout(proc, timeout, max_bytes):
    """Read proc.stdout up to max_bytes within timeout seconds, killing on timeout or overflow."""
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    chunks = []
    total = 0
    deadline = time.monotonic() + timeout
    try:
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                proc.kill()
                return None
            if not sel.select(timeout=rem):
                proc.kill()
                return None
            try:
                chunk = os.read(proc.stdout.fileno(), 65536)
            except OSError:
                break
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                proc.kill()
                return None
            chunks.append(chunk)
    finally:
        sel.close()
        try:
            proc.stdout.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1)
    return b"".join(chunks)


def _pdf_page1(path, side, timeout=THUMB_PDF_TIMEOUT):
    """Render page 1 of a PDF via pdftoppm with strict size, timeout, stdout and pixel caps."""
    if not PDFTOPPM:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not statmod.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > THUMB_MAX_PDF_BYTES:
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
    except OSError:
        return None
    if b"%PDF-" not in head:
        return None
    proc = None
    try:
        proc = subprocess.Popen(
            [PDFTOPPM, "-png", "-singlefile", "-f", "1", "-l", "1",
             "-scale-to", str(int(side)), "--", path],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        data = _read_bounded_stdout(proc, timeout, THUMB_PDF_MAX_STDOUT)
    except Exception:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=1)
        return None
    if not data or proc.returncode != 0:
        return None
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    r = QImageReader(buf, b"png")
    sz = r.size()
    if sz.isValid():
        if (sz.width() <= 0 or sz.height() <= 0 or sz.width() > THUMB_MAX_DIM
                or sz.height() > THUMB_MAX_DIM or sz.width() * sz.height() > THUMB_MAX_PIXELS):
            return None
        if sz.width() > side or sz.height() > side:
            r.setScaledSize(sz.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio))
    img = r.read()
    if (img.isNull() or img.width() <= 0 or img.height() <= 0
            or img.width() > THUMB_MAX_DIM or img.height() > THUMB_MAX_DIM
            or img.width() * img.height() > THUMB_MAX_PIXELS):
        return None
    return img


def _load_thumb(path, plain=False, cancel_check=None):
    """Preview image for a picture, video (a frame), audio file (cover art), or PDF page 1.
    plain: a video frame as it is, uncropped and without the film strip."""
    core.set_idle_io_priority(19)
    if core._wait_if_fullscreen(cancel_check):
        return None
    ext = core.ext_of(os.path.basename(path))
    if ext == "pdf" and not PDFTOPPM:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    side = 480 if plain else 320      # folder faces are drawn larger than file previews
    tag = "|plain480" if plain else ("|sq" if ext in core.VIDEO_EXT else "")
    cache = os.path.join(THUMB_DIR, hashlib.md5(
        f"{path}|{st.st_mtime_ns}|{st.st_size}{tag}".encode("utf-8", "surrogateescape")).hexdigest() + ".png")
    if os.path.exists(cache):
        img = QImage(cache)
        if not img.isNull():
            _touch_thumb_cache(cache)
            return img
    if core._wait_if_fullscreen(cancel_check):
        return None
    img = None
    if ext == "pdf":
        img = _pdf_page1(path, side)
        if img is None:
            return None
        save = True
    elif ext in MEDIA_EXT:
        if not FFMPEG:
            return None
        video = ext in core.VIDEO_EXT
        seek = 0.0
        if video and FFPROBE:
            proc = None
            try:
                proc = subprocess.Popen(
                    [FFPROBE, "-v", "error", "-protocol_whitelist", "file",
                     "-show_entries", "format=duration", "-of", "csv=p=0", "--", "file:" + os.path.abspath(path)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                out = _read_bounded_stdout(proc, 15, 65536)
                if out and proc.returncode == 0:
                    seek = min(float(out.decode("utf-8", "replace").strip()) * 0.15, 120.0)
            except Exception:
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=1)
                seek = 0.0
        if cancel_check and cancel_check():
            return None
        img = _ffmpeg_frame(path, seek, video and not plain, side)
        if img is None and seek and not (cancel_check and cancel_check()):
            img = _ffmpeg_frame(path, 0.0, video and not plain, side)
        if img is None:
            return None
        if video and not plain:
            img = _film_strip(img)
        save = True
    else:
        max_bytes = THUMB_MAX_SVG_BYTES if ext == "svg" else THUMB_MAX_BYTES
        if st.st_size > max_bytes:
            return None
        r = QImageReader(path)
        r.setAutoTransform(True)
        sz = r.size()
        if sz.isValid():
            if (sz.width() <= 0 or sz.height() <= 0 or sz.width() > THUMB_MAX_DIM
                    or sz.height() > THUMB_MAX_DIM or sz.width() * sz.height() > THUMB_MAX_PIXELS):
                return None
            if sz.width() > side or sz.height() > side:
                r.setScaledSize(sz.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio))
        elif ext == "svg":
            r.setScaledSize(QSize(side, side))
        img = r.read()
        if (img.isNull() or img.width() <= 0 or img.height() <= 0
                or img.width() > THUMB_MAX_DIM or img.height() > THUMB_MAX_DIM
                or img.width() * img.height() > THUMB_MAX_PIXELS):
            return None
        save = st.st_size > 512 * 1024      # small pictures are quick to read again
    if cancel_check and cancel_check():
        return None
    if save:
        try:
            _save_thumb_png(img, cache)
        except OSError:
            pass
    return img


# ---- folders: a picture of what is inside, tucked into the folder icon
_COVER_NAMES = ("cover", "folder", "poster", "front", "thumb", "albumart")
_FOLDER_SCAN_LOCAL = 2000   # entries looked at per local folder
_FOLDER_SCAN_NET = 300      # entries looked at per network folder
_FOLDER_SCAN = _FOLDER_SCAN_NET
_FOLDER_SUBDIRS = 4         # sub-folders tried when the folder itself has no media


def _sort_folder_images(entries, net):
    """Order candidate images: natural filename order on network shares (no stat flood),
    newest st_mtime_ns first with deterministic filename/path tie-breaker locally."""
    if net:
        return sorted((e.path for e in entries), key=lambda p: (core.natural_key(os.path.basename(p)), p))
    timed = []
    for e in entries:
        try:
            timed.append((e.stat().st_mtime_ns, e.path))
        except OSError:
            continue
    return [p for _, p in sorted(
        timed,
        key=lambda item: (-item[0], core.natural_key(os.path.basename(item[1])), item[1]),
    )]


def _scan_folder_media(path, collect_subdirs=False):
    """Scan up to _FOLDER_SCAN_LOCAL (or _FOLDER_SCAN_NET on network paths) entries."""
    net = _is_network_path(path)
    scan_cap = _FOLDER_SCAN_NET if net else _FOLDER_SCAN_LOCAL
    covers, videos, images, subdirs = [], [], [], []
    try:
        with os.scandir(path) as it:
            for e in itertools.islice(it, scan_cap):
                name = e.name
                if name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        if collect_subdirs:
                            subdirs.append(e.path)
                        continue
                    if not e.is_file():
                        continue
                    ext = core.ext_of(name)
                    if ext in core.THUMB_EXT:
                        stem = name.rsplit(".", 1)[0].lower()
                        (covers if stem in _COVER_NAMES else images).append(e)
                    elif FFMPEG and ext in core.VIDEO_EXT and "sample" not in name.lower():
                        videos.append((e.stat().st_size, e.path))
                except OSError:
                    continue
    except OSError:
        return None
    return net, [e.path for e in covers], images, videos, subdirs


def _folder_media(path, depth=1):
    """The file that best shows what a folder holds: a cover picture, else its largest
    video, else its newest local (or first network) picture, else from a sub-folder."""
    scanned = _scan_folder_media(path, collect_subdirs=depth > 0)
    if scanned is None:
        return None
    net, covers, images, videos, subdirs = scanned
    if covers:
        return sorted(covers)[0]
    if videos and FFMPEG:
        return max(videos)[1]
    if images:
        ordered = _sort_folder_images(images, net)
        if ordered:
            return ordered[0]
    if depth > 0:
        for d in sorted(subdirs, key=lambda p: core.natural_key(os.path.basename(p)))[:_FOLDER_SUBDIRS]:
            found = _folder_media(d, depth - 1)
            if found:
                return found
    return None


def _folder_with_picture(pic):
    """One picture or a list (up to 3): see _folder_with_pictures."""
    return _folder_with_pictures([] if pic is None else (pic if isinstance(pic, list) else [pic]))


def _folder_with_pictures(pics):
    """The chosen set's folder (key folder_icons) with pictures of its contents ON its front, fully
    visible, as the live preview has it (the user, 2026-11-20: "keep folder previews like in live
    style where it is fully visible on front"): the picture fills the front face inside a thin rim
    of the folder, a dark 1 px line around it; rounded corners on Classic, the cut corner on
    Esports.  Several pictures (up to three) stack on the face, the top one whole, the ones behind
    peeking out up and to the right.  512 px so Extra large icons stay sharp.  No pictures = the
    plain folder."""
    S = 512
    u = S / 32.0                        # the sets' svgs: 32 x 32, front panel 2..30 x 10.5..28
    out = QImage(S, S, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    base = core.folder_image(S)
    p.drawImage(0, 0, base)
    pics = [x for x in pics[:3] if x is not None and not x.isNull()]
    n = len(pics)
    if n:                               # the user, 2026-11-20: "expand preview to use whole space until
        # near top border": the front grows up to the back's top edge (8u, right of the tab) in the
        # front's own colour (only over the back's own pixels, so its outline and corners stay), and
        # the picture fills it inside the same thin rim (1.1u) on all four sides; the tab stays
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        p.fillRect(QRectF(0, 8.0 * u, S, 3.0 * u), base.pixelColor(int(16 * u), int(20 * u)))
        p.restore()
    face = QRectF(3.1 * u, 9.1 * u, 25.8 * u, 17.8 * u)
    classic = core.folder_icons() == "classic"
    step = 1.1 * u
    w, h = face.width() - (n - 1) * step, face.height() - (n - 1) * step

    def shape(r):
        path = QPainterPath()
        if classic:
            path.addRoundedRect(r, 1.0 * u, 1.0 * u)
        else:                           # the Esports cut corner, bottom right
            c = 1.6 * u
            path.moveTo(r.left(), r.top())
            path.lineTo(r.right(), r.top())
            path.lineTo(r.right(), r.bottom() - c)
            path.lineTo(r.right() - c, r.bottom())
            path.lineTo(r.left(), r.bottom())
            path.closeSubpath()
        return path
    for i in reversed(range(n)):        # the last farthest back (up and right), the first in front
        card = QRectF(face.x() + i * step, face.y() + (n - 1 - i) * step, w, h)
        img = pics[i]
        sz = QSizeF(img.size()).scaled(card.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        x = card.x() - (sz.width() - card.width()) / 2.0
        y = card.y() - (sz.height() - card.height()) * 0.35
        clip = shape(card)
        p.save()
        p.setClipPath(clip)
        p.drawImage(QRectF(x, y, sz.width(), sz.height()), img)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 70), 2.0))
        p.drawPath(clip)
    p.end()
    return out


def _folder_media_list(path, n=3):
    """Up to n files that show what a folder holds: a cover first, then its pictures (newest
    mtime first locally, natural order on network paths), or the largest video, else from a sub-folder."""
    scanned = _scan_folder_media(path, collect_subdirs=False)
    if scanned is None:
        return []
    net, covers, images, videos, _ = scanned
    out = sorted(covers)[:1]
    if len(out) < n and images:
        out.extend(_sort_folder_images(images, net))
    if not out and videos and FFMPEG:
        out = [max(videos)[1]]
    if not out:
        one = _folder_media(path)
        out = [one] if one else []
    return out[:n]


def _load_folder_thumb(path, cancel_check=None):
    """Folder icon with a preview of its contents; None when it holds no media."""
    core.set_idle_io_priority(19)
    if core._wait_if_fullscreen(cancel_check):
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    cache = os.path.join(THUMB_DIR, hashlib.md5(
        f"{path}|{st.st_mtime_ns}|dir8|{core.folder_icons()}".encode("utf-8", "surrogateescape")).hexdigest() + ".png")
    none_mark = cache[:-4] + ".none"
    if os.path.exists(cache):
        img = QImage(cache)
        if not img.isNull():
            _touch_thumb_cache(cache)
            return img
    if os.path.exists(none_mark):
        _touch_thumb_cache(none_mark)
        return None
    if core._wait_if_fullscreen(cancel_check):
        return None
    pics = [x for x in (_load_thumb(m, plain=True, cancel_check=cancel_check) for m in _folder_media_list(path))
            if x is not None]
    if cancel_check and cancel_check():
        return None
    try:
        _ensure_thumb_dir()
    except OSError:
        pass
    if not pics:
        try:
            fd = os.open(none_mark, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            os.chmod(none_mark, 0o600)
            _note_disk_cache_write()
        except OSError:
            pass
        return None
    out = _folder_with_pictures(pics)
    try:
        _save_thumb_png(out, cache)
    except OSError:
        pass
    return out


def _is_network_path(path):
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            best, fs = "", ""
            for line in f:
                parts = line.split()
                if len(parts) > 2:
                    mp = parts[1].replace("\\040", " ")
                    if (path == mp or path.startswith(mp.rstrip("/") + "/")) and len(mp) > len(best):
                        best, fs = mp, parts[2]
        return fs in ("cifs", "smb3", "nfs", "nfs4", "fuse.sshfs", "autofs")
    except OSError:
        return False


def renamable_entry(e):
    """A real file or folder on this PC (not inside an archive, on a phone, in the Recycle Bin, a
    network place or a saved search)."""
    p = getattr(e, "path", "") or ""
    return bool(p.startswith("/") and not hasattr(e, "orig") and not hasattr(e, "arc")
                and not DV.is_uri(p) and os.path.lexists(p))


# Preview pictures one view (FileModel) keeps in memory: the least recently shown go first once
# their pixels pass THUMB_BUDGET bytes (a 320 px picture is ~0.4 MB, a 512 px folder face 1 MB).
# Before 2026-11-26 a view kept up to 3000 of them across every folder it had shown (1.2 to 3 GB
# per view; the resident Explorer peaked at 15.8 GB in a long session).  An evicted picture comes
# back from the disk cache (THUMB_DIR) when it is shown again.
def _default_thumb_budget():
    total = core.mem_total_bytes()
    if total > 0:
        return min(160 * 1024 * 1024, max(32 * 1024 * 1024, total // 64))
    return 160 * 1024 * 1024


THUMB_BUDGET = _default_thumb_budget()
THUMB_MAX_ENTRIES = 20000     # "no preview" marks too (they hold no pixels)

_PROC_THUMBS = OrderedDict()   # (id(model), key) -> (weakref.ref(model), key, nbytes)
_PROC_THUMB_BYTES = 0


class FileModel(QAbstractTableModel):
    COLS = ["Name", "Date modified", "Type", "Size", "Folder", "Tags", "Rating"]
    renameRequested = pyqtSignal(object, str)
    dropped = pyqtSignal(list, str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.raw, self.rows = [], []
        self._row_map = {}
        self.filter = ""
        self.cut = set()
        self.readonly = False
        self.renamable = False     # files here can be renamed in place (also search results, Recent, Quick access)
        self.pin_target = False    # Quick access list: dropped folders get pinned
        self.thumbs = False
        self.folder = None
        self.sort_col, self.sort_desc = cfg["sort"][0], bool(cfg["sort"][1])
        self._thumbs, self._pending = OrderedDict(), set()   # (path, mtime) -> QIcon | False, oldest first
        self._thumb_px, self._thumb_bytes = {}, 0                # key -> bytes of its picture; their sum
        self._thumb_gen = 0
        # optional features (set by the window)
        self.result_filter = None             # search filters: entry -> bool
        self.expand_enabled = False           # expandable folders (Details only)
        self.expanded, self.children, self.depth = set(), {}, {}
        self.dir_sizes = False                # folder sizes in the Size column
        self._dir_size, self._dir_pending = {}, set()
        self._dir_stop, self._dir_gen = core.StopEvent(), 0
        self.tags_enabled = False
        self._tag_cache = {}
        self.date_label = "Date modified"

    def cancel_pending(self):
        """Cancel any queued/running folder-size walks and pending thumbnail jobs for this view."""
        self._dir_stop.set()
        self._dir_stop = core.StopEvent()
        self._dir_pending.clear()
        self._dir_gen += 1
        self._pending.clear()
        self._thumb_gen += 1

    def clear_thumbs(self):
        """Drop all cached thumbnails owned by this view and release their process budget."""
        global _PROC_THUMB_BYTES
        mid = id(self)
        for pk in [pk for pk in _PROC_THUMBS if pk[0] == mid]:
            entry = _PROC_THUMBS.pop(pk, None)
            if entry is not None:
                _PROC_THUMB_BYTES = max(0, _PROC_THUMB_BYTES - entry[2])
        self._thumbs.clear()
        self._thumb_px.clear()
        self._thumb_bytes = 0

    # ---- content
    def icons_changed(self):
        """The folder icon set changed: folder pictures are made again, every row redrawn."""
        self.clear_thumbs()
        self._pending.clear()
        self._thumb_gen += 1
        self._icon_gen = getattr(self, "_icon_gen", 0) + 1   # pictures still being made: dropped
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0),
                                  [Qt.ItemDataRole.DecorationRole])

    def set_entries(self, entries):
        self.cancel_pending()
        self.beginResetModel()
        self.raw = list(entries)
        self._apply()
        self.endResetModel()

    def add_entries(self, entries):
        self.beginResetModel()
        self.raw.extend(entries)
        self._apply()
        self.endResetModel()

    def set_filter(self, text):
        self.beginResetModel()
        self.filter = text.strip().lower()
        self._apply()
        self.endResetModel()

    def refilter(self):
        self.beginResetModel()
        self._apply()
        self.endResetModel()

    def _visible(self, e, top=True):
        if not (self.cfg["show_hidden"] or not e.hidden):
            return False
        if top and self.filter and self.filter not in e.name.lower():
            return False
        if top and self.result_filter is not None and not self.result_filter(e):
            return False
        return True

    def _apply(self):
        self.rows = self._sorted([e for e in self.raw if self._visible(e)])
        self.depth = {}
        if self.expand_enabled and self.expanded:
            out = []

            def add(entries, d):
                for e in entries:
                    out.append(e)
                    if d:
                        self.depth[e.path] = d
                    if e.is_dir and e.path in self.expanded and e.path in self.children and d < 30:
                        add(self._sorted([c for c in self.children[e.path] if self._visible(c, False)]), d + 1)
            add(self.rows, 0)
            self.rows = out
        self._row_map = {e.path: r for r, e in enumerate(self.rows)}

    def _sort_rows(self):
        self._apply()

    def _sorted(self, rows):
        col = self.sort_col
        if col == 1:
            key = lambda e: e.mtime
        elif col == 2:
            key = lambda e: (e.type.lower(), core.natural_key_of(e))
        elif col == 3:
            key = lambda e: (self._dir_size.get(e.path, (0, 0))[1] if e.is_dir else e.size,
                             core.natural_key_of(e))
        elif col == 4:
            key = lambda e: (os.path.dirname(getattr(e, "orig", "") or e.path).lower(), core.natural_key_of(e))
        elif col == 5:
            key = lambda e: (", ".join(self.tags_of(e)).lower(), core.natural_key_of(e))
        elif col == 6:
            key = lambda e: (self.rating_of(e), core.natural_key_of(e))
        else:
            key = core.natural_key_of
        dirs = sorted((e for e in rows if e.is_dir), key=key, reverse=self.sort_desc)
        files = sorted((e for e in rows if not e.is_dir), key=key, reverse=self.sort_desc)
        # "Folders first" (Sort by menu, on by default): folders stay on top in both
        # directions; off = descending puts the files first
        if self.sort_desc and not self.cfg.get("folders_first", True):
            return files + dirs
        return dirs + files

    # ---- expandable folders
    def toggle_expand(self, path, after=None):
        if path in self.expanded:
            gone = {p for p in self.expanded if p == path or p.startswith(path.rstrip("/") + "/")}
            self.expanded -= gone
            self.refilter()
            if after:
                after()
            return
        self.expanded.add(path)
        if path in self.children:
            self.refilter()
            if after:
                after()
            return

        def got(r):
            if path not in self.expanded:
                return
            self.children[path] = r if isinstance(r, list) else []
            self.refilter()
            if after:
                after()
        core.run_async(lambda: core.list_dir(path), got)

    def reset_expanded(self):
        self.expanded, self.children, self.depth = set(), {}, {}

    def refresh_children(self, after=None):
        """Read the expanded folders again (after the folder changed)."""
        todo = list(self.expanded)
        if not todo:
            return

        def read():
            out = {}
            for p in todo:
                try:
                    out[p] = core.list_dir(p)
                except OSError:
                    pass
            return out

        def got(r):
            if isinstance(r, dict):
                self.children.update(r)
                self.expanded &= set(r) | {p for p in self.expanded if p not in todo}
                self.refilter()
                if after:
                    after()
        core.run_async(read, got)

    # ---- folder sizes
    def _dir_size_text(self, e):
        hit = self._dir_size.get(e.path)
        if hit and hit[0] == e.mtime:
            return core.fmt_kb(hit[1])
        if e.path not in self._dir_pending and len(self._dir_pending) < 64:
            self._dir_pending.add(e.path)
            path, mtime = e.path, e.mtime
            stop, gen = self._dir_stop, self._dir_gen

            def work():
                if stop.is_set() or gen != self._dir_gen:
                    return None
                if _is_network_path(path):
                    return None
                return core.folder_stats([path], stop)[0]

            def got(size):
                self._dir_pending.discard(path)
                if gen != self._dir_gen or stop.is_set():
                    return
                if isinstance(size, int):
                    self._dir_size[path] = (mtime, size)
                    r = self.row_of(path)
                    if r >= 0:
                        self.dataChanged.emit(self.index(r, 3), self.index(r, 3))
            core.run_async(work, got, size=True)
        return ""

    # ---- tags and ratings
    def _xattrs(self, e):
        hit = self._tag_cache.get(e.path)
        if hit is None or hit[0] != e.mtime:
            import extras
            hit = (e.mtime, extras.get_tags(e.path), extras.get_rating(e.path))
            if len(self._tag_cache) > 5000:
                self._tag_cache.clear()
            self._tag_cache[e.path] = hit
        return hit

    def tags_of(self, e):
        return self._xattrs(e)[1] if self.tags_enabled else []

    def rating_of(self, e):
        return self._xattrs(e)[2] if self.tags_enabled else 0

    def forget_tags(self, paths=None):
        if paths is None:
            self._tag_cache.clear()
        else:
            for p in paths:
                self._tag_cache.pop(p, None)
        if self.rows:
            self.dataChanged.emit(self.index(0, 5), self.index(len(self.rows) - 1, 6))

    def sort(self, col, order=Qt.SortOrder.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        old_entries = [self.rows[i.row()] if i.row() < len(self.rows) else None for i in old]
        self.sort_col, self.sort_desc = col, order == Qt.SortOrder.DescendingOrder
        self._apply()
        pos = {id(e): r for r, e in enumerate(self.rows)}
        new = [self.index(pos[id(e)], i.column()) if e is not None and id(e) in pos else QModelIndex()
               for i, e in zip(old, old_entries)]
        self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()

    def entry(self, index):
        return self.rows[index.row()] if index.isValid() and index.row() < len(self.rows) else None

    def row_of(self, path):
        r = self._row_map.get(path)
        if r is not None and r < len(self.rows) and self.rows[r].path == path:
            return r
        for r, e in enumerate(self.rows):
            if e.path == path:
                self._row_map[path] = r
                return r
        return -1

    def set_cut(self, paths):
        self.cut = set(paths)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0))

    # ---- Qt model API
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return self.date_label if section == 1 else self.COLS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def display_name(self, e):
        if not e.is_dir and not self.cfg["show_ext"]:
            if e.name.lower().endswith(".desktop") and not core.is_trusted_desktop(e.path):
                return e.name
            stem = os.path.splitext(e.name)[0]
            return stem or e.name
        return e.name

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        e = self.entry(index)
        if e is None:
            return None
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return self.display_name(e)
            if col == 1:
                return core.fmt_date(e.mtime) if e.mtime else ""
            if col == 2:
                return e.type
            if col == 3:
                if e.is_dir:
                    return self._dir_size_text(e) if self.dir_sizes and e.path.startswith("/") else ""
                return core.fmt_kb(e.size)
            if col == 5:
                return ", ".join(self.tags_of(e))
            if col == 6:
                r = self.rating_of(e)
                return "\u2605" * (r // 2) + ("\u00bd" if r % 2 else "") if r else ""
            own = getattr(e, "col4", None)       # entries inside an archive: compressed size
            if own is not None:
                return own
            orig = getattr(e, "orig", None)
            return os.path.dirname(orig) if orig else os.path.dirname(e.path)
        if role == Qt.ItemDataRole.EditRole and col == 0:
            return e.name
        if role == Qt.ItemDataRole.DecorationRole and col == 0:
            ext = core.ext_of(e.name) if self.thumbs and not e.is_dir else ""
            folder = self.thumbs and e.is_dir and e.icon == "folder" and self.cfg.get("folder_previews", True)
            if folder or can_thumb(ext):
                key = (e.path, e.mtime)
                th = self._thumbs.get(key)
                if th is not None:
                    self._thumbs.move_to_end(key)     # shown now: the last to be dropped
                    pk = (id(self), key)
                    if pk in _PROC_THUMBS:
                        _PROC_THUMBS.move_to_end(pk)
                if th:
                    return th
                if th is None and key not in self._pending and len(self._pending) < 400:
                    self._pending.add(key)
                    tg = self._thumb_gen
                    ig = getattr(self, "_icon_gen", 0)
                    load = _load_folder_thumb if folder else _load_thumb

                    def _work(p=e.path, tg=tg, ig=ig, load=load):
                        if tg != self._thumb_gen or ig != getattr(self, "_icon_gen", 0):
                            return None
                        return load(p, cancel_check=lambda: tg != self._thumb_gen or ig != getattr(self, "_icon_gen", 0))

                    core.run_async(_work,
                                   lambda img, key=key, tg=tg, ig=ig:
                                   self._thumb_ready(key, img, tg)
                                   if tg == self._thumb_gen and ig == getattr(self, "_icon_gen", 0) else None,
                                   thumbs=True)
            return icon(e.icon)          # meanwhile (and without a picture): the set's own folder
        if role == Qt.ItemDataRole.TextAlignmentRole and col == 3:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole and col == 0:
            tip = f"Type: {e.type}\nDate modified: {core.fmt_date(e.mtime)}"
            if not e.is_dir:
                tip = f"Type: {e.type}\nSize: {core.fmt_size(e.size)}\nDate modified: {core.fmt_date(e.mtime)}"
            return tip
        if role == ROLE:
            return e
        return None

    def _thumb_ready(self, key, img, thumb_gen=None):
        if thumb_gen is not None and thumb_gen != self._thumb_gen:
            return
        self._pending.discard(key)
        if img is None or isinstance(img, Exception):
            self._keep_thumb(key, False, 0)     # no preview: keep the type icon, do not retry
            return
        # centre on a square canvas so every item in the icon views lines up
        side = max(img.width(), img.height(), 1)
        pm = QPixmap(side, side)
        pm.fill(Qt.GlobalColor.transparent)
        qp = QPainter(pm)
        qp.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
        qp.end()
        self._keep_thumb(key, QIcon(pm), side * side * 4)
        r = self.row_of(key[0])
        if r >= 0:
            self.dataChanged.emit(self.index(r, 0), self.index(r, 0), [Qt.ItemDataRole.DecorationRole])

    def _keep_thumb(self, key, value, nbytes):
        """Keep one preview (or a "none" mark), then drop the least recently shown ones while the
        process-wide memory budget passes THUMB_BUDGET bytes or per-view marks pass THUMB_MAX_ENTRIES."""
        global _PROC_THUMB_BYTES
        old_b = self._thumb_px.pop(key, 0)
        self._thumb_bytes -= old_b
        pk = (id(self), key)
        prev = _PROC_THUMBS.pop(pk, None)
        if prev is not None:
            _PROC_THUMB_BYTES = max(0, _PROC_THUMB_BYTES - prev[2])
        self._thumbs[key] = value
        self._thumbs.move_to_end(key)
        if nbytes:
            self._thumb_px[key] = nbytes
            self._thumb_bytes += nbytes
        _PROC_THUMBS[pk] = (weakref.ref(self), key, nbytes)
        _PROC_THUMBS.move_to_end(pk)
        _PROC_THUMB_BYTES += nbytes
        # Prune any dead FileModel instances first
        for dead_pk in [k for k, (ref, _ok, _ob) in _PROC_THUMBS.items() if ref() is None]:
            dead = _PROC_THUMBS.pop(dead_pk, None)
            if dead is not None:
                _PROC_THUMB_BYTES = max(0, _PROC_THUMB_BYTES - dead[2])
        while len(self._thumbs) > 1 and len(self._thumbs) > THUMB_MAX_ENTRIES:
            old_k, _v = self._thumbs.popitem(last=False)
            if old_k == key:
                self._thumbs[old_k] = _v
                break
            self._thumb_bytes = max(0, self._thumb_bytes - self._thumb_px.pop(old_k, 0))
            ent = _PROC_THUMBS.pop((id(self), old_k), None)
            if ent is not None:
                _PROC_THUMB_BYTES = max(0, _PROC_THUMB_BYTES - ent[2])
        while len(_PROC_THUMBS) > 1 and _PROC_THUMB_BYTES > THUMB_BUDGET:
            old_pk, (ref, ok, ob) = next(iter(_PROC_THUMBS.items()))
            if old_pk == pk:
                _PROC_THUMBS.move_to_end(old_pk)
                old_pk, (ref, ok, ob) = next(iter(_PROC_THUMBS.items()))
            _PROC_THUMBS.pop(old_pk)
            _PROC_THUMB_BYTES = max(0, _PROC_THUMB_BYTES - ob)
            owner = ref()
            if owner is not None:
                owner._thumbs.pop(ok, None)
                owner._thumb_bytes = max(0, owner._thumb_bytes - owner._thumb_px.pop(ok, 0))

    def flags(self, index):
        e = self.entry(index)
        if e is None:
            return Qt.ItemFlag.ItemIsDropEnabled if (not self.readonly or self.pin_target) \
                else Qt.ItemFlag.NoItemFlags
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
        if index.column() == 0 and (not self.readonly or (self.renamable and renamable_entry(e))):
            # a folder (also the desktop's built-in icons, renamed by name only), or a real file in
            # search results / Recent / Quick access
            f |= Qt.ItemFlag.ItemIsEditable
        if e.is_dir:
            f |= Qt.ItemFlag.ItemIsDropEnabled
        return f

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        e = self.entry(index)
        if e is None or role != Qt.ItemDataRole.EditRole:
            return False
        new = str(value).strip()
        if new and new != e.name:
            self.renameRequested.emit(e, new)
        return False

    # ---- drag and drop
    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        paths = []
        for i in indexes:
            e = self.entry(i)
            if e and i.column() == 0:
                paths.append(e.path)
        md = DV.mime_with(QMimeData(), paths)            # local paths and phone / camera uris
        md.setText("\n".join(paths))      # for programs that only take text (terminals, editors)
        return md

    def supportedDropActions(self):
        return Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction

    def supportedDragActions(self):
        return Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction

    def canDropMimeData(self, data, action, row, column, parent):
        ok = self._can_drop(data, parent)
        _dnd(f"       canDrop folder={self.folder!r} on={getattr(self.entry(parent), 'name', None)!r} "
             f"action={action} -> {ok}")
        return ok

    def _can_drop(self, data, parent):
        if not data.hasUrls():
            return False
        e = self.entry(parent)
        if e is not None:
            return e.is_dir
        return self.pin_target or (bool(self.folder) and not self.readonly)

    def dropMimeData(self, data, action, row, column, parent):
        if not self.canDropMimeData(data, action, row, column, parent):
            return False
        e = self.entry(parent)
        dest = e.path if e is not None else ("" if self.pin_target else self.folder)
        paths = DV.paths_of_mime(data)
        if self.pin_target:
            paths = [p for p in paths if not DV.is_uri(p)]
        if paths and (dest or self.pin_target):
            # hand over after the drag has fully finished
            QTimer.singleShot(0, lambda: self.dropped.emit(paths, dest))
        return False   # we move the files ourselves; the view must not remove rows


def _dnd(msg):
    """Drag-and-drop trace, see explorer.dnd_log (only while its flag file exists)."""
    m = sys.modules.get("explorer")
    if m is not None and hasattr(m, "dnd_log"):
        m.dnd_log(msg)


class NameDelegate(QStyledItemDelegate):
    LINES = 3

    def __init__(self, icon_mode, parent=None):
        super().__init__(parent)
        self.icon_mode = icon_mode

    def _cells(self):
        return self.icon_mode and self.parent().viewMode() == QListView.ViewMode.IconMode

    def sizeHint(self, option, index):
        if self._cells():
            return self.parent().gridSize()
        return super().sizeHint(option, index)

    @staticmethod
    def _lines(text, font, width, max_lines):
        """Break a file name anywhere it has to, like Explorer; elide the last line."""
        lay = QTextLayout(text, font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        lay.setTextOption(opt)
        out = []
        lay.beginLayout()
        while True:
            line = lay.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            start, n = line.textStart(), line.textLength()
            if len(out) == max_lines - 1 and start + n < len(text):
                out.append(QFontMetrics(font).elidedText(text[start:], Qt.TextElideMode.ElideRight, int(width)))
                break
            out.append(text[start:start + n].strip())
        lay.endLayout()
        return out

    def paint(self, p, option, index):
        m = index.model()
        e = m.entry(index)
        faded = e is not None and index.column() == 0 and (e.path in m.cut or e.hidden)
        if not self._cells() and not self.icon_mode and m.expand_enabled and index.column() == 0 and e is not None:
            indent = 14 * m.depth.get(e.path, 0)
            rc = option.rect
            if e.is_dir:
                draw_chevron(p, rc.x() + indent + 8, rc.center().y() + 0.5,
                             "d" if e.path in m.expanded else "r", 3.0,
                             K.text if e.path in m.expanded else K.chevron_closed, 1.1)
            opt = QStyleOptionViewItem(option)
            opt.rect = QRect(rc.x() + indent + 16, rc.y(), max(rc.width() - indent - 16, 0), rc.height())
            p.save()
            if faded:
                p.setOpacity(0.5)
            super().paint(p, opt, index)
            p.restore()
            return
        if not self._cells():
            if faded:
                p.save()
                p.setOpacity(0.5)
                super().paint(p, option, index)
                p.restore()
            else:
                super().paint(p, option, index)
            return
        view = self.parent()
        rc = option.rect.adjusted(1, 1, -1, -1)
        S = QStyle.StateFlag
        sel, hov = bool(option.state & S.State_Selected), bool(option.state & S.State_MouseOver)
        p.save()
        if sel:
            p.fillRect(rc, K.cell_sel_hover if hov else (K.selfocus if view.hasFocus() else K.cell_sel_idle))
        elif hov:
            p.fillRect(rc, K.hover)
        isz = view.iconSize().width()
        ic = index.data(Qt.ItemDataRole.DecorationRole)
        if faded:
            p.setOpacity(0.5)
        if isinstance(ic, QIcon):
            ic.paint(p, QRect(rc.x() + (rc.width() - isz) // 2, rc.y() + 3, isz, isz))
        p.setOpacity(1.0)
        if view.state() != QAbstractItemView.State.EditingState or view.currentIndex() != index:
            fm = option.fontMetrics
            p.setFont(option.font)
            p.setPen(K.text)
            y = rc.y() + 3 + isz + 4
            for line in self._lines(index.data(Qt.ItemDataRole.DisplayRole) or "", option.font,
                                    rc.width() - 6, self.LINES):
                p.drawText(QRect(rc.x() + 3, y, rc.width() - 6, fm.height()),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)
                y += fm.height()
        p.restore()

    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent)
        look.styled(ed, "QLineEdit{background:%(edit_bg)s;color:%(edit_text)s;border:1px solid %(accent)s;padding:0 1px;"
                        "selection-background-color:%(accent)s;selection-color:%(on_accent)s;}")
        if self.icon_mode:
            ed.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        return ed

    def setEditorData(self, editor, index):
        name = index.data(Qt.ItemDataRole.EditRole) or ""
        e = index.model().entry(index)
        editor.setText(name)
        dot = name.rfind(".")
        n = len(name) if (e is None or e.is_dir or dot <= 0) else dot
        QTimer.singleShot(0, lambda: editor.setSelection(0, n))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.text(), Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(self, editor, option, index):
        rc = QRect(option.rect)
        if self._cells():
            isz = self.parent().iconSize().width()
            editor.setGeometry(QRect(rc.x() + 2, rc.y() + isz + 7, rc.width() - 4, 20))
            return
        m = index.model()
        e = m.entry(index)
        if m.expand_enabled and e is not None and not self.icon_mode:
            rc.setLeft(rc.left() + 16 + 14 * m.depth.get(e.path, 0))
        rc.setLeft(rc.left() + 22)
        fm = editor.fontMetrics()
        want = fm.horizontalAdvance(editor.text()) + 40
        rc.setWidth(max(min(rc.width(), max(want, 80)), 60))
        editor.setGeometry(rc)


class _ViewMixin:
    """Shared behaviour of the details and icon views."""
    key_handler = None
    empty_text = ""

    def keyPressEvent(self, e):
        if self.state() != QAbstractItemView.State.EditingState and self.key_handler and self.key_handler(e):
            return
        super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.model() is not None and self.model().rowCount() == 0 and self.empty_text:
            p = QPainter(self.viewport())
            p.setPen(K.empty_text)
            p.drawText(QRect(0, 14, self.viewport().width(), 24), Qt.AlignmentFlag.AlignHCenter, self.empty_text)

    def mousePressEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        if not idx.isValid() and e.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            if not e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
                self.clearSelection()
                self.selectionModel().clearCurrentIndex()
        super().mousePressEvent(e)

    def startDrag(self, supported):
        """Offer the files as a copy: players, browsers and editors refuse a "move"."""
        idx = [i for i in self.selectionModel().selectedIndexes() if i.column() == 0]
        paths = [e.path for e in (self.model().entry(i) for i in idx) if e is not None]
        if not paths:
            return
        md = self.model().mimeData(idx)
        bridge = None
        if DRAG_HOOK is not None:
            try:
                bridge = DRAG_HOOK(self, md, paths)
            except Exception:                  # never block a drag
                pass
        drag = QDrag(self)
        drag.setMimeData(md)
        ic = idx[0].data(Qt.ItemDataRole.DecorationRole)
        if isinstance(ic, QIcon):
            pm = ic.pixmap(48, 48)
            if len(paths) > 1:
                p = QPainter(pm)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(K.bar)
                r = QRectF(26, 28, 22, 18)
                p.drawRoundedRect(r, 3, 3)
                p.setPen(K.on_accent)
                f = p.font()
                f.setPixelSize(12)
                f.setBold(True)
                p.setFont(f)
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(len(paths)) if len(paths) < 1000 else "999+")
                p.end()
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(12, 12))
        action = drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
                           Qt.DropAction.CopyAction)
        if bridge is not None:
            try:
                bridge.drag_ended(action != Qt.DropAction.IgnoreAction, drag.target() is not None)
            except Exception:
                pass

    def dragMoveEvent(self, e):
        super().dragMoveEvent(e)
        if e.mimeData().hasUrls():
            e.setDropAction(self._drop_action(e))
            e.accept()

    def dropEvent(self, e):
        self._last_drop_mods = e.modifiers()
        _dnd(f"       view drop: action={e.dropAction()} proposed={e.proposedAction()}")
        super().dropEvent(e)
        _dnd(f"       view drop done: accepted={e.isAccepted()} action={e.dropAction()}")

    @staticmethod
    def _drop_action(e):
        mods = e.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            return Qt.DropAction.CopyAction
        if mods & Qt.KeyboardModifier.ShiftModifier:
            return Qt.DropAction.MoveAction
        return e.proposedAction() if e.proposedAction() != Qt.DropAction.IgnoreAction else Qt.DropAction.CopyAction


class DetailsView(_ViewMixin, QTreeView):
    def __init__(self, model, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setModel(model)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setIndentation(0)
        self.setIconSize(QSize(16, 16))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
        self.setItemDelegateForColumn(0, NameDelegate(False, self))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(22)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionsMovable(True)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.setMinimumSectionSize(30)
        h.setFixedHeight(25)
        widths = list(cfg["columns"])
        widths += [160, 100][max(len(widths) - 5, 0):]
        for i, w in enumerate(widths[:7]):
            self.setColumnWidth(i, int(w))
        h.setSortIndicator(model.sort_col, Qt.SortOrder.DescendingOrder if model.sort_desc else Qt.SortOrder.AscendingOrder)
        self.setSortingEnabled(True)
        h.sectionResized.connect(self._save_cols)
        self.setColumnHidden(4, True)
        self.setColumnHidden(5, True)
        self.setColumnHidden(6, True)
        h.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.box_select = False        # rubberband feature
        self._band = None
        self._band_origin = None
        self._band_base = set()

    def _save_cols(self, i, _old, new):
        cols = self.cfg["columns"]
        while len(cols) <= i:
            cols.append(110)
        if new > 0:
            cols[i] = new

    # ---- expandable folders
    def _on_arrow(self, idx, pos):
        m = self.model()
        if not m.expand_enabled or not idx.isValid() or idx.column() != 0:
            return False
        e = m.entry(idx)
        if e is None or not e.is_dir:
            return False
        x0 = self.visualRect(idx).x() + 14 * m.depth.get(e.path, 0)
        return x0 <= pos.x() < x0 + 16

    def _toggle(self, idx):
        m = self.model()
        e = m.entry(idx)
        keep = [x.path for x in (m.entry(i) for i in self.selectionModel().selectedRows()) if x]
        cur = e.path

        def again():
            sm = self.selectionModel()
            F = QItemSelectionModel.SelectionFlag
            for p in keep:
                r = m.row_of(p)
                if r >= 0:
                    sm.select(m.index(r, 0), F.Select | F.Rows)
            r = m.row_of(cur)
            if r >= 0:
                sm.setCurrentIndex(m.index(r, 0), F.NoUpdate)
        m.toggle_expand(e.path, again)

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        idx = self.indexAt(pos)
        if e.button() == Qt.MouseButton.LeftButton and self._on_arrow(idx, pos):
            self._toggle(idx)
            return
        if self.box_select and e.button() == Qt.MouseButton.LeftButton and \
                (not idx.isValid() or idx.column() != 0):
            ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if not ctrl:
                self.clearSelection()
            self._band_base = set(r.row() for r in self.selectionModel().selectedRows()) if ctrl else set()
            self._band_origin = QPoint(pos.x() + self.horizontalOffset(), pos.y() + self.verticalOffset())
            if self._band is None:
                self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
            self._band.setGeometry(QRect(pos, QSize()))
            self._band.show()
            self.setFocus()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._band_origin is not None:
            pos = e.position().toPoint()
            o = self._band_origin - QPoint(self.horizontalOffset(), self.verticalOffset())
            rc = QRect(o, pos).normalized()
            self._band.setGeometry(rc)
            m = self.model()
            sm = self.selectionModel()
            sel = QItemSelection()
            last = m.columnCount() - 1
            for r in range(m.rowCount()):
                vr = self.visualRect(m.index(r, 0))
                if vr.top() > rc.bottom():
                    break
                if vr.bottom() >= rc.top():
                    sel.select(m.index(r, 0), m.index(r, last))
            for r in self._band_base:
                sel.select(m.index(r, 0), m.index(r, last))
            sm.select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            if pos.y() > self.viewport().height():
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 20)
            elif pos.y() < 0:
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 20)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._band_origin is not None:
            self._band_origin = None
            self._band.hide()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        pos = e.position().toPoint()
        if self._on_arrow(self.indexAt(pos), pos):
            return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e):
        m = self.model()
        if m.expand_enabled and e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Left) and \
                self.state() != QAbstractItemView.State.EditingState and \
                not e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            idx = self.currentIndex()
            ent = m.entry(idx)
            if ent is not None and ent.is_dir:
                opened = ent.path in m.expanded
                if (e.key() == Qt.Key.Key_Right) != opened:
                    self._toggle(m.index(idx.row(), 0))
                    return
        super().keyPressEvent(e)


class IconView(_ViewMixin, QListView):
    MODES = {
        "xlarge": (256, QSize(276, 316), True),
        "large": (96, QSize(118, 156), True),
        "medium": (48, QSize(82, 108), True),
        "small": (16, QSize(250, 21), False),
        "list": (16, QSize(250, 21), False),
    }

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self.setItemDelegate(NameDelegate(True, self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionRectVisible(True)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.verticalScrollBar().setSingleStep(30)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.set_mode("large")

    def set_mode(self, mode):
        size, grid, icons = self.MODES[mode]
        self.setViewMode(QListView.ViewMode.IconMode if icons else QListView.ViewMode.ListMode)
        self.setIconSize(QSize(size, size))
        self.setGridSize(grid)
        self.setWordWrap(icons)
        self.setWrapping(True)
        self.setFlow(QListView.Flow.TopToBottom if mode == "list" else QListView.Flow.LeftToRight)
        self.setMovement(QListView.Movement.Static)
        self.setSpacing(0)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # setViewMode resets these, including the viewport's own drop flag: without it
        # drags from other programs (xfdesktop, browsers) were refused in the icon views
        # while Details accepted them (found 2026-11-12 with the DnD trace)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    # Qt's icon mode has its own "move the icons around" on top of drag and drop: a drop of
    # this view's own items anywhere but on a folder shifted them by the drag distance, off
    # the grid and over their neighbours, even with Movement.Static (user report 2026-11-14:
    # four videos lying across other files).  Both events therefore skip QListView's part
    # and go straight to the plain item-view handling (drop on a folder, drop into the folder).
    def dragMoveEvent(self, e):
        QAbstractItemView.dragMoveEvent(self, e)
        if e.mimeData().hasUrls():
            e.setDropAction(self._drop_action(e))
            e.accept()

    def dropEvent(self, e):
        self._last_drop_mods = e.modifiers()
        _dnd(f"       view drop: action={e.dropAction()} proposed={e.proposedAction()}")
        QAbstractItemView.dropEvent(self, e)
        _dnd(f"       view drop done: accepted={e.isAccepted()} action={e.dropAction()}")

    def off_grid(self):
        """Rows whose cell is not where the grid puts it (must stay empty; tests use it)."""
        m, g = self.model(), self.gridSize()
        if m is None or self.viewMode() != QListView.ViewMode.IconMode:
            return []
        out = []
        for row in range(m.rowCount()):
            r = self.rectForIndex(m.index(row, 0))
            if r.x() % g.width() or r.y() % g.height() or r.size() != g:
                out.append(row)
        return out


# ==========================================================================
# Tab strip (tabs feature)
# ==========================================================================

def glyph_png(code, size, color, name):
    """A symbol (draw_glyph) saved as a small picture, for style sheets that want a file.
    One file per symbol and colour, so the dark and the light look each keep their own ("-sym-": not the
    old icon-font renders still in the cache)."""
    tint = QColor(color).name(QColor.NameFormat.HexArgb)[1:]
    path = _EW.cache_path(f"{name}-sym-{tint}.png")
    if not os.path.exists(path):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            img = QImage(size * 2, size * 2, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            draw_glyph(p, code, size, size, size * 0.75, color)
            p.end()
            img.save(path)
        except OSError:
            return ""
    return path


class TabStrip(QTabBar):
    """Folder tabs above the files, with a + button after the last tab."""
    newRequested = pyqtSignal()
    dropped = pyqtSignal(list, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDocumentMode(True)
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setDrawBase(False)
        self.setIconSize(QSize(16, 16))
        self.setAcceptDrops(True)
        self._hover_tab = -1
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._switch_hover_tab)
        look.styled(self, self._sheet)
        self.plus = QPushButton(self)
        self.plus.setText("+")
        self.plus.setToolTip("New tab (Ctrl+T)")
        self.plus.setFixedSize(28, 26)
        look.styled(self.plus, "QPushButton{background:transparent;border:none;color:%(ftab_plus)s;font-size:13pt;"
                               "min-width:0;padding:0;}QPushButton:hover{background:%(ftab_hover)s;}")
        self.plus.clicked.connect(self.newRequested.emit)

    @staticmethod
    def _sheet():
        close = glyph_png(G_CANCEL, 10, K.ftab_close, "tab_close")
        return ("QTabBar { background:%(nav)s; }"
                "QTabBar::tab { background:%(ftab)s; color:%(ftab_text)s; border:none; border-right:1px solid %(nav)s;"
                " padding:5px 8px 5px 10px; min-width:90px; max-width:230px; }"
                "QTabBar::tab:selected { background:%(bg)s; color:%(text)s; border-top:2px solid %(accent)s; }"
                "QTabBar::tab:hover:!selected { background:%(ftab_hover)s; }" % K
                + (f"QTabBar::close-button {{ image:url({close}); subcontrol-position:right; margin:2px; }}"
                   "QTabBar::close-button:hover { background:%(hover)s; }" % K if close else ""))

    def _place_plus(self):
        if not hasattr(self, "plus"):
            return
        n = self.count()
        x = self.tabRect(n - 1).right() + 3 if n else 2
        self.plus.move(min(x, max(self.width() - self.plus.width(), 0)), (self.height() - 26) // 2)

    def tabLayoutChange(self):
        super().tabLayoutChange()
        self._place_plus()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_plus()

    def tabSizeHint(self, i):
        sz = super().tabSizeHint(i)
        return QSize(sz.width(), 30)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            i = self.tabAt(e.position().toPoint())
            if i >= 0:
                self.tabCloseRequested.emit(i)
                return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.tabAt(e.position().toPoint()) < 0:
            self.newRequested.emit()
            return
        super().mouseDoubleClickEvent(e)

    def _switch_hover_tab(self):
        if 0 <= self._hover_tab < self.count() and self._hover_tab != self.currentIndex():
            self.setCurrentIndex(self._hover_tab)

    def _drag_paths(self, md):
        import devices as DV
        return DV.paths_of_mime(md) or ([u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else [])

    def dragEnterEvent(self, e):
        if self._drag_paths(e.mimeData()):
            self._hover_tab = self.tabAt(e.position().toPoint())
            if self._hover_tab >= 0:
                self._hover_timer.start(350)
            e.acceptProposedAction()
            return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if self._drag_paths(e.mimeData()):
            idx = self.tabAt(e.position().toPoint())
            if idx != self._hover_tab:
                self._hover_tab = idx
                if idx >= 0:
                    self._hover_timer.start(350)
                else:
                    self._hover_timer.stop()
            if idx >= 0:
                e.acceptProposedAction()
                return
        e.ignore()

    def dragLeaveEvent(self, e):
        self._hover_timer.stop()
        self._hover_tab = -1
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self._hover_timer.stop()
        self._hover_tab = -1
        idx = self.tabAt(e.position().toPoint())
        paths = self._drag_paths(e.mimeData()) if idx >= 0 else []
        if idx >= 0 and paths:
            e.acceptProposedAction()
            self.dropped.emit(paths, idx)
            return
        e.ignore()


# ==========================================================================
# Status bar
# ==========================================================================

class StatusBar(QWidget):
    viewRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self.items_text, self.sel_text = "", ""
        self.mode = "details"
        self.show_toggles = False
        self.hover = None
        self.zoom = None              # zoom feature: a slider left of the view buttons

    def add_zoom(self, slider):
        self.zoom = slider
        slider.setParent(self)
        self._place_zoom()

    def _place_zoom(self):
        if self.zoom is not None:
            self.zoom.move(self.width() - 52 - self.zoom.width(), (self.height() - self.zoom.height()) // 2)
            self.zoom.setVisible(self.show_toggles)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_zoom()

    def set_text(self, items, sel):
        self.items_text, self.sel_text = items, sel
        self.update()

    def set_mode(self, mode, show):
        self.mode, self.show_toggles = mode, show
        if self.zoom is not None:
            self.zoom.set_mode(mode)
            self._place_zoom()
        self.update()

    def _btns(self):
        w = self.width()
        return {"details": QRect(w - 44, 0, 21, 22), "large": QRect(w - 23, 0, 21, 22)}

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), K.status)
        fm = self.fontMetrics()
        x = 14
        for text in (self.items_text, self.sel_text):
            if not text:
                continue
            p.setPen(K.dim)
            p.drawText(QRect(x, 0, 600, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            x += fm.horizontalAdvance(text) + 10
            p.fillRect(x, 5, 1, 13, K.status_line)
            x += 11
        if not self.show_toggles:
            return
        for name, rc in self._btns().items():
            on = (self.mode == name) or (name == "large" and self.mode not in ("details",) and False)
            if on:
                p.fillRect(rc.adjusted(0, 1, 0, -1), K.toggle_on)
                p.setPen(pen(K.toggle_on_edge))
                p.drawRect(rc.adjusted(0, 1, -1, -2))
            elif self.hover == name:
                p.fillRect(rc.adjusted(0, 1, 0, -1), K.toggle_hover)
            cx, cy = rc.center().x(), rc.center().y()
            p.setPen(pen(K.text))
            if name == "details":
                for dy in (-4, -1, 2, 5):
                    p.drawLine(cx - 5, cy + dy, cx - 4, cy + dy)
                    p.drawLine(cx - 2, cy + dy, cx + 5, cy + dy)
            else:
                p.drawRect(cx - 5, cy - 5, 4, 4)
                p.drawRect(cx + 1, cy - 5, 4, 4)
                p.drawRect(cx - 5, cy + 1, 4, 4)
                p.drawRect(cx + 1, cy + 1, 4, 4)

    def mouseMoveEvent(self, e):
        h = next((n for n, rc in self._btns().items() if rc.contains(e.position().toPoint())), None)
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if self.show_toggles and self.hover:
            self.viewRequested.emit(self.hover)


# ==========================================================================
# Dialogs
# ==========================================================================

class ProgressDialog(QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("0% complete")
        self.setMinimumWidth(430)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        self.head = QLabel(job.headline())
        self.pct = QLabel("Preparing...")
        f = self.pct.font()
        f.setPointSizeF(f.pointSizeF() + 3)
        self.pct.setFont(f)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.detail = QLabel("")
        self.detail.setMinimumHeight(34)
        look.styled(self.detail, "color:%(dim)s;")
        btn = QPushButton("Cancel")
        btn.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(btn)
        for w in (self.head, self.pct, self.bar, self.detail):
            lay.addWidget(w)
        lay.addLayout(row)
        job.progress.connect(self.on_progress)

    def on_progress(self, frac, headline, detail):
        self.head.setText(headline)
        fm = self.detail.fontMetrics()
        self.detail.setText("\n".join(fm.elidedText(l, Qt.TextElideMode.ElideMiddle, 390) for l in detail.split("\n")))
        if frac < 0:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(frac * 1000))
            self.pct.setText(f"{core.fmt_pct(int(frac * 100))} complete")
            self.setWindowTitle(f"{core.fmt_pct(int(frac * 100))} complete")

    def reject(self):
        self.job.cancel()
        super().reject()


class ConflictDialog(QDialog):
    def __init__(self, src, dst, parent=None):
        super().__init__(parent)
        self.choice = "skip"
        self.setWindowTitle("Replace or Skip Files")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        name = os.path.basename(dst)
        lay.addWidget(QLabel(f"The destination already has a file named \"{name}\""))

        def describe(p):
            try:
                import archive
                virt = archive.VIRTUAL.get(p)      # a file inside an archive (extracting)
                if virt:
                    return f"{core.fmt_size(virt[0])}" + (f", modified {core.fmt_date(virt[1])}" if virt[1] else "")
                st = os.stat(p)
                return f"{core.fmt_size(st.st_size)}, modified {core.fmt_date(st.st_mtime)}"
            except OSError:
                return ""
        info = QLabel(f"Source:  {describe(src)}\nDestination:  {describe(dst)}")
        look.styled(info, "color:%(dim)s;")
        lay.addWidget(info)
        self.all = QCheckBox("Do this for all conflicts")
        lay.addWidget(self.all)
        row = QHBoxLayout()
        row.addStretch(1)
        for text, choice in (("Replace", "replace"), ("Skip", "skip"), ("Keep both", "keep")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, c=choice: self._pick(c))
            row.addWidget(b)
        lay.addLayout(row)

    def _pick(self, c):
        self.choice = c
        self.accept()


class PieWidget(QWidget):
    def __init__(self, used, free, parent=None):
        super().__init__(parent)
        self.used, self.free = used, free
        self.setFixedSize(150, 84)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rc = QRectF(15, 8, 120, 62)
        total = max(self.used + self.free, 1)
        span = int(round(360 * 16 * self.used / total))
        p.setPen(pen(K.pie_edge, 1))
        p.setBrush(K.pie_free)
        p.drawEllipse(rc)
        p.setBrush(K.bar)
        if span >= 360 * 16:
            p.drawEllipse(rc)
        elif span > 0:
            p.drawPie(rc, 90 * 16 - span, span)


class PropSection(QWidget):
    """One block of the Properties dialog: a divider line and a grid of rows."""

    def __init__(self, dlg, line=True, key=None):
        super().__init__()
        self.dlg, self._key = dlg, key
        self._natural = True          # shown as far as the dialog itself is concerned
        self.user_hidden = False      # hidden by the user ("Edit" in the dialog)
        self.cover = None             # click catcher while the dialog is being edited
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)
        self.line = None
        if line:
            self.line = QFrame()
            self.line.setFixedHeight(1)
            look.styled(self.line, "background:%(prop_line)s;")
            v.addWidget(self.line)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(7)
        self.grid.setColumnStretch(1, 1)
        v.addLayout(self.grid)

    @property
    def key(self):
        """Saved-order name: given, or the first label of the block ('Modified:')."""
        if self._key:
            return self._key
        it = self.grid.itemAtPosition(0, 0)
        if it is not None and isinstance(it.widget(), QLabel):
            return it.widget().text()
        return ""

    def is_empty(self):
        return self.grid.count() == 0

    def setVisible(self, v):
        """show()/hide() from the dialog set the block's own state; a block the user
        hid stays invisible on top of that (except while editing, where it is dimmed)."""
        self._natural = bool(v)
        self.refresh()

    def refresh(self):
        arr = self.dlg.arranger
        editing = arr is not None and arr.editing
        super().setVisible(self._natural and (editing or not self.user_hidden))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.cover is not None:
            self.cover.setGeometry(self.rect())

    def contextMenuEvent(self, e):
        arr = self.dlg.arranger
        if arr is None or arr.editing or self not in arr.movable():
            return
        m = QMenu(self)
        m.addAction("Hide this part", lambda: arr.set_hidden(self, True))
        m.addAction("Edit parts...", lambda: arr.set_editing(True))
        m.exec(e.globalPos())

    def mousePressEvent(self, e):
        if self.dlg.arranger is not None:
            self.dlg.arranger.press(self, e)

    def mouseMoveEvent(self, e):
        if self.dlg.arranger is not None:
            self.dlg.arranger.move(self, e)

    def mouseReleaseEvent(self, e):
        if self.dlg.arranger is not None:
            self.dlg.arranger.release(self, e)


class PropCover(QWidget):
    """Lies over one block while the Properties dialog is being edited: a click hides
    or shows the block, and a hidden one is drawn dimmed with a note."""

    def __init__(self, sec, arranger):
        super().__init__(sec)
        self.sec, self.arranger = sec, arranger
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to hide or show this part")
        self.setGeometry(sec.rect())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.arranger.set_hidden(self.sec, not self.sec.user_hidden)

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect()
        if self.sec.user_hidden:
            p.fillRect(r, K.prop_veil)
            text = "Hidden  (click to show)"
            tw = p.fontMetrics().horizontalAdvance(text) + 16
            th = p.fontMetrics().height() + 8
            box = QRect(r.right() - tw - 2, r.center().y() - th // 2, tw, th)
            p.fillRect(box, K.dialog)
            p.setPen(K.prop_hidden_text)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        else:
            p.setPen(K.accent)
            p.drawRect(r.adjusted(0, 2, -1, -1))


class PropArranger:
    """Drag blocks of the Properties dialog up and down; save() gets the new order.
    "Edit" mode (button at the bottom left, or right-click a block): click blocks to
    hide or show them; save_hidden() gets the hidden blocks' keys."""

    def __init__(self, dlg, order, save, hidden=(), save_hidden=None):
        self.dlg, self.save = dlg, save
        self.editing, self.save_hidden, self.button = False, save_hidden, None
        self.stored_hidden = list(hidden)     # incl. blocks this file doesn't have
        for sec in dlg.sections:
            if sec.key in self.stored_hidden and sec.key != "::head":
                sec.user_hidden = True
                sec.refresh()
        self.drag = None
        self.start = None
        self.target = None
        self.line = QWidget(dlg)
        look.styled(self.line, "background:%(accent)s;")
        self.line.hide()
        self.shade = QWidget(dlg)
        look.styled(self.shade, "background:%(drop_shade)s;")
        self.shade.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.shade.hide()
        self.apply(order)
        for sec in self.movable():
            sec.setCursor(Qt.CursorShape.OpenHandCursor)
            sec.setToolTip("Drag to move this block")

    def movable(self):
        return [s for s in self.dlg.sections if s.key != "::head" and (not s.is_empty() or s.key == "media")]

    # ---- hide / show blocks
    def _fit(self):
        d = self.dlg
        d.layout().activate()
        d.resize(d.width(), d.sizeHint().height())

    def set_hidden(self, sec, hidden):
        sec.user_hidden = hidden
        key = sec.key
        if hidden and key not in self.stored_hidden:
            self.stored_hidden.append(key)
        elif not hidden and key in self.stored_hidden:
            self.stored_hidden.remove(key)
        sec.refresh()
        if sec.cover is not None:
            sec.cover.update()
        if self.save_hidden is not None:
            self.save_hidden(list(self.stored_hidden))
        self._update_button()
        self._fit()

    def set_editing(self, on):
        self.editing = on
        for sec in self.movable():
            if on and sec.cover is None:
                sec.cover = PropCover(sec, self)
            if sec.cover is not None:
                sec.cover.setVisible(on)
                sec.cover.raise_()
            sec.refresh()
            if sec.cover is not None:
                sec.cover.setGeometry(sec.rect())
        self._update_button()
        self._fit()

    def _update_button(self):
        if self.button is None:
            return
        n = sum(1 for s in self.movable() if s.user_hidden)
        self.button.setText("Done" if self.editing else (f"Edit ({n} hidden)" if n else "Edit"))

    def apply(self, order):
        if not order:
            return
        secs = self.movable()
        rank = {k: i for i, k in enumerate(order)}
        last, placed = -1.0, []
        for i, sec in enumerate(secs):
            r = rank.get(sec.key)
            if r is None:
                r = last + 0.001 * (i + 1)
            else:
                last = r
            placed.append((r, i, sec))
        placed.sort(key=lambda t: (t[0], t[1]))
        self._relayout([p[2] for p in placed])

    def _relayout(self, secs):
        body = self.dlg.body
        for sec in secs:
            body.removeWidget(sec)
        for sec in secs:
            body.addWidget(sec)
        rest = [x for x in self.dlg.sections if x not in secs]
        self.dlg.sections = rest[:1] + secs + rest[1:]      # the name block stays on top

    def visible(self):
        return [s for s in self.movable() if s.isVisible()]

    def press(self, sec, e):
        if e.button() == Qt.MouseButton.LeftButton and sec in self.movable() and not self.editing:
            self.start = (sec, e.globalPosition().toPoint())
            sec.setCursor(Qt.CursorShape.ClosedHandCursor)

    def move(self, sec, e):
        if self.start is None:
            return
        gp = e.globalPosition().toPoint()
        if self.drag is None and (gp - self.start[1]).manhattanLength() >= QApplication.startDragDistance():
            self.drag = self.start[0]
        if self.drag is None:
            return
        # the blocks' geometry is in their own page's coordinates: with a Sharing tab that page
        # sits inside the tab widget, ~35 px lower than the dialog's top (wave B2), so the pointer
        # and the drop line / shade are mapped through that page, never taken as dialog points
        page = self.drag.parentWidget() or self.dlg
        y = page.mapFromGlobal(gp).y()
        vis = self.visible()
        i = len(vis)
        for k, s in enumerate(vis):
            g = s.geometry()
            if y < g.center().y():
                i = k
                break
        self.target = i
        if i < len(vis):
            ly = vis[i].geometry().top() - 4
        else:
            ly = vis[-1].geometry().bottom() + 4
        top = page.mapTo(self.dlg, QPoint(0, ly)) if page is not self.dlg else QPoint(0, ly)
        self.line.setGeometry(12, top.y(), self.dlg.width() - 24, 2)
        self.line.show()
        self.line.raise_()
        g = self.drag.geometry()
        at = page.mapTo(self.dlg, g.topLeft()) if page is not self.dlg else g.topLeft()
        self.shade.setGeometry(at.x() - 4, at.y(), g.width() + 8, g.height())
        self.shade.show()
        self.shade.raise_()

    def release(self, sec, e):
        if self.start is not None:
            self.start[0].setCursor(Qt.CursorShape.OpenHandCursor)
        moving, self.drag, self.start = self.drag, None, None
        self.line.hide()
        self.shade.hide()
        if moving is None:
            return
        vis = self.visible()
        i = self.target if self.target is not None else len(vis)
        src = vis.index(moving)
        if i in (src, src + 1):
            return
        allm = self.movable()
        allm.remove(moving)
        anchor = vis[i] if i < len(vis) else None
        allm.insert(allm.index(anchor) if anchor is not None else len(allm), moving)
        self._relayout(allm)
        self.save([s.key for s in allm])


class FitScroll(QScrollArea):
    """Holds a page at its own natural size and scrolls only when the screen is too small for it
    (wave B2 X5: a 1366 x 768 screen at 100 %, a Properties page with media details, rights and
    checksums is taller than the screen).  Looks like the bare page otherwise: no frame, the
    page's own background."""

    RESERVE = 140          # title bar, tab row, buttons and margins around the page

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(page)
        self.viewport().setAutoFillBackground(False)
        page.setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea{background:transparent;}")

    def eventFilter(self, obj, e):
        r = super().eventFilter(obj, e)
        if obj is self.widget() and e.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()          # the page grew (media details arrived): the dialog follows
        return r

    def _room(self):
        from PyQt6.QtGui import QGuiApplication
        scr = self.screen() or QGuiApplication.primaryScreen()
        return max(160, scr.availableGeometry().height() - self.RESERVE) if scr is not None else 100000

    def _need(self):
        """The page's own size at the width it gets (wrapped labels make it taller than its
        plain size hint)."""
        page = self.widget()
        s, m = page.sizeHint(), page.minimumSizeHint()
        width = max(self.viewport().width() if self.isVisible() else 0, s.width(), m.width())
        lay = page.layout()
        hfw = lay.totalHeightForWidth(width) if lay is not None and lay.hasHeightForWidth() else -1
        return QSize(max(s.width(), m.width()), max(s.height(), m.height(), hfw))

    def sizeHint(self):
        need = self._need()
        h = min(need.height(), self._room())
        extra = self.verticalScrollBar().sizeHint().width() if h < need.height() else 0
        return QSize(need.width() + extra, h)

    def minimumSizeHint(self):
        need = self._need()
        return QSize(need.width(), min(need.height(), self._room()))


class PropertiesDialog(QDialog):
    """General tab of the Properties dialog for files, folders or a drive."""

    def __init__(self, paths, drive=None, parent=None, extra=None):
        super().__init__(parent)
        self._stop = core.StopEvent()
        self.on_accept = []
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        # the dialog is a column of sections; each one starts with a divider line.  They sit on a
        # "General" page; a folder gets a "Sharing" tab next to it when the Sharing app is installed
        general = QWidget()
        self.body = QVBoxLayout(general)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(7)
        self.tabs = None
        self.sections = []
        self.arranger = None
        self.new_section(line=False, key="::head")
        if drive is not None:
            self._drive(drive)
        elif len(paths) == 1:
            self._single(paths[0])
        else:
            self._multi(paths)
        if extra is not None:
            extra(self, paths, drive)
        self.align()
        self.body.addStretch(1)
        sharing = None
        if drive is None and len(paths) == 1:
            import sharinghook
            sharing = sharinghook.sharing_page(paths[0], self)
        if sharing is not None:               # tabs: General | Sharing
            from PyQt6.QtWidgets import QTabWidget
            self.tabs = QTabWidget()
            general.setContentsMargins(10, 10, 10, 6)
            self.tabs.addTab(FitScroll(general), "General")
            self.tabs.addTab(sharing, "Sharing")
            self.sharing_page = sharing
            lay.addWidget(self.tabs, 1)
        else:
            lay.addWidget(FitScroll(general), 1)
        btns = QHBoxLayout()
        if self.arranger is not None:
            edit = QPushButton("Edit")
            edit.setAutoDefault(False)
            edit.setToolTip("Choose which parts this window shows: click parts to hide or show them.\n"
                            "Right-click a part to hide it at once; drag parts to reorder them.")
            edit.clicked.connect(lambda: self.arranger.set_editing(not self.arranger.editing))
            self.arranger.button = edit
            self.arranger._update_button()
            btns.addWidget(edit)
        btns.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        btns.addWidget(ok)
        lay.addLayout(btns)
        self.setMinimumWidth(380)

    def done(self, r):
        if isinstance(self._stop, core.threading.Event):
            self._stop.set()
        else:
            self._stop.append(1)
        if r:
            for fn in self.on_accept:
                fn()
        super().done(r)

    def _head(self, icon_name, text):
        ic = QLabel()
        ic.setPixmap(icon(icon_name).pixmap(QSize(32, 32), self.devicePixelRatioF()))
        name = QLineEdit(text)
        name.setReadOnly(True)
        look.styled(name, "QLineEdit{background:%(field)s;color:%(text)s;border:1px solid %(border)s;padding:2px 4px;}")
        self.grid.addWidget(ic, self.row, 0)
        self.grid.addWidget(name, self.row, 1)
        self.row += 1
        self._sep()

    def new_section(self, line=True, key=None, hidden=False):
        """Start a block of rows; later rows go into it."""
        sec = PropSection(self, line, key)
        self.body.addWidget(sec)
        self.sections.append(sec)
        self.grid, self.row = sec.grid, 0
        if hidden:
            sec.hide()
        return sec

    def _sep(self):
        if self.row == 0 and self.sections and self.sections[-1].key != "::head":
            return                     # the current block is still empty: never two lines in a row
        self.new_section()

    def align(self):
        """Line the labels of every block up in one column."""
        w = 0
        for sec in self.sections:
            for r in range(sec.grid.rowCount()):
                it = sec.grid.itemAtPosition(r, 0)
                if it is not None and it.widget() is not None and isinstance(it.widget(), QLabel) and \
                        sec.grid.itemAtPosition(r, 1) is not None and \
                        sec.grid.itemAtPosition(r, 1).widget() is not it.widget():
                    w = max(w, it.widget().sizeHint().width())
        for sec in self.sections:
            sec.grid.setColumnMinimumWidth(0, w)
            if sec.is_empty() and sec.key != "media":
                sec.hide()             # a block nothing was put into leaves no line behind

    def _add(self, label, value):
        v = QLabel(value)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.setWordWrap(True)
        l = QLabel(label)
        l.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(l, self.row, 0)
        self.grid.addWidget(v, self.row, 1)
        self.row += 1
        return v

    def _opens_with(self, path):
        """"Opens with: <icon> <app>  [Change...]"; Change... sets the default app
        for the type ("How do you want to open .ext files from now on?", openwith.py)."""
        import openwith as OW
        mime = OW.mime_of(path)
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        pic, name = QLabel(), QLabel()
        btn = QPushButton("Change...")

        def show():
            app = OW.default_app(mime)
            pic.setPixmap((app.icon() if app else core.icon("file")).pixmap(16, 16))
            name.setText(app.name if app else "Pick an app")
            self.opens_with_app = app
        show()
        btn.clicked.connect(lambda: OW.ChooseAppDialog(path, "change", parent=self).exec() and show())
        h.addWidget(pic)
        h.addWidget(name)
        h.addStretch(1)
        h.addWidget(btn)
        self.opens_with_button, self.opens_with_label = btn, name
        l = QLabel("Opens with:")
        l.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.grid.addWidget(l, self.row, 0)
        self.grid.addWidget(box, self.row, 1)
        self.row += 1

    def _async_size(self, paths, size_label, contains_label):
        def got(r):
            if isinstance(r, tuple) and not self._stop:
                size, files, folders = r
                size_label.setText(f"{core.fmt_size(size)} ({core.fmt_bytes(size)})")
                if contains_label is not None:
                    contains_label.setText(f"{core.fmt_num(files)} Files, {core.fmt_num(folders)} Folders")
        stop = self._stop
        core.run_async(lambda: core.folder_stats(paths, stop), got, size=True)

    def _single(self, path):
        e = core.make_entry(path)
        self.setWindowTitle(f"{e.name} Properties")
        self._head(e.icon, e.name)
        self._add("Type:", e.type)
        if not e.is_dir and not e.link and os.path.isfile(path) and not path.lower().endswith(".desktop"):
            self._opens_with(path)
        self._add("Location:", os.path.dirname(path) or "/")
        if e.link:
            try:
                self._add("Link target:", os.readlink(path))
            except OSError:
                pass
        if e.is_dir:
            size = self._add("Size:", "Calculating...")
            contains = self._add("Contains:", "")
            self._async_size([path], size, contains)
        else:
            self._add("Size:", f"{core.fmt_size(e.size)} ({core.fmt_bytes(e.size)})")
        self._sep()
        try:
            st = os.stat(path)
            self._add("Modified:", core.fmt_date(st.st_mtime))
            self._add("Accessed:", core.fmt_date(st.st_atime))
            self._add("Changed:", core.fmt_date(st.st_ctime))
            self._sep()
            try:
                owner = pwd.getpwuid(st.st_uid).pw_name
            except KeyError:
                owner = str(st.st_uid)
            self._add("Owner:", owner)
            self._add("Permissions:", f"{statmod.filemode(st.st_mode)}  ({statmod.S_IMODE(st.st_mode):o})")
            attrs = []
            if not os.access(path, os.W_OK):
                attrs.append("Read-only")
            if e.hidden:
                attrs.append("Hidden")
            self._add("Attributes:", ", ".join(attrs) or "Normal")
        except OSError as ex:
            self._add("Error:", str(ex))

    def _multi(self, paths):
        entries = [core.make_entry(p) for p in paths]
        nd = sum(1 for e in entries if e.is_dir)
        nf = len(entries) - nd
        self.setWindowTitle("Multiple items Properties")
        self._head("file", f"{nf} Files, {nd} Folders")
        types = {e.type for e in entries}
        self._add("Type:", types.pop() if len(types) == 1 else "Multiple Types")
        self._add("Location:", "All in " + (os.path.dirname(paths[0]) or "/"))
        size = self._add("Size:", "Calculating...")
        contains = self._add("Contains:", "")
        self._async_size(paths, size, contains)

    def _drive(self, d):
        self.setWindowTitle(f"{d['name']} Properties")
        self._head(core.drive_icon_name(d), d["label"])
        self._add("Type:", "Network Drive" if d["network"] else ("USB Drive" if d["kind"] == "usb" else
                                                                "CD / DVD Drive" if d["kind"] == "optical" else "Local Disk"))
        self._add("File system:", d["fstype"])
        if d.get("locked"):
            self._add("Status:", "Locked (Clear key detected)" if d.get("clear_key") else "Locked")
        self._add("Location:", d["mount"] or "(not mounted)")
        self._add("Device:", d["dev"] or "")
        self._sep()
        if d.get("free") is not None and d.get("total"):
            used = d["total"] - d["free"]

            def line(label, n, color):
                sw = QLabel(f"<span style='color:{color}'>■</span>&nbsp; {label}" if color else label)
                v = QLabel(f"{core.fmt_bytes(n)}        {core.fmt_size(n)}")
                self.grid.addWidget(sw, self.row, 0)
                self.grid.addWidget(v, self.row, 1)
                self.row += 1
            line("Used space:", used, K.hex("bar"))
            line("Free space:", d["free"], K.hex("pie_free"))
            self._sep()
            line("Capacity:", d["total"], None)
            pie = PieWidget(used, d["free"])
            self.grid.addWidget(pie, self.row, 0, 1, 2, Qt.AlignmentFlag.AlignHCenter)
            self.row += 1
            lab = QLabel(f"Drive {d['letter']}:")
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(lab)
            row.addStretch(1)
            if core.can_clean(d):             # button right of "Drive C:" under the pie
                b = QPushButton("Disk Cleanup")
                b.setObjectName("disk_cleanup")
                b.clicked.connect(lambda _=False, m=d["mount"]: core.disk_cleanup(m))
                row.addWidget(b)
            self.grid.addLayout(row, self.row, 0, 1, 2)
            self.row += 1
        else:
            self._add("Capacity:", core.fmt_size(d["total"]) if d.get("total") else "Unknown")
        acts = QHBoxLayout()
        acts.setSpacing(8)
        win = self.parentWidget()
        if d.get("locked"):
            if hasattr(win, "unlock_encrypted_drive"):
                ub = QPushButton("Unlock Drive...")
                ub.clicked.connect(lambda _=False, dr=d, w=win: (self.reject(), w.unlock_encrypted_drive(dr)))
                acts.addWidget(ub)
        else:
            if not d.get("network") and d.get("kind") != "os" and d.get("dev") and d.get("kind") in ("fixed", "usb"):
                mb = QPushButton("Mount at startup...")
                mb.clicked.connect(lambda _=False, dev=d["dev"]: core.open_diskmgmt_properties(dev))
                acts.addWidget(mb)
            if d.get("key") != "/" and d.get("kind") != "os" and hasattr(win, "change_drive_letter"):
                lb = QPushButton("Change letter...")
                lb.clicked.connect(lambda _=False, dr=d, w=win: (w.change_drive_letter(dr), self.reject()))
                acts.addWidget(lb)
        if acts.count():
            acts.addStretch(1)
            self.grid.addLayout(acts, self.row, 0, 1, 2)
            self.row += 1


# ==========================================================================
# Middle-click autoscroll
# ==========================================================================

AUTOSCROLL_SIZE = 24      # the sign and the pointer picture, in logical px (48 on the 200 % screen);
                          # was 32 until 2026-11-14.  Keep it even so the centre is a whole pixel.


def _autoscroll_pixmap(up, down, left, right, dot=True, size=None):
    """The round-less autoscroll sign: a dot with small arrows, black with a white edge."""
    size = size or AUTOSCROLL_SIZE
    k = size / 32.0                                # the shapes were drawn for 32
    from PyQt6.QtGui import QGuiApplication
    scr = QGuiApplication.primaryScreen()          # drawn at the screen's own scale (no 2.0 constant)
    dpr = max(1.0, scr.devicePixelRatio() if scr is not None else 1.0)
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    c = size / 2
    path = QPainterPath()
    if dot:
        path.addEllipse(QPointF(c, c), 2.5 * k, 2.5 * k)
    for on, (dx, dy) in ((up, (0, -1)), (down, (0, 1)), (left, (-1, 0)), (right, (1, 0))):
        if not on:
            continue
        tip, base, half = 12.0 * k, 7.0 * k, 5.0 * k   # distances from the centre
        px, py = -dy, dx                           # across the arrow
        path.moveTo(c + dx * tip, c + dy * tip)
        path.lineTo(c + dx * base + px * half, c + dy * base + py * half)
        path.lineTo(c + dx * base - px * half, c + dy * base - py * half)
        path.closeSubpath()
    p.setPen(QPen(QColor("#ffffff"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#000000"))
    p.drawPath(path)
    p.end()
    return pm


class _AutoScrollAnchor(QWidget):
    """The sign left at the place of the middle click: white disc, dot and arrows."""
    SIZE = AUTOSCROLL_SIZE

    def __init__(self, area, vert, horiz):
        super().__init__(area)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.sign = _autoscroll_pixmap(vert, vert, horiz, horiz, size=self.SIZE)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor("#8a8a8a"), 1))
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawEllipse(QPointF(self.SIZE / 2, self.SIZE / 2), self.SIZE / 2 - 1.5, self.SIZE / 2 - 1.5)
        p.drawPixmap(0, 0, self.sign)


class AutoScroller(QObject):
    """Middle-click autoscroll for one scroll area at a time.

    start(area, global_pos) leaves the sign at that point; the further the pointer is from
    it, the faster the area scrolls that way.  Ends on any mouse press, any key, the wheel,
    the window losing focus, or (when the middle button was held and dragged) on release."""
    DEAD = 14              # px around the sign where nothing moves
    TICK_MS = 4            # timer step; the distance scrolled follows the real time passed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.area = None
        self.anchor = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(self.TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.clock = QElapsedTimer()
        self._cursors = {}

    def active(self):
        return self.area is not None

    @staticmethod
    def can_scroll(area):
        v, h = area.verticalScrollBar(), area.horizontalScrollBar()
        return v.maximum() > v.minimum(), h.maximum() > h.minimum()

    def start(self, area, gpos):
        self.stop()
        vert, horiz = self.can_scroll(area)
        if not (vert or horiz):
            return False
        self.area, self.vert, self.horiz = area, vert, horiz
        self.origin = QPoint(gpos)
        self.dragged = False            # the pointer left the dead zone while the button was down
        self.held = True                # the middle button that started it is still down
        self.rem_x = self.rem_y = 0.0
        self.anchor = _AutoScrollAnchor(area, vert, horiz)
        s = self.anchor.SIZE
        self.anchor.move(area.mapFromGlobal(gpos) - QPoint(s // 2, s // 2))
        self.anchor.show()
        self.anchor.raise_()
        self._shape = None
        QApplication.setOverrideCursor(self._cursor((0, 0)))
        self._shape = (0, 0)
        QApplication.instance().installEventFilter(self)
        self.clock.start()
        self.timer.start()
        return True

    def stop(self):
        if self.area is None:
            return
        self.timer.stop()
        QApplication.instance().removeEventFilter(self)
        QApplication.restoreOverrideCursor()
        try:
            self.anchor.hide()
            self.anchor.deleteLater()
        except RuntimeError:
            pass
        self.area = self.anchor = None

    def _cursor(self, d):
        cur = self._cursors.get((d, self.vert, self.horiz))
        if cur is None:
            if d == (0, 0):
                pm = _autoscroll_pixmap(self.vert, self.vert, self.horiz, self.horiz)
            else:
                pm = _autoscroll_pixmap(d[1] < 0, d[1] > 0, d[0] < 0, d[0] > 0)
            cur = self._cursors[(d, self.vert, self.horiz)] = QCursor(pm, AUTOSCROLL_SIZE // 2, AUTOSCROLL_SIZE // 2)
        return cur

    @classmethod
    def speed(cls, dist):
        """Pixels per second for a pointer this far (px) from the sign."""
        d = abs(dist) - cls.DEAD
        if d <= 0:
            return 0.0
        v = d * 4.0 + d * d * 0.06
        return v if dist > 0 else -v

    def _tick(self):
        area = self.area
        try:
            if area is None or not area.isVisible() or not area.window().isActiveWindow():
                self.stop()
                return
            dt = min(self.clock.restart(), 100) / 1000.0
            off = QCursor.pos() - self.origin
            dx = off.x() if self.horiz else 0
            dy = off.y() if self.vert else 0
            vx, vy = self.speed(dx), self.speed(dy)
            if (vx or vy) and self.held:
                self.dragged = True
            shape = ((vx > 0) - (vx < 0), (vy > 0) - (vy < 0))
            if shape != self._shape:
                self._shape = shape
                QApplication.changeOverrideCursor(self._cursor(shape))
            self.rem_x += vx * dt
            self.rem_y += vy * dt
            sx, sy = int(self.rem_x), int(self.rem_y)
            if sx:
                self.rem_x -= sx
                bar = area.horizontalScrollBar()
                bar.setValue(bar.value() + sx)
            if sy:
                self.rem_y -= sy
                bar = area.verticalScrollBar()
                bar.setValue(bar.value() + sy)
        except RuntimeError:            # the view was closed under us
            self.area = None
            self.timer.stop()
            QApplication.restoreOverrideCursor()

    def eventFilter(self, obj, e):
        if self.area is None:
            return False
        t = e.type()
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            self.stop()
            return True                         # the click only ends the scrolling
        if t == QEvent.Type.MouseButtonRelease:
            if e.button() == Qt.MouseButton.MiddleButton and self.held:
                self.held = False
                if self.dragged:                # held and dragged: over on release
                    self.stop()
            return True
        if t == QEvent.Type.ShortcutOverride:   # keep window shortcuts (Delete...) from firing
            e.accept()
            return True
        if t == QEvent.Type.KeyPress:
            self.stop()
            return True                         # the key only ends the scrolling
        if t == QEvent.Type.KeyRelease:
            return False
        if t in (QEvent.Type.Wheel, QEvent.Type.ContextMenu):
            self.stop()
            return t == QEvent.Type.ContextMenu
        if t in (QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate):
            self.stop()
        return False


AUTOSCROLL = None


def autoscroller():
    """The one AutoScroller of this program (made on first use)."""
    global AUTOSCROLL
    if AUTOSCROLL is None:
        AUTOSCROLL = AutoScroller(QApplication.instance())
    return AUTOSCROLL


def __getattr__(name):
    """Old names, for code outside this file: `widgets.STYLE` and `widgets.C_TEXT` give the
    style sheet / colour of the look in force.  Ask at the time of use, do not keep them."""
    if name == "STYLE":
        return style_sheet()
    if name in _OLD_NAMES:
        return getattr(K, _OLD_NAMES[name])
    raise AttributeError("module 'widgets' has no attribute %r" % name)
