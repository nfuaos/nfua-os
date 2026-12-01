"""The emoji and symbol picker (Super+. / Super+;): a small panel in the flyout's look with
three tabs (Emoji, Kaomoji, Symbols), a search line, a category strip and a grid, painted by
one widget like the clipboard flyout.  It only chooses: `insertRequested(text)` goes to the
daemon, which types the text into the window that had focus and puts the clipboard back.

Mouse: click a cell = insert, tabs / category strip / tone button switch, wheel scrolls.
Keys: arrows move, Enter inserts, Tab / Shift+Tab switch tab, Ctrl+T next skin tone,
typing searches (all emoji at once), Backspace edits, Esc closes.
Recent items and the skin tone live in `emoji.json` next to the clipboard history.
"""

import json
import os

from PyQt6.QtCore import QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPainter
from PyQt6.QtWidgets import QWidget

import emojidata
import popup as P
import symbolsdata

W = 368
PAD = 8
TAB_H = 40
SEARCH_H = 40
CAT_H = 36
CELL = 42
COLS = 8
ROWS = 6
VIEW_H = CELL * ROWS
NAME_H = 24                    # the chosen item's name under the grid
H = TAB_H + SEARCH_H + CAT_H + VIEW_H + NAME_H
KAO_H = 36                    # one kaomoji row
RECENT_MAX = 32
ACCENT = QColor("#0078d7")
TONE_SWATCH = ("#f7d26a", "#f3d2b3", "#e0b48b", "#c08a5c", "#8d5a3a", "#4f3322")   # none + 5 tones

TABS = ("Emoji", "Kaomoji", "Symbols")

EMOJI_CATS = [("Recent", "🕘"), ("Smileys", "😀"), ("People", "👋"), ("Animals & nature", "🐶"),
              ("Food & drink", "🍔"), ("Travel & places", "🚗"), ("Activities", "⚽"),
              ("Objects", "💡"), ("Symbols", "🔣"), ("Flags", "🏳")]
SYMBOL_CATS = [("Recent", "⏲"), ("Punctuation", "¶"), ("Currency", "€"), ("Math", "∑"), ("Arrows", "→"),
               ("Shapes & misc", "★"), ("Latin", "Ä"), ("Greek", "Ω"), ("Cyrillic", "Я")]

_emoji_family = None


def emoji_family():
    """A colour emoji font among the installed families (by its own name, never a fixed one)."""
    global _emoji_family
    if _emoji_family is None:
        fams = [f for f in QFontDatabase.families() if "emoji" in f.casefold()]
        fams.sort(key=lambda f: "color" not in f.casefold() and "colour" not in f.casefold())
        _emoji_family = fams[0] if fams else ""
    return _emoji_family


def with_tone(text, tone):
    """Base emoji + skin tone modifier (1..5); the text-style selector is dropped first."""
    if not tone:
        return text
    return text.replace("️", "") + chr(0x1F3FB + tone - 1)


class EmojiPicker(QWidget):
    insertRequested = pyqtSignal(str)
    shown = pyqtSignal()

    def __init__(self, data_dir):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowTitle("Emoji and symbols")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize(W, H)
        self._file = os.path.join(data_dir, "emoji.json")
        self.recent = []
        self.tone = 0
        self._load()
        self.tab = 0
        self.cat = [1, 1, 1]               # per tab (emoji / symbols; kaomoji has none): first real category
        self.filter = ""
        self.sel = 0
        self.scroll = 0
        self.hover = None                  # ("cell", i) | ("tab", i) | ("cat", i) | ("tone",)
        self.items = []                    # [(text, name, tone_ok)]
        self._painted = True
        self._grab_tries = 0
        self._grab_timer = QTimer(self, interval=15, timeout=self._retry_grab)
        self.f_ui = P._font(14)
        self.f_small = P._font(12)
        self.f_sym = P._font(22)
        self.f_emoji = QFont(emoji_family() or self.f_ui.family())
        self.f_emoji.setPixelSize(24)
        self.f_cat = QFont(emoji_family() or self.f_ui.family())
        self.f_cat.setPixelSize(18)
        self._names = {}
        for lst in emojidata.CATEGORIES.values():
            for text, name, _ in lst:
                self._names[text] = name
        self._rebuild()

    # ------------------------------------------------------------------ persistence
    def _load(self):
        try:
            with open(self._file) as f:
                d = json.load(f)
            self.recent = [s for s in d.get("recent", []) if isinstance(s, str) and 0 < len(s) < 32][:RECENT_MAX]
            t = d.get("tone", 0)
            self.tone = t if isinstance(t, int) and 0 <= t <= 5 else 0
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self):
        try:
            tmp = self._file + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"recent": self.recent, "tone": self.tone}, f)
            os.replace(tmp, self._file)
        except OSError:
            pass

    def remember(self, text):
        self.recent = [text] + [s for s in self.recent if s != text]
        self.recent = self.recent[:RECENT_MAX]
        self._save()

    # ------------------------------------------------------------------ model
    def cats(self):
        return EMOJI_CATS if self.tab == 0 else SYMBOL_CATS if self.tab == 2 else []

    def _all_items(self):
        if self.tab == 0:
            for lst in emojidata.CATEGORIES.values():
                for text, name, tone_ok in lst:
                    yield text, name, tone_ok
        elif self.tab == 1:
            for text, name in symbolsdata.KAOMOJI:
                yield text, name, 0
        else:
            for lst in symbolsdata.SYMBOLS.values():
                for text, name in lst:
                    yield text, name, 0

    def _rebuild(self):
        q = self.filter.casefold()
        if q:
            self.items = [(t, n, k) for t, n, k in self._all_items() if q in n or q in t.casefold()]
        elif self.tab == 1:
            self.items = [(t, n, 0) for t, n in symbolsdata.KAOMOJI]
        else:
            name = self.cats()[self.cat[self.tab]][0]
            if name == "Recent":
                look = {t: (n, k) for t, n, k in self._all_items()}
                self.items = []
                for s in self.recent:
                    base = s.replace("️", "")
                    # a recent with a tone modifier maps back to its base for the name
                    key = next((b for b in (s, base) if b in look), None)
                    if key is None and len(s) > 1 and 0x1F3FB <= ord(s[-1]) <= 0x1F3FF:
                        key = next((b for b in (s[:-1], s[:-1] + "️") if b in look), None)
                    n, k = look.get(key, (self._names.get(s, ""), 0))
                    self.items.append((s, n, 0))
            elif self.tab == 0:
                self.items = [(t, n, k) for t, n, k in emojidata.CATEGORIES[name]]
            else:
                self.items = [(t, n, 0) for t, n in symbolsdata.SYMBOLS[name]]
        self.sel = min(self.sel, max(len(self.items) - 1, 0))
        self.scroll = max(0, min(self.scroll, self._max_scroll()))
        self.update()

    def shown_text(self, i):
        t, _, tone_ok = self.items[i]
        return with_tone(t, self.tone) if tone_ok else t

    def _row_h(self):
        return KAO_H if self.tab == 1 else CELL

    def _content_h(self):
        if self.tab == 1:
            return len(self.items) * KAO_H
        return ((len(self.items) + COLS - 1) // COLS) * CELL

    def _max_scroll(self):
        return max(0, self._content_h() - VIEW_H)

    # ------------------------------------------------------------------ geometry
    def _tab_rect(self, i):
        w = (W - 2 * PAD) // 3
        return QRect(PAD + i * w, 0, w, TAB_H)

    def _search_rect(self):
        return QRect(PAD, TAB_H + 4, W - 2 * PAD - (CELL if self.tab == 0 else 0), SEARCH_H - 8)

    def _tone_rect(self):
        return QRect(W - PAD - CELL + 4, TAB_H + 4, CELL - 4, SEARCH_H - 8)

    def _cat_rect(self, i):
        n = len(self.cats())
        w = (W - 2 * PAD) / n
        return QRect(int(PAD + i * w), TAB_H + SEARCH_H, int(w), CAT_H)

    def _view(self):
        return QRect(0, TAB_H + SEARCH_H + CAT_H, W, VIEW_H)

    def _cell_rect(self, i):
        top = self._view().top() - self.scroll
        if self.tab == 1:
            return QRect(PAD, top + i * KAO_H, W - 2 * PAD, KAO_H)
        return QRect(PAD + (i % COLS) * CELL, top + (i // COLS) * CELL, CELL, CELL)

    def _hit(self, pos):
        if pos.y() < TAB_H:
            for i in range(3):
                if self._tab_rect(i).contains(pos):
                    return ("tab", i)
            return None
        if self.tab == 0 and self._tone_rect().contains(pos):
            return ("tone",)
        if not self.filter and self.cats() and TAB_H + SEARCH_H <= pos.y() < TAB_H + SEARCH_H + CAT_H:
            for i in range(len(self.cats())):
                if self._cat_rect(i).contains(pos):
                    return ("cat", i)
            return None
        v = self._view()
        if v.contains(pos):
            if self.tab == 1:
                i = (pos.y() - v.top() + self.scroll) // KAO_H
            else:
                col = (pos.x() - PAD) // CELL
                if not 0 <= col < COLS:
                    return None
                i = (pos.y() - v.top() + self.scroll) // CELL * COLS + col
            if 0 <= i < len(self.items):
                return ("cell", i)
        return None

    # ------------------------------------------------------------------ open / grab
    def open_at(self, pos=None, center=None, tray=None):
        """Show the panel centred on `center`, with its corner near `pos` / the pointer, or above `tray`;
        always inside the screen."""
        from PyQt6.QtGui import QCursor, QGuiApplication
        import bargeo
        self.filter = ""
        self.sel, self.scroll = 0, 0
        self.hover = None
        self.tab = 0
        self.cat[0] = 0 if self.recent else 1
        self._rebuild()
        ref = center or tray or pos or QCursor.pos()
        scr = QGuiApplication.screenAt(ref) or QGuiApplication.primaryScreen()
        if scr is not None and self.screen() is not scr:
            self.setScreen(scr)
        area = (bargeo.work_area(bargeo.geometry(), scr.geometry(), scr.availableGeometry())
                if scr is not None else QRect(0, 0, 1920, 1080))
        if tray is not None:
            pt = bargeo.flyout_pos(bargeo.geometry(), area, W, H, tray)
            x, y = pt.x(), pt.y()
        elif center is not None:
            x, y = center.x() - W // 2, center.y() - H // 2
        else:
            x, y = ref.x() - W // 2, ref.y() + 12
            if y + H > area.bottom() - 8:
                y = ref.y() - H - 12
        m = 0 if tray is not None else 8
        x = min(max(x, area.left() + m), area.right() + 1 - W - m)
        y = min(max(y, area.top() + m), area.bottom() + 1 - H - m)
        self.move(x, y)
        self._painted = False
        self.show()
        self.raise_()
        self._grab_tries = 0
        self._retry_grab()

    def _retry_grab(self):
        wh = self.windowHandle()
        if not self.isVisible() or wh is None:
            self._grab_timer.stop()
            return
        if wh.setKeyboardGrabEnabled(True):
            self._grab_timer.stop()
        else:
            self._grab_tries += 1
            if self._grab_tries > 130:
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
        p.fillRect(r, P.C_WIN)
        self._paint_tabs(p)
        self._paint_search(p)
        self._paint_cats(p)
        self._paint_grid(p)
        p.setPen(P.C_FRAME)
        p.drawRect(r.adjusted(0, 0, -1, -1))
        p.end()
        if not self._painted:
            self._painted = True
            self.shown.emit()

    def _paint_tabs(self, p):
        p.setFont(self.f_ui)
        for i, name in enumerate(TABS):
            rc = self._tab_rect(i)
            if self.hover == ("tab", i) and i != self.tab:
                p.fillRect(rc, P.C_BTN_HOVER)
            p.setPen(P.C_TEXT if i == self.tab else P.C_DIM)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, name)
            if i == self.tab:
                p.fillRect(QRect(rc.left() + 10, rc.bottom() - 2, rc.width() - 20, 3), ACCENT)

    def _paint_search(self, p):
        rc = self._search_rect()
        p.fillRect(rc, P.C_CARD)
        p.setPen(P.C_FRAME)
        p.drawRect(rc.adjusted(0, 0, -1, -1))
        P.draw_glyph(p, P.G_SEARCH, rc.right() - 16, rc.center().y(), 14, P.C_DIM)
        p.setFont(self.f_ui)
        if self.filter:
            p.setPen(P.C_TEXT)
            p.drawText(rc.adjusted(10, 0, -30, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.filter)
        else:
            p.setPen(P.C_DIM)
            p.drawText(rc.adjusted(10, 0, -30, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "Search")
        if self.tab == 0:
            tr = self._tone_rect()
            if self.hover == ("tone",):
                p.fillRect(tr, P.C_BTN_HOVER)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONE_SWATCH[self.tone]))
            p.drawRoundedRect(QRectF(tr.center().x() - 8, tr.center().y() - 8, 16, 16), 8, 8)
            p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_cats(self, p):
        cats = self.cats()
        if not cats or self.filter:
            return
        for i, (name, glyph) in enumerate(cats):
            rc = self._cat_rect(i)
            if self.hover == ("cat", i) and i != self.cat[self.tab]:
                p.fillRect(rc, P.C_BTN_HOVER)
            p.setFont(self.f_cat if self.tab == 0 else self.f_ui)
            p.setPen(P.C_TEXT)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, glyph)
            if i == self.cat[self.tab]:
                p.fillRect(QRect(rc.left() + 6, rc.bottom() - 2, rc.width() - 12, 3), ACCENT)

    def _paint_grid(self, p):
        v = self._view()
        p.save()
        p.setClipRect(v)
        if not self.items:
            p.setPen(P.C_DIM)
            p.setFont(self.f_ui)
            msg = "No matches" if self.filter else ("Nothing used yet" if self.cats() and
                                                    self.cats()[self.cat[self.tab]][0] == "Recent" else "")
            p.drawText(v.adjusted(PAD, 24, -PAD, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, msg)
        first = max(0, self.scroll // self._row_h()) * (1 if self.tab == 1 else COLS)
        last = len(self.items)
        per = 1 if self.tab == 1 else COLS
        for i in range(first, min(last, first + (ROWS + 2) * per)):
            rc = self._cell_rect(i)
            if rc.bottom() < v.top() or rc.top() > v.bottom():
                continue
            if self.hover == ("cell", i):
                p.fillRect(rc.adjusted(1, 1, -1, -1), P.C_CARD_HOVER)
            if i == self.sel:
                p.setPen(P.C_FOCUS)
                p.drawRect(rc.adjusted(1, 1, -2, -2))
            text = self.shown_text(i)
            if self.tab == 1:
                p.setFont(self.f_ui)
                p.setPen(P.C_TEXT)
                p.drawText(rc.adjusted(10, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            else:
                p.setFont(self.f_emoji if self.tab == 0 or (self.cats() and self.cats()[self.cat[self.tab]][0] == "Flags")
                          else self.f_sym)
                p.setPen(P.C_TEXT)
                p.drawText(rc, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()
        i = self.hover[1] if self.hover and self.hover[0] == "cell" else self.sel
        if self.tab != 1 and 0 <= i < len(self.items) and self.items[i][1]:
            p.setFont(self.f_small)
            p.setPen(P.C_DIM)
            p.drawText(QRect(PAD + 2, v.bottom() + 1, W - 2 * PAD, NAME_H), Qt.AlignmentFlag.AlignVCenter,
                       self.items[i][1])

    # ------------------------------------------------------------------ mouse
    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if not self.rect().contains(e.position().toPoint()):
            self.close()                   # a click outside (Qt.Popup grabs the pointer, so it lands
            return                         # here): close, like the clipboard flyout and Qt's own popups
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hit(e.position().toPoint())
        if h is None:
            return
        if h[0] == "tab":
            self.set_tab(h[1])
        elif h[0] == "cat":
            self.set_cat(h[1])
        elif h[0] == "tone":
            self.next_tone()
        elif h[0] == "cell":
            self.sel = h[1]
            self.choose(h[1])

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy:
            self._scroll_to(self.scroll - (dy // 120) * (CELL if self.tab != 1 else KAO_H))
        e.accept()

    def _scroll_to(self, v):
        v = max(0, min(v, self._max_scroll()))
        if v != self.scroll:
            self.scroll = v
            self.update()

    # ------------------------------------------------------------------ actions
    def set_tab(self, i):
        if i == self.tab:
            return
        self.tab = i % 3
        self.filter = ""
        self.sel = self.scroll = 0
        if self.tab != 1 and self.cat[self.tab] >= len(self.cats()):
            self.cat[self.tab] = 1
        self._rebuild()

    def set_cat(self, i):
        self.cat[self.tab] = i
        self.filter = ""
        self.sel = self.scroll = 0
        self._rebuild()

    def next_tone(self):
        self.tone = (self.tone + 1) % 6
        self._save()
        self.update()

    def choose(self, i):
        if 0 <= i < len(self.items):
            text = self.shown_text(i)
            self.remember(text)
            self.insertRequested.emit(text)

    def _ensure_visible(self):
        rc = self._cell_rect(self.sel)
        v = self._view()
        if rc.top() < v.top():
            self._scroll_to(self.scroll - (v.top() - rc.top()))
        elif rc.bottom() > v.bottom():
            self._scroll_to(self.scroll + (rc.bottom() - v.bottom()))

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        K = Qt.Key
        n = len(self.items)
        per = 1 if self.tab == 1 else COLS
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if k == K.Key_Escape:
            self.close()
            return
        if k == K.Key_Tab or k == K.Key_Backtab:
            back = k == K.Key_Backtab or bool(mods & Qt.KeyboardModifier.ShiftModifier)
            self.set_tab(self.tab + (-1 if back else 1))
            return
        if ctrl and k == K.Key_T:
            if self.tab == 0:
                self.next_tone()
            return
        if k in (K.Key_Return, K.Key_Enter):
            if n:
                self.choose(self.sel)
            return
        step = {K.Key_Left: -1, K.Key_Right: 1, K.Key_Up: -per, K.Key_Down: per}.get(k)
        if step is not None and n:
            if self.tab == 1 and k in (K.Key_Left, K.Key_Right):
                return
            self.sel = max(0, min(n - 1, self.sel + step))
        elif k in (K.Key_PageUp, K.Key_PageDown) and n:
            self.sel = max(0, min(n - 1, self.sel + (per * ROWS if k == K.Key_PageDown else -per * ROWS)))
        elif k == K.Key_Home and n:
            self.sel = 0
        elif k == K.Key_End and n:
            self.sel = n - 1
        elif k == K.Key_Backspace:
            if self.filter:
                self.filter = self.filter[:-1]
                self.sel = self.scroll = 0
                self._rebuild()
            return
        else:
            t = e.text()
            if t and t.isprintable() and not (mods & (Qt.KeyboardModifier.ControlModifier |
                                                      Qt.KeyboardModifier.AltModifier |
                                                      Qt.KeyboardModifier.MetaModifier)):
                self.filter += t
                self.sel = self.scroll = 0
                self._rebuild()
            return
        self._ensure_visible()
        self.update()
