"""One note window: a thin coloured strip (colour dot, +, ..., x), the text, a small format bar.

The window has no frame of the window manager: the strip moves it (the window manager's own
move, `startSystemMove`), the edges and the corner grip resize it. Every change is saved after
a short pause (text 0.4 s, place 0.6 s) and at once when the note closes, the colour changes or
the program quits, always as an atomic write of the note's own file.
"""
import time

from PyQt6.QtCore import QEvent, QMimeData, QPoint, QSize, Qt, QTimer
from PyQt6.QtGui import (QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut,
                         QTextCharFormat, QTextCursor, QTextDocument, QTextListFormat)
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMenu, QMessageBox, QSizeGrip,
                             QTextEdit, QToolButton, QVBoxLayout, QWidget)

from nfua_common.qt import widgets
from nfua_common.qt import winstate as qws

from .. import DISPLAY_NAME, store
from . import look

TEXT_SAVE_MS = 400
PLACE_SAVE_MS = 600


def colour_dot(colour, size, ring=None):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    ring = ring or look.swatch_edge(colour)
    if ring:
        pen = QPen(QColor(ring))
        pen.setWidth(max(1, size // 16))
        p.setPen(pen)
    else:
        p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(look.NOTE_LIGHT[colour][0] if look.MODE["now"] == "light" else look.NOTE_DARK[colour][0]))
    m = max(1, size // 8)
    p.drawEllipse(m, m, size - 2 * m - 1, size - 2 * m - 1)
    p.end()
    return pm


def kept_format(f):
    """Only what a note keeps of a character format: bold, italic, underline, strike."""
    out = QTextCharFormat()
    if f.fontWeight() > QFont.Weight.Normal:
        out.setFontWeight(QFont.Weight.Bold)
    if f.fontItalic():
        out.setFontItalic(True)
    if f.fontUnderline():
        out.setFontUnderline(True)
    if f.fontStrikeOut():
        out.setFontStrikeOut(True)
    return out


class NoteEdit(QTextEdit):
    """The text: rich text kept to bold / italic / underline / strike / bullets. Paste keeps
    only those (no pictures, no foreign fonts, sizes or colours); `plain_next` = plain text."""

    plain_next = False

    def insertFromMimeData(self, source):
        plain, self.plain_next = self.plain_next, False
        c = self.textCursor()
        if source.hasHtml() and not plain:
            doc = QTextDocument()
            doc.setHtml(source.html())
            c.beginEditBlock()
            b = doc.begin()
            first = True
            while b.isValid():
                if not first:
                    c.insertBlock()
                first = False
                it = b.begin()
                while not it.atEnd():
                    fr = it.fragment()
                    if fr.isValid():
                        c.insertText(fr.text().replace("\ufffc", ""), kept_format(fr.charFormat()))
                    it += 1
                b = b.next()
            c.endEditBlock()
        elif source.hasText():
            c.insertText(source.text())

    def canInsertFromMimeData(self, source):
        return source.hasText() or source.hasHtml()

    def paste_plain(self):
        self.plain_next = True
        self.paste()
        self.plain_next = False

    def contextMenuEvent(self, e):
        self.window().show_menu(e.globalPos(), text=True)


class Strip(QWidget):
    """The top strip: dragging it moves the window (the window manager's move)."""

    def __init__(self, note, parent=None):
        super().__init__(parent)
        self.note = note
        self.setObjectName("strip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._press = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            h = self.window().windowHandle()
            if h is not None and h.startSystemMove():
                return
            self._press = e.globalPosition().toPoint() - self.window().pos()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None:
            self.window().move(e.globalPosition().toPoint() - self._press)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.note.edit.setFocus()

    def contextMenuEvent(self, e):
        self.note.show_menu(e.globalPos(), text=False)


class NoteWindow(QWidget):
    def __init__(self, shell, note):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.shell, self.lk = shell, shell.lk
        self.note = dict(note)
        self.nid = note["id"]
        self.dirty = False
        self.last_error = ""
        self.deleting = False
        self.saves = 0
        self.setObjectName("noteRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setWindowIcon(shell.icon)
        self.setMinimumSize(self.lk.px(160), self.lk.px(120))
        px = self.lk.px
        self.edge = max(3, px(4))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(self.edge, self.edge, self.edge, self.edge)
        lay.setSpacing(0)

        self.strip = Strip(self)
        sl = QHBoxLayout(self.strip)
        sl.setContentsMargins(px(4), px(2), px(4), px(2))
        sl.setSpacing(px(2))
        self.dot = self._strip_btn(None, "Colour", self.colour_menu)
        self.add_b = self._strip_btn("sticky.add", "New note (Ctrl+N)", lambda: shell.new_note(near=self))
        self.more_b = self._strip_btn("sticky.more", "Menu", self.more_menu)
        self.close_b = self._strip_btn("sticky.close", "Close the note (it stays in the notes list)", self.close)
        sl.addWidget(self.dot)
        sl.addWidget(self.add_b)
        sl.addStretch(1)
        self.hint = QLabel("Copied", self.strip)
        self.hint.setObjectName("hint")
        self.hint.hide()
        sl.addWidget(self.hint)
        self.hint_timer = QTimer(self, singleShot=True, interval=1500)
        self.hint_timer.timeout.connect(self.hint.hide)
        sl.addWidget(self.more_b)
        sl.addWidget(self.close_b)
        lay.addWidget(self.strip)

        self.edit = NoteEdit(self)
        self.edit.setObjectName("body")
        self.edit.setAcceptRichText(True)
        self.edit.setFrameShape(QTextEdit.Shape.NoFrame)
        self.edit.setTabChangesFocus(False)
        self.edit.setPlaceholderText("Take a note…")
        lay.addWidget(self.edit, 1)

        self.bar = QWidget(self)
        self.bar.setObjectName("bar")
        self.bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(px(4), px(2), 0, 0)
        bl.setSpacing(px(2))
        self.fmt = {}
        for key, slot, tip in (("bold", "sticky.bold", "Bold (Ctrl+B)"), ("italic", "sticky.italic", "Italic (Ctrl+I)"),
                               ("underline", "sticky.underline", "Underline (Ctrl+U)"),
                               ("strike", "sticky.strike", "Strikethrough (Ctrl+T)"),
                               ("bullets", "sticky.bullets", "Bullets (Ctrl+Shift+L)")):
            b = QToolButton(self.bar)
            b.setObjectName("fmt")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, k=key: self.toggle(k))
            b.setProperty("slot", slot)
            bl.addWidget(b)
            self.fmt[key] = b
        bl.addStretch(1)
        self.grip = QSizeGrip(self.bar)
        bl.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        lay.addWidget(self.bar)

        for seq, fn in (("Ctrl+B", lambda: self.toggle("bold")), ("Ctrl+I", lambda: self.toggle("italic")),
                        ("Ctrl+U", lambda: self.toggle("underline")), ("Ctrl+T", lambda: self.toggle("strike")),
                        ("Ctrl+Shift+L", lambda: self.toggle("bullets")),
                        ("Ctrl+N", lambda: shell.new_note(near=self)), ("Ctrl+D", self.delete),
                        ("Ctrl+W", self.close), ("Ctrl+H", shell.show_list),
                        ("Ctrl+Shift+C", self.copy_note), ("Ctrl+Shift+V", self.edit.paste_plain)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)

        self.text_timer = QTimer(self, singleShot=True, interval=TEXT_SAVE_MS)
        self.text_timer.timeout.connect(self.flush)
        self.place_timer = QTimer(self, singleShot=True, interval=PLACE_SAVE_MS)
        self.place_timer.timeout.connect(self.flush)

        self.restyle()
        if note.get("html"):
            self.edit.setHtml(note["html"])
        self.edit.document().clearUndoRedoStacks()
        self.edit.document().setModified(False)
        self.edit.textChanged.connect(self.text_changed)
        self.edit.currentCharFormatChanged.connect(lambda _f: self.update_fmt())
        self.edit.cursorPositionChanged.connect(self.update_fmt)
        self.set_on_top(note.get("on_top", False), save=False)
        self.place(note.get("geometry"))
        self.paint_watch = widgets.PaintWatch(self)
        self.update_fmt()

    # ---- building ----------------------------------------------------------------------------
    def _strip_btn(self, slot, tip, fn):
        b = QToolButton(self.strip)
        b.setObjectName("stripBtn")
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setProperty("slot", slot)
        b.clicked.connect(fn)
        return b

    def restyle(self):
        """Colours and sizes of the look shown now and the note's colour."""
        n = look.note_colours(self.note["colour"])
        self.setStyleSheet(self.lk.note_qss(self.note["colour"]))
        z = self.lk.px(16)
        for b in (self.add_b, self.more_b, self.close_b):
            b.setIcon(self.shell.slot_icon(b.property("slot"), z, n["icon"]))
            b.setIconSize(QSize(z, z))
        self.dot.setIcon(QIcon(colour_dot(self.note["colour"], z, ring=n["icon"])))
        self.dot.setIconSize(QSize(z, z))
        for b in self.fmt.values():
            b.setIcon(self.shell.slot_icon(b.property("slot"), z, n["text"]))
            b.setIconSize(QSize(z, z))
        f = self.lk.note_font(self.shell.font_size())
        self.edit.document().setDefaultFont(f)
        self.edit.setFont(f)
        self.strip.setFixedHeight(self.lk.px(28))
        self.update()

    def place(self, geometry):
        px = self.lk.px
        if geometry:
            x, y, w, h = geometry
            self.resize(max(w, self.minimumWidth()), max(h, self.minimumHeight()))
            self.move(x, y)
        else:
            self.resize(px(300), px(280))
        qws.keep_on_screen(self)

    # ---- saving --------------------------------------------------------------------------------
    def text_changed(self):
        self.dirty = True
        self.text_timer.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        if self.isVisible():
            self.dirty = True
            self.place_timer.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.dirty = True
            self.place_timer.start()

    def snapshot(self):
        g = self.geometry()
        d = dict(self.note)
        d["html"] = store.clean_html(self.edit.toHtml()) if self.edit.toPlainText() else ""
        d["text"] = self.edit.toPlainText()
        d["geometry"] = [g.x(), g.y(), g.width(), g.height()]
        return d

    def flush(self, force=False):
        """Write the note now when something changed (or `force`). False when it was refused."""
        self.text_timer.stop()
        self.place_timer.stop()
        if not (self.dirty or force):
            return True
        d = self.snapshot()
        if d["text"] != self.note.get("text") or d["html"] != self.note.get("html"):
            d["modified"] = time.time()
        try:
            store.save(d)
        except (PermissionError, OSError, ValueError) as ex:
            self.last_error = str(ex)
            return False
        self.note = d
        self.dirty = False
        self.saves += 1
        self.last_error = ""
        self.shell.note_saved(self)
        return True

    # ---- formatting ------------------------------------------------------------------------------
    def toggle(self, key):
        c = self.edit.textCursor()
        if key == "bullets":
            doc = self.edit.document()
            c.beginEditBlock()
            if c.currentList() is not None:          # take the selected lines out of their list
                b = doc.findBlock(c.selectionStart())
                last = doc.findBlock(c.selectionEnd())
                while b.isValid():
                    lst = b.textList()
                    if lst is not None:
                        lst.remove(b)
                        bf = b.blockFormat()
                        bf.setIndent(0)
                        QTextCursor(b).setBlockFormat(bf)
                    if b == last:
                        break
                    b = b.next()
            else:
                c.createList(QTextListFormat.Style.ListDisc)
            c.endEditBlock()
        else:
            cur = self.edit.currentCharFormat()
            f = QTextCharFormat()
            if key == "bold":
                f.setFontWeight(QFont.Weight.Normal if cur.fontWeight() > QFont.Weight.Normal else QFont.Weight.Bold)
            elif key == "italic":
                f.setFontItalic(not cur.fontItalic())
            elif key == "underline":
                f.setFontUnderline(not cur.fontUnderline())
            elif key == "strike":
                f.setFontStrikeOut(not cur.fontStrikeOut())
            if not c.hasSelection():
                self.edit.mergeCurrentCharFormat(f)
            else:
                c.mergeCharFormat(f)
                self.edit.mergeCurrentCharFormat(f)
        self.edit.setFocus()
        self.update_fmt()

    def update_fmt(self):
        f = self.edit.currentCharFormat()
        on = {"bold": f.fontWeight() > QFont.Weight.Normal, "italic": f.fontItalic(),
              "underline": f.fontUnderline(), "strike": f.fontStrikeOut(),
              "bullets": self.edit.textCursor().currentList() is not None}
        for k, b in self.fmt.items():
            b.setChecked(bool(on[k]))

    # ---- menus -----------------------------------------------------------------------------------
    def colour_menu(self):
        m = self.make_colour_menu()
        m.exec(self.dot.mapToGlobal(QPoint(0, self.dot.height())))

    def make_colour_menu(self, parent=None):
        m = QMenu(parent or self)
        z = self.lk.px(16)
        for c in store.COLOURS:
            a = m.addAction(QIcon(colour_dot(c, z)), "&" + store.COLOUR_NAMES[c])
            a.setCheckable(True)
            a.setChecked(c == self.note["colour"])
            a.triggered.connect(lambda _c=False, col=c: self.set_colour(col))
        return m

    def build_menu(self, text=True):
        """The note's menu: on the text (text=True) with the edit items, on the strip and behind
        ... without them."""
        m = QMenu(self)
        m.setObjectName("noteMenu")
        has = bool(self.edit.toPlainText())
        a = m.addAction("Copy &note\tCtrl+Shift+C", self.copy_note)
        a.setEnabled(has)
        a = m.addAction("Copy note with &formatting", lambda: self.copy_note(rich=True))
        a.setEnabled(has)
        if text:
            e = self.edit
            sel = e.textCursor().hasSelection()
            clip = QApplication.clipboard().mimeData()
            can_paste = bool(clip) and e.canInsertFromMimeData(clip) and not e.isReadOnly()
            m.addSeparator()
            for label, fn, on in (("Cu&t\tCtrl+X", e.cut, sel), ("&Copy\tCtrl+C", e.copy, sel),
                                  ("&Paste\tCtrl+V", e.paste, can_paste),
                                  ("Paste as plain te&xt\tCtrl+Shift+V", e.paste_plain, can_paste),
                                  ("Select &all\tCtrl+A", e.selectAll, has)):
                m.addAction(label, fn).setEnabled(on)
            m.addSeparator()
            doc = e.document()
            m.addAction("&Undo\tCtrl+Z", e.undo).setEnabled(doc.isUndoAvailable())
            m.addAction("&Redo\tCtrl+Y", e.redo).setEnabled(doc.isRedoAvailable())
        m.addSeparator()
        cm = self.make_colour_menu(m)
        cm.setTitle("C&olour")
        m.addMenu(cm)
        a = m.addAction("Keep on to&p")
        a.setCheckable(True)
        a.setChecked(bool(self.note.get("on_top")))
        a.triggered.connect(lambda on: self.set_on_top(on))
        m.addSeparator()
        m.addAction("Ne&w note\tCtrl+N", lambda: self.shell.new_note(near=self))
        m.addAction("Notes &list\tCtrl+H", self.shell.show_list)
        m.addSeparator()
        m.addAction("&Delete note\tCtrl+D", self.delete)
        return m

    def show_menu(self, pos, text=True):
        self.menu = self.build_menu(text)
        self.menu.exec(pos)

    def more_menu(self):
        self.show_menu(self.more_b.mapToGlobal(QPoint(0, self.more_b.height())), text=False)

    def copy_note(self, rich=False):
        """The whole note to the clipboard (plain text; with `rich` also as HTML)."""
        text = self.edit.toPlainText()
        if not text:
            return False
        md = QMimeData()
        md.setText(text)
        if rich:
            md.setHtml(store.clean_html(self.edit.toHtml()))
        QApplication.clipboard().setMimeData(md)
        self.hint.setText("Copied with formatting" if rich else "Copied")
        self.hint.show()
        self.hint_timer.start()
        return True

    def set_colour(self, colour):
        if colour not in store.COLOURS:
            return
        self.note["colour"] = colour
        self.restyle()
        self.dirty = True
        self.flush()

    def set_on_top(self, on, save=True):
        on = bool(on)
        self.note["on_top"] = on
        vis = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if vis:
            self.show()
        if save:
            self.dirty = True
            self.flush()

    # ---- closing and deleting ------------------------------------------------------------------
    def delete(self):
        """Move the note to "Recently deleted" (kept 7 days; an empty note goes for good)."""
        if store.gate():
            self.last_error = store.gate()
            return False
        self.deleting = True
        self.close()
        return True

    def closeEvent(self, e):
        quitting = self.shell.quitting
        d = self.snapshot()
        try:
            if store.is_empty(d) and not quitting:
                store.remove_file(self.nid)                    # nothing to keep
            else:
                if not quitting:
                    d["open"] = False
                if self.deleting:
                    d["deleted"] = time.time()
                    d["open"] = False
                if d["text"] != self.note.get("text") or d["html"] != self.note.get("html"):
                    d["modified"] = time.time()
                store.save(d)
                self.note = d
        except (PermissionError, OSError, ValueError) as ex:
            self.last_error = str(ex)
            self.shell.last_error = str(ex)
            if not quitting:
                self.deleting = False
                e.ignore()
                QMessageBox.warning(
                    self, DISPLAY_NAME,
                    "Could not save this note:\n\n%s\n\nThe note was kept open so nothing is lost." % ex,
                )
                return
        self.text_timer.stop()
        self.place_timer.stop()
        self.dirty = False
        e.accept()
        self.shell.note_closed(self)

    def event(self, e):
        if e.type() == QEvent.Type.WindowDeactivate and self.dirty:
            self.flush()
        return super().event(e)

    # ---- resizing at the edges (no frame of the window manager) ----------------------------------
    def _edges(self, pos):
        r, m = self.rect(), self.edge * 2
        ed = Qt.Edge(0)
        if pos.x() <= m:
            ed |= Qt.Edge.LeftEdge
        elif pos.x() >= r.width() - m:
            ed |= Qt.Edge.RightEdge
        if pos.y() <= m:
            ed |= Qt.Edge.TopEdge
        elif pos.y() >= r.height() - m:
            ed |= Qt.Edge.BottomEdge
        return ed

    def mouseMoveEvent(self, e):
        ed = self._edges(e.position().toPoint())
        shapes = {Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor, Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
                  Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor, Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
                  Qt.Edge.LeftEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeFDiagCursor,
                  Qt.Edge.RightEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeFDiagCursor,
                  Qt.Edge.RightEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeBDiagCursor,
                  Qt.Edge.LeftEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeBDiagCursor}
        if ed in shapes:
            self.setCursor(shapes[ed])
        else:
            self.unsetCursor()
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        ed = self._edges(e.position().toPoint())
        h = self.windowHandle()
        if e.button() == Qt.MouseButton.LeftButton and ed != Qt.Edge(0) and h is not None:
            if h.startSystemResize(ed):
                return
        super().mousePressEvent(e)

    def status(self):
        g = self.geometry()
        return {"id": self.nid, "visible": self.isVisible(), "colour": self.note["colour"],
                "on_top": bool(self.note.get("on_top")), "geometry": [g.x(), g.y(), g.width(), g.height()],
                "dirty": self.dirty, "text_chars": len(self.edit.toPlainText())}
