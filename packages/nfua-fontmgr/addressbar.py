"""The Fonts window's address bar: clickable path segments (Control Panel › Appearance and
Personalization › Fonts › family), a click on the empty part or Alt+D / Ctrl+L / F4 turns it into
a text field for typing a place. Kept small on purpose: the library will bring ONE shared Control
Panel address bar, and this class is what gets swapped for it.

AddressBar(crumb_clicked, typed)
    crumb_clicked(i)  index of the segment clicked
    typed(text)       Enter in the text field; returns True when the place was found
set_crumbs([names]); text() = the path as one line ("  ›  A  ›  B"); edit() starts typing."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QStackedLayout, QToolButton, QWidget

SEP = "  ›  "


class _Strip(QWidget):
    """The segments; a click on its empty part starts typing."""

    def __init__(self, bar):
        super().__init__()
        self.bar = bar

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.bar.edit()
        super().mousePressEvent(ev)


class AddressBar(QWidget):
    def __init__(self, crumb_clicked, typed, px=lambda n: n):
        super().__init__()
        self.setObjectName("addressbar")
        self.crumb_clicked = crumb_clicked
        self.typed = typed
        self.px = px
        self.crumbs = []
        self.stack = QStackedLayout(self)
        self.strip = _Strip(self)
        self.strip.setObjectName("addressStrip")
        self.strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.row = QHBoxLayout(self.strip)
        self.row.setContentsMargins(px(3), 0, px(3), 0)
        self.row.setSpacing(0)
        self.field = QLineEdit()
        self.field.setObjectName("address")
        self.field.returnPressed.connect(self._enter)
        self.field.editingFinished.connect(self._leave)
        self.field.installEventFilter(self)
        self.stack.addWidget(self.strip)
        self.stack.addWidget(self.field)
        self.buttons = []

    def set_crumbs(self, names):
        self.crumbs = list(names)
        while self.row.count():
            w = self.row.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.buttons = []
        for i, name in enumerate(self.crumbs):
            if i:
                s = QLabel("›")
                s.setObjectName("crumbSep")
                self.row.addWidget(s)
            b = QToolButton()
            b.setObjectName("crumb")
            b.setText(name.replace("&", "&&"))      # X3: a family's name is text, not a mnemonic
            b.setAutoRaise(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=i: self.crumb_clicked(k))
            self.row.addWidget(b)
            self.buttons.append(b)
        self.row.addStretch(1)
        self.field.setText(self.path())
        self.stack.setCurrentWidget(self.strip)

    def path(self):
        """The path typed form: Control Panel\\Appearance and Personalization\\Fonts."""
        return "\\".join(self.crumbs)

    def text(self):
        return SEP + SEP.join(self.crumbs)

    def editing(self):
        return self.stack.currentWidget() is self.field

    def edit(self):
        self.field.setText(self.path())
        self.stack.setCurrentWidget(self.field)
        self.field.setFocus()
        self.field.selectAll()

    def _enter(self):
        text = self.field.text().strip()
        self.stack.setCurrentWidget(self.strip)
        if text and text != self.path():
            if not self.typed(text):
                self.field.setText(text)
                self.stack.setCurrentWidget(self.field)
                self.field.selectAll()

    def _leave(self):
        if not self.field.hasFocus():
            self.stack.setCurrentWidget(self.strip)

    def eventFilter(self, obj, ev):
        if obj is self.field and ev.type() == ev.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
            self.field.setText(self.path())
            self.stack.setCurrentWidget(self.strip)
            return True
        return False
