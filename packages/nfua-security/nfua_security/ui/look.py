"""Colours, sizes and the style sheet (dark / light, model B: Qt's own scaling is off and every
size is multiplied by the session scale here). Every colour comes from the library's table plus
the few of this window below, one value per mode; state colours keep 4.5:1 on their background."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {"nav": "#25272d", "nav_hover": "#343740", "nav_sel": "#0078d7", "nav_sel_text": "#ffffff",
             "heading": "#ffffff", "tile": "#262930", "tile_hover": "#2f333c", "tile_line": "#383d48",
             "hero_bg": "#23262e", "hero_line": "#383d48",
             "good": "#6cc24a", "warn": "#fce100", "bad": "#ff6b5b", "off": "#a6a6a6", "unknown": "#a6a6a6",
             "pill_good_bg": "#1e3a24", "pill_good_fg": "#6cc24a",
             "pill_warn_bg": "#3b3218", "pill_warn_fg": "#fce100",
             "pill_bad_bg": "#3d1f22", "pill_bad_fg": "#ff6b5b",
             "pill_off_bg": "#32353d", "pill_off_fg": "#c2c7d0",
             "pill_dis_bg": "#2d3036", "pill_dis_fg": "#9ea4b0",
             "note_bg": "#262930", "gate_bg": "#3b3a1e", "gate_text": "#ffffff"},
    "light": {"nav": "#f0f4f9", "nav_hover": "#dce8f5", "nav_sel": "#cce4f7", "nav_sel_text": "#000000",
              "heading": "#1e3287", "tile": "#ffffff", "tile_hover": "#f4f8fd", "tile_line": "#d9e1eb",
              "hero_bg": "#ffffff", "hero_line": "#d5dfec",
              "good": "#107c10", "warn": "#8a5a00", "bad": "#c42b1c", "off": "#575757", "unknown": "#575757",
              "pill_good_bg": "#e6f4ea", "pill_good_fg": "#107c10",
              "pill_warn_bg": "#fff4ce", "pill_warn_fg": "#8a5a00",
              "pill_bad_bg": "#fde7e9", "pill_bad_fg": "#c42b1c",
              "pill_off_bg": "#eef1f5", "pill_off_fg": "#575757",
              "pill_dis_bg": "#f0f2f5", "pill_dis_fg": "#6d6d6d",
              "note_bg": "#ffffff", "gate_bg": "#fff4ce", "gate_text": "#000000"},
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
        d = dict(C, px1=max(1, px(1)), px2=max(1, px(2)), r4=px(4), r6=px(6), r8=px(8), r10=px(10),
                 pad="%dpx %dpx" % (px(3), px(6)),
                 navpad="%dpx %dpx" % (px(8), px(12)), h1=px(24), h2=px(16), h3=px(14), small=px(11),
                 gpad=px(12), tpad=px(14), bpad="%dpx %dpx" % (px(5), px(12)),
                 pillpad="%dpx %dpx" % (px(2), px(8)), chippad="%dpx %dpx" % (px(3), px(10)))
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QWidget#page, QScrollArea#pageScroll { background:%(window)s; }
QListWidget#nav { background:%(nav)s; color:%(text)s; border:none; outline:0; padding-top:%(gpad)dpx; }
QListWidget#nav::item { padding:%(navpad)s; border:none; border-radius:%(r6)dpx; margin:1px %(r6)dpx; }
QListWidget#nav::item:hover { background:%(nav_hover)s; }
QListWidget#nav::item:selected { background:%(nav_sel)s; color:%(nav_sel_text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; font-weight:bold; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#tileTitle { color:%(text)s; font-size:%(h3)dpx; font-weight:bold; }
QLabel#dim, QLabel#key, QLabel#tileStatus { color:%(text_dim)s; }
QLabel#small { color:%(text_dim)s; font-size:%(small)dpx; }
QLabel#state_good { color:%(good)s; font-size:%(h3)dpx; }
QLabel#state_warn { color:%(warn)s; font-size:%(h3)dpx; }
QLabel#state_bad { color:%(bad)s; font-size:%(h3)dpx; }
QLabel#state_off, QLabel#state_unknown { color:%(text_dim)s; font-size:%(h3)dpx; }
QLabel#note { color:%(text)s; }
QLabel#pill_good { background:%(pill_good_bg)s; color:%(pill_good_fg)s; border-radius:%(r10)dpx; padding:%(pillpad)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#pill_warn { background:%(pill_warn_bg)s; color:%(pill_warn_fg)s; border-radius:%(r10)dpx; padding:%(pillpad)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#pill_bad { background:%(pill_bad_bg)s; color:%(pill_bad_fg)s; border-radius:%(r10)dpx; padding:%(pillpad)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#pill_off, QLabel#pill_unknown { background:%(pill_off_bg)s; color:%(pill_off_fg)s; border-radius:%(r10)dpx; padding:%(pillpad)s; font-size:%(small)dpx; font-weight:bold; }
QLabel#pill_dismissed { background:%(pill_dis_bg)s; color:%(pill_dis_fg)s; border-radius:%(r10)dpx; padding:%(pillpad)s; font-size:%(small)dpx; font-weight:bold; }
QFrame#hero { background:%(hero_bg)s; border:%(px1)dpx solid %(hero_line)s; border-radius:%(r8)dpx; }
QFrame#tile { background:%(tile)s; border:%(px1)dpx solid %(tile_line)s; border-radius:%(r8)dpx; }
QFrame#tile[hover="true"] { background:%(tile_hover)s; border-color:%(accent)s; }
QFrame#details { background:%(note_bg)s; border:%(px1)dpx solid %(tile_line)s; border-radius:%(r8)dpx; }
QFrame#gate { background:%(gate_bg)s; border:none; }
QFrame#gate QLabel { color:%(gate_text)s; }
QFrame#sep { background:%(tile_line)s; border:none; max-height:%(px1)dpx; min-height:%(px1)dpx; }
QDialog, QMessageBox { background:%(dialog)s; color:%(text)s; }
QPushButton#link { background:transparent; border:none; color:%(link)s; text-align:left; padding:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QPushButton#fix, QPushButton#softBtn, QPushButton#hdrBtn { padding:%(bpad)s; border-radius:%(r6)dpx; }
QPushButton#fix[tier="primary"] { background:%(accent)s; color:#ffffff; border:none; font-weight:bold; }
QPushButton#fix[tier="primary"]:hover { background:%(accent_hover)s; }
QPushButton#dismissBtn { background:transparent; border:%(px1)dpx solid %(tile_line)s; color:%(text_dim)s; padding:%(bpad)s; border-radius:%(r6)dpx; }
QPushButton#dismissBtn:hover { color:%(text)s; border-color:%(text_dim)s; }
QPushButton#sectionToggle { background:transparent; border:none; color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; text-align:left; padding:%(px2)dpx 0; }
QPushButton#sectionToggle:hover { color:%(link)s; }
""" % d
