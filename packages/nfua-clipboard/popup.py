"""The Win+V flyout: a dark list of cards, painted by one widget (no child widgets, so it
shows in a few milliseconds).

Mouse: click a card = paste it, "..." (or right-click) = Delete / Pin / Clear all,
header "Clear all", wheel scrolls.  Keys: Up/Down/PgUp/PgDn/Home/End move, Enter pastes,
Delete deletes, Menu or Shift+F10 opens the card menu, Esc closes, typing filters,
Backspace edits the filter.
"""

import bargeo
import os

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon,
                         QPainter, QPainterPath, QPixmap, QTextLayout, QTextOption)
from PyQt6.QtCore import QMimeDatabase
from PyQt6.QtWidgets import QMenu, QWidget

HERE = os.path.dirname(os.path.abspath(__file__))

# colours: ONE table with a value per mode.  "dark" is the Explorer clone's dark theme exactly as
# before (no theme file = dark = today's look); "light" is the light flyout.  The
# names are prefixed so the table can sit next to nfua_common's roles (see `table`).
PALETTE = {
    "dark": dict(win="#202020", frame="#4a4a4a", card="#2d2d2d", card_hover="#393939", card_down="#454545",
                 btn_hover="#4f4f4f", btn_down="#5c5c5c", text="#ffffff", dim="#a6a6a6", focus="#ffffff",
                 scroll="#8a8a8a", sb_track="#2b2b2b", sb_hover="#a6a6a6", sb_drag="#d0d0d0",
                 disabled="#6d6d6d", thumb_bg="#3a3a3a",
                 menu_bg="#2b2b2b", menu_border="#a0a0a0", menu_sel="#414141", menu_sep="#808080"),
    "light": dict(win="#f0f0f0", frame="#adadad", card="#ffffff", card_hover="#e5f3ff", card_down="#cce8ff",
                  btn_hover="#e1e1e1", btn_down="#cdcdcd", text="#000000", dim="#575757", focus="#000000",
                  scroll="#9a9a9a", sb_track="#e6e6e6", sb_hover="#6e6e6e", sb_drag="#4d4d4d",
                  disabled="#6d6d6d", thumb_bg="#e1e1e1",
                  menu_bg="#f2f2f2", menu_border="#8c8c8c", menu_sel="#cce8ff", menu_sep="#d7d7d7"),
}

MENU_STYLE = ""            # the card menu and the tray menu; rebuilt by restyle()


def table(mode):
    """The library's roles plus this popup's own, per mode: what qmode.follow(colours=...) takes."""
    from nfua_common import theme
    return {**(theme.LIGHT if mode == "light" else theme.DARK),
            **{"clip_" + k: v for k, v in PALETTE["light" if mode == "light" else "dark"].items()}}


def ui_family():
    """The shell's UI font, by role (nfua_common.fonts: the user's choice, a free stand-in of it, or
    the free default); never a family named here. Quotes cannot reach the style sheet."""
    from nfua_common import fonts
    return (fonts.family("ui") or "sans-serif").replace("'", "").replace(";", "").replace("}", "")


def restyle(c, mode):
    """The ONE place that applies the colours (called by qmode.follow now and at every change)."""
    global MENU_STYLE, C_WIN, C_FRAME, C_CARD, C_CARD_HOVER, C_CARD_DOWN, C_BTN_HOVER, C_BTN_DOWN
    global C_TEXT, C_DIM, C_FOCUS, C_SCROLL, C_SB_TRACK, C_SB_HOVER, C_SB_DRAG, C_DISABLED, C_THUMB_BG
    q = {k[5:]: QColor(v) for k, v in c.items() if k.startswith("clip_")}
    C_WIN, C_FRAME, C_CARD, C_CARD_HOVER, C_CARD_DOWN = q["win"], q["frame"], q["card"], q["card_hover"], q["card_down"]
    C_BTN_HOVER, C_BTN_DOWN, C_TEXT, C_DIM, C_FOCUS = q["btn_hover"], q["btn_down"], q["text"], q["dim"], q["focus"]
    C_SCROLL, C_SB_TRACK, C_SB_HOVER, C_SB_DRAG = q["scroll"], q["sb_track"], q["sb_hover"], q["sb_drag"]
    C_DISABLED, C_THUMB_BG = q["disabled"], q["thumb_bg"]
    MENU_STYLE = f"""
QMenu {{ background:{c['clip_menu_bg']}; color:{c['clip_text']}; border:1px solid {c['clip_menu_border']}; padding:2px 0;
        font-family:'{ui_family()}'; font-size:9pt; }}
QMenu::item {{ padding:5px 34px 5px 14px; background:transparent; }}
QMenu::item:selected {{ background:{c['clip_menu_sel']}; }}
QMenu::separator {{ height:1px; background:{c['clip_menu_sep']}; margin:3px 0; }}
"""


restyle(table("dark"), "dark")

# old icon-font code points, drawn as the library's shared slots (draw_glyph)
G_MORE, G_PIN, G_SEARCH, G_FILE, G_FOLDER = 0xE712, 0xE718, 0xE721, 0xE8A5, 0xE8B7

# geometry, logical pixels (Qt doubles them on the 200 % screen)
WIDTH = 360
MAX_H = 520
PAD = 12               # window edge to cards
HEAD_H = 46
GAP = 6                # between cards
CP_X, CP_Y = 12, 11    # inside a card
MORE = 32              # "..." button square
TEXT_LINES = 3
THUMB_MAX_H = 120
FILE_ROWS = 3
ROW_H = 22
ICON = 16              # file icons: 16 logical = the 16x16@2 file 1:1 (20 was resized)
SCROLL_W = 4           # thin scrollbar
SB_WIDE = 8            # scrollbar while hovered / dragged (stays in the 12 px right margin)
SB_MARGIN = 2
BOTTOM_INSET = 6       # band above the bottom frame that cards never enter
SB_ZONE = 18           # right edge that grabs the scrollbar (wider than it looks)
DRAG_START = 6         # px a press must move before it scrolls the list instead of pasting


# ---------------------------------------------------------------------------- symbols
def draw_glyph(p, code, cx, cy, size, color):
    """The symbol that replaces icon-font glyph CODE (nfua_common 0.2.13: the user's System UI Line set
    as shared slots, a Fluent stand-in for a gap), SIZE logical px centred on (cx, cy), tinted COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


def _font(px, weight=None):
    f = QFont(ui_family())
    f.setPixelSize(px)
    if weight is not None:
        f.setWeight(weight)
    return f


def text_lines(text, font, width, max_lines):
    """The first `max_lines` wrapped lines of `text`; the last one elided when more follows."""
    fm = QFontMetrics(font)
    src = text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(4).strip()
    out = []
    paras = src.split("\n")
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    for pi, para in enumerate(paras):
        if len(out) >= max_lines:
            return out, True
        para = para[:2000]
        if not para:
            out.append("")
            continue
        lay = QTextLayout(para, font)
        lay.setTextOption(opt)
        lay.beginLayout()
        while True:
            line = lay.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            s, n = line.textStart(), line.textLength()
            if len(out) == max_lines - 1:
                rest = para[s:]
                later = pi < len(paras) - 1
                more = later or fm.horizontalAdvance(rest) > width
                cand = rest.rstrip() + " \u2026" if later else rest
                out.append(fm.elidedText(cand, Qt.TextElideMode.ElideRight, width))
                lay.endLayout()
                return out, more
            out.append(para[s:s + n].rstrip())
        lay.endLayout()
    return out, False


class Card:
    __slots__ = ("item", "y", "h", "lines", "more")

    def __init__(self, item):
        self.item = item
        self.y = self.h = 0
        self.lines = []
        self.more = False


class Popup(QWidget):
    pasteRequested = pyqtSignal(object)      # Item
    pastePlainRequested = pyqtSignal(object) # Item (Shift+Enter / Shift+Click: stripped plain text)
    deleteRequested = pyqtSignal(object)
    pinRequested = pyqtSignal(object, bool)
    copyPathRequested = pyqtSignal(str)
    clearRequested = pyqtSignal()
    restoreRequested = pyqtSignal()
    shown = pyqtSignal()                     # first paint after a show (for timing)

    def __init__(self, store):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowTitle("Clipboard")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.store = store
        self.f_title = _font(15)
        self.f_link = _font(13)
        self.f_text = _font(14)
        self.f_small = _font(12)
        self.fm_text = QFontMetrics(self.f_text)
        self.fm_small = QFontMetrics(self.f_small)
        self.filter = ""
        self.cards = []
        self.content_h = 0
        self.scroll = 0
        self.sel = 0
        self.kb_focus = True
        self.hover = None              # ("card", i) | ("more", i) | ("clear",) | None
        self.pressed = None
        self._layout_cache = {}        # (id, filter-independent) -> (lines, more, h)
        self._thumbs = {}
        self._icons = {}
        self._mimedb = QMimeDatabase()
        self._painted = True
        self._menu_open = False
        self._sb_hover = False
        self._sb_drag = None           # (press y, scroll at press, scroll px per px)
        self._press = None             # (press y, scroll at press) for drag-to-scroll
        self._content_drag = False
        self._wheel_acc = 0.0
        self._grab_tries = 0
        self._grab_timer = QTimer(self, interval=15, timeout=self._retry_grab)
        self.reload()

    # ------------------------------------------------------------------ model
    def reload(self):
        """Rebuild the card list from the store (and the current filter)."""
        import time as _t
        b = self.store.cleared_batches() if hasattr(self.store, "cleared_batches") else []
        self._restorable = bool(b) and b[0][2] > _t.time() - 3600
        items = self.store.items()
        known = {i.id for i in items}
        for cache in (self._layout_cache, self._thumbs):
            for k in [k for k in cache if k not in known]:
                del cache[k]
        q = self.filter.casefold()
        if q:
            items = [i for i in items if q in i.preview.casefold()]
        self.cards = [Card(i) for i in items]
        y = HEAD_H
        cw = WIDTH - 2 * PAD
        for c in self.cards:
            c.lines, c.more, c.h = self._measure(c.item, cw)
            c.y = y
            y += c.h + GAP
        self.content_h = (y - GAP + PAD) if self.cards else HEAD_H + 110
        self.sel = min(self.sel, max(len(self.cards) - 1, 0))
        self._fit_height()
        self.update()

    def _measure(self, item, cw):
        hit = self._layout_cache.get(item.id)
        if hit and hit[3] == (item.preview[:64], item.pinned, item.thumb):
            return hit[:3]
        tw = cw - CP_X - MORE - 4
        lines, more = [], False
        if item.kind == "text":
            lines, more = text_lines(item.preview, self.f_text, tw, TEXT_LINES)
            h = CP_Y * 2 + max(len(lines), 1) * self.fm_text.lineSpacing()
            h = max(h, MORE + 8)
        elif item.kind == "image":
            th = self._thumb_size(item, tw)
            h = CP_Y * 2 + th.height()
        else:
            rows = min(len(item.files), FILE_ROWS)
            h = CP_Y * 2 + rows * ROW_H
            if len(item.files) > FILE_ROWS or item.cut:
                h += self.fm_small.lineSpacing() + 2
            h = max(h, MORE + 8)
        self._layout_cache[item.id] = (lines, more, h, (item.preview[:64], item.pinned, item.thumb))
        return lines, more, h

    def _thumb_size(self, item, maxw):
        w, h = max(item.w, 1), max(item.h, 1)
        # never larger than the picture's own pixels (1 px = 1 device pixel)
        k = min(maxw / w, THUMB_MAX_H / h, 1.0 / max(self.devicePixelRatioF(), 1.0))
        return QSize(max(int(w * k), 8), max(int(h * k), 8))

    def _thumb(self, item):
        pm = self._thumbs.get(item.id)
        if pm is None:
            pm = QPixmap(self.store.thumb_path(item)) if item.thumb else QPixmap()
            self._thumbs[item.id] = pm
        return pm

    def _file_icon(self, path):
        is_dir = path.endswith("/")
        name = "folder" if is_dir else self._mimedb.mimeTypeForFile(
            path, QMimeDatabase.MatchMode.MatchExtension).iconName()
        pm = self._icons.get(name)
        if pm is None:
            ic = QIcon.fromTheme(name)
            if ic.isNull() and not is_dir:
                mt = self._mimedb.mimeTypeForFile(path, QMimeDatabase.MatchMode.MatchExtension)
                ic = QIcon.fromTheme(mt.genericIconName())
            if ic.isNull():
                ic = QIcon.fromTheme("folder" if is_dir else "text-x-generic")
            pm = ic.pixmap(QSize(ICON, ICON), self.devicePixelRatioF()) if not ic.isNull() else QPixmap()
            self._icons[name] = pm
        return pm

    # ------------------------------------------------------------------ showing
    def _fit_height(self):
        scr = self._area(self.screen())
        h = min(self.content_h, MAX_H, scr.height() - 16)
        if self.height() != h or self.width() != WIDTH:
            self.resize(WIDTH, h)
        self.scroll = max(0, min(self.scroll, self._max_scroll()))

    def _area(self, scr):
        """Free part of `scr` (logical): Qt's, cut by the taskbar's work area on the bar's monitor."""
        if scr is None:
            return QRect(0, 0, 1920, 1080)
        return bargeo.work_area(bargeo.geometry(), scr.geometry(), scr.availableGeometry())

    def _max_scroll(self):
        return max(0, self.content_h - self.height())     # content_h ends with PAD > BOTTOM_INSET

    def open_at(self, pos=None, center=None, tray=None):
        """Show the flyout centred on `center` (global, logical: the active window), or with
        its corner at `pos` / the mouse pointer.  Always kept inside the screen."""
        self.filter = ""
        self.sel, self.scroll, self.kb_focus = 0, 0, True
        self.hover = self.pressed = None
        self._sb_hover, self._sb_drag, self._press, self._content_drag = False, None, None, False
        self._wheel_acc = 0.0
        ref = center or tray or pos or QCursor.pos()
        scr = QGuiApplication.screenAt(ref) or QGuiApplication.primaryScreen()
        if scr is not None and self.screen() is not scr:
            self.setScreen(scr)
        self.reload()
        area = self._area(scr)
        g = bargeo.geometry()
        if tray is not None:
            # above (or below, for a top panel) the tray icon, like a shell flyout
            # flush against the panel, like a shell flyout on the taskbar
            pt = bargeo.flyout_pos(g, area, self.width(), self.height(), tray)
            x, y = pt.x(), pt.y()
        elif center is not None:
            x = center.x() - self.width() // 2
            y = center.y() - self.height() // 2
        else:
            x = ref.x()
            y = ref.y() + 8
            if y + self.height() > area.bottom() - 8:      # no room below: above the point
                y = ref.y() - self.height() - 8
        m = 0 if tray is not None else 8      # tray flyout may touch the screen edge
        x = min(max(x, area.left() + m), area.right() + 1 - self.width() - m)
        y = min(max(y, area.top() + m), area.bottom() + 1 - self.height() - m)
        self.move(x, y)
        self._painted = False
        self.show()
        self.raise_()
        self._grab_tries = 0
        self._retry_grab()

    def _retry_grab(self):
        """While the shortcut key is still held, the global-shortcut daemon keeps the
        keyboard grabbed; ours succeeds once it lets go, so keep trying for a while."""
        wh = self.windowHandle()
        if not self.isVisible() or wh is None:
            self._grab_timer.stop()
            return
        ok = wh.setKeyboardGrabEnabled(True)
        if ok:
            self._grab_timer.stop()
        else:
            self._grab_tries += 1
            if self._grab_tries > 130:            # ~2 s
                self._grab_timer.stop()
            elif not self._grab_timer.isActive():
                self._grab_timer.start()

    def keyboard_grabbed(self):
        return not self._grab_timer.isActive()

    def hideEvent(self, e):
        self._grab_timer.stop()
        super().hideEvent(e)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, C_WIN)
        clip = e.rect()
        self._paint_header(p)
        p.save()
        view = self._viewport()
        p.setClipRect(view)
        if not self.cards:
            p.setPen(C_TEXT)
            p.setFont(self.f_title)
            msg = "No matches" if self.filter else "Nothing here yet"
            p.drawText(QRect(PAD, HEAD_H + 22, r.width() - 2 * PAD, 26), Qt.AlignmentFlag.AlignHCenter, msg)
            if not self.filter:
                p.setPen(C_DIM)
                p.setFont(self.f_small)
                p.drawText(QRect(PAD, HEAD_H + 54, r.width() - 2 * PAD, 40),
                           Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap,
                           "Copy text, pictures or files and they show up here.")
        vis_map = {idx: slot + 1 for slot, idx in enumerate(self._visible_indices()[:9])}
        for i, c in enumerate(self.cards):
            top = c.y - self.scroll
            if top > r.height() or top + c.h < HEAD_H:
                continue
            rc = QRect(PAD, top, r.width() - 2 * PAD, c.h)
            if not rc.intersects(clip):
                continue
            self._paint_card(p, i, c, rc, num_hint=vis_map.get(i))
        p.restore()
        self._paint_scrollbar(p)
        p.setPen(C_FRAME)
        p.drawRect(r.adjusted(0, 0, -1, -1))
        p.end()
        if not self._painted:
            self._painted = True
            self.shown.emit()

    def _viewport(self):
        """Where cards are drawn: inside the 1 px frame, below the header, above a small
        bottom band, so nothing ever runs into the window border."""
        return QRect(1, HEAD_H, self.width() - 2, self.height() - HEAD_H - 1 - BOTTOM_INSET)

    def _header_link(self):
        """("Clear all", enabled) normally; ("Restore", True) right after a Clear all left
        nothing unpinned, for an hour."""
        if any(not i.pinned for i in self.store.items()):
            return "Clear all", True
        if self._restorable:
            return "Restore", True
        return "Clear all", False

    def _clear_rect(self):
        fm = QFontMetrics(self.f_link)
        w = fm.horizontalAdvance(self._header_link()[0]) + 20
        return QRect(self.width() - PAD - w + 6, 9, w, HEAD_H - 18)

    def _paint_header(self, p):
        w = self.width()
        if self.filter:
            draw_glyph(p, G_SEARCH, PAD + 8, HEAD_H / 2, 13, C_DIM)
            p.setFont(self.f_title)
            p.setPen(C_TEXT)
            fm = QFontMetrics(self.f_title)
            cr = self._clear_rect()
            txt = fm.elidedText(self.filter, Qt.TextElideMode.ElideLeft, cr.left() - PAD - 34)
            tr = QRect(PAD + 22, 0, cr.left() - PAD - 26, HEAD_H)
            p.drawText(tr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
            cx = tr.left() + fm.horizontalAdvance(txt) + 2
            p.fillRect(QRect(cx, HEAD_H // 2 - 9, 1, 18), C_TEXT)       # caret
        else:
            p.setFont(self.f_title)
            p.setPen(C_TEXT)
            p.drawText(QRect(PAD + 2, 0, w // 2, HEAD_H), Qt.AlignmentFlag.AlignVCenter, "Clipboard")
        cr = self._clear_rect()
        label, enabled = self._header_link()
        if self.hover == ("clear",) and enabled:
            p.fillRect(cr, C_BTN_DOWN if self.pressed == ("clear",) else C_CARD_HOVER)
        p.setFont(self.f_link)
        p.setPen(C_TEXT if enabled else C_DISABLED)
        p.drawText(cr, Qt.AlignmentFlag.AlignCenter, label)

    def _more_rect(self, rc):
        return QRect(rc.right() - MORE - 3, rc.top() + 4, MORE, MORE)

    def _visible_indices(self):
        """Card indices currently visible inside the viewport (top to bottom)."""
        vp = self._viewport()
        return [i for i, c in enumerate(self.cards)
                if c.y - self.scroll + c.h > vp.top() + 4 and c.y - self.scroll < vp.bottom() - 4]

    def _paint_card(self, p, i, c, rc, num_hint=None):
        hov = self.hover in (("card", i), ("more", i))
        down = self.pressed == ("card", i) and self.hover == ("card", i)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rc), 4, 4)
        p.fillPath(path, C_CARD_DOWN if down else C_CARD_HOVER if hov else C_CARD)
        if i == self.sel and self.kb_focus:
            fp = QPainterPath()
            fp.addRoundedRect(QRectF(rc).adjusted(1, 1, -1, -1), 3.5, 3.5)
            pen = p.pen()
            pen.setColor(C_FOCUS)
            pen.setWidthF(2.0)
            p.strokePath(fp, pen)
        p.restore()
        it = c.item
        mr = self._more_rect(rc)
        x0, y0 = rc.left() + CP_X, rc.top() + CP_Y
        tw = rc.width() - CP_X - MORE - 4
        if it.kind == "text":
            p.setFont(self.f_text)
            p.setPen(C_TEXT)
            ls = self.fm_text.lineSpacing()
            asc = self.fm_text.ascent()
            for n, line in enumerate(c.lines):
                p.drawText(x0, y0 + n * ls + asc, line)
        elif it.kind == "image":
            pm = self._thumb(it)
            sz = self._thumb_size(it, tw)
            if not pm.isNull():
                p.save()
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                p.drawPixmap(QRect(x0, y0, sz.width(), sz.height()), pm)
                p.restore()
            else:
                p.fillRect(QRect(x0, y0, sz.width(), sz.height()), C_THUMB_BG)
        else:
            p.setFont(self.f_text)
            for n, path in enumerate(it.files[:FILE_ROWS]):
                ry = y0 + n * ROW_H
                pm = self._file_icon(path)
                if not pm.isNull():
                    p.drawPixmap(QRect(x0, ry + (ROW_H - ICON) // 2, ICON, ICON), pm)
                else:
                    draw_glyph(p, G_FOLDER if path.endswith("/") else G_FILE,
                               x0 + ICON / 2, ry + ROW_H / 2, 16, C_DIM)
                name = path.rstrip("/").rsplit("/", 1)[-1] or path
                p.setPen(C_TEXT)
                p.drawText(QRect(x0 + ICON + 8, ry, tw - ICON - 8, ROW_H),
                           Qt.AlignmentFlag.AlignVCenter,
                           self.fm_text.elidedText(name, Qt.TextElideMode.ElideMiddle, tw - ICON - 8))
            extra = len(it.files) - FILE_ROWS
            notes = []
            if extra > 0:
                notes.append(f"+ {extra} more")
            if it.cut:
                notes.append("cut")
            if notes:
                p.setFont(self.f_small)
                p.setPen(C_DIM)
                p.drawText(x0 + ICON + 8, y0 + min(len(it.files), FILE_ROWS) * ROW_H + 2 +
                           self.fm_small.ascent(), "  ·  ".join(notes))
        # "..." button (and the pin mark of pinned items)
        if self.hover == ("more", i):
            p.fillRect(mr, C_BTN_DOWN if self.pressed == ("more", i) else C_BTN_HOVER)
        draw_glyph(p, G_MORE, mr.center().x() + 0.5, mr.center().y() + 0.5, 14, C_TEXT)
        if it.pinned:
            draw_glyph(p, G_PIN, mr.center().x() + 0.5, mr.bottom() + 14, 13, C_DIM)
        if num_hint is not None:
            p.setFont(self.f_small)
            dim = QColor(C_DIM)
            dim.setAlpha(170)
            p.setPen(dim)
            nx = (mr.left() - 12) if (it.pinned and rc.height() < 64) else (rc.right() - 14)
            p.drawText(QRect(nx, rc.bottom() - 18, 12, 16), Qt.AlignmentFlag.AlignCenter, str(num_hint))

    def _sb_rects(self):
        """(track, thumb) of the scrollbar, or None when everything fits.  Thin while the
        mouse is elsewhere, wide (with a visible track) on hover and while dragging."""
        ms = self._max_scroll()
        if ms <= 0:
            return None
        w = SB_WIDE if (self._sb_hover or self._sb_drag) else SCROLL_W
        view = self._viewport()
        track = QRect(self.width() - 1 - SB_MARGIN - w, view.top() + 2, w, view.height() - 4)
        view = self.height() - HEAD_H
        total = self.content_h - HEAD_H
        th = max(int(track.height() * view / total), 32)
        ty = track.top() + round((track.height() - th) * self.scroll / ms)
        return track, QRect(track.left(), ty, w, th)

    def _paint_scrollbar(self, p):
        r = self._sb_rects()
        if r is None:
            return
        track, thumb = r
        if self._sb_hover or self._sb_drag:
            p.fillRect(track, C_SB_TRACK)
            p.fillRect(thumb, C_SB_DRAG if self._sb_drag else C_SB_HOVER)
        else:
            p.fillRect(thumb, C_SCROLL)

    # ------------------------------------------------------------------ hit testing
    def _hit(self, pos):
        if pos.y() < HEAD_H:
            return ("clear",) if self._clear_rect().contains(pos) else None
        if self._max_scroll() > 0 and pos.x() >= self.width() - SB_ZONE:
            return ("sb",)
        if not self._viewport().contains(pos):        # a card's cut-off part isn't clickable
            return None
        for i, c in enumerate(self.cards):
            rc = QRect(PAD, c.y - self.scroll, self.width() - 2 * PAD, c.h)
            if rc.contains(pos):
                return ("more", i) if self._more_rect(rc).contains(pos) else ("card", i)
        return None

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        left_down = bool(e.buttons() & (Qt.MouseButton.LeftButton | Qt.MouseButton.MiddleButton)) \
            if hasattr(e, "buttons") else False
        if self._sb_drag is not None and left_down:          # dragging the scrollbar thumb
            y0, s0, k = self._sb_drag
            self._scroll_to(round(s0 + (pos.y() - y0) * k))
            return
        if self._press is not None and left_down:            # dragging the list itself
            y0, s0 = self._press
            if self._content_drag or abs(pos.y() - y0) > DRAG_START:
                if not self._content_drag:
                    self._content_drag = True
                    self.pressed = None                      # no paste on release
                self._scroll_to(s0 - (pos.y() - y0))
                return
        h = self._hit(pos)
        sbh = h == ("sb",)
        if h != self.hover or sbh != self._sb_hover:
            self.hover = h
            self._sb_hover = sbh
            if h and h[0] in ("card", "more"):
                self.sel = h[1]
                self.kb_focus = False
            self.update()

    def leaveEvent(self, e):
        if self.hover is not None or self._sb_hover:
            self.hover = None
            self._sb_hover = False
            self.update()

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if not self.rect().contains(pos):
            self.close()                      # click outside: Qt.Popup closes
            return
        h = self._hit(pos)
        self.hover = h
        if e.button() == Qt.MouseButton.RightButton and h and h[0] in ("card", "more"):
            self.sel = h[1]
            self._menu(h[1], e.globalPosition().toPoint())
            return
        if e.button() == Qt.MouseButton.MiddleButton:
            self._press = (pos.y(), self.scroll)          # middle drag = scroll anywhere
            self._content_drag = True
            return
        if e.button() == Qt.MouseButton.LeftButton:
            if h == ("sb",):
                track, thumb = self._sb_rects()
                if not thumb.contains(pos):               # click on the track: jump there
                    frac = (pos.y() - track.top() - thumb.height() / 2) / max(track.height() - thumb.height(), 1)
                    self._scroll_to(round(frac * self._max_scroll()))
                    track, thumb = self._sb_rects()
                k = self._max_scroll() / max(track.height() - thumb.height(), 1)
                self._sb_drag = (pos.y(), self.scroll, k)
                self._sb_hover = True
                self.update()
                return
            self.pressed = h
            self._press = (pos.y(), self.scroll)
            self._content_drag = False
            if h and h[0] == "more":
                self.sel = h[1]
                self.update()
                rc = QRect(PAD, self.cards[h[1]].y - self.scroll, self.width() - 2 * PAD, self.cards[h[1]].h)
                self._menu(h[1], self.mapToGlobal(self._more_rect(rc).bottomLeft()))
                self.pressed = None
                self._press = None
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            self._press = None
            self._content_drag = False
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        was_drag = self._content_drag or self._sb_drag is not None
        self._press = None
        self._content_drag = False
        if self._sb_drag is not None:
            self._sb_drag = None
            self._sb_hover = self._hit(e.position().toPoint()) == ("sb",)
            self.update()
            return
        h = self._hit(e.position().toPoint())
        pressed, self.pressed = self.pressed, None
        if not was_drag and h is not None and h == pressed:
            if h[0] == "card":
                self._activate(h[1], plain=bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return
            if h[0] == "clear":
                label, enabled = self._header_link()
                if enabled:
                    (self.restoreRequested if label == "Restore" else self.clearRequested).emit()
        self.update()

    def wheelEvent(self, e):
        px = e.pixelDelta().y()
        if px:                                    # touchpad: exact pixels
            self._scroll_to(self.scroll - px)
        else:                                     # wheel: one notch = 72 px (about a card)
            self._wheel_acc += e.angleDelta().y()
            steps = int(self._wheel_acc / 120 * 72)
            if steps:
                self._wheel_acc -= steps * 120 / 72
                self._scroll_to(self.scroll - steps)
        self.mouseMoveEvent(e)

    def _scroll_to(self, v):
        v = max(0, min(v, self._max_scroll()))
        if v != self.scroll:
            self.scroll = v
            self.update()

    def _ensure_visible(self, i):
        if not self.cards:
            return
        c = self.cards[i]
        top, bottom = c.y - GAP, c.y + c.h + PAD
        if top - self.scroll < HEAD_H:
            self._scroll_to(top - HEAD_H)
        elif bottom - self.scroll > self.height():
            self._scroll_to(bottom - self.height())

    # ------------------------------------------------------------------ keys
    def keyPressEvent(self, e):
        k = e.key()
        mods = e.modifiers()
        n = len(self.cards)
        K = Qt.Key
        if k == K.Key_Escape:
            self.close()
            return
        if k in (K.Key_Return, K.Key_Enter, K.Key_Space) and not (k == K.Key_Space and self.filter):
            if n:
                self._activate(self.sel, plain=bool(mods & Qt.KeyboardModifier.ShiftModifier))
            return
        if K.Key_1 <= k <= K.Key_9 and n:
            if (not self.filter and not (mods & (Qt.KeyboardModifier.ControlModifier |
                                                Qt.KeyboardModifier.AltModifier |
                                                Qt.KeyboardModifier.MetaModifier))) or \
               (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
                vis = self._visible_indices()
                slot = k - K.Key_1
                if slot < len(vis):
                    self._activate(vis[slot], plain=bool(mods & Qt.KeyboardModifier.ShiftModifier))
                return
        moves = {K.Key_Up: -1, K.Key_Down: 1}
        if k in moves and n:
            self.sel = max(0, min(n - 1, self.sel + moves[k]))
        elif k in (K.Key_PageUp, K.Key_PageDown) and n:
            # a screenful at a time, like a list box
            page = self.height() - HEAD_H - PAD
            cur = self.cards[self.sel]
            target = cur.y + (page if k == K.Key_PageDown else -page)
            best = min(range(n), key=lambda i: abs(self.cards[i].y - target))
            if best == self.sel:
                best = max(0, min(n - 1, self.sel + (1 if k == K.Key_PageDown else -1)))
            self.sel = best
        elif k == K.Key_Home and n:
            self.sel = 0
        elif k == K.Key_End and n:
            self.sel = n - 1
        elif k == K.Key_Delete and n:
            self.deleteRequested.emit(self.cards[self.sel].item)
            return
        elif (k == K.Key_Menu or (k == K.Key_F10 and mods & Qt.KeyboardModifier.ShiftModifier)) and n:
            self._ensure_visible(self.sel)
            c = self.cards[self.sel]
            rc = QRect(PAD, c.y - self.scroll, self.width() - 2 * PAD, c.h)
            self._menu(self.sel, self.mapToGlobal(self._more_rect(rc).bottomLeft()))
            return
        elif k == K.Key_Backspace:
            if self.filter:
                self.filter = self.filter[:-1]
                self.sel = 0
                self._refilter()
            return
        else:
            t = e.text()
            if t and t.isprintable() and not (mods & (Qt.KeyboardModifier.ControlModifier |
                                                      Qt.KeyboardModifier.AltModifier |
                                                      Qt.KeyboardModifier.MetaModifier)):
                self.filter += t
                self.sel = 0
                self._refilter()
            return
        self.kb_focus = True
        self._ensure_visible(self.sel)
        self.update()

    def _refilter(self):
        self.kb_focus = True
        old_top = self.geometry().top()
        self.reload()
        self.move(self.x(), old_top)
        self.scroll = 0
        self.update()

    def _activate(self, i, plain=False):
        if 0 <= i < len(self.cards):
            (self.pastePlainRequested if plain else self.pasteRequested).emit(self.cards[i].item)

    def _menu(self, i, gpos):
        it = self.cards[i].item
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        a_del = m.addAction("Delete")
        a_pin = m.addAction("Unpin" if it.pinned else "Pin")
        a_pin.setEnabled(it.pinned or self.store.can_pin())
        a_path = None
        if it.kind == "image":
            import shotfile
            path = shotfile.find(self.store, it)
            a_path = m.addAction("Copy file location")
            a_path.setEnabled(bool(path))
            if not path:
                a_path.setText("Copy file location (not in Screenshots)")
        a_clear = m.addAction("Clear all")
        a_clear.setEnabled(any(not x.pinned for x in self.store.items()))
        a_plain = m.addAction("Paste as plain text") if it.kind in ("text", "files") else None
        self._menu_open = True
        try:
            act = m.exec(gpos)
        finally:
            self._menu_open = False
            m.deleteLater()                    # one menu per click: don't keep them
        self.hover = self._hit(self.mapFromGlobal(QCursor.pos()))
        if a_plain is not None and act is a_plain:
            self.pastePlainRequested.emit(it)
        elif act is a_del:
            self.deleteRequested.emit(it)
        elif act is a_pin:
            self.pinRequested.emit(it, not it.pinned)
        elif act is a_clear:
            self.clearRequested.emit()
        elif a_path is not None and act is a_path and it.file:
            self.copyPathRequested.emit(it.file)
        self.update()
