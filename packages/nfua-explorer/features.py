"""Optional features, and the switch between the simple and the full edition.

Every feature added on top of the original explorer has a key here.  The simple
edition turns all of them off, which gives back the explorer exactly as it was;
the full edition turns all of them on.  Single features can be switched in
View > Features..., which is how a feature is tried out on its own."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

import look

# key, name, what it does, group
FEATURES = [
    ("tabs", "Tabs", "Several folders in one window: Ctrl+T, middle-click a folder, Ctrl+Tab", "Browsing"),
    ("split", "Split view", "Two folders side by side (F3); copy or move to the other side", "Browsing"),
    ("info_panel", "Details pane", "Preview and details of the selected item on the right (Alt+P)", "Browsing"),
    ("terminal", "Terminal panel", "A terminal under the files that follows the folder (F4)", "Browsing"),
    ("zoom", "Zoom", "Ctrl+mouse wheel changes icon size; zoom slider in the status bar", "Browsing"),
    ("typeahead", "Type-ahead", "Typing a name selects it and shows what was typed", "Browsing"),
    ("rubberband", "Box selection in Details", "Drag a box from empty space to select rows", "Browsing"),
    ("expand_folders", "Expandable folders", "Arrows in Details view open sub-folders in place", "Browsing"),
    ("recent", "Recent files", "Recently used files and folders in Quick access", "Browsing"),
    ("fast_start", "Fast start", "Stays loaded in the background (also from login) with a window ready, "
     "so it opens instantly", "Browsing"),
    ("global_view", "View tab sets the default", "View and Sort by in the View tab apply to every folder you "
     "haven't set yourself; right-click and column headers set one folder", "Browsing"),
    ("session", "Remember open folders", "Reopen the last tabs and folders when started without a folder",
     "Browsing"),
    ("undo", "Undo / Redo", "Ctrl+Z / Ctrl+Y for move, copy, rename, delete, new items", "Files"),
    ("recycle_bin", "Recycle Bin", "Browse deleted files, restore them or empty the bin", "Files"),
    ("archives", "Archives", "Extract zip, 7z, rar, tar and more; compress to zip, 7z or tar.gz", "Files"),
    ("link_duplicate", "Duplicate and links", "Duplicate here (Ctrl+D) and Create link in the menus", "Files"),
    ("copy_move_menu", "Copy to / Move to menus", "Recent destinations and the other pane in the menus",
     "Files"),
    ("batch_rename", "Batch rename", "F2 on several items: numbered names or find and replace", "Files"),
    ("job_queue", "Copy queue", "Copies run one after another in one progress window", "Files"),
    ("iso_mount", "Mount images", "Mount and unmount ISO and IMG files", "Files"),
    ("service_menus", "Extra actions", "Right-click actions from action files (~/.local/share/kio/servicemenus)", "Files"),
    ("permissions", "Permissions", "Edit read, write and run rights in Properties", "Properties"),
    ("media_info", "Media details", "Length, resolution, codecs and tags in Properties and the details pane",
     "Properties"),
    ("checksums", "Checksums", "MD5, SHA-1 and SHA-256 in Properties", "Properties"),
    ("folder_sizes", "Folder sizes", "Size of folders in the Details view, counted in the background",
     "Properties"),
    ("tags", "Tags and ratings", "Tags and star ratings (shared with Dolphin), with Details columns",
     "Properties"),
    ("live_search", "Search while typing", "Typing in the search box searches this folder and all folders "
     "inside it at once (no Enter needed)", "Search"),
    ("content_search", "Search in contents", "Search also finds text inside files", "Search"),
    ("index_search", "Indexed search", "Folders that the shell's Search has indexed are searched at once from its "
     "index; other folders are searched the usual way", "Search"),
    ("search_filters", "Search filters", "Search tab: kind, date modified and size", "Search"),
    ("saved_searches", "Saved searches", "Keep a search in the navigation pane", "Search"),
    ("network", "Network", "Find PCs and shares on the network, open smb:// and sftp:// addresses",
     "Places"),
    ("sidebar_edit", "Edit navigation pane", "Rename pins, add separators, hide drives", "Places"),
    ("selection_mode", "Selection mode", "A bar for selecting with the mouse only (Space)", "Places"),
    ("menu_order", "Arrange menus and Properties", "Drag the blocks of right-click menus and of the "
     "Properties window into your own order", "Places"),
]

KEYS = [f[0] for f in FEATURES]


def on(cfg, key):
    """Every feature is always on: there is only the full edition now (2026-11-11).
    The switches were removed after the simple and the full edition measured the same."""
    return key in KEYS


def edition(cfg):
    """'simple' when nothing is on, 'full' when everything is, else 'custom'."""
    n = sum(1 for k in KEYS if on(cfg, k))
    return "simple" if n == 0 else ("full" if n == len(KEYS) else "custom")


def set_all(cfg, value):
    cfg["features"] = {k: bool(value) for k in KEYS}


class FeaturesDialog(QDialog):
    """Check boxes for every feature, with Simple / Full buttons."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Features")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.boxes = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        intro = QLabel("The simple edition is the explorer without any of these. "
                       "Switch single features on to try them one by one.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 6, 8, 6)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        row, group = 0, None
        for key, name, desc, grp in FEATURES:
            if grp != group:
                group = grp
                head = QLabel(grp)
                look.styled(head, "color:%(link)s; font-weight:bold; padding-top:8px;")
                grid.addWidget(head, row, 0, 1, 2)
                row += 1
            box = QCheckBox(name)
            box.setChecked(on(cfg, key))
            box.setToolTip(desc)
            lab = QLabel(desc)
            look.styled(lab, "color:%(note)s;")
            grid.addWidget(box, row, 0)
            grid.addWidget(lab, row, 1)
            self.boxes[key] = box
            row += 1
        area = QScrollArea()
        area.setWidget(inner)
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setMinimumHeight(420)
        lay.addWidget(area, 1)
        btns = QHBoxLayout()
        simple = QPushButton("Simple edition")
        full = QPushButton("Full edition")
        simple.clicked.connect(lambda: [b.setChecked(False) for b in self.boxes.values()])
        full.clicked.connect(lambda: [b.setChecked(True) for b in self.boxes.values()])
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for b in (simple, full):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)
        self.resize(720, 560)

    def values(self):
        return {k: b.isChecked() for k, b in self.boxes.items()}
