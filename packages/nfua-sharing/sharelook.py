"""The sharing app's look (named sharelook so it never meets the Explorer's look.py in one process).
Sizes, font and style sheet. Qt's own scaling is off in this app's windows (model B of
nfua_common.scale): every size is a 100 % UI size times the desktop scale; text is Arial
12 px x scale drawn 1:1 in device pixels. Inside the Explorer (model A: Qt scales) the Sharing
page is built with Look(1.0) and takes the host's style sheet.
Colours: nfua_common.theme (DARK / LIGHT) plus the app's own roles, one value per mode."""

import sharenames as N
N.use_library()

from nfua_common import theme  # noqa: E402
from nfua_common.qt import crisp, marks  # noqa: E402

OVERRIDES = {
    "dark": {"page": "#202020", "frame": "#2b2b2b", "group_line": "#535353", "head": "#9fc8ff",
             "link": "#4cc2ff", "link_hover": "#99ebff", "disabled_text": "#8a8a8a", "error_text": "#ff6b6b",
             "dim": "#b8b8b8", "warn_bg": "#3a2023", "warn_line": "#e81123", "warn_text": "#ffffff",
             "info_bg": "#3a3320", "info_line": "#f7b500", "ok_bg": "#1f3b24", "ok_line": "#3fae49",
             "table": "#191919", "table_head": "#2b2b2b", "row_sel": "#0078d7", "row_sel_text": "#ffffff",
             "folder": "#e8b84a", "folder_dark": "#b88a22", "folder_back": "#c99a2e",
             "person": "#9fc8ff", "person_dark": "#4a7fb8", "shield_blue": "#3a7bd5", "shield_gold": "#e8b84a",
             "cp_page": "#1f1f1f", "cp_head": "#9fc8ff", "cp_text": "#ffffff", "cp_dim": "#b8b8b8",
             "cp_addr": "#2b2b2b", "cp_addr_line": "#454545", "cp_section_line": "#454545",
             "cp_note": "#9a9a9a", "cp_strip": "#2b2b2b", "glyph": "#e6e6e6"},
    "light": {"page": "#ffffff", "frame": "#f0f0f0", "group_line": "#dcdcdc", "head": "#1e3287",
              "link": "#0066cc", "link_hover": "#3399ff", "disabled_text": "#6d6d6d", "error_text": "#c50f1f",
              "dim": "#575757", "warn_bg": "#fdf1f1", "warn_line": "#d70f1f", "warn_text": "#000000",
              "info_bg": "#fff8e1", "info_line": "#d39b12", "ok_bg": "#e6f2e1", "ok_line": "#2e9a38",
              "table": "#ffffff", "table_head": "#ffffff", "row_sel": "#cce8ff", "row_sel_text": "#000000",
              "folder": "#f2c94c", "folder_dark": "#c99a1e", "folder_back": "#dcae32",
              "person": "#5b8fd6", "person_dark": "#2a5ba8", "shield_blue": "#2a62c9", "shield_gold": "#f2c94c",
              "cp_page": "#ffffff", "cp_head": "#1e3287", "cp_text": "#000000", "cp_dim": "#575757",
              "cp_addr": "#ffffff", "cp_addr_line": "#d9d9d9", "cp_section_line": "#c5d5e6",
              "cp_note": "#6d6d6d", "cp_strip": "#f0f0f0", "glyph": "#3c3c3c"},
}

ARROWS = """
QComboBox { padding-right:%(arrow_w)dpx; }
QComboBox::drop-down { subcontrol-origin:padding; subcontrol-position:top right; width:%(arrow_w)dpx; border:none; }
QComboBox::down-arrow { image:url(%(down)s); width:%(px10)dpx; height:%(px10)dpx; }
QComboBox::down-arrow:disabled { image:url(%(down_off)s); }
QSpinBox { padding-right:%(spin_w)dpx; }
QSpinBox::up-button, QSpinBox::down-button { subcontrol-origin:border; width:%(spin_w)dpx; border:none; background:transparent; }
QSpinBox::up-button { subcontrol-position:top right; }
QSpinBox::down-button { subcontrol-position:bottom right; }
QSpinBox::up-arrow { image:url(%(up)s); width:%(px8)dpx; height:%(px8)dpx; }
QSpinBox::down-arrow { image:url(%(down)s); width:%(px8)dpx; height:%(px8)dpx; }
QSpinBox::up-arrow:disabled { image:url(%(up_off)s); }
QSpinBox::down-arrow:disabled { image:url(%(down_off)s); }
"""

MODE = {"now": "dark"}
C = {}


def table(mode):
    return dict(theme.LIGHT if mode == "light" else theme.DARK, **OVERRIDES["light" if mode == "light" else "dark"])


def use(mode):
    mode = "light" if mode == "light" else "dark"
    MODE["now"] = mode
    C.clear()
    C.update(table(mode))
    return C


use("dark")


class Look:
    def __init__(self, s=1.0):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = dict(theme.METRICS)
        m.update({"scrollbar": px(17), "scroll_handle_min": px(24),
                  "menu_row_pad": (px(4), px(34), px(4), px(32)),
                  "menu_separator_margin": (px(3), 0, px(3), px(30)),
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m)
        sm = theme.scaled(self.s)
        base += theme.indicator_qss(C, sm, **marks.for_sheet(C, sm["indicator"]))
        d = dict(C, px1=max(1, px(1)), px2=px(2), px3=px(3), px4=px(4), px6=px(6), px8=px(8), px10=px(10),
                 px12=px(12), px16=px(16), item_h=px(20), h1=px(16), h2=px(14), big=px(15),
                 field_pad="%dpx %dpx" % (px(2), px(4)), tab_pad="%dpx %dpx" % (px(3), px(8)), edge=px(4))
        import icons
        n = px(9)
        d.update(arrow_w=px(17), spin_w=px(16),
                 down=icons.arrow_file("down", C["text"], n), up=icons.arrow_file("up", C["text"], n),
                 down_off=icons.arrow_file("down", C["disabled_text"], n),
                 up_off=icons.arrow_file("up", C["disabled_text"], n))
        return base + SHEET % d + ARROWS % d


SHEET = """
QDialog, QWidget#window { background:%(frame)s; color:%(text)s; }
QWidget#page, QWidget#wizard { background:%(page)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QLabel#head { color:%(head)s; font-size:%(h1)dpx; }
QLabel#dim, QLabel#note { color:%(dim)s; }
QLabel#error { color:%(error_text)s; }
QLabel#link { color:%(link)s; }
QLabel#link:disabled { color:%(disabled_text)s; }
QLabel#bold { font-weight:bold; }
QWidget#strip { background:%(frame)s; border-top:%(px1)dpx solid %(dialog_strip_line)s; }
QWidget#warn { background:%(warn_bg)s; border:%(px1)dpx solid %(warn_line)s; }
QWidget#warn QLabel { color:%(warn_text)s; }
QWidget#info { background:%(info_bg)s; border:%(px1)dpx solid %(info_line)s; }
QWidget#okbar { background:%(ok_bg)s; border:%(px1)dpx solid %(ok_line)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(group_line)s; margin-top:%(px8)dpx; padding-top:%(px8)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(px8)dpx; padding:0 %(px3)dpx; }
QGroupBox:disabled { color:%(disabled_text)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(page)s; }
QTabBar::tab { background:%(frame)s; color:%(text_dim)s; border:%(px1)dpx solid %(border)s; padding:%(tab_pad)s;
    margin-right:-%(px1)dpx; }
QTabBar::tab:selected { background:%(page)s; color:%(text)s; border-bottom-color:%(page)s; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QListWidget {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; padding:%(field_pad)s; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color:%(disabled_text)s;
    border-color:%(button_border_disabled)s; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QCheckBox, QRadioButton { color:%(text)s; background:transparent; }
QCheckBox:disabled, QRadioButton:disabled { color:%(disabled_text)s; }
QPushButton:default { border:%(px2)dpx solid %(accent)s; }
QTreeWidget, QListWidget#people { background:%(table)s; color:%(text)s; border:%(px1)dpx solid %(border)s; outline:0; }
QTreeWidget::item, QListWidget#people::item { min-height:%(item_h)dpx; border:none; padding:0 %(px2)dpx; }
QTreeWidget::item:hover, QListWidget#people::item:hover { background:%(hover_list)s; }
QTreeWidget::item:selected, QListWidget#people::item:selected { background:%(row_sel)s; color:%(row_sel_text)s; }
QHeaderView { background:%(table_head)s; }
QHeaderView::section { background:%(table_head)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(group_line)s; border-bottom:%(px1)dpx solid %(group_line)s; padding:%(field_pad)s; }
QToolButton#level { background:transparent; color:%(text)s; border:%(px1)dpx solid transparent; padding:0 %(px4)dpx;
    text-align:left; }
QToolButton#level:hover { background:%(button_hover)s; border-color:%(border)s; }
QToolButton#level::menu-indicator { image:none; width:0; }
QPushButton#cmdlink { background:transparent; border:%(px1)dpx solid transparent; text-align:left;
    padding:%(px6)dpx %(px8)dpx; color:%(head)s; font-size:%(big)dpx; }
QPushButton#cmdlink:hover { background:%(button_hover)s; border-color:%(border)s; }
QLabel#cmdnote { color:%(dim)s; }
/* ---- Control Panel page ---- */
QWidget#cpWindow, QWidget#cpBody, QScrollArea#cpScroll, QScrollArea#cpScroll > QWidget > QWidget { background:%(cp_page)s; }
QScrollArea#cpScroll { border:none; }
QWidget#cpAddress { background:%(cp_addr)s; border-bottom:%(px1)dpx solid %(cp_addr_line)s; }
QLabel#crumb { color:%(cp_text)s; padding:0 %(px2)dpx; }
QLabel#cpH1 { color:%(cp_head)s; font-size:%(h1)dpx; }
QLabel#cpH2 { color:%(cp_text)s; font-weight:bold; }
QLabel#cpText { color:%(cp_text)s; }
QLabel#cpNote { color:%(cp_note)s; }
QPushButton#cpProfile { background:transparent; color:%(cp_text)s; border:none; border-bottom:%(px1)dpx solid %(cp_section_line)s;
    text-align:left; font-size:%(h2)dpx; padding:%(px4)dpx %(px2)dpx; min-height:0; }
QPushButton#cpProfile:hover { color:%(link)s; }
QWidget#cpRule { background:%(cp_section_line)s; }
QWidget#cpStrip { background:%(cp_strip)s; border-top:%(px1)dpx solid %(cp_addr_line)s; }
"""
