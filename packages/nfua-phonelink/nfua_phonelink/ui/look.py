"""Colours, sizes and the style sheet of the Phone Link windows (dark / light; model B: Qt's own
scaling is off and every size is multiplied by the session scale here). Every colour comes from
the library's table plus the few of this window below, one value per mode."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {"heading": "#ffffff", "warn": "#ff6b5b", "good": "#6cc24a", "panel": "#202020", "panel_line": "#3a3a3a",
             "card": "#2b2b2b", "card_line": "#3a3a3a", "key_bg": "#1f3a5c", "key_text": "#ffffff",
             "bar_bg": "#3a3a3a", "bar": "#3794ff", "banner": "#3b2e00", "banner_text": "#ffd75e",
             "item_hover": "#333333"},
    "light": {"heading": "#1e3287", "warn": "#c42b1c", "good": "#107c10", "panel": "#f3f3f3", "panel_line": "#e1e1e1",
              "card": "#ffffff", "card_line": "#e1e1e1", "key_bg": "#e5f1fb", "key_text": "#003e73",
              "bar_bg": "#e6e6e6", "bar": "#0067c0", "banner": "#fff4ce", "banner_text": "#5c4400",
              "item_hover": "#e5f1fb"},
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
        d = dict(C, px1=max(1, px(1)), pad="%dpx %dpx" % (px(4), px(8)), h1=px(22), h2=px(15), key=px(26),
                 barh=px(14), r=px(4), cpad="%dpx %dpx" % (px(12), px(14)), bpad="%dpx %dpx" % (px(8), px(12)))
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QWidget#page, QDialog { background:%(window)s; }
QWidget#side { background:%(panel)s; border-right:%(px1)dpx solid %(panel_line)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; }
QLabel#warn { color:%(warn)s; }
QLabel#good { color:%(good)s; }
QLabel#banner { background:%(banner)s; color:%(banner_text)s; padding:%(bpad)s; }
QLabel#key { background:%(key_bg)s; color:%(key_text)s; font-size:%(key)dpx; font-weight:bold;
    padding:%(bpad)s; border-radius:%(r)dpx; }
QFrame#card { background:%(card)s; border:%(px1)dpx solid %(card_line)s; border-radius:%(r)dpx; }
QListWidget#devices { background:%(panel)s; color:%(text)s; border:none; outline:0; }
QListWidget#devices::item { padding:%(pad)s; border-radius:%(r)dpx; }
QListWidget#devices::item:hover { background:%(item_hover)s; }
QListWidget#devices::item:selected { background:%(selected)s; color:%(text)s; }
QListWidget#transfers { background:transparent; border:none; }
QProgressBar { background:%(bar_bg)s; border:none; height:%(barh)dpx; text-align:center; color:%(text)s; }
QProgressBar::chunk { background:%(bar)s; }
QPushButton#link { background:transparent; border:none; color:%(link)s; text-align:left; padding:0 %(r)dpx;
    min-width:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QLineEdit, QPlainTextEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    padding:%(pad)s; selection-background-color:%(accent)s; }
QLineEdit:focus, QPlainTextEdit:focus { border-color:%(field_border_focus)s; }
""" % d
