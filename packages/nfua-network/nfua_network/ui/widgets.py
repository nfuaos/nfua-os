"""Small widgets: the on / off switch of the settings pages, a clickable card, a read-only banner, a key field
with "show characters"."""
from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QToolButton,
                             QVBoxLayout, QWidget)

from . import look


class Switch(QAbstractButton):
    """On / Off switch with its word beside it (the settings pages' toggle)."""

    def __init__(self, parent=None, on_text="On", off_text="Off"):
        QAbstractButton.__init__(self, parent)
        self.setCheckable(True)
        self.on_text, self.off_text = on_text, off_text
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda _v: self.update())

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(44 + 8 + max(fm.horizontalAdvance(self.on_text), fm.horizontalAdvance(self.off_text)) + 2, 22)

    def text_now(self):
        return self.on_text if self.isChecked() else self.off_text

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 2, 42, 18)
        on = self.isChecked()
        enabled = self.isEnabled()
        col = QColor(look.C["switch_on"] if on else look.C["switch_off"])
        if not enabled:
            col = QColor(look.C["text_disabled"])
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
        else:
            p.setPen(col)
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 9, 9)
        knob = QRectF(r.right() - 14, r.top() + 4, 10, 10) if on else QRectF(r.left() + 4, r.top() + 4, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff") if on else col)
        p.drawEllipse(knob)
        if self.hasFocus():
            p.setPen(QColor(look.C["text"]))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 10, 10)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(QColor(look.C["text"] if enabled else look.C["text_disabled"]))
        p.drawText(QRectF(52, 0, self.width() - 52, self.height()), int(Qt.AlignmentFlag.AlignVCenter), self.text_now())
        p.end()


class Card(QFrame):
    """A row on a settings page: icon, title, a dim line; clicked() when pressed."""
    clicked = pyqtSignal()

    def __init__(self, slot, title, sub="", parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        self.icon = QLabel()
        self.slot = slot
        self.icon.setPixmap(look.pixmap(slot, 32, "text"))
        lay.addWidget(self.icon)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel(look.amp(title))
        self.sub = QLabel(look.amp(sub))
        self.sub.setObjectName("dim")
        col.addWidget(self.title)
        col.addWidget(self.sub)
        lay.addLayout(col, 1)

    def set(self, slot, title, sub):
        if slot != self.slot or getattr(self, "_gen", None) != look.GENERATION[0]:
            self.slot = slot
            self._gen = look.GENERATION[0]
            self.icon.setPixmap(look.pixmap(slot, 32, "text"))
        self.title.setText(look.amp(title))
        self.sub.setText(look.amp(sub))

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        QFrame.keyPressEvent(self, ev)


class Banner(QFrame):
    """A one-line notice across the top (read-only mode, NetworkManager not running)."""

    def __init__(self, text="", parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("yellowBox")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)
        self.setVisible(bool(text))

    def set(self, text):
        self.label.setText(text or "")
        self.setVisible(bool(text))


class KeyField(QWidget):
    """Password line with a "show characters" eye; text() never logged anywhere."""
    returnPressed = pyqtSignal()

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.edit = QLineEdit()
        self.setFocusProxy(self.edit)          # a form label's access key (its buddy is this box) reaches the line
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setAccessibleName("Network security key")
        self.edit.returnPressed.connect(self.returnPressed)
        self.eye = QToolButton()
        self.eye.setCheckable(True)
        self.eye.setToolTip("Show characters")
        self.eye.setIcon(look.icon("network.show-key", "text"))
        self.eye.toggled.connect(lambda on: self.edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.eye)

    def changeEvent(self, ev):
        from PyQt6.QtCore import QEvent
        if ev.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.eye.setIcon(look.icon("network.show-key", "text"))      # the eye follows dark / light
        QWidget.changeEvent(self, ev)

    def text(self):
        return self.edit.text()

    def clear(self):
        self.edit.clear()

    def setFocus(self):
        self.edit.setFocus()


def label(text, name=None, wrap=True, plain=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    if plain:
        lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(wrap)
    return lab


def link(text, slot=None):
    from PyQt6.QtWidgets import QPushButton
    b = QPushButton(text)
    b.setObjectName("linkButton")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFlat(True)
    return b
