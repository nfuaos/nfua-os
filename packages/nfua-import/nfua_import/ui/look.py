"""Colours, sizes and the style sheet (dark / light, model B: Qt's own scaling is off and every
size is multiplied by the session scale here). Every colour comes from the library's table plus
the few of this window below, one value per mode."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {"heading": "#ffffff", "warn": "#ff6b5b", "good": "#6cc24a", "box": "#252525", "box_line": "#3a3a3a",
             "bar_bg": "#3a3a3a", "bar": "#06b025", "group": "#2b2b2b", "banner": "#3b2e00", "banner_text": "#ffd75e",
             "thumb_bg": "#1f1f1f", "card": "#2b2b2b", "card_hover": "#3a3a3a"},
    "light": {"heading": "#1e3287", "warn": "#c42b1c", "good": "#107c10", "box": "#ffffff", "box_line": "#d9d9d9",
              "bar_bg": "#e6e6e6", "bar": "#06b025", "group": "#f5f7fa", "banner": "#fff4ce", "banner_text": "#5c4400",
              "thumb_bg": "#e9e9e9", "card": "#ffffff", "card_hover": "#e5f1fb"},
}
MODE = {"now": "dark"}
C = {}


def table(mode):
    light = mode == "light"
    return dict(theme.LIGHT if light else theme.DARK, **OWN["light" if light else "dark"])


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

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), pad="%dpx %dpx" % (px(3), px(6)), h1=px(20), h2=px(14), barh=px(16),
                 r=px(2), gpad=px(10), bpad="%dpx %dpx" % (px(8), px(12)))
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QWidget#page, QScrollArea#groups, QWidget#groupsInner
    { background:%(window)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; }
QLabel#warn { color:%(warn)s; }
QLabel#warnBig { color:%(warn)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#good { color:%(good)s; }
QLabel#banner { background:%(banner)s; color:%(banner_text)s; padding:%(bpad)s; }
QFrame#group { background:%(group)s; border:%(px1)dpx solid %(box_line)s; }
QFrame#bottom { background:%(window)s; border-top:%(px1)dpx solid %(box_line)s; }
QProgressBar { background:%(bar_bg)s; border:%(px1)dpx solid %(box_line)s; height:%(barh)dpx; text-align:center;
    color:%(text)s; }
QProgressBar::chunk { background:%(bar)s; }
QListWidget { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s; outline:0;
    selection-background-color:%(selected)s; selection-color:%(text)s; }
QListWidget#thumbs { background:%(group)s; border:none; }
QListWidget#devices::item { padding:%(pad)s; }
QListWidget#devices::item:hover { background:%(card_hover)s; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background:%(field)s; color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s; padding:%(pad)s; selection-background-color:%(accent)s; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color:%(field_border_focus)s; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; }
QDialog, QMessageBox { background:%(dialog)s; color:%(text)s; }
QPushButton#link { background:transparent; border:none; color:%(link)s; text-align:left; padding:0 %(r)dpx;
    min-width:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QTextEdit#errors { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s; }
""" % d
