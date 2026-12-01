"""Colours and the style sheet (dark / light; model A: Qt scales, lengths in logical pixels)."""
from nfua_common import paths, theme

from . import spinlook

OWN = {
    "dark": {"tile": "#2b2b2b", "tile_hover": "#353535", "tile_sel": "#0f3d61", "tile_sel_border": "#0078d7",
             "panel": "#202020", "side": "#1b1b1b", "banner": "#3b3214", "banner_text": "#ffe08a",
             "warn": "#ffb454", "err": "#ff6b5b", "good": "#6ccb5f", "user": "#4cc2ff", "stand_in": "#8a8a8a",
             "third": "#ffb454", "none": "#5d5d5d"},
    "light": {"tile": "#ffffff", "tile_hover": "#e5f1fb", "tile_sel": "#cce4f7", "tile_sel_border": "#0078d7",
              "panel": "#ffffff", "side": "#f3f3f3", "banner": "#fff4ce", "banner_text": "#5c4400",
              "warn": "#9d5d00", "err": "#c42b1c", "good": "#0f7b0f", "user": "#005fb8", "stand_in": "#767676",
              "third": "#9d5d00", "none": "#b0b0b0"},
}
# the two backgrounds every preview is drawn on (the real light and dark window colours)
PREVIEW_BG = {"light": theme.LIGHT["window"], "dark": theme.DARK["window"]}
PREVIEW_FG = {"light": theme.LIGHT["text"], "dark": theme.DARK["text"]}
MODE = {"now": "dark"}
C = {}
STATE_COLOUR = {"user": "user", "assigned": "good", "current": "good", "thirdparty": "third",
                "fallback": "stand_in", "none": "none"}


def table(mode):
    light = mode == "light"
    return dict(theme.LIGHT if light else theme.DARK, **OWN["light" if light else "dark"])


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))
    return C


use("dark")


def mark_files():
    """The tick / radio dot pictures of the library's accent form (logical size: Qt scales, the
    @2x twins serve the 200 % screen). Drawing needs a QGuiApplication; without one: no pictures
    (a ticked box is still filled with the accent colour)."""
    from PyQt6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        return {}
    from nfua_common.qt import marks
    return marks.for_sheet(C, theme.METRICS["indicator"])


def qss(spin=True, indicators=True):
    """The whole sheet. Check boxes and radio buttons: the library's accent form (an unticked box
    has a border in box_border and box_hover under the pointer; a ticked one is filled with the
    accent colour and has a white tick); indicators=False = Qt's own (the "before" picture)."""
    base = theme.style_sheet(font=None, light=MODE["now"] == "light", indicators=indicators,
                             **(mark_files() if indicators else {}))
    return base + """
QMainWindow, QWidget#central, QDialog { background:%(window)s; color:%(text)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; }
QMenuBar::item { background:transparent; padding:2px 7px; }
QMenuBar::item:selected { background:%(hover)s; }
QTreeWidget#areas { background:%(side)s; color:%(text)s; border:none; outline:0; }
QTreeWidget#areas::item { padding:3px 2px; }
QTreeWidget#areas::item:selected { background:%(selected)s; color:%(text)s; }
QListView#grid { background:%(window)s; border:none; outline:0; }
QScrollArea#detailScroll, QWidget#detail { background:%(panel)s; border:none; }
QLabel { color:%(text)s; background:transparent; }
QLabel#dim, QLabel#where { color:%(text_dim)s; }
QLabel#title { font-weight:bold; }
QLabel#banner { background:%(banner)s; color:%(banner_text)s; padding:6px 10px; }
QLineEdit, QComboBox { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s; padding:2px 5px; }
QLineEdit:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color:%(text_disabled)s; border-color:%(line)s; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; selection-background-color:%(accent)s; }
QListWidget#messages { background:%(panel)s; color:%(text)s; border:1px solid %(border)s; }
QListView#folderIcons { background:%(field)s; color:%(text)s; border:1px solid %(border)s; }
QCheckBox { color:%(text)s; }
QPushButton:default { border:2px solid %(accent)s; }
QTabWidget#pages::pane { border:none; border-top:1px solid %(line)s; background:%(window)s; }
QTabBar::tab { background:%(window)s; color:%(text)s; padding:7px 18px; border:1px solid transparent; border-bottom:none; }
QTabBar::tab:selected { background:%(panel)s; border-color:%(line)s; font-weight:bold; }
QTabBar::tab:hover:!selected { background:%(hover)s; }
QFrame#themeStrip { background:%(panel)s; border:1px solid %(border)s; border-radius:6px; }
QGroupBox { border:1px solid %(line)s; border-radius:6px; margin-top:8px; padding-top:8px; }
QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; color:%(text)s; }
QListWidget#presetList, QTreeWidget#presetParts { background:%(panel)s; color:%(text)s; border:1px solid %(border)s; border-radius:4px; }
QTreeWidget, QHeaderView::section { color:%(text)s; }
QSlider::groove:horizontal { height:4px; background:%(line)s; }
QSlider::handle:horizontal { background:%(accent)s; width:12px; margin:-5px 0; }
QSpinBox { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s; padding:2px 4px; }
QHeaderView::section { background:%(window)s; border:none; border-bottom:1px solid %(line)s; padding:2px 6px; }
""" % C + (spin_css() if spin else "")


def spin_css():
    """Clear up / down buttons on every number box (spinlook; Qt scales: logical sizes, @2x arrows)."""
    return spinlook.spin_css(C, scale=1, folder=paths.cache_dir("studio", "arrows"))
