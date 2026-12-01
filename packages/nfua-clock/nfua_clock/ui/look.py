"""Colours, sizes, fonts and the style sheet (dark / light; model B: Qt's own scaling is off and
every size is multiplied by the session scale here)."""
from nfua_common import fonts, paths, theme
from nfua_common.qt import crisp, marks

from . import spinlook

OVERRIDES = {
    "dark": {"card": "#2b2b2b", "card_border": "#3c3c3c", "ring_track": "#454545", "ring_paused": "#9a9a9a",
             "ring_done": "#e8a33c", "best": "#6ccb5f", "worst": "#ff6b5b", "big_text": "#ffffff",
             "preset": "#333333", "preset_hover": "#404040", "note_text": "#c8c8c8", "warn": "#ff6b5b",
             "break": "#38b26f"},
    "light": {"card": "#ffffff", "card_border": "#d5d5d5", "ring_track": "#dedede", "ring_paused": "#7a7a7a",
              "ring_done": "#b35c00", "best": "#107c10", "worst": "#c42b1c", "big_text": "#000000",
              "preset": "#ffffff", "preset_hover": "#e5f1fb", "note_text": "#4a4a4a", "warn": "#c42b1c",
              "break": "#107c41"},
}
MODE = {"now": "dark"}
C = {}


def table(mode):
    light = mode == "light"
    return dict(theme.LIGHT if light else theme.DARK, **OVERRIDES["light" if light else "dark"])


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))
    return C


use("dark")


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def mono(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold, family=fonts.family("mono"))

    def qss(self, spin=True):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), tb=px(2), mb=px(7), pad="%dpx %dpx" % (px(3), px(6)),
                 bpad="%dpx %dpx" % (px(4), px(12)), tabpad="%dpx %dpx" % (px(5), px(16)), r=px(4))
        return base + """
QMainWindow, QWidget#central, QWidget#page, QScrollArea#cards, QWidget#cardsInner { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(tb)dpx; }
QMenuBar::item { background:transparent; padding:%(tb)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QTabWidget::pane { border:none; border-top:%(px1)dpx solid %(line)s; background:%(window)s; }
QTabBar::tab { background:%(window)s; color:%(text)s; padding:%(tabpad)s; border:none;
    border-bottom:%(tb)dpx solid transparent; }
QTabBar::tab:selected { border-bottom-color:%(accent)s; }
QTabBar::tab:hover:!selected { background:%(hover)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#note { color:%(note_text)s; }
QLabel#warn { color:%(warn)s; }
QLabel#big { color:%(big_text)s; }
QFrame#card { background:%(card)s; border:%(px1)dpx solid %(card_border)s; border-radius:%(r)dpx; }
QPushButton { padding:%(bpad)s; }
QPushButton#preset { background:%(preset)s; border:%(px1)dpx solid %(card_border)s; padding:%(bpad)s; }
QPushButton#preset:hover { background:%(preset_hover)s; }
QPushButton#primary { background:%(accent_text_bg)s; color:%(accent_text)s; border:%(px1)dpx solid %(accent_text_bg)s; }
QPushButton#primary:hover { background:%(accent_hover)s; }
QPushButton#primary:disabled { background:%(button)s; color:%(text_disabled)s; border-color:%(button_border)s; }
QToolButton#mic { background:transparent; border:%(px1)dpx solid transparent; padding:%(tb)dpx; }
QToolButton#mic:hover { background:%(hover)s; }
QToolButton#mic:disabled { background:transparent; }
QLineEdit, QSpinBox, QTimeEdit, QComboBox { background:%(field)s; color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s; padding:%(pad)s; selection-background-color:%(accent)s;
    selection-color:#ffffff; }
QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus { border-color:%(field_border_focus)s; }
QTreeWidget { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(border)s; outline:0; }
QHeaderView::section { background:%(list)s; color:%(text_dim)s; border:none;
    border-bottom:%(px1)dpx solid %(line)s; padding:%(pad)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(card_border)s; margin-top:%(mb)dpx; padding-top:%(mb)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(mb)dpx; padding:0 %(tb)dpx; }
""" % d + (self.spin_css() if spin else "")

    def spin_css(self):
        """Clear up / down buttons on every number and time box (spinlook)."""
        return spinlook.spin_css(C, scale=self.s, font_px=self.px(12),
                                 folder=paths.cache_dir("clock", "arrows"))
