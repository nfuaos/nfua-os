"""Sizes, font, colours and the style sheet. Qt's own scaling is off (model B of
nfua_common.scale): every size is a classic size at 100 % times the desktop scale; text is
Arial 12 px at 100 % drawn 1:1 in device pixels without smoothing. Dark by default; light
follows the shell's `apps` key, or the app's own three-state switch (Follow / Dark / Light)."""

import wire  # noqa: F401  (finds nfua_common first)
from nfua_common import theme
from nfua_common.qt import crisp, marks

import icons

# own roles, a value per mode (light = the classic Sound dialog: white list, grey body)
OVERRIDES = {
    "dark": {"list_bg": "#191919", "list_text": "#ffffff", "list_dim": "#a6a6a6",
             "row_sel": "#3d3d3d", "row_sel_border": "#777777", "row_hover": "#2b2b2b",
             "meter_off": "#3a3a3a", "meter_on": "#3fae49", "page": theme.DARK["dialog"],
             "note": "#a6a6a6", "tab_text_dim": "#c8c8c8"},
    "light": {"list_bg": "#ffffff", "list_text": "#000000", "list_dim": "#575757",
              "row_sel": "#cce8ff", "row_sel_border": "#99d1ff", "row_hover": "#e5f3ff",
              "meter_off": "#e1e1e1", "meter_on": "#2e9a38", "page": "#ffffff",
              "note": "#575757", "tab_text_dim": "#3c3c3c"},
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
        light = MODE["now"] == "light"
        m = theme.scaled(self.s)
        mk = marks.files(m["indicator"], C["field_text"])
        base = theme.style_sheet(font=None, light=light, scale=self.s, indicators=True, **mk)
        d = dict(C, px1=max(1, px(1)), tab_pad="%dpx %dpx" % (px(3), px(8)), field_pad="%dpx %dpx" % (px(2), px(4)),
                 chev=icons.chevron_file(px(16), C["text"]), r=px(3), gb=px(9), gbt=px(8), sl_h=px(4), sl_hw=px(8), sl_hh=px(20))
        return base + """
QDialog, QWidget#root { background:%(dialog)s; color:%(text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(text_disabled)s; }
QLabel#note { color:%(note)s; }
QTabWidget::pane { border:%(px1)dpx solid %(border)s; top:-%(px1)dpx; background:%(page)s; }
QTabBar::tab { background:%(dialog)s; color:%(tab_text_dim)s; border:%(px1)dpx solid %(border)s;
    padding:%(tab_pad)s; margin-right:-%(px1)dpx; }
QTabBar::tab:selected { background:%(page)s; color:%(text)s; border-bottom-color:%(page)s; }
QTabBar::tab:hover:!selected { background:%(button_hover)s; }
QWidget#page { background:%(page)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(border)s; margin-top:%(gb)dpx; padding-top:%(r)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(gbt)dpx; padding:0 %(r)dpx; }
QListWidget#devices, QListWidget#events, QListWidget#jacks {
    background:%(list_bg)s; color:%(list_text)s; border:%(px1)dpx solid %(border)s; outline:0; }
QListWidget#events::item, QListWidget#jacks::item { padding:%(px1)dpx %(r)dpx; }
QListWidget#events::item:selected { background:%(row_sel)s; color:%(list_text)s; }
QLineEdit, QComboBox, QSpinBox {
    background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; padding:%(field_pad)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:read-only { background:%(dialog)s; }
QLineEdit:disabled, QComboBox:disabled { color:%(text_disabled)s; background:%(dialog)s; border-color:%(button_border_disabled)s; }
QComboBox:hover, QLineEdit:hover { border-color:%(field_border_hover)s; }
QComboBox:focus, QLineEdit:focus { border-color:%(field_border_focus)s; }
QComboBox::drop-down { border:none; width:%(sl_hh)dpx; }
QComboBox::down-arrow { image:url(%(chev)s); width:%(sl_hh)dpx; height:%(sl_hh)dpx; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QSlider::groove:horizontal { height:%(sl_h)dpx; background:%(meter_off)s; border:none; }
QSlider::sub-page:horizontal { background:%(accent)s; }
QSlider::handle:horizontal { width:%(sl_hw)dpx; height:%(sl_hh)dpx; margin:-%(sl_hw)dpx 0; background:%(accent)s; border:none; }
QSlider::handle:horizontal:hover { background:%(text)s; }
QSlider::handle:horizontal:disabled, QSlider::sub-page:horizontal:disabled { background:%(text_disabled)s; }
QPushButton:default { border:%(px1)dpx solid %(accent)s; }
QToolButton#mute { background:transparent; border:%(px1)dpx solid transparent; }
QToolButton#mute:hover { background:%(button_hover)s; border-color:%(button_border_hover)s; }
QRadioButton, QCheckBox { color:%(text)s; background:transparent; }
QRadioButton:disabled, QCheckBox:disabled { color:%(text_disabled)s; }
""" % d
