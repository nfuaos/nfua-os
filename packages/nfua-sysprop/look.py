"""Sizes, font and style sheet. Qt's own scaling is off (model B of nfua_common.scale): every size
is a design size at 100 % times the desktop scale; text is the shell's UI font (nfua_common.fonts role
"ui") 12 px x scale, drawn 1:1 in
device pixels. Colours: nfua_common.theme (DARK / LIGHT) plus the dialog's own roles, one value
per mode. Classic System Properties: grey dialog, white tab page (dark: #2b2b2b), group boxes."""

from nfua_common import fonts, theme
from nfua_common.qt import crisp, marks

OVERRIDES = {
    "dark": {"page": "#2b2b2b", "page_text": "#ffffff", "group_line": "#5a5a5a", "glyph": "#e6e6e6",
             "glyph_dim": "#8a8a8a", "bezel_line": "#8a8a8a", "paper": "#2b2b2b", "screen": "#3a7bd5", "red": "#e81123", "yellow": "#f7b500",
             "blue": "#4cc2ff", "green": "#3fae49", "disabled_text": "#8a8a8a", "error_text": "#ff6b6b",
             "warn_bg": "#3a2023", "warn_line": "#e81123", "warn_head": "#c50f1f", "warn_head_text": "#ffffff",
             "note_bg": "#2b3a4a", "note_line": "#3a7bd5", "shield_blue": "#3a7bd5", "shield_gold": "#e8b84a",
             "table": "#191919", "table_text": "#ffffff", "table_sel": theme.DARK["accent"], "table_sel_text": "#ffffff",
             "header_line": "#636363", "row_dim": "#8a8a8a", "mono": "#d0d0d0", "diff_add": "#7ee787",
             "diff_del": "#ff7b72"},
    "light": {"page": "#ffffff", "page_text": "#000000", "group_line": "#dcdcdc", "glyph": "#3c3c3c",
              "glyph_dim": "#9a9a9a", "bezel_line": "#2b2b2b", "paper": "#ffffff", "screen": "#2a62c9", "red": "#d70f1f", "yellow": "#d39b12",
              "blue": "#0063b1", "green": "#2e9a38", "disabled_text": "#6d6d6d", "error_text": "#c50f1f",
              "warn_bg": "#fdf1f1", "warn_line": "#d70f1f", "warn_head": "#c50f1f", "warn_head_text": "#ffffff",
              "note_bg": "#e5f1fb", "note_line": "#2a62c9", "shield_blue": "#2a62c9", "shield_gold": "#f2c94c",
              "table": "#ffffff", "table_text": "#000000", "table_sel": "#cce8ff", "table_sel_text": "#000000",
              "header_line": "#d7d7d7", "row_dim": "#6d6d6d", "mono": "#202020", "diff_add": "#116329",
              "diff_del": "#a40e26"},
}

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
    def __init__(self, s):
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
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(2), px(8)),
                  "button_min": (px(75) - 2 * px(8), px(17))})
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m)
        sm = theme.scaled(self.s)
        base += theme.indicator_qss(C, sm, **marks.for_sheet(C, sm["indicator"]))
        d = dict(C, px1=max(1, px(1)), px2=px(2), px3=px(3), px4=px(4), px6=px(6), px8=px(8), px10=px(10),
                 px12=px(12), item_h=px(17), field_pad="%dpx %dpx" % (px(2), px(3)), tab_pad="%dpx %dpx" % (px(3), px(6)),
                 group_top=px(7), big=px(15), mono_family=fonts.family("mono") or "monospace")
        return base + """
QDialog, QWidget#dialogBody { background:%(dialog)s; color:%(text)s; }
QWidget#strip { background:%(dialog)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(page)s; }
QWidget#tabPage { background:%(page)s; }
QTabBar::tab { background:%(dialog)s; color:%(text)s; border:%(px1)dpx solid %(border)s; border-bottom:none;
    padding:%(tab_pad)s; margin-right:-%(px1)dpx; margin-top:%(px2)dpx; }
QTabBar::tab:selected { background:%(page)s; margin-top:0; padding-bottom:%(px4)dpx; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(group_line)s; margin-top:%(group_top)dpx;
    padding:%(px8)dpx %(px6)dpx %(px6)dpx %(px6)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(px6)dpx; padding:0 %(px2)dpx; }
QGroupBox:disabled { color:%(disabled_text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QLabel#dim { color:%(text_dim)s; }
QLabel#warnText { color:%(error_text)s; }
QLabel#link { color:%(link)s; }
QLabel#link:disabled { color:%(disabled_text)s; }
QLabel#mono, QPlainTextEdit#mono { font-family:"%(mono_family)s", monospace; color:%(mono)s; }
QLabel#title { font-size:%(big)dpx; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; padding:%(field_pad)s; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color:%(disabled_text)s; border-color:%(button_border_disabled)s; }
QLineEdit[readOnly="true"] { background:%(dialog)s; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QTreeWidget, QListWidget { background:%(table)s; color:%(table_text)s; border:%(px1)dpx solid %(field_border)s;
    outline:0; }
QTreeWidget:disabled, QListWidget:disabled { color:%(disabled_text)s; }
QTreeWidget::item, QListWidget::item { min-height:%(item_h)dpx; border:none; padding:0 %(px2)dpx; }
QTreeWidget::item:hover, QListWidget::item:hover { background:%(hover_list)s; }
QTreeWidget::item:selected:active, QListWidget::item:selected:active { background:%(table_sel)s; color:%(table_sel_text)s; }
QTreeWidget::item:selected:!active, QListWidget::item:selected:!active { background:%(selected_inactive)s; color:%(table_text)s; }
QHeaderView { background:%(table)s; }
QHeaderView::section { background:%(table)s; color:%(text)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(header_line)s; padding:%(field_pad)s; }
QCheckBox, QRadioButton { color:%(text)s; background:transparent; }
QCheckBox:disabled, QRadioButton:disabled { color:%(disabled_text)s; }
QPushButton:default { border:%(px2)dpx solid %(accent)s; }
QFrame#rule { background:%(group_line)s; }
QWidget#warnHead { background:%(warn_head)s; }
QLabel#warnHeadText { color:%(warn_head_text)s; font-weight:bold; font-size:%(big)dpx; }
QWidget#warnBox { background:%(warn_bg)s; border:%(px1)dpx solid %(warn_line)s; }
QWidget#noteBox { background:%(note_bg)s; border:%(px1)dpx solid %(note_line)s; }
QPlainTextEdit#diff { font-family:"%(mono_family)s", monospace; }
QPushButton[link="true"] { border:none; background:transparent; color:%(link)s; padding:0; text-align:left; min-height:0; }
QPushButton[link="true"]:hover { text-decoration:underline; }
QPushButton[link="true"]:disabled { color:%(disabled_text)s; }
""" % d
