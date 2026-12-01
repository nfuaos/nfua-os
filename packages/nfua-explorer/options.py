"""Folder Options ("File Explorer Options"): General, View and Search tabs.

Only settings the Explorer really has are on it.  Every check box is one key of hooks.KEYS
(or a plain setting of the config), and OK / Apply hand the changed keys to the caller's
`apply` (explorer.apply_settings), the same path a click in the ribbon or
"run.py --set" takes, so every open window follows at once.  Opened by View > Options and
from outside with "run.py --options [general|view|search]" (README "Folder Options")."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QRadioButton, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget)

import core
import hooks

TABS = ("general", "view", "search")
TAB_TITLES = {"general": "General", "view": "View", "search": "Search"}

# View tab, Advanced settings: (key, text, checked means the value is ...)
ADVANCED = [
    ("Files and Folders", [
        ("folders_first", "Keep folders on top when sorting", True),
        ("folder_previews", "Show a picture of the contents on folder icons", True),
        ("show_ext", "Hide extensions for known file types", False),
        ("hide_empty_drives", "Hide empty drives", False),
    ]),
    ("Navigation pane", [
        ("nav_visible", "Show the navigation pane", True),
    ]),
]
HIDDEN_KEY = "show_hidden"         # the two radio buttons "Hidden files and folders"
GENERAL_KEYS = ("confirm_trash", "autoscroll", "double_click_up")
VIEW_KEYS = tuple(k for _g, rows in ADVANCED for k, _t, _v in rows) + (HIDDEN_KEY,)
SEARCH_KEYS = ("index_search",)


def tab_of(word):
    """'general' / 'view' / 'search' (any case, also the tab's number 1..3), or None."""
    w = (word or "general").strip().lower()
    if w.isdigit() and 1 <= int(w) <= len(TABS):
        return TABS[int(w) - 1]
    return w if w in TABS else None


def current(cfg, key):
    """The value in force: the config's own value, or the default when it has none or a broken one."""
    if key in hooks.KEYS:
        return hooks.settings_of({key: cfg[key]} if key in cfg else {}, {key: hooks.KEYS[key]})[key]
    return bool(cfg.get(key, core.DEFAULTS.get(key, False)))


class OptionsDialog(QDialog):
    """apply(changes): take {key: value} and make it so (save + every window follows).
    clear_history(), reset_folders(): the two buttons that act at once.
    apply_to_folders(): None when there is no folder to take the view from (opened from outside)."""

    def __init__(self, cfg, tab="general", apply=None, clear_history=None, reset_folders=None,
                 apply_to_folders=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._apply = apply or (lambda changes: None)
        self._loading = False
        self.base = {}                   # the values as loaded or last applied
        self._radio_rows = []
        self.setWindowTitle("Folder Options")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.boxes = {}                  # key -> (QCheckBox | QTreeWidgetItem, checked means)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._general(clear_history), "General")
        self.tabs.addTab(self._view(reset_folders, apply_to_folders), "View")
        self.tabs.addTab(self._search(), "Search")
        lay.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.cancel = QPushButton("Cancel")
        self.apply_btn = QPushButton("Apply")
        for b in (self.ok, self.cancel, self.apply_btn):
            b.setMinimumWidth(75)
            row.addWidget(b)
        lay.addLayout(row)
        self.ok.clicked.connect(self._ok)
        self.cancel.clicked.connect(self.reject)
        self.apply_btn.clicked.connect(self.apply)
        self.load()
        self.show_tab(tab)
        self.resize(420, 500)

    # ------------------------------------------------------------ the three pages
    def _general(self, clear_history):
        page = QWidget()
        lay = QVBoxLayout(page)
        box = QGroupBox("Files")
        bl = QVBoxLayout(box)
        self._check(bl, "confirm_trash", "Ask before moving items to the Recycle Bin")
        lay.addWidget(box)
        box = QGroupBox("Mouse")
        bl = QVBoxLayout(box)
        self._check(bl, "autoscroll", "Middle click starts autoscroll")
        self._check(bl, "double_click_up", "Double-click empty space to go up a folder")
        lay.addWidget(box)
        box = QGroupBox("Privacy")
        bl = QHBoxLayout(box)
        bl.addWidget(QLabel("Clear File Explorer history"), 1)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setEnabled(clear_history is not None)
        if clear_history is not None:
            self.clear_btn.clicked.connect(lambda: (clear_history(), self.clear_btn.setEnabled(False)))
        bl.addWidget(self.clear_btn)
        lay.addWidget(box)
        lay.addStretch(1)
        lay.addLayout(self._restore_row(GENERAL_KEYS))
        return page

    def _view(self, reset_folders, apply_to_folders):
        page = QWidget()
        lay = QVBoxLayout(page)
        box = QGroupBox("Folder views")
        bl = QVBoxLayout(box)
        text = QLabel("You can apply this view (such as Details or Icons) to all folders.")
        text.setWordWrap(True)
        bl.addWidget(text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.apply_folders_btn = QPushButton("Apply to Folders")
        self.apply_folders_btn.setEnabled(apply_to_folders is not None)
        if apply_to_folders is not None:
            self.apply_folders_btn.clicked.connect(apply_to_folders)
        self.reset_folders_btn = QPushButton("Reset Folders")
        self.reset_folders_btn.setEnabled(reset_folders is not None)
        if reset_folders is not None:
            self.reset_folders_btn.clicked.connect(lambda: self._reset_folders(reset_folders))
        row.addWidget(self.apply_folders_btn)
        row.addWidget(self.reset_folders_btn)
        bl.addLayout(row)
        lay.addWidget(box)
        lay.addWidget(QLabel("Advanced settings:"))
        tree = self.tree = QTreeWidget()
        # the application sheet's "QTreeView::item { padding-left:2px }" (navigation pane, Details)
        # makes Qt leave out the tick box of checkable rows: no item padding in this tree
        tree.setStyleSheet("QTreeView::item { padding-left:0px; }")
        tree.setHeaderHidden(True)
        tree.setRootIsDecorated(False)
        tree.setIndentation(14)
        for group, rows in ADVANCED:
            head = QTreeWidgetItem(tree, [group])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if group == "Files and Folders":
                hid = QTreeWidgetItem(head, ["Hidden files and folders"])
                hid.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.hidden_radio = {}     # real radio buttons in the rows
                self.hidden_group = QButtonGroup(self)
                for value, label in ((False, "Don't show hidden files, folders, or drives"),
                                     (True, "Show hidden files, folders, and drives")):
                    it = QTreeWidgetItem(hid, [""])
                    it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    rb = QRadioButton(label)
                    self.hidden_group.addButton(rb)
                    rb.toggled.connect(self._changed)
                    self.hidden_radio[value] = rb
                    self._radio_rows.append((it, rb))
            for key, label, means in rows:
                it = QTreeWidgetItem(head, [label])
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(0, Qt.CheckState.Unchecked)
                self.boxes[key] = (it, means)
        for it, rb in self._radio_rows:
            tree.setItemWidget(it, 0, rb)
        tree.expandAll()
        tree.itemChanged.connect(self._tree_changed)
        lay.addWidget(tree, 1)
        lay.addLayout(self._restore_row(VIEW_KEYS))
        return page

    def _search(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        box = QGroupBox("How to search")
        bl = QVBoxLayout(box)
        self._check(bl, "index_search", "Don't use the index when searching in file folders "
                    "(searches might take longer)", means=False)
        lay.addWidget(box)
        lay.addStretch(1)
        lay.addLayout(self._restore_row(SEARCH_KEYS))
        return page

    def _check(self, lay, key, text, means=True):
        b = QCheckBox(text)
        b.toggled.connect(self._changed)
        lay.addWidget(b)
        self.boxes[key] = (b, means)

    def _restore_row(self, keys):
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("Restore Defaults")
        b.clicked.connect(lambda: self.restore_defaults(keys))
        row.addWidget(b)
        return row

    # ------------------------------------------------------------ values
    def _set(self, key, value):
        if key == HIDDEN_KEY:
            self.hidden_radio[bool(value)].setChecked(True)
            return
        w, means = self.boxes[key]
        on = bool(value) == means
        if isinstance(w, QCheckBox):
            w.setChecked(on)
        else:
            w.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def values(self):
        """{key: value} as the dialog shows it now."""
        out = {}
        for key, (w, means) in self.boxes.items():
            on = w.isChecked() if isinstance(w, QCheckBox) else w.checkState(0) == Qt.CheckState.Checked
            out[key] = on == means
        out[HIDDEN_KEY] = self.hidden_radio[True].isChecked()
        return out

    def changes(self):
        """Only the keys changed in the dialog (a change made elsewhere meanwhile is kept)."""
        return {k: v for k, v in self.values().items() if v != self.base.get(k)}

    def load(self):
        """Show the values in force."""
        self.base = {key: current(self.cfg, key) for key in GENERAL_KEYS + VIEW_KEYS + SEARCH_KEYS}
        self._loading = True
        try:
            for key, value in self.base.items():
                self._set(key, value)
        finally:
            self._loading = False
        self._changed()

    def refresh(self):
        """A setting changed elsewhere (ribbon, Ctrl+H, run.py --set) while the dialog is open:
        show it, unless it was changed here and not applied yet."""
        shown = self.values()
        self._loading = True
        try:
            for key, was in list(self.base.items()):
                now = current(self.cfg, key)
                if shown[key] == was and now != was:
                    self.base[key] = now
                    self._set(key, now)
        finally:
            self._loading = False
        self._changed()

    def restore_defaults(self, keys):
        self._loading = True
        try:
            for key in keys:
                dflt = hooks.KEYS[key].default if key in hooks.KEYS else core.DEFAULTS.get(key, False)
                self._set(key, dflt)
        finally:
            self._loading = False
        self._changed()

    def _tree_changed(self, _item, _col):
        self._changed()

    def _changed(self, *_):
        if not getattr(self, "_loading", False):
            self.apply_btn.setEnabled(bool(self.changes()))

    # ------------------------------------------------------------ buttons
    def apply(self):
        ch = self.changes()
        if ch:
            self.base.update(ch)
            self._apply(ch)
        self.apply_btn.setEnabled(bool(self.changes()))
        return ch

    def _ok(self):
        self.apply()
        self.accept()

    def _reset_folders(self, reset_folders):
        r = QMessageBox.question(self, "Folder Views",
                                 "Do you want to reset all folders to their default view settings?\n\n"
                                 "Views remembered for single folders will be cleared.")
        if r == QMessageBox.StandardButton.Yes:
            reset_folders()

    def show_tab(self, tab):
        t = tab_of(tab) or "general"
        self.tabs.setCurrentIndex(TABS.index(t))

    def tab(self):
        return TABS[self.tabs.currentIndex()]
