"""Colours, sizes and the style sheet of the panel and the settings window (dark / light)."""
from nfua_common import fonts, theme
from nfua_common.qt import crisp, marks

OVERRIDES = {
    "dark": {
        "panel": "#0f1520",
        "panel_border": "#2a3548",
        "header_bg": "#121824",
        "card": "#171d28",
        "card_border": "#263247",
        "drawer_bg": "#141b27",
        "tile": "#1c2434",
        "tile_hover": "#243044",
        "tile_border": "#2e3c54",
        "tile_on": "#113b5c",
        "tile_on_border": "#38bdf8",
        "tile_rec": "#5e1520",
        "tile_rec_border": "#ff4d5e",
        "tile_open": "#18283e",
        "mic_on_bg": "#103a2b",
        "mic_on_border": "#38f2af",
        "mic_off_bg": "#4d1721",
        "mic_off_border": "#ff4d5e",
        "rec_badge_fg": "#ffffff",
        "badge_bg": "#121824",
        "keycap_bg": "#0b1019",
        "keycap_border": "#2a3850",
        "heading": "#f4f7fc",
        "text": "#e8edf6",
        "hint": "#8d9bb3",
        "warn": "#ff6b6b",
        "good": "#38f2af",
        "armed": "#ffc857",
        "graph_a": "#4aa3ff",
        "graph_b": "#ffb04a",
        "graph_c": "#38f2af",
        "graph_d": "#e070e0",
        "graph_grid": "#2a3548",
    },
    "light": {
        "panel": "#f4f6fa",
        "panel_border": "#c3cedd",
        "header_bg": "#eaf0f8",
        "card": "#ffffff",
        "card_border": "#d3dbe6",
        "drawer_bg": "#eef3fa",
        "tile": "#f7f9fc",
        "tile_hover": "#e6effa",
        "tile_border": "#c3cedd",
        "tile_on": "#cce4f7",
        "tile_on_border": "#0078d7",
        "tile_rec": "#f9d0d4",
        "tile_rec_border": "#c42b1c",
        "tile_open": "#dfeaf8",
        "mic_on_bg": "#d6f5e6",
        "mic_on_border": "#0f7b4f",
        "mic_off_bg": "#f9d0d4",
        "mic_off_border": "#c42b1c",
        "rec_badge_fg": "#8b111c",
        "badge_bg": "#ffffff",
        "keycap_bg": "#edf2f8",
        "keycap_border": "#c3cedd",
        "heading": "#182858",
        "hint": "#4a5568",
        "warn": "#c42b1c",
        "good": "#0f7b4f",
        "armed": "#9a6700",
        "graph_a": "#0063b1",
        "graph_b": "#b35c00",
        "graph_c": "#107c10",
        "graph_d": "#8e2b8e",
        "graph_grid": "#d3dbe6",
    },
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

    def heading(self, size=10, spacing=1.0):
        from PyQt6.QtGui import QFont
        f = crisp.px_font(self.px(size), bold=True, family=fonts.family("ui"))
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(1, self.px(spacing)))
        return f

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(
            C,
            px1=max(1, px(1)),
            tb=max(2, px(2)),
            r4=px(4),
            r6=px(6),
            r8=px(8),
            tpad="%dpx %dpx" % (px(6), px(8)),
            dpad="%dpx %dpx" % (px(5), px(10)),
            bpad="%dpx %dpx" % (px(4), px(12)),
            pillpad="%dpx %dpx" % (px(2), px(8)),
            kpad="%dpx %dpx" % (px(1), px(6)),
            hdrpad="%dpx %dpx" % (px(3), px(8)),
            btn_sz=px(24),
        )
        return base + """
QWidget#panel {
    background:%(panel)s;
    border:%(px1)dpx solid %(panel_border)s;
}
QFrame#headerCard, QFrame#footerCard {
    background:%(header_bg)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r8)dpx;
}
QFrame#card {
    background:%(card)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r8)dpx;
}
QFrame#drawerCard {
    background:%(drawer_bg)s;
    border:%(px1)dpx solid %(tile_on_border)s;
    border-radius:%(r8)dpx;
}
QFrame#previewFrame {
    background:%(keycap_bg)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r6)dpx;
}
QFrame#gpuBadge {
    background:%(badge_bg)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r6)dpx;
}
QFrame#accentBar {
    background:%(accent)s;
    border:none;
    border-radius:%(px1)dpx;
}
QLabel { color:%(text)s; background:transparent; }
QLabel#title { color:%(heading)s; }
QLabel#cardTitle { color:%(hint)s; }
QLabel#hint, QLabel#stats { color:%(hint)s; }
QLabel#warn { color:%(warn)s; }
QLabel#gpuTag {
    background:%(tile)s;
    color:%(accent)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r4)dpx;
    padding:%(kpad)s;
}
QLabel#footerTag {
    background:%(tile)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r4)dpx;
    padding:%(kpad)s;
}
QLabel#stateBadge {
    background:%(tile)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r4)dpx;
    padding:%(pillpad)s;
}
QLabel#stateBadge[state="on"] {
    background:%(tile_on)s;
    color:%(good)s;
    border:%(px1)dpx solid %(tile_on_border)s;
}
QLabel#stateBadge[state="armed"] {
    background:%(tile)s;
    color:%(armed)s;
    border:%(px1)dpx solid %(armed)s;
}
QLabel#stateBadge[state="rec"] {
    background:%(tile_rec)s;
    color:%(rec_badge_fg)s;
    border:%(px1)dpx solid %(tile_rec_border)s;
}
QLabel#keycapPill {
    background:%(keycap_bg)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(keycap_border)s;
    border-radius:%(r4)dpx;
    padding:%(kpad)s;
}
QFrame#statusDot {
    background:%(hint)s;
    border:none;
    border-radius:%(r4)dpx;
}
QFrame#statusDot[state="on"] { background:%(good)s; }
QFrame#statusDot[state="armed"] { background:%(armed)s; }
QFrame#statusDot[state="rec"] { background:%(tile_rec_border)s; }
QLabel#tileHint {
    background:%(keycap_bg)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-top:none;
    border-bottom-left-radius:%(r6)dpx;
    border-bottom-right-radius:%(r6)dpx;
    padding:0px %(r4)dpx;
}
QToolButton#tile {
    background:%(tile)s;
    color:%(text)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-radius:%(r6)dpx;
    padding:%(tpad)s;
}
QToolButton#tileTop {
    background:%(tile)s;
    color:%(text)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-top-left-radius:%(r6)dpx;
    border-top-right-radius:%(r6)dpx;
    border-bottom-left-radius:0px;
    border-bottom-right-radius:0px;
    padding:%(tpad)s;
}
QToolButton#tilePill {
    background:%(keycap_bg)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-top:none;
    border-top-left-radius:0px;
    border-top-right-radius:0px;
    border-bottom-left-radius:%(r6)dpx;
    border-bottom-right-radius:%(r6)dpx;
    padding:0px %(r6)dpx;
}
QToolButton#tileSub {
    background:%(tile)s;
    color:%(hint)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-radius:%(r6)dpx;
    padding:%(px1)dpx;
}
QToolButton#drawerBtn {
    background:%(tile)s;
    color:%(text)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-radius:%(r6)dpx;
    padding:%(dpad)s;
}
QToolButton#utilBtn {
    background:%(tile)s;
    color:%(text)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-radius:%(r6)dpx;
    padding:%(px1)dpx;
}
QToolButton#tile:hover, QToolButton#tileTop:hover, QToolButton#tilePill:hover, QToolButton#tileSub:hover, QToolButton#drawerBtn:hover, QToolButton#utilBtn:hover {
    background:%(tile_hover)s;
    border-color:%(accent)s;
    color:%(text)s;
}
QToolButton#tile:checked, QToolButton#tileTop:checked, QToolButton#drawerBtn:checked {
    background:%(tile_on)s;
    border:%(px1)dpx solid %(tile_on_border)s;
}
QToolButton#tile[drawer_open="true"], QToolButton#tileTop[drawer_open="true"], QToolButton#tilePill[drawer_open="true"], QToolButton#tileSub[drawer_open="true"] {
    background:%(tile_open)s;
    border:%(px1)dpx solid %(tile_on_border)s;
}
QToolButton#tile[vsync="off"], QToolButton#tileTop[vsync="off"] {
    background:%(tile)s;
    border:%(px1)dpx solid %(armed)s;
}
QToolButton#tile[vsync="on"], QToolButton#tileTop[vsync="on"] {
    background:%(tile_on)s;
    border:%(px1)dpx solid %(tile_on_border)s;
}
QToolButton#tile[rec="true"], QToolButton#tileTop[rec="true"], QToolButton#drawerBtn[rec="true"] {
    background:%(tile_rec)s;
    border:%(px1)dpx solid %(tile_rec_border)s;
}
QToolButton#utilBtn[mic="on"] {
    background:%(mic_on_bg)s;
    border:%(px1)dpx solid %(mic_on_border)s;
}
QToolButton#utilBtn[mic="off"] {
    background:%(mic_off_bg)s;
    border:%(px1)dpx solid %(mic_off_border)s;
}
QToolButton#tile[sel="true"], QToolButton#tileTop[sel="true"], QToolButton#tilePill[sel="true"], QToolButton#tileSub[sel="true"], QToolButton#drawerBtn[sel="true"], QToolButton#utilBtn[sel="true"] {
    border:%(tb)dpx solid %(accent)s;
}
QToolButton#tile:disabled, QToolButton#tileTop:disabled, QToolButton#tilePill:disabled, QToolButton#tileSub:disabled, QToolButton#drawerBtn:disabled, QToolButton#utilBtn:disabled {
    color:%(text_disabled)s;
    border-color:%(card_border)s;
}
QSpinBox#capSpin {
    background:%(keycap_bg)s;
    color:%(text)s;
    border:%(px1)dpx solid %(tile_border)s;
    border-radius:%(r4)dpx;
    padding:%(kpad)s;
}
QSpinBox#capSpin[sel="true"] {
    border:%(tb)dpx solid %(accent)s;
}
QToolButton#iconBtn, QToolButton#close {
    background:%(tile)s;
    color:%(text)s;
    border:%(px1)dpx solid %(card_border)s;
    border-radius:%(r6)dpx;
    min-width:%(btn_sz)dpx;
    min-height:%(btn_sz)dpx;
    padding:%(px1)dpx;
}
QToolButton#iconBtn:hover {
    background:%(tile_hover)s;
    border-color:%(accent)s;
}
QToolButton#close:hover {
    background:%(critical)s;
    border-color:%(critical)s;
    color:#ffffff;
}
QPushButton { padding:%(bpad)s; }
QDialog, QWidget#settings { background:%(window)s; }
""" % d
