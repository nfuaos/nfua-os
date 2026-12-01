"""Dark/Light style sheet and scaled metrics for System Check (model B: Qt scaling off)."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {
        "nav": "#161c26",
        "nav_hover": "#222b3a",
        "nav_sel": "#0078d7",
        "nav_sel_text": "#ffffff",
        "heading": "#f4f7fc",
        "card": "#1b2230",
        "card_alt": "#141924",
        "card_line": "#2c374b",
        "track": "#242e40",
        "good": "#38f2af",
        "warn": "#ffc857",
        "bad": "#ff6b6b",
        "gate_bg": "#3b341c",
        "gate_text": "#ffffff",
    },
    "light": {
        "nav": "#edf2f8",
        "nav_hover": "#dce6f2",
        "nav_sel": "#cce4f7",
        "nav_sel_text": "#000000",
        "heading": "#182858",
        "card": "#ffffff",
        "card_alt": "#f5f8fc",
        "card_line": "#d3dbe6",
        "track": "#dde5f0",
        "good": "#0f7b4f",
        "warn": "#9a6700",
        "bad": "#c42b1c",
        "gate_bg": "#fff4ce",
        "gate_text": "#000000",
    },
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
    def __init__(self, s=1.0, dpr=None):
        if dpr is None:
            try:
                from PyQt6.QtGui import QGuiApplication
                app = QGuiApplication.instance()
                dpr = app.devicePixelRatio() if app is not None else 1.0
            except Exception:
                dpr = 1.0
        eff_dpr = max(1.0, float(dpr or 1.0))
        self.s = max(1.0, float(s or 1.0) / eff_dpr)

    def px(self, v):
        if v <= 0:
            return 0
        return max(1, int(round(v * self.s)))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(
            font=None,
            light=MODE["now"] == "light",
            scale=self.s,
            metrics={"scrollbar": 16},
            indicators=True,
            **marks.for_sheet(C, m["indicator"]),
        )
        d = dict(
            C,
            px1=px(1),
            r6=px(6),
            r8=px(8),
            r10=px(10),
            h1=px(20),
            h2=px(14),
            small=px(11),
            pad="%dpx %dpx" % (px(5), px(10)),
            navpad="%dpx %dpx" % (px(8), px(12)),
            navmargin="%dpx %dpx" % (px(2), px(4)),
            cellpad="%dpx %dpx" % (px(4), px(6)),
            bpad="%dpx %dpx" % (px(6), px(14)),
        )
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QScrollArea#pageScroll, QWidget#pageBody {
    background:%(window)s;
    border:none;
}
QWidget#sidebar {
    background:%(nav)s;
    border-right:%(px1)dpx solid %(card_line)s;
}
QListWidget#nav {
    background:transparent;
    color:%(text)s;
    border:none;
    outline:0;
}
QListWidget#nav::item {
    padding:%(navpad)s;
    border-radius:%(r8)dpx;
    margin:%(navmargin)s;
}
QListWidget#nav::item:hover { background:%(nav_hover)s; }
QListWidget#nav::item:selected { background:%(nav_sel)s; color:%(nav_sel_text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; font-weight:bold; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; font-size:%(small)dpx; }
QLabel#good { color:%(good)s; font-weight:bold; }
QLabel#warn { color:%(warn)s; font-weight:bold; }
QLabel#bad { color:%(bad)s; font-weight:bold; }
QFrame#card {
    background:%(card)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r10)dpx;
}
QFrame#gate {
    background:%(gate_bg)s;
    border:%(px1)dpx solid %(warn)s;
    border-radius:%(r8)dpx;
}
QFrame#gate QLabel { color:%(gate_text)s; }
QPushButton#primary {
    background:%(accent)s;
    color:#ffffff;
    border:none;
    border-radius:%(r6)dpx;
    padding:%(bpad)s;
    font-weight:bold;
}
QPushButton#primary:hover { background:%(link)s; }
QPushButton#primary:disabled { background:%(track)s; color:%(text_disabled)s; }
QPushButton#secondary {
    background:%(card_alt)s;
    color:%(text)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r6)dpx;
    padding:%(bpad)s;
}
QPushButton#secondary:hover { border-color:%(accent)s; }
QPushButton#danger {
    background:%(card_alt)s;
    color:%(bad)s;
    border:%(px1)dpx solid %(bad)s;
    border-radius:%(r6)dpx;
    padding:%(bpad)s;
    font-weight:bold;
}
QTableWidget, QTextEdit, QPlainTextEdit {
    background:%(card_alt)s;
    color:%(text)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r6)dpx;
    gridline-color:%(card_line)s;
}
QTableWidget::item {
    padding:%(cellpad)s;
}
QTableWidget::item:selected {
    background:%(nav_sel)s;
    color:%(nav_sel_text)s;
}
QHeaderView::section {
    background:%(nav)s;
    color:%(text_dim)s;
    border:none;
    border-bottom:%(px1)dpx solid %(card_line)s;
    padding:%(pad)s;
}
QComboBox {
    background:%(field)s;
    color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s;
    border-radius:%(r6)dpx;
    padding:%(pad)s;
}
""" % d
