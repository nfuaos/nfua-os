"""Sizes, font and style sheet. Qt's own scaling is off (model B of nfua_common.scale): every
size is the classic size at 100 % multiplied by the desktop scale; text is the UI font role at 9 pt (12 px at
100 %) drawn 1:1 in device pixels without smoothing. Colours per mode (dark / light)."""

import os

import wire  # noqa: F401
from nfua_common import theme
from nfua_common.qt import crisp

# The app's own roles. Light is the classic Disk Management (white lists, white partition
# boxes with a dark blue band, black band for unallocated space); dark is the same drawing in
# the shell's dark colours.
OVERRIDES = {
    "dark": {"list": "#191919", "list_text": "#ffffff", "disabled_text": "#6d6d6d",
             "list_sel": theme.DARK["accent"], "list_sel_text": "#ffffff",
             "header_line": "#636363", "tb_hover_border": "#5a5a5a",
             "map_bg": "#191919", "head_bg": "#2b2b2b", "head_line": "#4a4a4a",
             "part_bg": "#1f1f1f", "part_line": "#4a4a4a", "part_text": "#ffffff",
             "part_dim": "#c8c8c8", "band_primary": "#4f72e8", "band_free": "#000000",
             "band_line": "#8a8a8a", "hatch": "#8a8a8a", "focus": "#ffffff",
             "pie_used": "#3a96dd", "pie_free": "#d0d0d0", "pie_line": "#7a7a7a",
             "glyph": "#e6e6e6", "glyph_off": "#6d6d6d", "glyph_blue": "#4cc2ff",
             "glyph_blue_off": "#5a5a5a", "glyph_paper": "#2b2b2b", "glyph_paper_off": "#202020",
             "glyph_box": "#3a3f45", "lock": "#c8c8c8", "warn": "#fce100", "bad": "#ff99a4",
             "good": "#6ccb5f", "danger_band": "#9b1c1c", "danger_text": "#ffffff",
             "danger_sub": "#ffd9d9", "danger_body": "#2b2b2b", "danger_button": "#c42b1c"},
    "light": {"list": "#ffffff", "list_text": "#000000", "disabled_text": "#6d6d6d",
              "list_sel": "#cce8ff", "list_sel_text": "#000000",
              "header_line": "#d7d7d7", "tb_hover_border": "#99d1ff",
              "map_bg": "#ffffff", "head_bg": "#f0f0f0", "head_line": "#a0a0a0",
              "part_bg": "#ffffff", "part_line": "#a0a0a0", "part_text": "#000000",
              "part_dim": "#000000", "band_primary": "#00007f", "band_free": "#000000",
              "band_line": "#000000", "hatch": "#808080", "focus": "#000000",
              "pie_used": "#2a7fd4", "pie_free": "#e6e6e6", "pie_line": "#808080",
              "glyph": "#3c3c3c", "glyph_off": "#a6a6a6", "glyph_blue": "#0063b1",
              "glyph_blue_off": "#b4b4b4", "glyph_paper": "#ffffff", "glyph_paper_off": "#f4f4f4",
              "glyph_box": "#dfe3e8", "lock": "#5f5f5f", "warn": "#9d5d00", "bad": "#c42b1c",
              "good": "#0f7b0f", "danger_band": "#c42b1c", "danger_text": "#ffffff",
              "danger_sub": "#ffe5e5", "danger_body": "#f0f0f0", "danger_button": "#c42b1c"},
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

    def arrow_image(self):
        import icons
        from nfua_common import paths
        cache = paths.cache_dir("diskmgmt", "img-%d" % self.px(16))
        os.makedirs(cache, exist_ok=True)
        p = os.path.join(cache, "down-%s.png" % MODE["now"])
        icons.down_arrow_png(p, self.px(16), C["text_dim"])
        return p

    def qss(self):
        px = self.px
        m = dict(theme.METRICS)
        m.update({"scrollbar": px(17), "scroll_handle_min": px(24),
                  "menu_row_pad": (px(4), px(34), px(4), px(32)),
                  "menu_separator_margin": (px(3), 0, px(3), px(30)),
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        from nfua_common.qt import marks                 # the shell's blue accent check boxes / radios
        sc = theme.scaled(self.s)
        m.update({k: sc[k] for k in ("indicator", "indicator_spacing") if k in sc})
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), item_h=px(18), indent=px(19), down=self.arrow_image(),
                 tab_pad="%dpx %dpx" % (px(3), px(8)), field_pad="%dpx %dpx" % (px(2), px(4)),
                 sb_h=px(22), tb=px(2), mb=px(7), split=px(4))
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
QSplitter::handle { background:%(window)s; }
QSplitter::handle:vertical { height:%(split)dpx; }
QTreeWidget#volumes, QTreeWidget#disks { background:%(list)s; color:%(list_text)s; border:none; outline:0; }
QTreeWidget#volumes::item, QTreeWidget#disks::item { min-height:%(item_h)dpx; border:none; padding:0 %(tb)dpx; }
QTreeWidget#volumes::item:hover, QTreeWidget#disks::item:hover { background:%(hover_list)s; }
QTreeWidget#volumes::item:selected:active, QTreeWidget#disks::item:selected:active { background:%(list_sel)s; color:%(list_sel_text)s; }
QTreeWidget#volumes::item:selected:!active, QTreeWidget#disks::item:selected:!active { background:%(selected_inactive)s; color:%(list_text)s; }
QScrollArea#mapscroll { background:%(map_bg)s; border:none; }
QWidget#map { background:%(map_bg)s; }
QHeaderView { background:%(list)s; }
QHeaderView::section { background:%(list)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(field_pad)s; }
QStatusBar { background:%(window)s; color:%(text_dim)s; border-top:%(px1)dpx solid %(line)s; min-height:%(sb_h)dpx; }
QStatusBar::item { border:none; }
QStatusBar QLabel { color:%(text)s; }
QDialog { background:%(dialog_strip)s; color:%(text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QLabel#reason { color:%(text_dim)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(dialog)s; }
QTabBar::tab { background:%(dialog_strip)s; color:%(text_dim)s; border:%(px1)dpx solid %(border)s;
    padding:%(tab_pad)s; margin-right:-%(px1)dpx; }
QTabBar::tab:selected { background:%(dialog)s; color:%(text)s; border-bottom-color:%(dialog)s; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QWidget#page { background:%(dialog)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(border)s; margin-top:%(indent)dpx; padding-top:%(tb)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(indent)dpx; padding:0 %(tb)dpx; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; padding:%(field_pad)s; }
QLineEdit:read-only { background:%(dialog)s; }
QTreeWidget#table, QPlainTextEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; outline:0; }
QPushButton:default { border:%(tb)dpx solid %(accent)s; }
QFrame#rule { background:%(line)s; }
QFrame#dangerband { background:%(danger_band)s; }
QLabel#dangertitle { color:%(danger_text)s; font-weight:bold; }
QLabel#dangertext { color:%(danger_sub)s; }
QWidget#dangerbody { background:%(danger_body)s; }
QPushButton#dangerok:enabled { background:%(danger_button)s; color:#ffffff; border:%(px1)dpx solid %(danger_band)s; }
QListWidget#paths { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(border)s; }
QWizard, QWizardPage { background:%(dialog)s; color:%(text)s; }
""" % d
