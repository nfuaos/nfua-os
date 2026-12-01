"""Sizes, font and style sheet. Qt's own scaling is off (model B of nfua_common.scale): every size
is a base size at 100 % times the desktop scale; text is Arial 12 px x scale, drawn 1:1 in
device pixels without smoothing. Colours: nfua_common.theme (DARK / LIGHT) plus the app's own
roles, one value per mode. The console (lusrmgr.msc) part uses the Services console's look; the
Control Panel part uses the classic Control Panel look (white page, blue links, dark-blue
heading). Taken from the Firewall's look.py (2026-11-16) and extended for the account tiles,
the red warnings and the netplwiz dialog."""

from nfua_common import theme
from nfua_common.qt import crisp, marks

OVERRIDES = {
    "dark": {"tree": "#191919", "tree_text": "#ffffff", "pane_head": "#2b2b2b", "pane_head_text": "#ffffff",
             "pane_head_line": "#3c3c3c", "action_text": "#ffffff", "action_hover": "#3a3a3a",
             "tree_sel": theme.DARK["accent"], "tree_sel_text": "#ffffff", "header_line": "#636363",
             "tb_hover_border": "#5a5a5a", "title_bg": "#2b2b2b", "box_head": "#2b2b2b",
             "glyph": "#e6e6e6", "glyph_dim": "#8a8a8a", "paper": "#2b2b2b", "paper_line": "#9a9a9a",
             "blue": "#4cc2ff", "green": "#3fae49", "red": "#e81123", "yellow": "#f7b500",
             "disabled_text": "#8a8a8a", "error_text": "#ff6b6b", "link": "#4cc2ff", "link_hover": "#99ebff",
             "shield_blue": "#3a7bd5", "shield_gold": "#e8b84a", "brick": "#b5562e", "brick_line": "#6e2f15",
             "globe": "#2f8fd8", "globe_land": "#58b04a",
             # Control Panel
             "cp_page": "#1f1f1f", "cp_nav": "#1f1f1f", "cp_nav_line": "#333333", "cp_head": "#9fc8ff",
             "cp_text": "#ffffff", "cp_dim": "#b8b8b8", "cp_section": "#2b2b2b", "cp_section_line": "#454545",
             "cp_on_bar": "#1f3b24", "cp_off_bar": "#4a1f22", "cp_on_edge": "#3fae49", "cp_off_edge": "#e81123",
             "cp_warn_bg": "#3a2023", "cp_warn_line": "#e81123", "cp_addr": "#2b2b2b", "cp_addr_line": "#454545",
             "cp_busy_bg": "#2b3a4a", "cp_busy_line": "#3a7bd5", "row_alt": "#232323",
             "tile": "#2b2b2b", "tile_line": "#454545", "tile_hover": "#323d48", "tile_hover_line": "#3a7bd5",
             "red_bg": "#3a2023", "red_line": "#e81123", "red_text": "#ff8a8a", "silhouette_bg": "#7a7a7a"},
    "light": {"tree": "#ffffff", "tree_text": "#000000", "pane_head": "#dde8f3", "pane_head_text": "#000000",
              "pane_head_line": "#b9cfe6", "action_text": "#000000", "action_hover": "#e5f3ff",
              "tree_sel": "#cce8ff", "tree_sel_text": "#000000", "header_line": "#d7d7d7",
              "tb_hover_border": "#99d1ff", "title_bg": "#f0f0f0", "box_head": "#e9eef4",
              "glyph": "#3c3c3c", "glyph_dim": "#9a9a9a", "paper": "#ffffff", "paper_line": "#7a7a7a",
              "blue": "#0063b1", "green": "#2e9a38", "red": "#d70f1f", "yellow": "#d39b12",
              "disabled_text": "#6d6d6d", "error_text": "#c50f1f", "link": "#0066cc", "link_hover": "#3399ff",
              "shield_blue": "#2a62c9", "shield_gold": "#f2c94c", "brick": "#c4602f", "brick_line": "#7a3418",
              "globe": "#2f8fd8", "globe_land": "#4ea53d",
              "cp_page": "#ffffff", "cp_nav": "#ffffff", "cp_nav_line": "#e5e5e5", "cp_head": "#1e3287",
              "cp_text": "#000000", "cp_dim": "#575757", "cp_section": "#ffffff", "cp_section_line": "#c5d5e6",
              "cp_on_bar": "#e6f2e1", "cp_off_bar": "#f8e1e1", "cp_on_edge": "#2e9a38", "cp_off_edge": "#d70f1f",
              "cp_warn_bg": "#fdf1f1", "cp_warn_line": "#d70f1f", "cp_addr": "#ffffff", "cp_addr_line": "#d9d9d9",
              "cp_busy_bg": "#e5f1fb", "cp_busy_line": "#2a62c9", "row_alt": "#f7f9fc",
              "tile": "#ffffff", "tile_line": "#d9d9d9", "tile_hover": "#e5f3fb", "tile_hover_line": "#70c0e7",
              "red_bg": "#fdf1f1", "red_line": "#d70f1f", "red_text": "#a80000", "silhouette_bg": "#7a7a7a"},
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
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m)
        sm = theme.scaled(self.s)
        base += theme.indicator_qss(C, sm, **marks.for_sheet(C, sm["indicator"]))
        d = dict(C, px1=max(1, px(1)), px2=px(2), px3=px(3), px4=px(4), px6=px(6), px8=px(8), px10=px(10),
                 px12=px(12), px16=px(16), px20=px(20), item_h=px(19), big=px(15), h1=px(19), h2=px(14),
                 mb=px(7), field_pad="%dpx %dpx" % (px(2), px(4)), tab_pad="%dpx %dpx" % (px(3), px(8)),
                 head_h=px(22), edge=px(4))
        return base + """
QMainWindow, QWidget#central, QWidget#middle { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(px2)dpx; }
QMenuBar::item { background:transparent; padding:%(px2)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QMenuBar::item:pressed { background:%(hover_list)s; }
QMenu::item:default { font-weight:bold; }
QToolBar { background:%(window)s; border:none; border-bottom:%(px1)dpx solid %(line)s; spacing:0; padding:%(px2)dpx; }
QToolBar::separator { background:%(line)s; width:%(px1)dpx; margin:%(px2)dpx %(px2)dpx; }
QToolButton { background:transparent; border:%(px1)dpx solid transparent; padding:%(px2)dpx; color:%(text)s; }
QToolButton:hover { background:%(button_hover)s; border-color:%(tb_hover_border)s; }
QToolButton:pressed { background:%(pressed)s; }
QToolButton:disabled { color:%(disabled_text)s; }
QSplitter::handle { background:%(line)s; }
QTreeWidget#nav, QTreeWidget#rules, QTreeWidget#apps, QTreeWidget#listeners, QTreeWidget#monitor {
    background:%(tree)s; color:%(tree_text)s; border:none; outline:0; alternate-background-color:%(row_alt)s; }
QTreeWidget#nav::item, QTreeWidget#rules::item, QTreeWidget#apps::item, QTreeWidget#listeners::item,
QTreeWidget#monitor::item { min-height:%(item_h)dpx; border:none; padding:0 %(px2)dpx; }
QTreeWidget#nav::item:hover, QTreeWidget#rules::item:hover, QTreeWidget#apps::item:hover,
QTreeWidget#listeners::item:hover, QTreeWidget#monitor::item:hover { background:%(hover_list)s; }
QTreeWidget#nav::item:selected:active, QTreeWidget#rules::item:selected:active, QTreeWidget#apps::item:selected:active,
QTreeWidget#listeners::item:selected:active, QTreeWidget#monitor::item:selected:active {
    background:%(tree_sel)s; color:%(tree_sel_text)s; }
QTreeWidget#nav::item:selected:!active, QTreeWidget#rules::item:selected:!active, QTreeWidget#apps::item:selected:!active,
QTreeWidget#listeners::item:selected:!active, QTreeWidget#monitor::item:selected:!active {
    background:%(selected_inactive)s; color:%(tree_text)s; }
QTreeWidget#apps, QTreeWidget#listeners { border:%(px1)dpx solid %(border)s; }
QHeaderView { background:%(tree)s; }
QHeaderView::section { background:%(tree)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(field_pad)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QLabel#paneTitle { background:%(title_bg)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(px3)dpx %(px6)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; }
QLabel#error { color:%(error_text)s; }
QWidget#actionsPane { background:%(tree)s; }
QLabel#actionsTitle { background:%(window)s; color:%(text)s; font-weight:bold; padding:%(px3)dpx %(px6)dpx;
    border-bottom:%(px1)dpx solid %(line)s; }
QToolButton#action { background:transparent; color:%(action_text)s; border:%(px1)dpx solid transparent; text-align:left;
    padding:%(px2)dpx %(px6)dpx %(px2)dpx %(px8)dpx; }
QToolButton#action:hover { background:%(action_hover)s; border-color:%(tb_hover_border)s; }
QToolButton#action:disabled { color:%(disabled_text)s; }
QPushButton#sectionHead { background:%(pane_head)s; color:%(pane_head_text)s; font-weight:bold; text-align:left;
    border:none; border-bottom:%(px1)dpx solid %(pane_head_line)s; padding:%(px3)dpx %(px6)dpx; min-height:0; }
QPushButton#sectionHead:hover { background:%(action_hover)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(dialog)s; }
QTabBar::tab { background:%(dialog_strip)s; color:%(text_dim)s; border:%(px1)dpx solid %(border)s;
    padding:%(tab_pad)s; margin-right:-%(px1)dpx; }
QTabBar::tab:selected { background:%(dialog)s; color:%(text)s; border-bottom-color:%(dialog)s; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QWidget#page { background:%(dialog)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QWidget#strip { background:%(dialog_strip)s; border-top:%(px1)dpx solid %(dialog_strip_line)s; }
QWidget#steps { background:%(dialog_strip)s; border-right:%(px1)dpx solid %(line)s; }
QLabel#step { color:%(text_dim)s; padding:%(px3)dpx %(px8)dpx; }
QLabel#stepNow { color:%(text)s; font-weight:bold; padding:%(px3)dpx %(px8)dpx; }
QLabel#wizTitle { font-size:%(head_h)dpx; padding:%(px4)dpx 0; }
QWidget#wizHead { background:%(dialog)s; border-bottom:%(px1)dpx solid %(line)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(border)s; margin-top:%(px8)dpx; padding-top:%(px8)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(px8)dpx; padding:0 %(px3)dpx; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QListWidget {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; padding:%(field_pad)s; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color:%(disabled_text)s; }
QPlainTextEdit#ruleset { font-family:monospace; }
QLabel[cmd="true"] { color:%(text_dim)s; font-family:"DejaVu Sans Mono", monospace; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QCheckBox, QRadioButton { color:%(text)s; background:transparent; }
QCheckBox:disabled, QRadioButton:disabled { color:%(disabled_text)s; }
QPushButton:default { border:%(px2)dpx solid %(accent)s; }
QFrame#rule { background:%(line)s; }
QWidget#overview { background:%(tree)s; }
QLabel#ovHead { color:%(tree_text)s; font-weight:bold; font-size:%(h2)dpx; }
QLabel#ovText { color:%(tree_text)s; }
QLabel#ovLink { color:%(link)s; }
QWidget#ovBox { background:%(tree)s; border:%(px1)dpx solid %(line)s; }
QLabel#ovBoxHead { background:%(box_head)s; color:%(tree_text)s; font-weight:bold; padding:%(px3)dpx %(px6)dpx; }

/* ---- Control Panel ---- */
QWidget#cpWindow, QWidget#cpBody { background:%(cp_page)s; }
QWidget#cpAddress { background:%(cp_addr)s; border-bottom:%(px1)dpx solid %(cp_addr_line)s; }
QLabel#crumb { color:%(cp_text)s; padding:0 %(px2)dpx; }
QLineEdit#cpSearch { min-width:%(px16)dpx; }
QWidget#cpNav { background:%(cp_nav)s; border-right:%(px1)dpx solid %(cp_nav_line)s; }
QWidget#cpPage { background:%(cp_page)s; }
QLabel#cpH1 { color:%(cp_head)s; font-size:%(h1)dpx; }
QLabel#cpH2 { color:%(cp_text)s; font-weight:bold; }
QLabel#cpText, QLabel#cpValue { color:%(cp_text)s; }
QLabel#cpDim, QLabel#cpKey { color:%(cp_dim)s; }
QLabel#cpLink, QLabel#navLink, QLabel#navHome { color:%(link)s; }
QLabel#navHome { padding-bottom:%(px6)dpx; }
QWidget#cpSection { background:%(cp_section)s; border:%(px1)dpx solid %(cp_section_line)s; }
QWidget#cpBarOn { background:%(cp_on_bar)s; border-left:%(edge)dpx solid %(cp_on_edge)s; }
QWidget#cpBarOff { background:%(cp_off_bar)s; border-left:%(edge)dpx solid %(cp_off_edge)s; }
QLabel#cpBarTitle { color:%(cp_text)s; font-weight:bold; font-size:%(h2)dpx; }
QLabel#cpBarState { color:%(cp_text)s; }
QPushButton[cpExpand="true"] { background:transparent; border:none; color:%(cp_text)s; padding:%(px2)dpx %(px6)dpx; min-height:0; }
QPushButton[cpExpand="true"]:hover { color:%(link)s; }
QLabel#fwState { color:%(cp_text)s; font-weight:bold; font-size:%(h2)dpx; }
QLabel#fwWarn { color:%(error_text)s; }
QFrame#quickTile { background:%(cp_section)s; border:%(px1)dpx solid %(cp_section_line)s; }
QFrame#quickTile:hover, QFrame#quickTile:focus { background:%(action_hover)s; border-color:%(tb_hover_border)s; }
QLabel#tileTitle { color:%(link)s; font-weight:bold; }
QWidget#netBar { background:%(cp_section)s; border:%(px1)dpx solid %(cp_section_line)s; }
QWidget#netBarOff { background:%(cp_off_bar)s; border:%(px1)dpx solid %(cp_section_line)s; }
QWidget#fwCardOn { background:%(cp_section)s; border:%(px1)dpx solid %(cp_section_line)s;
    border-left:%(edge)dpx solid %(cp_on_edge)s; }
QWidget#fwCardOff { background:%(cp_section)s; border:%(px1)dpx solid %(cp_section_line)s;
    border-left:%(edge)dpx solid %(cp_off_edge)s; }
QWidget#cpWarn { background:%(cp_warn_bg)s; border:%(px1)dpx solid %(cp_warn_line)s; }
QWidget#cpBusy { background:%(cp_busy_bg)s; border-bottom:%(px1)dpx solid %(cp_busy_line)s; }
QLabel#cpBusyText { color:%(cp_text)s; }
QWidget#cpSettingsBox { background:%(cp_page)s; }
QScrollArea#cpScroll { background:%(cp_page)s; border:none; }
QScrollArea#cpScroll > QWidget > QWidget { background:%(cp_page)s; }

/* ---- User Accounts ---- */
QLabel#tileName { color:%(cp_text)s; font-weight:bold; font-size:%(h2)dpx; }
QLabel#tileLine { color:%(cp_dim)s; }
QWidget#tile { background:%(tile)s; border:%(px1)dpx solid %(tile_line)s; }
QWidget#tile[hover="true"] { background:%(tile_hover)s; border-color:%(tile_hover_line)s; }
QWidget#plainTile { background:transparent; }
QWidget#redBox { background:%(red_bg)s; border:%(px1)dpx solid %(red_line)s; }
QLabel#redText { color:%(cp_text)s; }
QLabel#redHead { color:%(red_text)s; font-weight:bold; }
QLabel#blockText { color:%(cp_text)s; }
QWidget#blockBox { background:%(tile)s; border:%(px1)dpx solid %(tile_line)s; }
QWidget#infoBox { background:%(cp_busy_bg)s; border:%(px1)dpx solid %(cp_busy_line)s; }
QLabel#fieldLabel { color:%(cp_text)s; }
QLabel#fieldError { color:%(error_text)s; }
QLabel#greyLink { color:%(disabled_text)s; }
QWidget#buttonsRow { background:transparent; }
QListWidget#netUsers, QTreeWidget#netUsers, QTreeWidget#lusers, QTreeWidget#lgroups, QListWidget#members {
    background:%(tree)s; color:%(tree_text)s; border:%(px1)dpx solid %(border)s; outline:0; }
QTreeWidget#netUsers::item, QTreeWidget#lusers::item, QTreeWidget#lgroups::item { min-height:%(item_h)dpx; padding:0 %(px2)dpx; }
QTreeWidget#netUsers::item:selected:active, QTreeWidget#lusers::item:selected:active,
QTreeWidget#lgroups::item:selected:active, QListWidget#members::item:selected:active {
    background:%(tree_sel)s; color:%(tree_sel_text)s; }
QTreeWidget#netUsers::item:selected:!active, QTreeWidget#lusers::item:selected:!active,
QTreeWidget#lgroups::item:selected:!active, QListWidget#members::item:selected:!active {
    background:%(selected_inactive)s; color:%(tree_text)s; }
""" % d
