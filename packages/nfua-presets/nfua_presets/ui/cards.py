"""Shared modern surface cards and segmented pill controls for the configurator tabs."""
from PyQt6.QtWidgets import QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class SurfaceCard(QFrame):
    """Elevated surface card with 14 px padding, subtle 1 px hairline border, and optional title."""

    def __init__(self, title=None, object_name="surfaceCard", padding=(14, 12, 14, 14), spacing=8, parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.vbox = QVBoxLayout(self)
        self.vbox.setContentsMargins(*padding)
        self.vbox.setSpacing(spacing)
        self.title_label = None
        if title:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("cardTitle")
            self.vbox.addWidget(self.title_label)


class ToggleCard(QFrame):
    """Checkable surface card matching QGroupBox(checkable=True) API for existing callers/tests."""

    def __init__(self, title, padding=(14, 12, 14, 14), spacing=8, parent=None):
        super().__init__(parent)
        self.setObjectName("surfaceCard")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*padding)
        outer.setSpacing(spacing)
        self.toggle = QCheckBox(title)
        self.toggle.setObjectName("cardTitle")
        outer.addWidget(self.toggle)
        self.body = QWidget(self)
        self.body_vbox = QVBoxLayout(self.body)
        self.body_vbox.setContentsMargins(0, 0, 0, 0)
        self.body_vbox.setSpacing(spacing)
        outer.addWidget(self.body)
        self.toggled = self.toggle.toggled
        self.toggle.toggled.connect(self.body.setEnabled)
        self.body.setEnabled(self.toggle.isChecked())

    def isChecked(self):
        return self.toggle.isChecked()

    def setChecked(self, checked):
        self.toggle.setChecked(checked)


class SegBar(QFrame):
    """Segmented pill container holding exclusive checkable QPushButtons (#segBtn)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("segBar")
        self.hbox = QHBoxLayout(self)
        self.hbox.setContentsMargins(0, 0, 0, 0)
        self.hbox.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)

    def add_option(self, text, checked=False, on_click=None):
        btn = QPushButton(text, self)
        btn.setObjectName("segBtn")
        btn.setCheckable(True)
        btn.setChecked(checked)
        if on_click is not None:
            btn.clicked.connect(on_click)
        self.group.addButton(btn)
        self.hbox.addWidget(btn)
        return btn
