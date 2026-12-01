"""Sizes, font and style sheet. Qt's own scaling is off (model B of nfua_common.scale): every
size below is a design size at 100 % multiplied by the desktop scale, text is the UI font at 9 pt
(12 px at 100 %) drawn 1:1 in device pixels without smoothing."""

import os

from nfua_common import theme
from nfua_common.qt import crisp

import icons

# The app's own roles, a value per mode (light: white
# tree, grey toolbar and menu bar). Glyph and chevron colours live here too (icons.py).
OVERRIDES = {
    "dark": {"tree": "#191919", "tree_text": "#ffffff", "disabled_text": "#6d6d6d",
             "tree_sel": theme.DARK["accent"], "tree_sel_text": "#ffffff",
             "tb_hover_border": "#5a5a5a", "header_line": "#636363",
             "chevron": "#b8b8b8", "glyph": "#e6e6e6", "glyph_off": "#6d6d6d",
             "glyph_blue": "#4cc2ff", "glyph_blue_off": "#5a5a5a", "glyph_paper": "#2b2b2b",
             "glyph_paper_off": "#202020", "glyph_box": "#3a3f45", "glyph_green": "#3fae49",
             "glyph_red": "#e81123", "glyph_grey": "#9a9a9a", "glyph_grey_off": "#4a4a4a",
             "glyph_mark": "#202020", "warn_red": "#ff7a7a",
             "usb_ink": "#c5cad1"},
    "light": {"tree": "#ffffff", "tree_text": "#000000", "disabled_text": "#6d6d6d",
              "tree_sel": "#cce8ff", "tree_sel_text": "#000000",
              "tb_hover_border": "#99d1ff", "header_line": "#d7d7d7",
              "chevron": "#5f5f5f", "glyph": "#3c3c3c", "glyph_off": "#a6a6a6",
              "glyph_blue": "#0063b1", "glyph_blue_off": "#b4b4b4", "glyph_paper": "#ffffff",
              "glyph_paper_off": "#f4f4f4", "glyph_box": "#dfe3e8", "glyph_green": "#2e9a38",
              "glyph_red": "#e81123", "glyph_grey": "#7a7a7a", "glyph_grey_off": "#c8c8c8",
              "glyph_mark": "#ffffff", "warn_red": "#c42b1c",
              "usb_ink": "#3a3f45"},
}

MODE = {"now": "dark"}
C = {}                       # the table in force; changed in place by use(mode)


def table(mode):
    return dict(theme.LIGHT if mode == "light" else theme.DARK, **OVERRIDES[mode])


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

    def branch_images(self):
        from nfua_common import paths
        cache = paths.cache_dir("devmgr", "img-%d" % self.px(16))
        os.makedirs(cache, exist_ok=True)
        out = {}
        for name, open_ in (("closed", False), ("open", True)):
            # one file per mode: Qt caches style sheet images by their url
            p = os.path.join(cache, "branch-%s-%s.png" % (name, MODE["now"]))
            icons.chevron_png(p, self.px(16), open_, C["chevron"])
            out[name] = p
        return out

    def qss(self):
        px = self.px
        b = self.branch_images()
        m = dict(theme.METRICS)
        m.update({"scrollbar": px(17), "scroll_handle_min": px(24),
                  "menu_row_pad": (px(4), px(34), px(4), px(32)),
                  "menu_separator_margin": (px(3), 0, px(3), px(30)),
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        from nfua_common.qt import marks
        m.setdefault("indicator", theme.scaled(self.s)["indicator"])
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), closed=b["closed"], open=b["open"],
                 item_h=px(18), indent=px(19), tab_pad="%dpx %dpx" % (px(3), px(8)),
                 field_pad="%dpx %dpx" % (px(2), px(4)), sb_h=px(22), tb=px(2), mb=px(7))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(tb)dpx; }
QMenuBar::item { background:transparent; padding:%(tb)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QMenuBar::item:pressed { background:%(hover_list)s; }
QMenu::item:default { font-weight:bold; }
QToolBar { background:%(window)s; border:none; border-bottom:%(px1)dpx solid %(line)s; spacing:0; padding:%(tb)dpx; }
QToolBar::separator { background:%(line)s; width:%(px1)dpx; margin:%(tb)dpx %(tb)dpx; }
QToolButton { background:transparent; border:%(px1)dpx solid transparent; padding:%(tb)dpx; }
QToolButton:hover { background:%(button_hover)s; border-color:%(tb_hover_border)s; }
QToolButton:pressed { background:%(pressed)s; }
QTreeWidget#devices { background:%(tree)s; color:%(tree_text)s; border:none; outline:0;
    selection-background-color:%(selected)s; }
QTreeWidget#devices::item { min-height:%(item_h)dpx; border:none; padding:0 %(tb)dpx; }
QTreeWidget#devices::item:hover { background:%(hover_list)s; }
QTreeWidget#devices::item:selected:active { background:%(tree_sel)s; color:%(tree_sel_text)s; }
QTreeWidget#devices::item:selected:!active { background:%(selected_inactive)s; }
QTreeView::branch { background:transparent; }
QTreeView::branch:has-children:closed { image:url(%(closed)s); }
QTreeView::branch:has-children:open { image:url(%(open)s); }
QStatusBar { background:%(window)s; color:%(text_dim)s; border-top:%(px1)dpx solid %(line)s; min-height:%(sb_h)dpx; }
QStatusBar::item { border:none; }
QDialog { background:%(dialog_strip)s; color:%(text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(dialog)s; }
QTabBar::tab { background:%(dialog_strip)s; color:%(text_dim)s; border:%(px1)dpx solid %(border)s;
    padding:%(tab_pad)s; margin-right:-%(px1)dpx; }
QTabBar::tab:selected { background:%(dialog)s; color:%(text)s; border-bottom-color:%(dialog)s; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QWidget#page { background:%(dialog)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(border)s; margin-top:%(indent)dpx; padding-top:%(tb)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(indent)dpx; padding:0 %(tb)dpx; }
QPlainTextEdit, QListWidget, QTreeWidget#table, QComboBox {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; outline:0; }
QComboBox { padding:%(field_pad)s; border-color:%(field_border)s; }
QComboBox:hover { border-color:%(field_border_hover)s; }
QComboBox:focus { border-color:%(field_border_focus)s; }
QComboBox::drop-down { border:none; width:%(indent)dpx; }
QComboBox::down-arrow { image:url(%(open)s); width:%(indent)dpx; height:%(indent)dpx; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QListWidget::item { padding:%(px1)dpx %(tb)dpx; }
QHeaderView::section { background:%(dialog)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(field_pad)s; }
QPushButton:default { border:%(tb)dpx solid %(accent)s; }
QFrame#rule { background:%(line)s; }
""" % d
