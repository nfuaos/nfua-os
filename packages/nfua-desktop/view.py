"""The desktop itself: wallpaper, icons, selection, keyboard, inline rename, drag and drop.

DesktopView is a Qt item view on the hidden Explorer window's file list (bridge.Host): the same
model and the same selection, so everything the Explorer does to "the selected files" works on
what is selected here.  This file only decides where things are drawn and what the mouse and
keys mean; positions come from layout.py, file work goes to the Host.
"""
import ctypes
import ctypes.util
import json
import math
import os
import time

from PyQt6 import sip
from PyQt6.QtCore import (QEvent, QItemSelection, QItemSelectionModel, QMimeData, QModelIndex, QPointF, QRect,
                          QRectF, QSize, QSizeF, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QContextMenuEvent, QCursor, QDrag, QFont, QFontMetricsF, QIcon, QPainter, QPainterPath,
                         QPen, QPixmap, QRegion, QTextCursor, QTextLayout, QTextOption)
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView, QApplication, QFrame, QStyledItemDelegate,
                             QTextEdit,
                             QToolTip)

import bridge
import config as C
import hueshift as HS
import labels
import launchers
import layout as L
import slideshow as SS
import wallpaper as WP
from bridge import core, W

try:                         # the taskbar's geometry file (nfua_common.taskbar)
    from nfua_common import taskbar as TB
    if not hasattr(TB, "watch"):
        TB = None
except ImportError:
    TB = None


def free_area(avail, virt, g, dpr):
    """Where the icon grid may go, in logical px relative to the desktop window: the taskbar's
    `workarea` from its geometry file (screen px; contract notes/taskbar-geometry.md) when there is
    one, else the screen's available geometry (Qt's view of _NET_WORKAREA), as always.
    avail / virt: QRect (logical), g: the geometry dict or None."""
    wa = None
    if isinstance(g, dict):
        v = g.get("workarea")
        if isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(n, (int, float)) for n in v) \
                and v[2] > 0 and v[3] > 0:
            wa = [float(n) / dpr for n in v]
    if wa is None:
        return QRectF(avail.x() - virt.x(), avail.y() - virt.y(), avail.width(), avail.height())
    return QRectF(wa[0] - virt.x(), wa[1] - virt.y(), wa[2], wa[3])


_X11_LIB = None
_X11_ERR_CB = None


def _x11():
    global _X11_LIB, _X11_ERR_CB
    if _X11_LIB is None:
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        err_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        _X11_ERR_CB = err_t(lambda _d, _e: 0)
        lib.XSetErrorHandler.argtypes = [err_t]
        lib.XSetErrorHandler.restype = ctypes.c_void_p
        lib.XSetErrorHandler(_X11_ERR_CB)
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XMoveResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                          ctypes.c_uint, ctypes.c_uint]
        lib.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XLowerWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        _X11_LIB = lib
    return _X11_LIB


def _x11_window_state(win_id):
    """Return {'x', 'y', 'width', 'height', 'map_state'} for X11 window WIN_ID, or None."""
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not os.environ.get("DISPLAY") or not win_id:
        return None
    try:
        from nfua_common import x11
        xw = x11.cached_wins()
        if xw is None or not xw.ok:
            return None
        geom = xw.window_geometry(int(win_id))
        if geom is None:
            return None
        rx, ry, width, height, viewable = geom
        return {
            "x": int(rx), "y": int(ry),
            "width": int(width), "height": int(height),
            "map_state": 2 if viewable else 0,
        }
    except Exception:
        return None


def _x11_force_geometry(win_id, px, py, pw, ph):
    """Force X11 window map + lower + exact pixel bounds when Qt left an unmapped/320x320 stub."""
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or not os.environ.get("DISPLAY") or not win_id:
        return False
    try:
        x = _x11()
        dpy = x.XOpenDisplay(None)
        if not dpy:
            return False
        try:
            wid = int(win_id)
            x.XMoveResizeWindow(dpy, wid, int(px), int(py), max(int(pw), 1), max(int(ph), 1))
            x.XMapWindow(dpy, wid)
            x.XLowerWindow(dpy, wid)
            x.XFlush(dpy)
            return True
        finally:
            x.XCloseDisplay(dpy)
    except OSError:
        return False

OWN_MIME = "application/x-nfua-desktop-items"
# Colours of desktop items (drawn translucent over the wallpaper).  Fixed on purpose:
# the wallpaper, the icons, their labels, the selection frames and the shortcut arrow never
# change with the dark / light mode (notes/theme-mode.md: always dark).  Colours
# of the interface (menus, dialogs, the rename box) come from the Explorer's table: look.K.
SEL_FILL, SEL_EDGE = QColor(204, 232, 255, 77), QColor(153, 209, 255, 166)
SELHOT_FILL, SELHOT_EDGE = QColor(204, 232, 255, 102), QColor(153, 209, 255, 204)
HOT_FILL, HOT_EDGE = QColor(229, 243, 255, 38), QColor(229, 243, 255, 77)
DIM_FILL, DIM_EDGE = QColor(217, 217, 217, 51), QColor(217, 217, 217, 102)     # selected, desktop not active
BAND_FILL, BAND_EDGE = QColor(0, 120, 215, 102), QColor(0, 120, 215)
LABEL_BASE = 14.5        # first text baseline below the icon's bottom edge (logical px)
LABEL_PAD = 0.5          # free px left and right of the text inside the cell


class Item:
    __slots__ = ("id", "row", "entry", "label", "lines", "lines_sel", "launcher", "arrow", "key")

    def __init__(self, ident, row, entry):
        self.id, self.row, self.entry = ident, row, entry
        self.label = entry.name
        self.lines = self.lines_sel = None
        self.launcher = None
        self.arrow = False
        self.key = None


# ---------------------------------------------------------------------------------------------
# Label text: how a name is broken into lines
# ---------------------------------------------------------------------------------------------
# (labels.py: at spaces, hyphens, underscores, dots, camelCase, else between characters; an
#  unselected name has at most `lines` lines with "…" ending the last, a selected one all lines)


# ---------------------------------------------------------------------------------------------
# Inline rename
# ---------------------------------------------------------------------------------------------
class LabelEditor(QTextEdit):
    """Rename box on the desktop: light, centred, grows with the text."""
    commit = pyqtSignal()

    def __init__(self, parent, font, line_h):
        super().__init__(parent)
        self.line_h = line_h
        self.setFont(font)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptRichText(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.document().setDocumentMargin(1)
        bridge.look.styled(self, "QTextEdit{background:%(edit_bg)s;color:%(edit_text)s;border:1px solid %(accent)s;"
                                 "selection-background-color:%(accent)s;selection-color:%(on_accent)s;padding:0;}")
        self.textChanged.connect(self.fit)

    def set_name(self, text, select_to):
        self.setPlainText(text)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        cur = self.textCursor()
        cur.setPosition(0)
        cur.setPosition(select_to, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cur)
        self.fit()

    def fit(self):
        self.document().setTextWidth(self.width() - 2)
        h = int(math.ceil(self.document().size().height())) + 2
        if h != self.height():
            self.resize(self.width(), max(h, int(self.line_h) + 4))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.commit.emit()
            return
        super().keyPressEvent(e)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter)


class LabelDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        v = self.parent()
        ed = LabelEditor(parent, v.edit_font, v.m_line_h)
        ed.commit.connect(lambda: (self.commitData.emit(ed),
                                   self.closeEditor.emit(ed, QAbstractItemDelegate.EndEditHint.NoHint)))
        return ed

    def setEditorData(self, editor, index):
        v = self.parent()
        it = v.item_of_row(index.row())
        if it is None:
            return
        if it.launcher is not None or it.id.startswith("::"):
            name = it.label
            n = len(name)
        else:
            name = it.entry.name
            dot = name.rfind(".")
            n = len(name) if (it.entry.is_dir or dot <= 0) else dot
        editor.set_name(name, n)

    def setModelData(self, editor, model, index):
        self.parent().commit_rename(index, " ".join(editor.toPlainText().split("\n")).strip())

    def updateEditorGeometry(self, editor, option, index):
        v = self.parent()
        it = v.item_of_row(index.row())
        if it is None:
            return
        cell = v.cell_rect(it.id)
        top = cell.y() + v.m_top + v.m_icon + LABEL_BASE - v.m_ascent - 2
        w = max(v.m_cw + 6, 60)                 # a little wider than the cell
        x = min(max(cell.x() + (v.m_cw - w) / 2, 0), max(v.viewport().width() - w, 0))
        editor.setGeometry(int(round(x)), int(round(top)), int(w), int(v.m_line_h) + 4)
        editor.fit()


# ---------------------------------------------------------------------------------------------
class DesktopView(QAbstractItemView):
    statusChanged = pyqtSignal()

    def __init__(self, host, settings, store):
        super().__init__()
        self.host = host
        self.cfg = settings                    # the desktop's own settings (config.py), live
        self.store = store
        self.lay = None                        # layout.Layout for the current grid
        self.items = {}                        # id -> Item
        self.row_ids = []                      # model row -> id
        self.twins = {}                        # built-in id -> launcher file name it stands for
        self._pix = {}                         # (id, icon key, size) -> QPixmap
        self._icons = {}                       # launcher Icon= value -> QIcon
        self._wall = None                      # QPixmap of the wallpaper (None = plain colour)
        self._wall_orig = None                 # unmodified QPixmap (restored when hue shift turns off)
        self._wall_key = None
        self._wall_gen = 0
        self._slide_image = ""                 # the slideshow's picture now ("" = none yet)
        self.slides = SS.Slideshow(self)
        self.slides.changed.connect(self._slide_changed)
        self.hue_shift = HS.HueShiftController(self)
        self.hue_shift.frameReady.connect(self._hue_frame_ready)
        self.hue_shift.restoreOriginal.connect(self._restore_original_wallpaper)
        self._hover = None
        self._kbd_focus = False
        self._anchor = None
        self._press = None                     # dict of what the left button went down on
        self._band = None                      # QRectF while a selection rectangle is dragged
        self._band_base = set()
        self._drag_ids = []
        self._drag_from = QPointF()
        self._drag_right = False               # the drag in progress was started with the right button
        self._rpress = None                    # what the right button went down on
        self._edit_row = -1
        self._item_menu = False                # the Explorer's item menu is being built / shown
        self._drop_hot = None                  # id of the item a drag would drop INTO
        self._drop_ghost = []                  # [(id, QPointF)] where dragged icons would land
        self._typed, self._typed_at = "", 0.0
        self._area = QRectF()
        self._bar = None                       # the taskbar's geometry file (nfua_common.taskbar)
        self.error = None

        self.setWindowTitle("Desktop")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_X11NetWmWindowTypeDesktop, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)     # also while another window is active
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setStyleSheet("QAbstractItemView{background:transparent;border:none;}")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setItemDelegate(LabelDelegate(self))
        self.setModel(host.model)
        self.setSelectionModel(host.details.selectionModel())
        host.attach(self)
        host.filter_entries = self.filter_entries

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_positions)
        self._undo_arrange = None              # (reason, places, live ids, layout key) of the last arrange
        self._daily = QTimer(self, interval=3600 * 1000)          # a snapshot a day when anything moved
        self._daily.timeout.connect(self._daily_snapshot)
        self._daily.start()
        self._area_timer = QTimer(self, singleShot=True, interval=700)
        self._area_timer.timeout.connect(self.apply_geometry)
        self._rename_timer = QTimer(self, singleShot=True)
        self._rename_timer.timeout.connect(self._rename_clicked)
        self._rename_id = None
        app = QApplication.instance()
        app.primaryScreenChanged.connect(lambda *_: self._area_timer.start())
        app.screenAdded.connect(lambda *_: self._watch_screens())
        app.screenRemoved.connect(self._screen_removed)
        QApplication.clipboard().dataChanged.connect(self._clipboard_changed)
        self._watched = set()
        self._watch_screens()
        self._bar = TB.geometry() if TB else None       # the taskbar's geometry (None: no taskbar / no file)
        self._bar_watch = None
        if TB:
            try:
                self._bar_watch = TB.watch(self._bar_changed, flavour="qt")
            except Exception as ex:                   # no inotify: Qt's available geometry alone
                bridge.log("taskbar geometry watch failed: %r" % (ex,))
        self.apply_settings(first=True)
        self.apply_geometry()

    # ======================================================================== settings, geometry
    def _watch_screens(self):
        # a screen that was unplugged is gone (its Qt object deleted): never keep it here
        self._watched = {s for s in self._watched if not sip.isdeleted(s)}
        for s in QApplication.screens():
            if s not in self._watched:
                self._watched.add(s)
                s.geometryChanged.connect(lambda *_: self._area_timer.start())
                s.availableGeometryChanged.connect(lambda *_: self._area_timer.start())
        self._area_timer.start()

    def _screen_removed(self, screen):
        """A screen was unplugged: forget it (Qt deletes it right after this signal) and re-flow."""
        self._watched.discard(screen)
        self._area_timer.start()

    def _bar_changed(self, g):
        """The taskbar moved to another edge, changed size, quit or came back: re-flow."""
        self._bar = g
        self.apply_geometry()

    def desk_dir(self):
        return self.host.desk_dir

    def apply_settings(self, first=False):
        """The settings changed (or were just loaded): fonts, sizes, wallpaper, what is shown."""
        lab = self.cfg["label"]
        # The names are drawn 1:1 in screen pixels (painter scaled back by the screen factor) with
        # a font sized in screen pixels: Qt rounds a scaled font to whole logical pixels, which at
        # 200 % can only give 24 or 26 px, never the 25 px that 9.375 pt means.
        self.dpr = self.devicePixelRatioF()
        f = QFont(lab.get("font") or bridge.ui_family())      # "" = the shell's "ui" font role
        f.setPixelSize(max(int(round(float(lab.get("size_pt", 9.375)) * 96.0 / 72.0 * self.dpr)), 6))
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias if lab.get("smooth", True)
                           else QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting if lab.get("smooth", True)
                               else QFont.HintingPreference.PreferFullHinting)
        if lab.get("letter_spacing"):
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(lab["letter_spacing"]))
        self.label_font = f
        self.fm = QFontMetricsF(f)
        self.m_ascent = self.fm.ascent() / self.dpr
        # the rename box is an ordinary (scaled) widget: the nearest whole size not above the name's
        self.edit_font = QFont(lab.get("font") or bridge.ui_family())
        self.edit_font.setPixelSize(max(int(f.pixelSize() / self.dpr), 6))
        self.m_line_h = float(lab.get("line_height", 16))
        self.m_icon = float(self.cfg["icon_size"])
        self.m_cw, self.m_ch, self.m_top = C.grid_for(self.cfg, self.m_icon)
        self.m_label_w = self.m_cw - 2 * LABEL_PAD
        fp = self.cfg.get("folder_previews")
        self.host.cfg["folder_previews"] = self.host.cfg.get("folder_previews", True) if fp is None else bool(fp)
        self._pix.clear()
        for it in self.items.values():
            it.lines = it.lines_sel = None
        self.slides.apply(self.cfg["wallpaper"])
        self.hue_shift.set_mode(self.cfg.get("wallpaper_hue_shift", "off"))
        if not first:
            self.apply_geometry()
            self.host.reload_timer.start(0)
            self.load_wallpaper()
            self.viewport().update()

    def apply_geometry(self):
        """Cover the whole screen; lay the icons out inside the free area (above the taskbar)."""
        app = QApplication.instance()
        prim = app.primaryScreen()
        if prim is None:
            return
        if abs(self.devicePixelRatioF() - self.dpr) > 0.001:      # another screen scale: fonts again
            self.apply_settings(first=True)
            self._wall_key = None
        virt = prim.virtualGeometry()
        if self.geometry() != virt:
            self.setGeometry(virt)
        area = free_area(prim.availableGeometry(), virt, self._bar, prim.devicePixelRatio())
        mx, my = [float(v) for v in self.cfg["margin"]]
        area.adjust(mx, my, 0, 0)
        cols = max(int((area.width() + 0.01) // self.m_cw), 1)
        rows = max(int((area.height() + 0.01) // self.m_ch), 1)
        key = "%dx%d@%gx%g" % (cols, rows, self.m_cw, self.m_ch)
        moved = area != self._area
        self._area = area
        if self.lay is None or self.lay.key != key:
            if self.lay is not None:          # another screen or icon size: keep the old arrangement first
                self.snapshot("Before a screen or icon size change")
            if self.lay is not None and self._save_timer.isActive():
                self._save_timer.stop()
                self._save_positions()
            old_live = list(self.lay.live) if self.lay is not None else []
            self.lay = self.store.layout(key, cols, rows)
            if self.lay.fresh and self.store.data.get("last") is None:
                self._first_layout()
            self._sync_layout(order_hint=old_live)
            if self.lay.fresh:
                self.lay.refit(cols, rows)
                self._save_timer.start()
            moved = True
        if moved:
            self._hover = None
            self.viewport().update()
        if self.isVisible():
            self.ensure_mapped_geometry()
        self.load_wallpaper()
        self.statusChanged.emit()

    def ensure_mapped_geometry(self):
        """M-88: Verify X11 native attributes (IsViewable and full screen pixel bounds); recover if
        cold boot left an unmapped or 320x320 stub window."""
        app = QApplication.instance()
        prim = app.primaryScreen() if app is not None else None
        if prim is None or not self.isVisible():
            return False
        st = _x11_window_state(int(self.winId()))
        if st is None:
            return False
        virt = prim.virtualGeometry()
        dpr = float(prim.devicePixelRatio() or 1.0)
        px = int(round(virt.x() * dpr))
        py = int(round(virt.y() * dpr))
        pw = max(int(round(virt.width() * dpr)), 1)
        ph = max(int(round(virt.height() * dpr)), 1)
        if st["map_state"] == 2 and abs(st["width"] - pw) <= 4 and abs(st["height"] - ph) <= 4:
            return False
        bridge.log("M-88: recovering desktop X11 window (map_state=%d, %dx%d -> %dx%d)"
                   % (st["map_state"], st["width"], st["height"], pw, ph))
        self.setGeometry(virt)
        _x11_force_geometry(int(self.winId()), px, py, pw, ph)
        self.show()
        self.lower()
        self._wall_key = None
        self.load_wallpaper()
        self.viewport().update()
        return True

    def _first_layout(self):
        """Very first start: take over where xfdesktop had the icons."""
        prim = QApplication.instance().primaryScreen()
        dpr = prim.devicePixelRatio()
        size = prim.geometry().size()
        path = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(core.HOME, ".config"),
                            "xfce4", "desktop", "icons.screen0.yaml")
        got = L.import_xfdesktop(path, self.desk_dir(), int(round(size.width() * dpr)),
                                 int(round(size.height() * dpr)))
        if got:
            self.lay.pos.update({k: (float(v[0]), float(v[1])) for k, v in got.items()})
            self.store.data["imported"] = time.strftime("%F %T")
            bridge.log("took over %d icon positions from xfdesktop" % len(got))
        return len(got)

    def import_xfdesktop(self):
        """`nfua-desktop --import-xfdesktop`: put the icons where xfdesktop had them."""
        n = self._first_layout()
        if n:
            for twin, name in self.twins.items():          # the launcher a built-in icon replaced
                if name in self.lay.pos:
                    self.lay.pos[twin] = self.lay.pos[name]
            live = list(self.lay.live)
            self.lay.live = []
            self.lay.sync(live)
            self._save_timer.start()
            self.viewport().update()
        return n

    # ======================================================================== items
    @staticmethod
    def ident(e):
        return e.path if e.path.startswith("::") else e.name

    def filter_entries(self, entries):
        """A fresh listing of the Desktop folder -> what the desktop shows: without files named in
        `.hidden`, launchers meant for another desktop and launcher twins of built-in icons;
        with the built-in icons in front."""
        hide = set()
        if not self.host.cfg.get("show_hidden"):
            try:
                with open(os.path.join(self.desk_dir(), ".hidden"), encoding="utf-8", errors="replace") as f:
                    hide = {ln.strip() for ln in f if ln.strip()}
            except OSError:
                pass
        want = [i for i in ("::pc", "::home", "::trash") if self.cfg["special"].get(bridge.SPECIAL_KEYS[i])]
        self.twins = {}
        out = []
        for e in entries:
            if e.name in hide:
                continue
            if not e.is_dir and e.name.lower().endswith(".desktop"):
                info = launchers.parse(e.path)
                if info is not None:
                    if launchers.hidden(info):
                        continue
                    twin = launchers.builtin_twin(info)
                    if twin and self.cfg.get("hide_duplicates", True) and twin in want and twin not in self.twins:
                        self.twins[twin] = e.name
                        continue
            out.append(e)
        return [bridge.make_special(i, self.cfg.get("special_names")) for i in want] + out

    def reset(self):
        super().reset()
        self._rebuild()

    def _rebuild(self):
        rows = self.model().rows
        old = self.items
        self.items, self.row_ids = {}, []
        for r, e in enumerate(rows):
            ident = self.ident(e)
            it = Item(ident, r, e)
            self._describe(it)
            prev = old.get(ident)
            if prev is not None and prev.label == it.label:
                it.lines, it.lines_sel = prev.lines, prev.lines_sel
            self.items[ident] = it
            self.row_ids.append(ident)
        live = set(self.items)
        for k in [k for k in self._pix if k[0] not in live]:
            del self._pix[k]
        if self._hover not in self.items:
            self._hover = None
        if self.lay is not None:
            self._sync_layout()
        self.viewport().update()
        self.statusChanged.emit()

    def _describe(self, it):
        e = it.entry
        it.launcher, it.arrow = None, False
        if it.id.startswith("::"):
            it.label = e.name
        elif not e.is_dir and e.name.lower().endswith(".desktop"):
            info = launchers.parse(e.path)
            if info is not None:
                it.launcher = info
                it.label = launchers.display_name(info, e.name[:-8])
                it.arrow = True
            else:
                it.label = self.model().display_name(e)
        else:
            it.label = self.model().display_name(e)
            it.arrow = bool(e.link)
        it.key = (e.size, e.mtime)

    def _sorted_ids(self, by=None, desc=None):
        by = self.cfg["sort"][0] if by is None else by
        desc = bool(self.cfg["sort"][1]) if desc is None else desc
        return L.sort_ids([(it.id, it.label, it.entry.is_dir, it.entry.size, it.entry.mtime, it.entry.type)
                           for it in self.items.values()], by, desc)

    def _sync_layout(self, order_hint=None):
        ids = self._sorted_ids("name", False)
        import snapshots
        if self.lay.live and snapshots.moved_many(self.lay.live, ids):   # many icons come or go at once
            self.snapshot("Before many icons came or went")
            self._undo_arrange = None
        for twin, name in self.twins.items():       # a built-in icon takes its twin launcher's place
            if twin in self.items and twin not in self.lay.pos and name in self.lay.pos:
                self.lay.pos[twin] = self.lay.pos[name]
        changed = self.lay.sync(ids)
        if self.cfg.get("auto_arrange"):
            order = [i for i in self.lay.order() if i in self.items]
            changed = self.lay.arrange(order) or changed
        if changed:
            self._save_timer.start()

    def _save_positions(self):
        if self.lay is None:
            return
        try:
            self.store.save(self.lay)
        except OSError as ex:
            bridge.log("could not save icon positions: %s" % ex)

    def item_of_row(self, row):
        return self.items.get(self.row_ids[row]) if 0 <= row < len(self.row_ids) else None

    def index_of(self, ident):
        it = self.items.get(ident)
        return self.model().index(it.row, 0) if it is not None else QModelIndex()

    def selected_ids(self):
        rows = {i.row() for i in self.selectionModel().selectedIndexes()}
        return [self.row_ids[r] for r in sorted(rows) if r < len(self.row_ids)]

    def current_id(self):
        idx = self.selectionModel().currentIndex()
        return self.row_ids[idx.row()] if idx.isValid() and idx.row() < len(self.row_ids) else None

    def shown(self):
        return bool(self.cfg.get("show_icons", True))

    # ======================================================================== geometry of an item
    def cell_rect(self, ident, pos=None):
        gx, gy = pos if pos is not None else self.lay.pos.get(ident, (0.0, 0.0))
        return QRectF(self._area.x() + gx * self.m_cw, self._area.y() + gy * self.m_ch, self.m_cw, self.m_ch)

    def icon_rect(self, ident, pos=None):
        c = self.cell_rect(ident, pos)
        return QRectF(c.x() + (self.m_cw - self.m_icon) / 2, c.y() + self.m_top, self.m_icon, self.m_icon)

    def lines_of(self, it, selected):
        adv, width = self.fm.horizontalAdvance, self.m_label_w * self.dpr
        if selected:
            if it.lines_sel is None:
                it.lines_sel = labels.wrap(it.label, adv, width)
            return it.lines_sel
        if it.lines is None:
            it.lines = labels.wrap(it.label, adv, width, int(self.cfg["label"].get("lines", 2)))
        return it.lines

    def full_ids(self):
        """Icons whose whole name shows: the selected ones and the one with the dotted focus."""
        ids = set(self.selected_ids())
        if self._kbd_focus and self.current_id() is not None:
            ids.add(self.current_id())
        return ids

    def frame_rect(self, it, selected, pos=None):
        """The highlight box: from just above the icon to just below the last text line."""
        c = self.cell_rect(it.id, pos)
        n = len(self.lines_of(it, selected))
        bottom = c.y() + self.m_top + self.m_icon + LABEL_BASE + (n - 1) * self.m_line_h + 3.5
        return QRectF(c.x() + 0.5, c.y() + self.m_top - 0.5, self.m_cw - 1.0, bottom - (c.y() + self.m_top - 0.5))

    def hit_rect(self, it, selected):
        return self.cell_rect(it.id).united(self.frame_rect(it, selected))

    def paint_rect(self, it):
        return self.hit_rect(it, True).adjusted(-3, -3, 3, 3).toAlignedRect()

    def item_at(self, pos):
        """The item under a point (the last one drawn wins where two overlap)."""
        if not self.shown() or self.lay is None:
            return None
        p = QPointF(pos)
        full = self.full_ids()
        hit = None
        for ident in self.row_ids:               # a whole name lies over the icons below it
            it = self.items[ident]
            if ident in self.lay.pos and ident not in full and self.hit_rect(it, False).contains(p):
                hit = it
        for ident in self.row_ids:
            it = self.items[ident]
            if ident in self.lay.pos and ident in full and self.hit_rect(it, True).contains(p):
                hit = it
        return hit

    def grid_pos(self, pos):
        """A point -> (gx, gy) of the cell whose top-left corner it would be."""
        return ((pos.x() - self._area.x()) / self.m_cw, (pos.y() - self._area.y()) / self.m_ch)

    def cell_at(self, pos):
        gx, gy = self.grid_pos(pos)
        return (min(max(int(math.floor(gx)), 0), self.lay.cols - 1),
                min(max(int(math.floor(gy)), 0), self.lay.rows - 1))

    # ---- what QAbstractItemView needs from a view
    def visualRect(self, index):
        it = self.item_of_row(index.row()) if index.isValid() else None
        if it is None or self.lay is None or it.id not in self.lay.pos:
            return QRect()
        return self.paint_rect(it)

    def indexAt(self, point):
        it = self.item_at(point)
        return self.model().index(it.row, 0) if it is not None else QModelIndex()

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        pass

    def horizontalOffset(self):
        return 0

    def verticalOffset(self):
        return 0

    def isIndexHidden(self, index):
        return False

    def moveCursor(self, action, modifiers):
        return self.currentIndex()

    def setSelection(self, rect, flags):
        sel = QItemSelection()
        last = self.model().columnCount() - 1
        rf = QRectF(rect)
        for it in self.items.values():
            if it.id in self.lay.pos and self.frame_rect(it, False).intersects(rf):
                sel.select(self.model().index(it.row, 0), self.model().index(it.row, last))
        self.selectionModel().select(sel, flags)

    def visualRegionForSelection(self, selection):
        region = QRegion()
        for idx in selection.indexes():
            if idx.column() == 0:
                region = region.united(QRegion(self.visualRect(idx)))
        return region

    def selectionChanged(self, selected, deselected):
        super().selectionChanged(selected, deselected)
        for sel in (selected, deselected):
            for idx in sel.indexes():
                if idx.column() == 0:
                    self.viewport().update(self.visualRect(idx))

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        for idx in (current, previous):
            if idx.isValid():
                self.viewport().update(self.visualRect(idx))

    def dataChanged(self, top_left, bottom_right, roles=()):
        if self.lay is None:
            return
        for r in range(top_left.row(), bottom_right.row() + 1):
            it = self.item_of_row(r)
            if it is None:
                continue
            for k in [k for k in self._pix if k[0] == it.id]:
                del self._pix[k]
            self.viewport().update(self.paint_rect(it))

    # ======================================================================== selection helpers
    def _row_selection(self, ids):
        sel = QItemSelection()
        last = self.model().columnCount() - 1
        for i in ids:
            it = self.items.get(i)
            if it is not None:
                sel.select(self.model().index(it.row, 0), self.model().index(it.row, last))
        return sel

    def select_ids(self, ids, mode="set"):
        F = QItemSelectionModel.SelectionFlag
        flag = {"set": F.ClearAndSelect, "add": F.Select, "remove": F.Deselect, "toggle": F.Toggle}[mode]
        self.selectionModel().select(self._row_selection(ids), flag)

    def set_current(self, ident, anchor=True):
        idx = self.index_of(ident)
        if idx.isValid():
            self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
            if anchor:
                self._anchor = ident

    def clear_selection(self):
        self.selectionModel().clearSelection()

    def _range_ids(self, a, b):
        """Shift selection: everything inside the rectangle between two items."""
        if a not in self.items or b not in self.items:
            return [b] if b in self.items else []
        ra, rb = self.cell_rect(a), self.cell_rect(b)
        box = ra.united(rb)
        return [i for i in self.row_ids if i in self.lay.pos and box.contains(self.cell_rect(i).center())]

    # ======================================================================== painting
    def _slide_changed(self, path):
        self._slide_image = path
        self.load_wallpaper()
        self.statusChanged.emit()

    def next_background(self):
        """Slideshow: the next picture now (menu "Next desktop background"); False when none runs."""
        return bool(self.slides.cfg is not None and self.slides.next())

    def wallpaper_image(self):
        """The picture the background shows: by mode (slideshow.mode_of)."""
        wp = self.cfg["wallpaper"]
        mode = SS.mode_of(wp)
        if mode == "slideshow":
            return self._slide_image
        return (wp.get("image") or "") if mode == "picture" else ""

    def _hue_frame_ready(self, img, dpr, _angle):
        if img is None or img.isNull() or self._wall_orig is None:
            return
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self._wall = pm
        self.viewport().update()

    def _restore_original_wallpaper(self):
        if self._wall is not self._wall_orig:
            self._wall = self._wall_orig
            self.viewport().update()

    def load_wallpaper(self):
        wp = self.cfg["wallpaper"]
        dpr = self.devicePixelRatioF()
        size = QSize(int(round(self.width() * dpr)), int(round(self.height() * dpr)))
        key = (self.wallpaper_image(), wp.get("style"), wp.get("color"), size.width(), size.height())
        if key == self._wall_key:
            if self.hue_shift.needs_source() and self._wall_orig is not None:
                self.hue_shift.set_source(self._wall_orig.toImage(), dpr=dpr)
            return
        self._wall_key = key
        self._wall_gen += 1
        gen = self._wall_gen
        self.hue_shift.invalidate_base()
        image, style, color = key[0], key[1], key[2] or "#000000"
        if not image:
            self._wall = None
            self._wall_orig = None
            self.hue_shift.set_source(None)
            self.viewport().update()
            return
        origin = self.geometry().topLeft()
        screens = [QRect(int(round((s.geometry().x() - origin.x()) * dpr)),
                         int(round((s.geometry().y() - origin.y()) * dpr)),
                         int(round(s.geometry().width() * dpr)), int(round(s.geometry().height() * dpr)))
                   for s in QApplication.screens()]

        def ready(img):
            if gen != self._wall_gen:
                return
            if img is None or isinstance(img, Exception):
                if isinstance(img, Exception):
                    bridge.log("wallpaper: %r" % (img,))
                self._wall = None
                self._wall_orig = None
                self.hue_shift.set_source(None)
            else:
                pm = QPixmap.fromImage(img)
                pm.setDevicePixelRatio(dpr)
                self._wall_orig = pm
                self._wall = pm
                self.hue_shift.set_source(img, dpr=dpr)
            self.viewport().update()
        core.run_async(lambda: WP.compose(image, style, color, size, screens), ready, thumbs=True)

    def _icon_of(self, it):
        if it.launcher is not None:
            name = it.launcher.get("Icon", "")
            ic = self._icons.get(name)
            if ic is None:
                ic = QIcon()
                if name.startswith("/"):
                    if os.path.isfile(name):
                        ic = QIcon(name)
                elif name:
                    ic = QIcon.fromTheme(name)
                    if ic.isNull() and "." in name:
                        ic = QIcon.fromTheme(name.rsplit(".", 1)[0])
                if ic.isNull() or ic.pixmap(48, 48).isNull():
                    ic = core.icon("file_exe" if it.launcher.get("Type") != "Link" else "file")
                if len(self._icons) > 500:
                    self._icons.clear()
                self._icons[name] = ic
            return ic
        ic = self.model().data(self.model().index(it.row, 0), Qt.ItemDataRole.DecorationRole)
        return ic if isinstance(ic, QIcon) else core.icon("file")

    def _pixmap_of(self, it):
        ic = self._icon_of(it)
        dpr = self.devicePixelRatioF()
        key = (it.id, ic.cacheKey(), self.m_icon, dpr)
        pm = self._pix.get(key)
        if pm is None:
            side = int(self.m_icon)
            phys = max(1, int(round(side * dpr)))
            # Request physical size at dpr=1.0: Qt6 QIcon.pixmap(logical, dpr>1) can return a small
            # bitmap (e.g. 24x24/48x48) instead of scaling down a higher-resolution theme asset.
            pm = ic.pixmap(QSize(phys, phys), 1.0)
            if pm.isNull() or max(pm.width(), pm.height()) < phys:
                bigger = [s for s in ic.availableSizes() if max(s.width(), s.height()) >= phys]
                if bigger:
                    best = min(bigger, key=lambda s: (s.width() * s.height(), max(s.width(), s.height())))
                    big = ic.pixmap(best, 1.0)
                    if not big.isNull() and max(big.width(), big.height()) > max(pm.width(), pm.height()):
                        pm = big.scaled(QSize(phys, phys), Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
            if not pm.isNull() and (pm.width() != pm.height() or pm.width() != phys):
                # an icon theme gave another size or shape: centre it on a square of the right size
                canvas = QPixmap(phys, phys)
                canvas.fill(Qt.GlobalColor.transparent)
                canvas.setDevicePixelRatio(dpr)
                fit = pm.scaled(canvas.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
                fit.setDevicePixelRatio(dpr)
                qp = QPainter(canvas)
                qp.drawPixmap(QPointF((phys / dpr - fit.width() / dpr) / 2,
                                      (phys / dpr - fit.height() / dpr) / 2), fit)
                qp.end()
                pm = canvas
            elif not pm.isNull():
                pm.setDevicePixelRatio(dpr)
            if len(self._pix) > 1500:
                self._pix.clear()
            self._pix[key] = pm
        return pm

    def _draw_arrow(self, p, rc):
        """The shortcut badge (2026-11-20, drawn in code, NFUA): a cyan tile with its top-left corner
        cut at 45 degrees and a white arrow pointing up and right, bottom RIGHT of the icon; on
        whole device pixels."""
        dpr = self.devicePixelRatioF()
        s = max(round(self.m_icon * 0.34 * dpr), 9)          # device pixels
        t = p.deviceTransform()
        o = t.map(QPointF(rc.right() + 1, rc.bottom() + 1))
        x0, y0 = int(round(o.x())) - s, int(round(o.y())) - s
        back, _ok = t.inverted()

        def pt(x, y):                                          # device -> this painter's coordinates
            return back.map(QPointF(x0 + x, y0 + y))
        cut = max(2, round(s * 0.3))
        tile = QPainterPath()
        tile.moveTo(pt(cut, 0))
        for x, y in ((s, 0), (s, s), (0, s), (0, cut)):
            tile.lineTo(pt(x, y))
        tile.closeSubpath()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#00b7c3"))
        p.drawPath(tile)
        w = max(1.5, s * 0.14)
        p.setPen(QPen(QColor("#ffffff"), w / dpr, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(pt(s * 0.28, s * 0.74), pt(s * 0.66, s * 0.36))
        head = QPainterPath()
        head.moveTo(pt(s * 0.40, s * 0.26))
        head.lineTo(pt(s * 0.76, s * 0.26))
        head.lineTo(pt(s * 0.76, s * 0.62))
        head.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawPath(head)
        p.restore()

    def _draw_item(self, p, it, selected, state, editing, pos=None, ghost=False, full=None):
        """state: None, "hot" (pointer over it) or "drop" (a drag would drop into it).
        full: the whole name shows (default: when selected)."""
        cell = self.cell_rect(it.id, pos)
        full = (selected if full is None else full) and not ghost
        lines = self.lines_of(it, full)
        if not ghost and (selected or state):
            fr = self.frame_rect(it, full, pos)
            if selected or state == "drop":
                if not self._active and state != "drop":
                    fill, edge = DIM_FILL, DIM_EDGE
                elif state:
                    fill, edge = SELHOT_FILL, SELHOT_EDGE
                else:
                    fill, edge = SEL_FILL, SEL_EDGE
            else:
                fill, edge = HOT_FILL, HOT_EDGE
            p.fillRect(fr, fill)
            p.setPen(QPen(edge, 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(fr.adjusted(0.5, 0.5, -0.5, -0.5))
        e = it.entry
        faded = ghost or e.path in self.model().cut or (not it.id.startswith("::") and e.hidden)
        rc = self.icon_rect(it.id, pos)
        pm = self._pixmap_of(it)
        if faded:
            p.setOpacity(0.5)
        if not pm.isNull():
            p.drawPixmap(rc.topLeft(), pm)
        if it.arrow and self.cfg.get("shortcut_arrow", True):
            self._draw_arrow(p, rc)
        p.setOpacity(1.0)
        if editing:
            return
        base = cell.y() + self.m_top + self.m_icon + LABEL_BASE
        d = self.dpr
        p.save()
        p.scale(1.0 / d, 1.0 / d)                   # screen pixels from here on
        p.setFont(self.label_font)
        shadow = self.cfg["label"].get("shadow", True) and not ghost
        for n, line in enumerate(lines):
            x = round(cell.x() * d + (self.m_cw * d - self.fm.horizontalAdvance(line)) / 2)
            y = round((base + n * self.m_line_h) * d)
            if shadow:
                p.setPen(QColor(0, 0, 0, 150))
                for dx, dy in ((1, 1), (2, 2), (0, 2)):
                    p.drawText(QPointF(x + dx, y + dy), line)
            p.setPen(QColor(255, 255, 255, 140) if ghost else QColor("#ffffff"))
            p.drawText(QPointF(x, y), line)
        p.restore()
        if self._kbd_focus and self._active and not ghost and it.id == self.current_id():
            pen = QPen(QColor(255, 255, 255, 220), 1.0, Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.frame_rect(it, full, pos).adjusted(0.5, 0.5, -0.5, -0.5))

    @property
    def _active(self):
        return self.isActiveWindow() or self._drop_hot is not None

    def paintEvent(self, ev):
        p = QPainter(self.viewport())
        dirty = ev.rect()
        if self._wall is not None:
            p.drawPixmap(dirty, self._wall, QRectF(dirty.x() * self._wall.devicePixelRatio(),
                                                   dirty.y() * self._wall.devicePixelRatio(),
                                                   dirty.width() * self._wall.devicePixelRatio(),
                                                   dirty.height() * self._wall.devicePixelRatio()).toRect())
        else:
            p.fillRect(dirty, QColor(self.cfg["wallpaper"].get("color") or "#000000"))
        if not self.shown() or self.lay is None:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, bool(self.cfg["label"].get("smooth", True)))
        sel = set(self.selected_ids())
        full = self.full_ids()
        editing = self._edit_row if self.state() == QAbstractItemView.State.EditingState else -1
        drawn_late = []
        for ident in self.row_ids:
            it = self.items[ident]
            if ident not in self.lay.pos:
                continue
            if not self.paint_rect(it).intersects(dirty):
                continue
            if ident in full:
                drawn_late.append(it)            # whole names may hang over their neighbours
                continue
            state = "drop" if ident == self._drop_hot else ("hot" if ident == self._hover else None)
            self._draw_item(p, it, False, state, it.row == editing)
        for it in drawn_late:
            state = "drop" if it.id == self._drop_hot else ("hot" if it.id == self._hover else None)
            self._draw_item(p, it, it.id in sel, state, it.row == editing, full=True)
        for ident, pos in self._drop_ghost:
            it = self.items.get(ident)
            if it is not None:
                self._draw_item(p, it, False, None, False, pos=pos, ghost=True)
        if self._band is not None:
            rc = self._band.normalized()
            p.fillRect(rc, BAND_FILL)
            p.setPen(QPen(BAND_EDGE, 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rc.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange:
            self.viewport().update()
        super().changeEvent(e)

    def closeEvent(self, e):
        """The desktop window never closes (the program ends with --quit, a signal or the end
        of the session, none of which come through here).  A close request from the window
        manager is Alt+F4 with the desktop active: that opens the classic
        shutdown box, which is the taskbar's."""
        e.ignore()
        if e.spontaneous() and not QApplication.instance().isSavingSession():
            self.shutdown_box()

    def shutdown_box(self):
        argv = self.cfg.get("close_command")
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
            return False
        old = getattr(self, "_shutdown_proc", None)
        now = time.monotonic()
        # one box at a time: not while the one started here still runs, and not for a key
        # that repeats (with a taskbar running the command returns at once, the box is its)
        if (old is not None and old.poll() is None) or now - getattr(self, "_shutdown_at", -9) < 1.0:
            return False
        self._shutdown_at = now
        import subprocess
        try:
            self._shutdown_proc = subprocess.Popen(
                C.command(argv), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd=os.path.expanduser("~"))
        except OSError as ex:
            bridge.log("Alt+F4: could not start %r: %s" % (argv, ex))
            return False
        return True

    # ======================================================================== mouse
    def _set_hover(self, it):
        new = it.id if it is not None else None
        if new == self._hover:
            return
        for ident in (self._hover, new):
            o = self.items.get(ident)
            if o is not None:
                self.viewport().update(self.paint_rect(o))
        self._hover = new

    def _on_label(self, it, pos):
        c = self.cell_rect(it.id)
        return pos.y() >= c.y() + self.m_top + self.m_icon

    def mousePressEvent(self, e):
        self._rename_timer.stop()
        pos = e.position()
        it = self.item_at(pos)
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if self._kbd_focus:
            self._kbd_focus = False
            self.viewport().update()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if e.button() == Qt.MouseButton.LeftButton:
            sel = self.selected_ids()
            press = {"pos": pos, "item": it.id if it is not None else None, "moved": False,
                     "deselect": None, "collapse": None, "rename": None, "time": time.time()}
            self._press = press
            if it is None:
                if not (ctrl or shift):
                    self.clear_selection()
                    self.selectionModel().clearCurrentIndex()
                self._band_base = set(self.selected_ids()) if (ctrl or shift) else set()
                self._band = QRectF(pos, QSizeF(0, 0))
                return
            if shift and self._anchor in self.items:
                self.select_ids(self._range_ids(self._anchor, it.id), "add" if ctrl else "set")
                self.set_current(it.id, anchor=False)
            elif ctrl:
                if it.id in sel:
                    press["deselect"] = it.id
                else:
                    self.select_ids([it.id], "add")
                self.set_current(it.id)
            else:
                if it.id not in sel:
                    self.select_ids([it.id], "set")
                else:
                    press["collapse"] = it.id
                    if sel == [it.id] and self.current_id() == it.id and self._on_label(it, pos) \
                            and self._active:
                        press["rename"] = it.id
                self.set_current(it.id)
        elif e.button() == Qt.MouseButton.RightButton:
            if it is None:
                self.clear_selection()
            elif it.id not in self.selected_ids():
                self.select_ids([it.id], "set")
                self.set_current(it.id)
            # the menu opens on release, so the right button can also drag
            self._rpress = {"pos": pos, "item": it.id if it is not None else None, "moved": False}
        elif e.button() == Qt.MouseButton.MiddleButton:
            cmd = self.cfg.get("middle_click")
            if it is None and cmd:
                core._spawn(["/bin/sh", "-c", cmd], cwd=core.HOME)

    def mouseMoveEvent(self, e):
        pos = e.position()
        press = self._press
        if press is not None and e.buttons() & Qt.MouseButton.LeftButton:
            if self._band is not None:
                self._update_band(pos, e.modifiers())
                return
            if press["item"] is not None and not press["moved"]:
                d = pos - press["pos"]
                if abs(d.x()) + abs(d.y()) >= QApplication.startDragDistance():
                    press["moved"] = True
                    self.start_drag(press)
            return
        rp = self._rpress
        if rp is not None and e.buttons() & Qt.MouseButton.RightButton:
            if rp["item"] is not None and not rp["moved"]:
                d = pos - rp["pos"]
                if abs(d.x()) + abs(d.y()) >= QApplication.startDragDistance():
                    rp["moved"] = True
                    self._rpress = None
                    self.start_drag(rp, right=True)
            return
        if not e.buttons():
            self._set_hover(self.item_at(pos))

    def _update_band(self, pos, mods):
        old = self._band.normalized()
        self._band = QRectF(self._press["pos"], pos)
        rc = self._band.normalized()
        hit = {it.id for it in self.items.values()
               if it.id in self.lay.pos and self.frame_rect(it, False).intersects(rc)}
        if mods & Qt.KeyboardModifier.ControlModifier:
            want = self._band_base ^ hit
        else:
            want = self._band_base | hit
        if want != set(self.selected_ids()):
            self.select_ids([i for i in self.row_ids if i in want], "set")
        self.viewport().update(old.united(rc).adjusted(-2, -2, 2, 2).toAlignedRect())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            rp, self._rpress = self._rpress, None
            if rp is not None and not rp["moved"]:
                self.show_menu(e.position().toPoint())
            return
        press, self._press = self._press, None
        if e.button() != Qt.MouseButton.LeftButton or press is None:
            return
        if self._band is not None:
            rc = self._band.normalized().adjusted(-2, -2, 2, 2).toAlignedRect()
            self._band = None
            self.viewport().update(rc)
            sel = self.selected_ids()
            if sel and self.current_id() not in sel:
                self.set_current(sel[-1])
            return
        if press["moved"]:
            return
        if press["deselect"]:
            self.select_ids([press["deselect"]], "remove")
        elif press["collapse"]:
            self.select_ids([press["collapse"]], "set")
            if press["rename"]:
                self._rename_id = press["rename"]
                self._rename_timer.start(QApplication.doubleClickInterval() + 80)
        if self.cfg.get("single_click") and press["item"] and not e.modifiers():
            it = self.items.get(press["item"])
            if it is not None:
                self._rename_timer.stop()
                self.host.open_entry(it.entry)

    def mouseDoubleClickEvent(self, e):
        self._rename_timer.stop()
        if e.button() != Qt.MouseButton.LeftButton:
            return
        it = self.item_at(e.position())
        if it is None:
            return
        self._press = None
        if not self.cfg.get("single_click"):
            self.select_ids([it.id], "set")
            self.set_current(it.id)
            self.host.open_entry(it.entry)

    def _rename_clicked(self):
        """A second, slow click on the name of the selected item starts renaming."""
        ident = self._rename_id
        if ident in self.items and self.selected_ids() == [ident] and self._active \
                and self.state() != QAbstractItemView.State.EditingState and not QApplication.mouseButtons():
            self.rename(ident)

    def leaveEvent(self, e):
        self._set_hover(None)
        super().leaveEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier and e.angleDelta().y():
            self.step_icon_size(1 if e.angleDelta().y() > 0 else -1)
        e.accept()

    def step_icon_size(self, delta):
        sizes = C.SIZES
        cur = min(range(len(sizes)), key=lambda i: abs(sizes[i] - self.m_icon))
        new = sizes[min(max(cur + delta, 0), len(sizes) - 1)]
        if new != self.m_icon:
            self.change({"icon_size": new})

    def change(self, changes):
        """Change settings from the desktop itself (menus, Ctrl+wheel): saved, applied at once.
        Choosing a picture (or none) here is choosing Background = Picture (or Solid colour),
        so a running slideshow ends."""
        wpc = changes.get("wallpaper")
        if isinstance(wpc, dict) and "image" in wpc and "mode" not in wpc:
            changes = dict(changes, wallpaper=dict(wpc, mode="picture" if wpc["image"] else "color"))
        try:
            C.set_keys(changes)
        except OSError as ex:
            bridge.log("could not save settings: %s" % ex)
        new = C.merged(self.cfg, changes)
        self.cfg.clear()
        self.cfg.update(new)
        self.apply_settings()
        self.statusChanged.emit()

    def viewportEvent(self, ev):
        if ev.type() == QEvent.Type.ToolTip:
            it = self.item_at(ev.pos())
            text = self.tooltip_of(it) if it is not None else ""
            if text:
                QToolTip.showText(ev.globalPos(), text, self.viewport(), self.paint_rect(it))
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(ev)

    def tooltip_of(self, it):
        e = it.entry
        if it.id == "::trash":
            return "Contains the files and folders that you have deleted."
        if it.id == "::home":
            return "Contains folders for Documents, Pictures, Music, and other files that belong to you."
        if it.id == "::pc":
            return "Shows the disk drives and hardware connected to this computer."
        if it.launcher is not None:
            text = launchers.comment(it.launcher) or it.label
            if it.launcher.get("Type") == "Link":
                text += "\n" + it.launcher.get("URL", "")
            return text
        return self.model().data(self.model().index(it.row, 0), Qt.ItemDataRole.ToolTipRole) or ""

    # ======================================================================== keyboard
    def keyPressEvent(self, e):
        if self.state() == QAbstractItemView.State.EditingState:
            super().keyPressEvent(e)
            return
        k, mods = e.key(), e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key
        if ctrl and not shift and k == K.Key_Z and self.can_undo_arrange():
            self.undo_arrange()                # right after Sort by / Auto arrange / a restore
            return
        if not self.shown():
            if k == K.Key_F5:
                self.refresh()
            return
        if k in (K.Key_Left, K.Key_Right, K.Key_Up, K.Key_Down, K.Key_Home, K.Key_End,
                 K.Key_PageUp, K.Key_PageDown) and not alt:
            self._navigate(k, ctrl, shift)
            return
        if k == K.Key_Space and not alt:
            cur = self.current_id()
            if cur is not None:
                self._kbd_focus = True
                self.select_ids([cur], "toggle" if ctrl else "set")
            return
        if k == K.Key_F5 or (ctrl and k == K.Key_R):
            self.refresh()
            return
        if k == K.Key_Menu:
            return                      # Qt sends a context-menu event for this key by itself
        if shift and k == K.Key_F10:
            self.context_menu_at_current()
            return
        if ctrl and shift and k == K.Key_N:
            self.host.new_folder()
            return
        if k == K.Key_Escape:
            self._typed = ""
            if self.model().cut:
                self.host._view_key(e)
            return
        if k == K.Key_F2:
            cur = self.current_id()
            sel = self.selected_ids()
            if len(sel) == 1:
                self.rename(sel[0])
            elif len(sel) > 1:
                self.host.rename_selected()
            elif cur:
                self.rename(cur)
            return
        if k in (K.Key_Return, K.Key_Enter) and not alt:
            # opened here, not by the Explorer's key code: that only knows files, so Enter
            # did nothing on This PC, the home icon and the Recycle Bin
            if self.host.all_selected():
                self.host.open_selected()
            return
        if k in (K.Key_Return, K.Key_Enter) and alt:
            self.properties()
            return
        if k == K.Key_Backspace:
            return
        if self.host._view_key(e):
            return
        text = e.text()
        if text and text.isprintable() and not ctrl and not alt:
            self._type_ahead(text)
            return
        super().keyPressEvent(e)

    def _navigate(self, key, ctrl, shift):
        K = Qt.Key
        ids = [i for i in self.row_ids if i in self.lay.pos]
        if not ids:
            return
        cur = self.current_id()
        order = [i for i in self.lay.order() if i in self.items]
        target = None
        if cur not in self.items:
            target = order[0]
        elif key == K.Key_Home:
            target = order[0]
        elif key == K.Key_End:
            target = order[-1]
        else:
            cx, cy = self.lay.pos[cur]
            best = None
            for i in ids:
                if i == cur:
                    continue
                x, y = self.lay.pos[i]
                dx, dy = x - cx, y - cy
                if key in (K.Key_Left, K.Key_Right):
                    along, across = (dx if key == K.Key_Right else -dx), abs(dy)
                else:
                    along, across = (dy if key in (K.Key_Down, K.Key_PageDown) else -dy), abs(dx)
                if along <= 0.01:
                    continue
                if key in (K.Key_PageUp, K.Key_PageDown):
                    score = (across * 100 - along,)          # the far end of this column
                else:
                    score = (along + across * 3,) if across > 0.01 else (along,)
                    if across > along + 0.5:
                        continue                              # mostly sideways: not "that way"
                if best is None or score < best[0]:
                    best = (score, i)
            target = best[1] if best else None
        if target is None:
            return
        self._kbd_focus = True
        self._rename_timer.stop()
        if shift:
            if self._anchor not in self.items:
                self._anchor = cur if cur in self.items else target
            self.select_ids(self._range_ids(self._anchor, target), "set")
            self.set_current(target, anchor=False)
        elif ctrl:
            self.set_current(target, anchor=False)
        else:
            self.select_ids([target], "set")
            self.set_current(target)
        self.viewport().update()

    def _type_ahead(self, ch):
        """Typing a name jumps to it; the same letter again goes to the next one that starts with it."""
        now = time.time()
        if now - self._typed_at > 1.0:
            self._typed = ""
        self._typed_at = now
        order = [i for i in self.lay.order() if i in self.items]
        if not order:
            return
        cur = self.current_id()
        start = order.index(cur) if cur in order else -1
        typed = self._typed + ch.lower()
        if len(set(typed)) == 1:                      # "sss": cycle through the names starting with s
            probe, begin = typed[0], start + 1
        else:
            probe, begin = typed, max(start, 0)
        self._typed = typed
        for n in range(len(order)):
            i = order[(begin + n) % len(order)]
            if self.items[i].label.lower().startswith(probe):
                self._kbd_focus = True
                self.select_ids([i], "set")
                self.set_current(i)
                self.viewport().update()
                return

    # ======================================================================== actions
    def refresh(self):
        """F5 / Refresh: read the folder, the launchers and the wallpaper again."""
        launchers._cache.clear()
        self._icons.clear()
        self._pix.clear()
        self._wall_key = None
        self.load_wallpaper()
        self.host.refresh()
        self.host.refresh_trash_icon()

    def rename_soon(self, ident, tries=30):
        """Rename box on an icon that is about to appear (a file just made by a job)."""
        if ident in self.items and self.lay is not None and ident in self.lay.pos:
            self.rename(ident)
        elif tries > 0:
            QTimer.singleShot(100, lambda: self.rename_soon(ident, tries - 1))

    def rename(self, ident):
        it = self.items.get(ident)
        if it is None or not self.shown():
            return
        idx = self.model().index(it.row, 0)
        self.select_ids([ident], "set")
        self.set_current(ident)
        self.setFocus()
        self.edit(idx)

    def edit(self, index, trigger=None, event=None):
        if trigger is None:
            ok = super().edit(index, QAbstractItemView.EditTrigger.AllEditTriggers, None)
            it = self.item_of_row(index.row())
            if ok:
                self._edit_row = index.row()
            if it is not None:
                self.viewport().update(self.paint_rect(it))
            return ok
        return False                                   # the view never starts an edit by itself

    def closeEditor(self, editor, hint):
        super().closeEditor(editor, hint)
        self._edit_row = -1
        self.viewport().update()
        self.setFocus()

    def commit_rename(self, index, new):
        it = self.item_of_row(index.row())
        if it is None or not new:
            return
        if it.id.startswith("::"):
            key = bridge.SPECIAL_KEYS[it.id]
            default = bridge.SPECIAL[it.id][0]
            if new != it.label:
                names = dict(self.cfg.get("special_names") or {})
                if new == default:
                    names.pop(key, None)
                else:
                    names[key] = new
                try:                    # a broken config.json is put aside, not a lost rename
                    C.set_top("special_names", names)
                except OSError as ex:
                    bridge.log("could not save settings: %s" % ex)
                self.cfg["special_names"] = names
                self.host.reload_timer.start(0)
            return
        if it.launcher is not None:
            if new != it.label:
                try:
                    launchers.rename(it.entry.path, new)
                except OSError as ex:
                    self.host.message("Rename", "Could not rename %s.\n\n%s" % (it.label, ex.strerror or ex), "error")
                self.host.reload_timer.start(0)
            return
        self.model().setData(index, new, Qt.ItemDataRole.EditRole)

    def note_rename(self, old, new):
        if self.lay is not None and self.lay.rename(old, new):
            self._save_timer.start()

    def properties(self):
        sel = self.host.all_selected()
        special = [e for e in sel if e.path.startswith("::")]
        if special and len(sel) == 1:
            import menus
            menus.special_properties(self, special[0].path)
        elif self.host.selected_entries():
            self.host.show_properties()
        elif not sel:
            self.host.show_properties([self.desk_dir()])

    def contextMenuEvent(self, e):
        if e.reason() == QContextMenuEvent.Reason.Keyboard:
            self.context_menu_at_current()
        e.accept()                  # by mouse the menu opens when the right button is let go

    def show_menu(self, pos):
        import menus
        it = self.item_at(pos)
        self._press = None
        self._band = None
        if it is None:
            menus.background_menu(self, pos)
        elif it.id.startswith("::"):
            menus.special_menu(self, it, pos)
        else:
            self.item_menu(pos)

    def item_menu(self, pos):
        """The Explorer's own right-click menu for the selected files (menus.item_hook tidies it)."""
        self.host.refresh_drives()
        self._item_menu = True
        try:
            self.host._view_context(self, pos)
        finally:
            self._item_menu = False

    def context_menu_at_current(self):
        import menus
        cur = self.current_id()
        sel = self.selected_ids()
        if cur in self.items and cur in sel:
            it = self.items[cur]
            pos = self.icon_rect(it.id).center().toPoint()
            if it.id.startswith("::"):
                menus.special_menu(self, it, pos)
            else:
                self.item_menu(pos)
        else:
            menus.background_menu(self, self.mapFromGlobal(QCursor.pos()))

    def arrange(self, by=None, desc=None):
        """Sort by: line the icons up from the top left in that order."""
        self._before_arrange("Before Sort by %s" % {"name": "name", "size": "size", "type": "item type",
                                                     "date": "date modified"}.get(by or self.cfg["sort"][0], "name"))
        if by is not None:
            cur = self.cfg["sort"]
            if desc is None:
                desc = (not cur[1]) if (cur[0] == by and self._arranged_by == by) else False
            self._arranged_by = by
            self.change({"sort": [by, bool(desc)]})
        if self.lay.arrange(self._sorted_ids()):
            self._save_timer.start()
        self.viewport().update()
        self.statusChanged.emit()

    _arranged_by = None

    def set_auto_arrange(self, on):
        if on:
            self._before_arrange("Before Auto arrange")
        self.change({"auto_arrange": bool(on)})
        if on:
            order = [i for i in self.lay.order() if i in self.items]
            if self.lay.arrange(order):
                self._save_timer.start()
            self.viewport().update()

    def set_align(self, on):
        if on:
            self._before_arrange("Before Align to grid")
        self.change({"align_to_grid": bool(on)})
        if on and self.lay.snap_all():
            self._save_timer.start()
            self.viewport().update()

    # ---------------------------------------------------------- saved layouts (snapshots.py)
    def snapshot(self, reason="", name=None):
        """Keep the current arrangement (a named one from Save icon layout...).  Returns its path."""
        import snapshots
        if self.lay is None:
            return None
        try:
            return snapshots.take(C.CONFIG_DIR, self.lay.key, self.lay.cols, self.lay.rows, self.lay.pos,
                                  [i for i in self.lay.live if i in self.items], reason, name)
        except OSError as ex:
            bridge.log("could not keep the icon layout: %s" % ex)
            return None

    def snapshots(self):
        import snapshots
        return snapshots.all_snapshots(C.CONFIG_DIR)

    def _before_arrange(self, reason):
        """Before something moves many icons at once: a snapshot, and Undo arrange."""
        if self.lay is None:
            return
        self.snapshot(reason)
        self._undo_arrange = (reason, dict(self.lay.pos), list(self.lay.live), self.lay.key, self._file_undo_mark())

    @staticmethod
    def _file_undo_mark():
        """How many file actions the shared undo stack holds (a later one wins Ctrl+Z)."""
        try:
            import explorer_features as EF
            return len(EF.UNDO.done)
        except Exception:
            return 0

    def can_undo_arrange(self):
        """Only while the arrange is the last thing done (a file action since then is what Ctrl+Z undoes)."""
        return bool(self._undo_arrange) and self.lay is not None and self._undo_arrange[3] == self.lay.key \
            and self._undo_arrange[4] == self._file_undo_mark()

    def undo_arrange(self):
        """Put the icons back where they were before the last arrange."""
        if not self.can_undo_arrange():
            return False
        _reason, places, _live, _key, _mark = self._undo_arrange
        self._undo_arrange = None
        if self.cfg.get("auto_arrange"):
            self.change({"auto_arrange": False})
        for i in self.lay.live:
            if i in places:
                self.lay._set(i, *places[i])
        self.lay.take_changed()
        self._save_timer.start()
        self.viewport().update()
        self.statusChanged.emit()
        return True

    def restore_snapshot(self, snap):
        """Restore icon layout: every icon that still exists back where it was."""
        import snapshots
        if self.lay is None:
            return None
        self._before_arrange("Before restore")
        notes = []
        if self.cfg.get("auto_arrange"):
            self.change({"auto_arrange": False})
            notes.append("Auto arrange is off now (it would line the icons up again)")
        live = [i for i in self.lay.live if i in self.items]
        placed, missing, scaled = snapshots.restore(self.lay, snap, live)
        self._save_timer.start()
        self.viewport().update()
        self.statusChanged.emit()
        text = "Restored %d icon%s" % (placed, "" if placed == 1 else "s")
        if missing:
            text += "; %d no longer exist%s" % (missing, "s" if missing == 1 else "")
        if scaled:
            notes.append("it was saved on another screen size and was fitted to this one")
        self.notify(text + (". " + "; ".join(notes).capitalize() + "." if notes else "."))
        return placed, missing, scaled

    def _daily_snapshot(self):
        import snapshots
        if self.lay is not None and snapshots.daily_due(C.CONFIG_DIR, self.lay.key, self.lay.pos,
                                                       [i for i in self.lay.live if i in self.items]):
            self.snapshot("Daily")

    def notify(self, text):
        """A notification (the Action Center shows it), and the log."""
        bridge.log("layout: " + text)
        import subprocess
        try:
            subprocess.Popen(["notify-send", "-a", "Desktop", "Icon layout", text], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass

    def set_icons_shown(self, on):
        if bool(on) != self.shown():
            self.change({"show_icons": bool(on)})
            self.clear_selection()
            self._hover = None
            self.viewport().update()
            if on and hasattr(self.host, "refresh_trash_icon"):
                self.host.refresh_trash_icon(local_only=True)

    def _clipboard_changed(self):
        """Files cut in another program (an Explorer window) look faded here too."""
        try:
            paths, cut = self.host.clipboard_files()
        except Exception:
            return
        want = set(paths) if cut else set()
        if want != self.model().cut and not getattr(self.host, "_own_clip", False):
            self.model().set_cut(want)

    # ======================================================================== drag and drop
    def _drag_pixmap(self, ids, press_pos):
        """The dragged icons as one picture, with the pointer where it grabbed them."""
        rects = [self.icon_rect(i) for i in ids[:40]]
        box = rects[0]
        for r in rects[1:]:
            box = box.united(r)
        limit = QRectF(press_pos.x() - 400, press_pos.y() - 400, 800, 800)
        box = box.intersected(limit) if box.intersects(limit) else rects[0]
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(math.ceil(box.width() * dpr)), int(math.ceil(box.height() * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        for i, r in zip(ids, rects):
            if r.intersects(box):
                p.drawPixmap(r.topLeft() - box.topLeft(), self._pixmap_of(self.items[i]))
        p.end()
        return pm, (press_pos - box.topLeft()).toPoint()

    def start_drag(self, press, right=False):
        ids = [i for i in self.selected_ids() if i in self.lay.pos]
        if press["item"] not in ids:
            return
        ids.remove(press["item"])
        ids.insert(0, press["item"])
        files = [self.items[i] for i in ids if not i.startswith("::")]
        paths = [it.entry.path for it in files]
        md = self.model().mimeData([self.model().index(it.row, 0) for it in files]) if files else QMimeData()
        md.setData(OWN_MIME, json.dumps({"pid": os.getpid(), "ids": ids}).encode())
        hook = None
        if paths and W.DRAG_HOOK is not None:
            try:
                hook = W.DRAG_HOOK(self, md, paths)
            except Exception:
                hook = None
        drag = QDrag(self)
        drag.setMimeData(md)
        pm, hot = self._drag_pixmap(ids, press["pos"])
        drag.setPixmap(pm)
        drag.setHotSpot(hot)
        self._drag_ids = ids
        self._drag_from = press["pos"]
        self._drag_right = right
        self._set_hover(None)
        try:
            action = drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
                               Qt.DropAction.CopyAction)
        finally:
            self._drag_ids = []
            self._clear_drop_marks()
            self._press = None
        if hook is not None:
            try:
                hook.drag_ended(action != Qt.DropAction.IgnoreAction, drag.target() is not None)
            except Exception:
                pass

    def _clear_drop_marks(self):
        if self._drop_hot is not None or self._drop_ghost:
            self._drop_hot, self._drop_ghost = None, []
            self.viewport().update()

    def _is_own(self, e):
        return e.source() is self and bool(self._drag_ids)

    @staticmethod
    def _wants(md):
        return md.hasUrls() or md.hasFormat("text/x-moz-url") or md.hasFormat("_NETSCAPE_URL") or md.hasText()

    def _drop_target(self, pos, dragged=()):
        """The item a drop at pos goes INTO (folder, Recycle Bin, home, an application launcher)."""
        it = self.item_at(pos)
        if it is None or it.id in dragged:
            return None
        if it.id in ("::trash", "::home"):
            return it
        if it.id.startswith("::"):
            return None
        if it.entry.is_dir:
            return it
        if it.launcher is not None and it.launcher.get("Type") != "Link" and it.launcher.get("Exec"):
            return it
        return None

    def _moved_layout(self, pos, mods):
        """Where the dragged icons would sit after a drop at pos: {id: (gx, gy)}."""
        ids = self._drag_ids
        if self.cfg.get("auto_arrange"):
            tmp = L.Layout(self.lay.cols, self.lay.rows, self.lay.pos)
            tmp.live = list(self.lay.live)
            gx, gy = self.grid_pos(pos)
            tmp.reinsert(ids, tmp.index_at(gx - 0.5, gy - 0.5))
            return {i: tmp.pos[i] for i in tmp.live if tmp.pos[i] != self.lay.pos.get(i)}
        d = pos - self._drag_from
        tmp = L.Layout(self.lay.cols, self.lay.rows, self.lay.pos)
        tmp.live = list(self.lay.live)
        tmp.move(ids, d.x() / self.m_cw, d.y() / self.m_ch, bool(self.cfg.get("align_to_grid", True)))
        return {i: tmp.pos[i] for i in ids}

    @staticmethod
    def _ext_action(e):
        mods = e.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            return Qt.DropAction.CopyAction
        if mods & Qt.KeyboardModifier.ShiftModifier:
            return Qt.DropAction.MoveAction
        return e.proposedAction() if e.proposedAction() != Qt.DropAction.IgnoreAction else Qt.DropAction.CopyAction

    def dragEnterEvent(self, e):
        if self._is_own(e) or self._wants(e.mimeData()):
            self.dragMoveEvent(e)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        md = e.mimeData()
        pos = e.position()
        own = self._is_own(e)
        if not own and not self._wants(md):
            e.ignore()
            return
        target = self._drop_target(pos, self._drag_ids if own else ()) if md.hasUrls() or own else None
        hot = target.id if target is not None else None
        ghost = []
        if own and target is None:
            ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if not ctrl:
                ghost = sorted(self._moved_layout(pos, e.modifiers()).items())
        if hot != self._drop_hot or ghost != self._drop_ghost:
            self._drop_hot, self._drop_ghost = hot, ghost
            self.viewport().update()
        if own:
            only_special = all(i.startswith("::") for i in self._drag_ids)
            if target is not None and only_special:
                e.ignore()
                return
            e.setDropAction(Qt.DropAction.CopyAction if (e.modifiers() & Qt.KeyboardModifier.ControlModifier
                                                         and not only_special) else Qt.DropAction.MoveAction)
        else:
            e.setDropAction(self._ext_action(e))
        e.accept()

    def dragLeaveEvent(self, e):
        self._clear_drop_marks()

    def dropEvent(self, e):
        md = e.mimeData()
        pos = e.position()
        mods = e.modifiers()
        own = self._is_own(e)
        target = self._drop_target(pos, self._drag_ids if own else ())
        self._clear_drop_marks()
        gx, gy = self.grid_pos(pos)
        spot = (math.floor(gx), math.floor(gy)) if self.cfg.get("align_to_grid", True) else (gx - 0.5, gy - 0.5)
        if own:
            ids = list(self._drag_ids)
            paths = [self.items[i].entry.path for i in ids if i in self.items and not i.startswith("::")]
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            if self._drag_right and paths and (target is None or target.id == "::home" or target.entry.is_dir):
                tid, delta = (target.id if target is not None else None), pos - self._drag_from
                QTimer.singleShot(0, lambda: self.right_drop_menu(pos, tid, ids, paths, spot, delta))
            elif target is not None:
                if paths:
                    QTimer.singleShot(0, lambda: self.drop_into(target.id, paths, mods))
            elif ctrl and paths:
                self.lay.hint_next(spot[0], spot[1], count=len(paths))
                QTimer.singleShot(0, lambda: self.host.run_job("copy", paths, self.desk_dir()))
            else:
                if self.cfg.get("auto_arrange"):
                    self._undo_arrange = None          # moved by hand: nothing to undo any more
                    self.lay.reinsert(ids, self.lay.index_at(gx - 0.5, gy - 0.5))
                else:
                    d = pos - self._drag_from
                    self._undo_arrange = None          # moved by hand: nothing to undo any more
                    self.lay.move(ids, d.x() / self.m_cw, d.y() / self.m_ch,
                                  bool(self.cfg.get("align_to_grid", True)))
                self._save_timer.start()
                self.viewport().update()
                self.statusChanged.emit()
            e.setDropAction(Qt.DropAction.MoveAction)
            e.accept()
            return
        if not self._wants(md):
            e.ignore()
            return
        action = self._ext_action(e)
        urls = md.urls()
        local = [u.toLocalFile() for u in urls if u.isLocalFile()]
        local = [p for p in local if p]
        remote = [u for u in urls if not u.isLocalFile() and u.scheme() in ("http", "https", "ftp")]
        if local:
            if target is not None:
                QTimer.singleShot(0, lambda: self.drop_into(target.id, local, mods))
            else:
                QTimer.singleShot(0, lambda: self.drop_files_here(local, spot, mods))
        elif remote:
            title = self._moz_title(md)
            data = bytes(md.data("application/octet-stream")) if md.hasFormat("application/octet-stream") else b""
            QTimer.singleShot(0, lambda: self.drop_links(remote, title, spot, data))
            action = Qt.DropAction.CopyAction
        elif md.hasText() and self.cfg.get("drop_text", True) and md.text().strip():
            text = md.text()
            QTimer.singleShot(0, lambda: self.drop_text(text, spot))
            action = Qt.DropAction.CopyAction
        else:
            e.ignore()
            return
        e.setDropAction(action)
        e.accept()

    def right_drop_menu(self, pos, target, ids, paths, spot, delta):
        """Dragged with the right button: ask what to do at the drop."""
        host = self.host
        it = self.items.get(target) if target else None
        dest = core.HOME if target == "::home" else (it.entry.path if it is not None else self.desk_dir())
        here = it is None

        def copy():
            if here:
                self.lay.hint_next(spot[0], spot[1], count=len(paths), seconds=600)
            host.run_job("copy", paths, dest)

        def move():
            if not here:
                host.drop_files(paths, dest, Qt.KeyboardModifier.ShiftModifier)
            elif self.cfg.get("auto_arrange"):
                self._undo_arrange = None          # moved by hand: nothing to undo any more
                self.lay.reinsert(ids, self.lay.index_at(spot[0], spot[1]))
            else:
                self._undo_arrange = None          # moved by hand: nothing to undo any more
                self.lay.move(ids, delta.x() / self.m_cw, delta.y() / self.m_ch,
                              bool(self.cfg.get("align_to_grid", True)))
            self._save_timer.start()
            self.viewport().update()

        def shortcuts():
            made = []
            for p in paths:
                try:
                    link = core.unique_path(dest, os.path.basename(p.rstrip("/")) + " - Shortcut")
                    os.symlink(p, link)
                    made.append(link)
                except OSError as ex:
                    host.message("Desktop", "Could not create the shortcut.\n\n%s" % (ex.strerror or ex), "error")
                    break
            if made and here:
                for link in made:
                    self.lay.hint(os.path.basename(link), spot[0], spot[1])
                host.record("create", made)
                host.reload(select=made)
        m = host.menu()
        host.act(m, "Copy here", copy)
        a = host.act(m, "Move here", move)
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        host.act(m, "Create shortcuts here", shortcuts)
        m.addSeparator()
        host.act(m, "Cancel")
        m.exec(self.viewport().mapToGlobal(pos.toPoint()))

    @staticmethod
    def _moz_title(md):
        """The page title a browser sends along with a dragged link."""
        try:
            if md.hasFormat("text/x-moz-url"):
                raw = bytes(md.data("text/x-moz-url"))
                text = raw.decode("utf-16-le", "replace") if b"\x00" in raw[:4] else raw.decode("utf-8", "replace")
                parts = text.replace("\x00", "").lstrip("\ufeff").split("\n")
                if len(parts) > 1 and parts[1].strip():
                    return parts[1].strip()
            if md.hasFormat("_NETSCAPE_URL"):
                parts = bytes(md.data("_NETSCAPE_URL")).decode("utf-8", "replace").split("\n")
                if len(parts) > 1 and parts[1].strip():
                    return parts[1].strip()
        except Exception:
            pass
        return ""

    def drop_into(self, ident, paths, mods):
        """Files dropped on an icon: into the folder / Recycle Bin / home, or opened with the app."""
        it = self.items.get(ident)
        if it is None:
            return
        if ident == "::trash":
            self.host.drop_files(paths, "::trash")
        elif ident == "::home":
            self.host.drop_files(paths, core.HOME, mods)
        elif it.entry.is_dir:
            self.host.drop_files(paths, it.entry.path, mods)
        elif it.launcher is not None:
            if not self.host.allow_desktop_launch(it.entry.path):
                return
            if not core._spawn(["gio", "launch", it.entry.path] + list(paths)):
                argv = launchers.exec_argv(it.launcher, paths)
                if argv:
                    core._spawn(argv, cwd=core.HOME)

    def drop_files_here(self, paths, spot, mods):
        """Files dropped on the empty desktop: they land where they were dropped."""
        desk = os.path.realpath(self.desk_dir())
        inside, outside = [], []
        for p in paths:
            (inside if os.path.realpath(os.path.dirname(p.rstrip("/"))) == desk else outside).append(p)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if inside and not ctrl:                 # already here (dragged from an Explorer window): move the icon
            ids = [os.path.basename(p.rstrip("/")) for p in inside]
            for n, ident in enumerate(i for i in ids if i in self.items):
                if self.cfg.get("auto_arrange"):
                    self._undo_arrange = None          # moved by hand: nothing to undo any more
                    self.lay.reinsert([ident], self.lay.index_at(spot[0], spot[1]) + n)
                else:
                    self._undo_arrange = None          # moved by hand: nothing to undo any more
                    self.lay.place(ident, spot[0], spot[1], bool(self.cfg.get("align_to_grid", True)))
            self._save_timer.start()
            self.viewport().update()
        todo = outside + (inside if ctrl else [])
        if todo:
            for p in todo:
                self.lay.hint(os.path.basename(p.rstrip("/")), spot[0], spot[1], 600)
            self.lay.hint_next(spot[0], spot[1], count=len(todo), seconds=120)
            self.host.drop_files(todo, self.desk_dir(), mods)

    def drop_links(self, urls, title, spot, data=b""):
        """A link dragged from a browser becomes an internet shortcut; a dragged picture whose
        data the browser sends along is saved as a file."""
        made = []
        for n, u in enumerate(urls[:20]):
            url = u.toString()
            base = os.path.basename(u.path())
            ext = core.ext_of(base)
            try:
                if n == 0 and data and ext in core.IMAGE_EXT and len(data) > 64:
                    path = core.unique_path(self.desk_dir(), launchers.safe_file_name(base))
                    with open(path, "xb") as f:
                        f.write(data)
                else:
                    name = launchers.safe_file_name((title if n == 0 else "") or u.host() + u.path().rstrip("/"))
                    path = core.unique_path(self.desk_dir(), name + ".desktop")
                    launchers.write_link(path, name, url)
            except OSError as ex:
                self.host.message("Desktop", "Could not create the shortcut.\n\n%s" % (ex.strerror or ex), "error")
                break
            self.lay.hint(os.path.basename(path), spot[0], spot[1])
            made.append(path)
        if made:
            self.host.record("create", made)
            self.host.reload(select=made)

    def drop_text(self, text, spot):
        path = core.unique_path(self.desk_dir(), "Dropped Text.txt")
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(text)
        except OSError as ex:
            self.host.message("Desktop", "Could not create the file.\n\n%s" % (ex.strerror or ex), "error")
            return
        self.lay.hint(os.path.basename(path), spot[0], spot[1])
        self.host.record("create", [path])
        self.host.reload(select=[path])

    # ======================================================================== status
    def status(self):
        dpr = self.devicePixelRatioF()
        origin = self.geometry().topLeft()
        sel = set(self.selected_ids())
        full = self.full_ids()
        items = []
        for ident in (self.lay.order() if self.lay is not None else []):
            it = self.items.get(ident)
            if it is None:
                continue
            c = self.icon_rect(ident).center()
            f = self.frame_rect(it, ident in full)
            items.append({"id": ident, "label": it.label,
                          "cell": [int(v) if float(v).is_integer() else v for v in self.lay.pos[ident]],
                          "x": int(round((c.x() + origin.x()) * dpr)), "y": int(round((c.y() + origin.y()) * dpr)),
                          "frame": [int(round(v * dpr)) for v in (f.x() + origin.x(), f.y() + origin.y(),
                                                                  f.width(), f.height())],
                          "label_y": int(round((f.bottom() - 6 + origin.y()) * dpr)),
                          "lines": self.lines_of(it, ident in full),
                          "selected": ident in sel, "dir": bool(it.entry.is_dir),
                          "launcher": it.launcher is not None, "icon": it.entry.icon})
        return {"items": items, "selected": sorted(sel), "current": self.current_id(),
                "icons_shown": self.shown(), "icon_size": self.m_icon,
                "grid": {"cols": self.lay.cols if self.lay else 0, "rows": self.lay.rows if self.lay else 0,
                         "cell": [self.m_cw, self.m_ch], "key": self.lay.key if self.lay else None,
                         "area": [self._area.x(), self._area.y(), self._area.width(), self._area.height()],
                         "taskbar": (self._bar or {}).get("edge") if TB else "no reader"},
                "scale": dpr, "editing": self.state() == QAbstractItemView.State.EditingState,
                "wallpaper": dict(self.cfg["wallpaper"], loaded=self._wall is not None,
                                  shown=self.wallpaper_image(), mode_in_force=SS.mode_of(self.cfg["wallpaper"]),
                                  slideshow_now=self.slides.status(),
                                  hue_shift=self.hue_shift.status()),
                "hue_shift": self.hue_shift.status(),
                "auto_arrange": bool(self.cfg.get("auto_arrange")), "align_to_grid": bool(self.cfg.get("align_to_grid")),
                "sort": list(self.cfg["sort"]), "twins": dict(self.twins), "active": self.isActiveWindow()}
