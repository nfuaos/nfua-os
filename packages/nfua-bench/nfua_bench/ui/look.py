"""Dark/Light style sheet and metrics (model B: Qt scaling off, sizes scaled by session scale)."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {
        "nav": "#1c222e",
        "nav_hover": "#283142",
        "nav_sel": "#0078d7",
        "nav_sel_text": "#ffffff",
        "heading": "#f4f7fc",
        "card": "#171d28",
        "card_hover": "#1d2534",
        "card_line": "#2a3548",
        "hero_bg": "#121824",
        "track": "#222c3e",
        "good": "#38f2af",
        "warn": "#ffc857",
        "warn_bg": "#2f2412",
        "warn_line": "#d97706",
        "bad": "#ff6b6b",
        "gate_bg": "#3b3a1e",
        "gate_text": "#ffffff",
    },
    "light": {
        "nav": "#edf2f8",
        "nav_hover": "#dce6f2",
        "nav_sel": "#cce4f7",
        "nav_sel_text": "#000000",
        "heading": "#182858",
        "card": "#ffffff",
        "card_hover": "#f4f8fe",
        "card_line": "#d3dbe6",
        "hero_bg": "#f7fafe",
        "track": "#dde5f0",
        "good": "#0f7b4f",
        "warn": "#9a6700",
        "warn_bg": "#fff4ce",
        "warn_line": "#d97706",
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
    def __init__(self, s):
        raw = float(s or 1.0)
        dpr = crisp.screen_dpr()
        self.s = max(0.5, raw / dpr) if dpr > 1.0 else raw

    def px(self, v):
        return max(1, int(round(v * self.s)))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(
            font=theme.FONT,
            font_px=12,
            light=MODE["now"] == "light",
            scale=self.s,
            metrics={"scrollbar": 16},
            indicators=True,
            **marks.for_sheet(C, m["indicator"]),
        )
        arrow_half = max(4, px(5))
        down_arrow = marks.arrows(C, arrow_half)["down"]
        d = dict(
            C,
            px1=px(1),
            px2=px(2),
            r4=px(4),
            r8=px(8),
            r12=px(12),
            r14=px(14),
            fs=px(12),
            nav_fs=px(13),
            nav_h=px(38),
            qa_h=px(32),
            h1=px(22),
            h2=px(16),
            h3=px(14),
            small=px(11),
            qa_hdr=px(10),
            hero=px(40),
            cb_dd=px(24),
            cb_aw=2 * arrow_half,
            cb_ah=arrow_half,
            down_arrow=down_arrow,
            pad="%dpx %dpx" % (px(6), px(12)),
            navpad="%dpx %dpx" % (px(8), px(12)),
            qapad="%dpx %dpx" % (px(4), px(10)),
            bpad="%dpx %dpx" % (px(7), px(16)),
            pillpad="%dpx %dpx" % (px(4), px(14)),
            verpad="%dpx %dpx" % (px(2), px(8)),
            hdrpad="%dpx %dpx" % (px(6), px(8)),
        )
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QScrollArea#mainScroll, QWidget#scrollContent {
    background:%(window)s;
    font-size:%(fs)dpx;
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
    font-size:%(nav_fs)dpx;
}
QListWidget#nav::item {
    padding:%(navpad)s;
    border-radius:%(r8)dpx;
    min-height:%(nav_h)dpx;
}
QListWidget#nav::item:hover { background:%(nav_hover)s; }
QListWidget#nav::item:selected { background:%(nav_sel)s; color:%(nav_sel_text)s; }
QLabel { color:%(text)s; background:transparent; font-size:%(fs)dpx; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; font-weight:bold; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#catTitle { color:%(text)s; font-size:%(h3)dpx; font-weight:bold; }
QLabel#catPts { color:%(accent)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; font-size:%(fs)dpx; }
QLabel#small { color:%(text_dim)s; font-size:%(small)dpx; }
QLabel#qaHeader { color:%(text_dim)s; font-size:%(qa_hdr)dpx; font-weight:bold; letter-spacing:1px; }
QLabel#deltaGood { color:%(good)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#deltaBad { color:%(bad)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#warnText { color:%(warn)s; font-size:%(h3)dpx; font-weight:bold; }
QLabel#heroScore { color:%(heading)s; font-size:%(hero)dpx; font-weight:bold; }
QLabel#tierPill {
    color:#ffffff;
    background:%(accent)s;
    border-radius:%(r12)dpx;
    padding:%(pillpad)s;
    font-size:%(h3)dpx;
    font-weight:bold;
}
QLabel#verPill {
    color:%(accent)s;
    border:%(px1)dpx solid %(accent)s;
    border-radius:%(r8)dpx;
    padding:%(verpad)s;
    font-size:%(small)dpx;
    font-weight:bold;
}
QFrame#card, QFrame#heroCard {
    background:%(card)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r12)dpx;
}
QFrame#heroCard {
    background:%(hero_bg)s;
}
QFrame#gate {
    background:%(gate_bg)s;
    border-radius:%(r8)dpx;
}
QFrame#gate QLabel { color:%(gate_text)s; font-size:%(fs)dpx; }
QFrame#loadWarn {
    background:%(warn_bg)s;
    border:%(px1)dpx solid %(warn_line)s;
    border-radius:%(r8)dpx;
}
QFrame#loadWarn QLabel { color:%(warn)s; font-size:%(fs)dpx; font-weight:bold; }
QProgressBar {
    background:%(track)s;
    border:none;
    border-radius:%(r4)dpx;
    text-align:center;
    font-size:%(small)dpx;
}
QProgressBar::chunk {
    background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(accent)s, stop:1 %(good)s);
    border-radius:%(r4)dpx;
}
QPushButton {
    font-size:%(fs)dpx;
}
QPushButton#primary {
    background:%(accent)s;
    color:#ffffff;
    border:none;
    border-radius:%(r8)dpx;
    padding:%(bpad)s;
    font-size:%(fs)dpx;
    font-weight:bold;
}
QPushButton#primary:hover { background:%(link)s; }
QPushButton#primary:disabled { background:%(track)s; color:%(text_disabled)s; }
QPushButton#secondary {
    background:%(card)s;
    color:%(text)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r8)dpx;
    padding:%(pad)s;
    font-size:%(fs)dpx;
}
QPushButton#secondary:hover { background:%(card_hover)s; }
QPushButton#quickAction {
    text-align:left;
    background:transparent;
    color:%(text)s;
    border:none;
    border-radius:%(r8)dpx;
    padding:%(qapad)s;
    min-width:0;
    min-height:%(qa_h)dpx;
    font-size:%(fs)dpx;
}
QPushButton#quickAction:hover { background:%(nav_hover)s; }
QPushButton#quickAction:pressed { background:%(nav_sel)s; color:%(nav_sel_text)s; }
QComboBox {
    background:%(field)s;
    color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s;
    border-radius:%(r8)dpx;
    padding:%(pad)s;
    padding-right:%(cb_dd)dpx;
    font-size:%(fs)dpx;
}
QComboBox:hover { border-color:%(field_border_hover)s; }
QComboBox:focus { border-color:%(field_border_focus)s; }
QComboBox::drop-down {
    subcontrol-origin:padding;
    subcontrol-position:top right;
    width:%(cb_dd)dpx;
    border:none;
}
QComboBox::down-arrow {
    image:url(%(down_arrow)s);
    width:%(cb_aw)dpx;
    height:%(cb_ah)dpx;
}
QComboBox QAbstractItemView {
    background:%(list)s;
    color:%(text)s;
    border:%(px1)dpx solid %(list_border)s;
    selection-background-color:%(selected)s;
    selection-color:%(text)s;
    font-size:%(fs)dpx;
}
QListWidget, QTableWidget {
    background:%(card)s;
    color:%(text)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r8)dpx;
    gridline-color:%(card_line)s;
    font-size:%(fs)dpx;
}
QHeaderView::section {
    background:%(nav)s;
    color:%(text)s;
    border:none;
    padding:%(hdrpad)s;
    font-size:%(small)dpx;
    font-weight:bold;
}
QMenu, QMenu::item, QToolTip, QMessageBox, QMessageBox QLabel, QMessageBox QPushButton {
    font-size:%(fs)dpx;
}
""" % d
