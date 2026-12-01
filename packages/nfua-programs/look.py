"""Sizes, font and style sheet. Qt's own scaling is off (model B of nfua_common.scale): every
size is the classic size at 100 % multiplied by the desktop scale; text is the UI font drawn
1:1 in device pixels without smoothing. Colours come from nfua_common.theme: the app's
mode ("apps" key of the shell-wide dark/light switch) picks theme.DARK or theme.LIGHT plus the
app's own roles below, one value per mode. C is ONE dict changed in place by set_mode()."""

import os

import wire
from nfua_common import paths, theme
from nfua_common.qt import crisp, marks

import icons

OVERRIDES = {
    "dark": {"list_bg": "#191919", "header": "#202020", "header_line": "#636363", "row_hover": "#2f2f2f",
             "row_selected": "#094771", "row_selected_inactive": "#383838", "row_selected_text": "#ffffff",
             "cmd_hover": "#3a3a3a", "cmd_border": "#5a5a5a", "disabled_text": "#6d6d6d", "warn": "#ffd24c",
             "title_text": "#ffffff", "glyph": "#e6e6e6", "glyph_dim": "#5a5a5a", "glyph_faint": "#a6a6a6",
             "arrow": "#b8b8b8", "arrow_dim": "#6d6d6d"},
    # The classic light page: white list and panes, the blue-grey command bar,
    # the dark-blue page title, light-blue selection.
    "light": {"window": "#ffffff", "pane": "#ffffff", "list_bg": "#ffffff", "header": "#ffffff",
              "header_line": "#e5e5e5", "row_hover": "#e5f3ff", "row_selected": "#cce8ff",
              "row_selected_inactive": "#d9d9d9", "row_selected_text": "#000000",
              "bar": "#f1f5fb", "line": "#dae2ed", "cmd_hover": "#dcebfc", "cmd_border": "#7eb4ea",
              "pressed": "#c4ddf8", "disabled_text": "#6d6d6d", "warn": "#8a4b00", "title_text": "#1e3287",
              "glyph": "#3c3c3c", "glyph_dim": "#b4b4b4", "glyph_faint": "#6d6d6d",
              "arrow": "#606060", "arrow_dim": "#b4b4b4"},
}

C = {}
MODE = [None]


def table(mode):
    """The app's full colour table for a mode."""
    mode = "light" if mode == "light" else "dark"
    return dict(theme.LIGHT if mode == "light" else theme.DARK, **OVERRIDES[mode])


def set_mode(mode):
    mode = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(mode))
    MODE[0] = mode
    return C


set_mode("dark")


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def cache(self):
        return paths.cache_dir(wire.FILES, "img")

    def qss(self):
        px = self.px
        m = dict(theme.METRICS)
        m.update({"scrollbar": px(17), "scroll_handle_min": px(24),
                  "menu_row_pad": (px(4), px(34), px(4), px(32)),
                  "menu_separator_margin": (px(3), 0, px(3), px(30)),
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        # library check boxes / radio buttons (0.1.21 accent form) at this scale
        m.update({"indicator": px(13), "indicator_spacing": px(6)})
        mk = marks.for_sheet(C, m["indicator"], folder=os.path.join(self.cache(), "marks"))
        base = theme.style_sheet(font=None, light=MODE[0] == "light", metrics=m, indicators=True, **mk)
        d = dict(C, px1=max(1, px(1)), p2=px(2), p3=px(3), p4=px(4), p6=px(6), p8=px(8), p10=px(10), p12=px(12),
                 row=px(21), head=px(23), title=px(16), cmd_h=px(27), field_h=px(22), arrow=px(16),
                 down=icons.png_file("down", px(16), self.cache(), C["arrow"]).replace("\\", "/"),
                 down_dim=icons.png_file("down", px(16), self.cache(), C["arrow_dim"]).replace("\\", "/"),
                 chunk=px(8))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QWidget#navbar { background:%(window)s; }
QFrame#address { background:%(pane)s; border:%(px1)dpx solid %(border)s; }
QToolButton#crumb { color:%(text)s; background:transparent; border:%(px1)dpx solid transparent;
    padding:0 %(p3)dpx; min-height:%(field_h)dpx; }
QToolButton#crumb[live="true"]:hover, QToolButton#crumbsep:hover, QToolButton#addrbtn:hover {
    background:%(cmd_hover)s; border:%(px1)dpx solid %(cmd_border)s; }
QToolButton#crumbsep, QToolButton#addrbtn { background:transparent; border:%(px1)dpx solid transparent; padding:0; }
QFrame#address QLineEdit#addredit { background:%(pane)s; color:%(text)s; border:none; padding:0 %(p2)dpx;
    selection-background-color:%(accent)s; }
QToolButton#navrecent { background:transparent; border:none; padding:0; }
QToolButton#navrecent:hover:enabled { background:%(cmd_hover)s; }
QLineEdit#search { background:%(pane)s; color:%(text)s; border:%(px1)dpx solid %(border)s;
    padding:0 %(p6)dpx; selection-background-color:%(accent)s; min-height:%(field_h)dpx; }
QLineEdit#search:hover { border-color:%(field_border_hover)s; }
QLineEdit#search:focus { border-color:%(accent)s; }
QToolButton#nav { background:transparent; border:none; padding:%(p4)dpx; }
QToolButton#nav:hover:enabled { background:%(cmd_hover)s; }
QWidget#leftpane { background:%(window)s; }
QLabel#link { color:%(link)s; background:transparent; border:%(px1)dpx solid transparent; }
QLabel#link:hover { text-decoration:underline; }
QLabel#link:disabled { color:%(disabled_text)s; }
QLabel#link:focus { border:%(px1)dpx dotted %(text_dim)s; }
QLabel#title { color:%(title_text)s; background:transparent; font-size:%(title)dpx; }
QLabel#hint { color:%(text)s; background:transparent; }
QWidget#cmdbar { background:%(bar)s; border-top:%(px1)dpx solid %(line)s; border-bottom:%(px1)dpx solid %(line)s; }
QToolButton#cmd { background:transparent; color:%(text)s; border:%(px1)dpx solid transparent;
    padding:%(p3)dpx %(p8)dpx; min-height:%(arrow)dpx; }
QToolButton#cmd:hover:enabled { background:%(cmd_hover)s; border-color:%(cmd_border)s; }
QToolButton#cmd:pressed:enabled, QToolButton#cmd:open { background:%(pressed)s; }
QToolButton#cmd:disabled { color:%(disabled_text)s; }
QToolButton#cmd::menu-indicator { image:url(%(down)s); subcontrol-origin:padding;
    subcontrol-position:right center; width:%(arrow)dpx; height:%(arrow)dpx; }
QToolButton#cmd[popupMode="2"] { padding-right:%(p12)dpx; }
QTreeWidget#programs { background:%(list_bg)s; color:%(text)s; border:none; outline:0; }
QTreeWidget#programs::item { min-height:%(row)dpx; border:none; padding:0 %(p4)dpx; }
QTreeWidget#programs::item:hover { background:%(row_hover)s; }
QTreeWidget#programs::item:selected:active { background:%(row_selected)s; color:%(row_selected_text)s; }
QTreeWidget#programs::item:selected:!active { background:%(row_selected_inactive)s; color:%(row_selected_text)s; }
QHeaderView::section { background:%(header)s; color:%(text)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; padding:0 %(p6)dpx; min-height:%(head)dpx; }
QHeaderView::section:hover { background:%(cmd_hover)s; }
QHeaderView::down-arrow, QHeaderView::up-arrow { width:%(chunk)dpx; height:%(chunk)dpx; subcontrol-position:top center; }
QWidget#details { background:%(window)s; border-top:%(px1)dpx solid %(line)s; }
QLabel#dname { color:%(text)s; background:transparent; }
QLabel#dkey { color:%(text_dim)s; background:transparent; }
QLabel#dval { color:%(text)s; background:transparent; }
QLabel#dwarn { color:%(warn)s; background:transparent; }
QDialog { background:%(dialog)s; color:%(text)s; }
QWidget#strip { background:%(dialog_strip)s; border-top:%(px1)dpx solid %(dialog_strip_line)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#dlgmain { font-size:%(title)dpx; color:%(text)s; }
QLabel#dlgdim { color:%(text_dim)s; }
QLabel#dlgwarn { color:%(warn)s; }
QListWidget#dlglist, QPlainTextEdit#dlgout { background:%(field)s; color:%(field_text)s;
    border:%(px1)dpx solid %(border)s; outline:0; selection-background-color:%(accent)s; }
QListWidget#dlglist::item { padding:%(px1)dpx %(p4)dpx; }
QPushButton:default { border:%(p2)dpx solid %(accent)s; }
QPushButton#flat { background:transparent; border:none; color:%(link)s; padding:%(p2)dpx 0; text-align:left; }
QPushButton#flat:hover { text-decoration:underline; }
QProgressBar { background:%(field)s; border:%(px1)dpx solid %(border)s; min-height:%(p12)dpx; max-height:%(p12)dpx; }
QProgressBar::chunk { background:#06b025; }
""" % d
