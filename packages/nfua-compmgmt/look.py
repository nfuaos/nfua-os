"""Sizes, font and style sheet (started from the Services app's look.py, the same MMC look, so the
console frame matches the snap-ins it hosts). Qt's own scaling is off (model B of
nfua_common.scale): every size is a 100 % design size times the desktop scale; text is the ui font
role at 12 px x scale, drawn 1:1 in device pixels without smoothing (nfua_common.qt.crisp). Colours:
nfua_common.theme (DARK / LIGHT) plus the console's own roles, one value per mode."""

from nfua_common import theme
from nfua_common.qt import crisp, marks

# Light is modelled on the classic Computer Management console (mmc): white panes, grey bars, the light-blue
# Actions pane headers, the Extended tab's link colour. Dark follows the shell's dark app look.
OVERRIDES = {
    "dark": {"tree": "#191919", "tree_text": "#ffffff", "pane_head": "#2b2b2b", "pane_head_text": "#ffffff",
             "pane_head_line": "#3c3c3c", "action_text": "#ffffff", "action_hover": "#3a3a3a",
             "tree_sel": theme.DARK["accent"], "tree_sel_text": "#ffffff", "header_line": "#636363",
             "tb_hover_border": "#5a5a5a", "title_bg": "#2b2b2b", "box_head": "#2b2b2b",
             "glyph": "#e6e6e6", "glyph_dim": "#8a8a8a", "paper": "#2b2b2b", "paper_line": "#9a9a9a",
             "folder": "#e8b84a", "folder_dark": "#b88a22", "blue": "#4cc2ff", "green": "#3fae49",
             "red": "#e81123", "running": "#4cc2ff", "disabled_text": "#8a8a8a", "error_text": "#ff6b6b",
             "link": "#4cc2ff", "gear": "#a8b4c0", "gear_dark": "#6c7a88", "shield": "#e8b84a",
             "screen": "#2b6cb0", "screen_glow": "#7fb8f0", "case": "#9aa6b2", "case_dark": "#4b5662",
             "disk": "#b8c0c8", "disk_dark": "#59636d", "person": "#4c8fd6", "person_dark": "#24588f",
             "chart": "#3fae49", "notice": "#2b2b2b", "notice_border": "#4a4a4a"},
    "light": {"tree": "#ffffff", "tree_text": "#000000", "pane_head": "#dde8f3", "pane_head_text": "#000000",
              "pane_head_line": "#b9cfe6", "action_text": "#000000", "action_hover": "#e5f3ff",
              "tree_sel": "#cce8ff", "tree_sel_text": "#000000", "header_line": "#d7d7d7",
              "tb_hover_border": "#99d1ff", "title_bg": "#f0f0f0", "box_head": "#e9eef4",
              "glyph": "#3c3c3c", "glyph_dim": "#9a9a9a", "paper": "#ffffff", "paper_line": "#7a7a7a",
              "folder": "#f2c94c", "folder_dark": "#c99a1e", "blue": "#0063b1", "green": "#2e9a38",
              "red": "#d70f1f", "running": "#0063b1", "disabled_text": "#6d6d6d", "error_text": "#c50f1f",
              "link": "#0066cc", "gear": "#8a96a3", "gear_dark": "#4d5966", "shield": "#d39b12",
              "screen": "#1f6fc5", "screen_glow": "#9fd0ff", "case": "#8f9aa6", "case_dark": "#4d5966",
              "disk": "#c9d0d7", "disk_dark": "#5f6a75", "person": "#2f7ed8", "person_dark": "#1b4f8a",
              "chart": "#2e9a38", "notice": "#ffffff", "notice_border": "#d7d7d7"},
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
        sm = theme.scaled(self.s)                  # check boxes and radio buttons: the shared accent form (0.1.21)
        base += theme.indicator_qss(C, sm, **marks.for_sheet(C, sm["indicator"]))
        d = dict(C, px1=max(1, px(1)), px2=px(2), px3=px(3), px4=px(4), px6=px(6), px8=px(8),
                 item_h=px(19), big=px(15), sb_h=px(22), mb=px(7), field_pad="%dpx %dpx" % (px(2), px(4)),
                 tab_pad="%dpx %dpx" % (px(3), px(8)), head_h=px(22))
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
QTreeWidget#nav, QTreeWidget#list, QTreeWidget#members { background:%(tree)s; color:%(tree_text)s; border:none; outline:0;
    alternate-background-color:%(tree)s; }
QTreeWidget#nav::item, QTreeWidget#list::item, QTreeWidget#members::item { min-height:%(item_h)dpx; border:none; padding:0 %(px2)dpx; }
QTreeWidget#nav::item:hover, QTreeWidget#list::item:hover, QTreeWidget#members::item:hover { background:%(hover_list)s; }
QTreeWidget#nav::item:selected:active, QTreeWidget#list::item:selected:active, QTreeWidget#members::item:selected:active {
    background:%(tree_sel)s; color:%(tree_sel_text)s; }
QTreeWidget#nav::item:selected:!active, QTreeWidget#list::item:selected:!active, QTreeWidget#members::item:selected:!active {
    background:%(selected_inactive)s; color:%(tree_text)s; }
QHeaderView { background:%(tree)s; }
QHeaderView::section { background:%(tree)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(field_pad)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(disabled_text)s; }
QLabel#paneTitle { background:%(title_bg)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(px3)dpx %(px6)dpx; font-weight:bold; }
QLabel#boxHead { background:%(box_head)s; padding:%(px3)dpx %(px6)dpx; font-weight:bold; border:%(px1)dpx solid %(line)s; }
QLabel#dim { color:%(text_dim)s; }
QLabel#error { color:%(error_text)s; }
QWidget#actionsPane { background:%(tree)s; }
QLabel#actionsTitle { background:%(window)s; color:%(text)s; font-weight:bold; padding:%(px3)dpx %(px6)dpx;
    border-bottom:%(px1)dpx solid %(line)s; }
QToolButton#sectionHead { background:%(pane_head)s; color:%(pane_head_text)s; font-weight:bold; text-align:left;
    border:none; border-bottom:%(px1)dpx solid %(pane_head_line)s; padding:%(px3)dpx %(px6)dpx; }
QToolButton#action { background:transparent; color:%(action_text)s; border:%(px1)dpx solid transparent; text-align:left;
    padding:%(px2)dpx %(px6)dpx %(px2)dpx %(px8)dpx; }
QToolButton#action:hover { background:%(action_hover)s; border-color:%(tb_hover_border)s; }
QToolButton#action:disabled { color:%(disabled_text)s; }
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
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(border)s; margin-top:%(px8)dpx; padding-top:%(px8)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(px8)dpx; padding:0 %(px3)dpx; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QTimeEdit, QDateEdit, QListWidget {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; padding:%(field_pad)s; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QTimeEdit:hover, QDateEdit:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QTimeEdit:focus, QDateEdit:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QTimeEdit:disabled, QDateEdit:disabled {
    color:%(disabled_text)s; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QCheckBox:disabled, QRadioButton:disabled { color:%(disabled_text)s; }
QPushButton:default { border:%(px2)dpx solid %(accent)s; }
QPushButton#sectionHead { background:%(pane_head)s; color:%(pane_head_text)s; font-weight:bold; text-align:left;
    border:none; border-bottom:%(px1)dpx solid %(pane_head_line)s; padding:%(px3)dpx %(px6)dpx; min-height:0; }
QPushButton#sectionHead:hover { background:%(action_hover)s; }
QFrame#rule { background:%(line)s; }
QWidget#extended { background:%(tree)s; border-right:%(px1)dpx solid %(line)s; }
QLabel#extName { color:%(tree_text)s; font-weight:bold; font-size:%(big)dpx; }
QLabel#extLink { color:%(link)s; }
QLabel#extText { color:%(tree_text)s; }
QLabel#protected { color:%(text)s; background:%(box_head)s; border:%(px1)dpx solid %(shield)s; padding:%(px4)dpx %(px6)dpx; }
QTabBar#viewTabs::tab { background:%(window)s; color:%(text_dim)s; border:%(px1)dpx solid %(border)s; border-top:none;
    padding:%(px2)dpx %(px8)dpx; margin-right:-%(px1)dpx; }
QTabBar#viewTabs::tab:selected { background:%(tree)s; color:%(text)s; }
QLabel#paneHead { background:%(title_bg)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(px3)dpx %(px6)dpx; }
QProgressBar { background:%(field)s; border:%(px1)dpx solid %(field_border)s; height:%(px8)dpx; }
QProgressBar::chunk { background:%(green)s; }
QWidget#snapinHost, QWidget#page, QWidget#notice { background:%(tree)s; }
QWidget#statusbar, QStatusBar { background:%(window)s; color:%(text_dim)s; border-top:%(px1)dpx solid %(line)s; }
QLabel#noticeTitle { color:%(tree_text)s; font-size:%(big)dpx; }
QLabel#noticeText { color:%(tree_text)s; }
QLabel#counter { color:%(tree_text)s; font-size:%(big)dpx; font-weight:bold; }
QLabel#counterName { color:%(text_dim)s; }
QPushButton#link { color:%(link)s; background:transparent; border:none; text-align:left; padding:%(px2)dpx 0; min-height:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(disabled_text)s; }
QTreeWidget#nav::item:disabled, QTreeWidget#list::item:disabled { color:%(disabled_text)s; }
""" % d
