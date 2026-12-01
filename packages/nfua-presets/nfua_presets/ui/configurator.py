""""Start button & wheel": one window, two tabs: Wheel (the presets wheel, editor.py) and Start button
(patterns and program rules, starttab.py). Opened by `nfua-presets`, `nfua-presets --configure
[wheel|start]`, the wheel's right click, the taskbar's Start button right click and Settings."""
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QTabWidget,
                             QVBoxLayout, QWidget)

from nfua_presets.ui.editor import Editor
from nfua_presets.ui.starttab import StartTab

TITLE = "Start button & wheel"
TABS = ("wheel", "start")
SIZE = (1140, 740)          # the first open's size; winstate keeps it inside the work area


def scrolled(w):
    """X5: a tab's page in a scroll area (no frame), so the window's smallest size stays compact
    on a 1366 x 768 screen; a smaller window scrolls instead."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(w)
    return sa


class Configurator(QWidget):
    def __init__(self, pixmap_for=None, on_apply=None, tab="wheel"):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setObjectName("nfua-presets-configurator")
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.l_status = QLabel()
        self.l_status.setObjectName("status")
        self.wheel = Editor(pixmap_for=pixmap_for, on_apply=on_apply, embedded=True, on_status=self._sync_status)
        self.start = StartTab(self.wheel.ctx, embedded=True, on_status=self._sync_status)
        self.tabs.addTab(scrolled(self.wheel), "&Wheel")
        self.tabs.addTab(scrolled(self.start), "S&tart button")

        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 4, 2, 0)
        bottom.setSpacing(8)
        root.addLayout(bottom)
        self.b_defaults = QPushButton("Reset to &defaults")
        self.b_defaults.clicked.connect(self.wheel.defaults)
        bottom.addWidget(self.b_defaults)
        bottom.addWidget(self.l_status, 1)
        self.b_apply = QPushButton("Apply &now")
        self.b_apply.clicked.connect(self.wheel.apply_now)
        self.b_apply.setEnabled(self.wheel.b_apply.isEnabled())
        self.b_apply.setToolTip(self.wheel.b_apply.toolTip())
        bottom.addWidget(self.b_apply)
        self.b_save = QPushButton("&Save")
        self.b_save.setDefault(True)
        self.b_save.clicked.connect(self._save_active)
        bottom.addWidget(self.b_save)
        self.b_close = QPushButton("&Close")
        self.b_close.clicked.connect(self.close)
        bottom.addWidget(self.b_close)

        self.tabs.currentChanged.connect(self._tab_changed)
        self.quiet_close = False
        self.show_tab(tab)
        self._tab_changed()
        self.resize(*SIZE)

    def _active_tab(self):
        return self.start if self.tabs.currentIndex() == 1 else self.wheel

    def _save_active(self):
        self._active_tab().save()
        self._sync_status()

    def _sync_status(self, *_a):
        self.l_status.setText(self._active_tab().l_status.text())

    def _tab_changed(self, *_a):
        is_wheel = self.tabs.currentIndex() == 0
        self.b_defaults.setVisible(is_wheel)
        self.b_apply.setVisible(is_wheel)
        self._sync_status()

    def show_tab(self, tab):
        self.tabs.setCurrentIndex(TABS.index(tab) if tab in TABS else 0)
        self._tab_changed()

    # the old editor's API (tests, app.py)
    @property
    def items(self):
        return self.wheel.items

    def closeEvent(self, e):
        dirty = [n for n, t in (("the wheel", self.wheel), ("the Start button", self.start)) if t.changed()]
        if dirty and not self.quiet_close:
            r = QMessageBox.question(self, TITLE, "Save the changes to %s?" % " and ".join(dirty),
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                     | QMessageBox.StandardButton.Cancel)
            if r == QMessageBox.StandardButton.Cancel:
                e.ignore()
                return
            if r == QMessageBox.StandardButton.Save:
                for t in (self.wheel, self.start):
                    if t.changed() and not t.save():
                        self.tabs.setCurrentIndex((self.wheel, self.start).index(t))
                        e.ignore()
                        return
        self.wheel._preview_timer.stop()
        self.start.stop_workers()
        e.accept()

    def state(self):
        st = self.wheel.state()
        st.update(visible=self.isVisible(), title=self.windowTitle(), tab=TABS[self.tabs.currentIndex()],
                  start=self.start.state())
        return st
