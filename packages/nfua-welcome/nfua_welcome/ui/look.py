"""Colours, sizes and the style sheet (dark / light, model B: Qt's own scaling is off and every
size is multiplied by the session scale here). Colours come from the library's table plus the
few of this window below; the accent can be previewed live (the Look step)."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {"stage": "#111318", "card": "#1d2027", "card_footer": "#171a20", "panel": "#262a33",
             "panel_line": "#383e4b", "heading": "#ffffff", "warn": "#ff6b5b", "good": "#5fd368",
             "banner": "#4a3b00", "banner_text": "#ffe08a", "step_off": "#8f96a6",
             "pill_bg": "#262b36", "pill_border": "#3b4252", "tile": "#262a33", "tile_line": "#434a59"},
    "light": {"stage": "#e7ebf2", "card": "#ffffff", "card_footer": "#f6f8fb", "panel": "#f5f7fa",
              "panel_line": "#d6dce6", "heading": "#141820", "warn": "#c42b1c", "good": "#107c10",
              "banner": "#fff4ce", "banner_text": "#5c4400", "step_off": "#666e7d",
              "pill_bg": "#eef1f6", "pill_border": "#d0d7e2", "tile": "#ffffff", "tile_line": "#c6cedb"},
}
MODE = {"now": "dark", "accent": None}
C = {}


def _shade(hexcol, f):
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    if f < 0:
        r, g, b = (int(v * (1 + f)) for v in (r, g, b))
    else:
        r, g, b = (int(v + (255 - v) * f) for v in (r, g, b))
    return "#%02x%02x%02x" % (r, g, b)


def table(mode):
    light = mode == "light"
    t = dict(theme.LIGHT if light else theme.DARK, **OWN["light" if light else "dark"])
    a = MODE.get("accent")
    if a:
        t.update(accent=a, accent_hover=_shade(a, 0.12), accent_pressed=_shade(a, -0.2), accent_text_bg=a)
    return t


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
        # Avoid double-scaling when Qt HiDPI scaling is active; keep un-multiplied logical px.
        self.s = max(1.0, raw / dpr) if dpr > 1.0 else max(1.0, raw)

    def px(self, v):
        return max(1, int(round(v * self.s))) if v > 0 else 0

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=theme.FONT, font_px=12, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 14}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        sel_bg = C["accent"]
        sel_fg = "#ffffff" if theme.contrast(sel_bg, "#ffffff") >= 3.0 else "#111111"
        d = dict(C, px1=max(1, px(1)), px2=max(1, px(2)), pad="%dpx %dpx" % (px(5), px(10)),
                 big="%dpx %dpx" % (px(7), px(20)), fs=px(12), h0=px(13), h1=px(24), h2=px(14), sub=px(13),
                 r=px(4), rcard=px(16), rsm=px(8), rpill=px(12), step=px(12),
                 row_h=px(32), hpad=px(10), sel_bg=sel_bg, sel_fg=sel_fg,
                 spad="%dpx %dpx" % (px(4), px(10)), ppad="%dpx %dpx" % (px(4), px(12)))
        return base + """
QWidget#stage { background:%(stage)s; }
QFrame#card { background:%(card)s; border:%(px1)dpx solid %(panel_line)s; border-radius:%(rcard)dpx; }
QFrame#cardHeader { background:%(card)s; border-top-left-radius:%(rcard)dpx; border-top-right-radius:%(rcard)dpx;
    border-bottom:%(px1)dpx solid %(panel_line)s; }
QStackedWidget#pages, QWidget#page, QScrollArea { background:transparent; border:none; }
QLabel { color:%(text)s; background:transparent; }
QLabel#hello { color:%(heading)s; font-size:%(h0)dpx; font-weight:bold; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; font-weight:bold; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#sub, QLabel#dim { color:%(text_dim)s; font-size:%(sub)dpx; }
QLabel#small { color:%(text_dim)s; }
QLabel#warn { color:%(warn)s; }
QLabel#gpuTitle { color:%(warn)s; font-weight:bold; }
QLabel#good { color:%(good)s; }
QLabel#badgeRec { background:%(accent)s; color:#ffffff; font-size:%(step)dpx; font-weight:bold;
    border-radius:%(r)dpx; padding:%(px1)dpx %(rsm)dpx; }
QLabel#badgeSrc { background:%(pill_bg)s; color:%(text_dim)s; font-size:%(step)dpx;
    border:%(px1)dpx solid %(pill_border)s; border-radius:%(r)dpx; padding:%(px1)dpx %(rsm)dpx; }
QLabel#badgeGood { background:%(pill_bg)s; color:%(good)s; font-size:%(step)dpx; font-weight:bold;
    border:%(px1)dpx solid %(pill_border)s; border-radius:%(r)dpx; padding:%(px1)dpx %(rsm)dpx; }
QLabel#stepOn { background:%(accent)s; color:#ffffff; font-size:%(step)dpx; font-weight:bold;
    border-radius:%(rpill)dpx; padding:%(spad)s; }
QLabel#stepDone { background:%(pill_bg)s; color:%(good)s; font-size:%(step)dpx; font-weight:bold;
    border:%(px1)dpx solid %(pill_border)s; border-radius:%(rpill)dpx; padding:%(spad)s; }
QLabel#stepOff { background:%(pill_bg)s; color:%(step_off)s; font-size:%(step)dpx;
    border:%(px1)dpx solid %(pill_border)s; border-radius:%(rpill)dpx; padding:%(spad)s; }
QLabel#banner { background:%(banner)s; color:%(banner_text)s; padding:%(pad)s; border-radius:%(rsm)dpx; }
QFrame#panel, QFrame#extraCard, QFrame#packCard, QFrame#summaryRow { background:%(panel)s; border:%(px1)dpx solid %(panel_line)s;
    border-radius:%(rsm)dpx; }
QFrame#packCard[selected="true"], QFrame#extraCard[prominent="true"] { border:%(px1)dpx solid %(accent)s; }
QFrame#offlineBanner { background:%(panel)s; border:%(px1)dpx solid %(warn)s; border-radius:%(rsm)dpx; }
QFrame#gpuBanner { background:%(panel)s; border:%(px1)dpx solid %(warn)s; border-radius:%(rsm)dpx; }
QFrame#layoutPill { background:%(pill_bg)s; border:%(px1)dpx solid %(pill_border)s; border-radius:%(rpill)dpx; }
QFrame#layoutPill[primary="true"] { border:%(px1)dpx solid %(accent)s; }
QFrame#bottom { background:%(card_footer)s; border-top:%(px1)dpx solid %(panel_line)s;
    border-bottom-left-radius:%(rcard)dpx; border-bottom-right-radius:%(rcard)dpx; }
QPushButton#primary { background:%(accent)s; color:#ffffff; border:%(px1)dpx solid %(accent)s; padding:%(big)s;
    border-radius:%(rsm)dpx; font-weight:bold; }
QPushButton#primary:hover { background:%(accent_hover)s; border-color:%(accent_hover)s; }
QPushButton#primary:pressed { background:%(accent_pressed)s; }
QPushButton#primary:disabled { background:%(button)s; color:%(text_disabled)s; border-color:%(button_border)s; }
QPushButton#plain { padding:%(big)s; border-radius:%(rsm)dpx; }
QPushButton#segBtn { background:%(pill_bg)s; color:%(text)s; border:%(px1)dpx solid %(pill_border)s;
    padding:%(ppad)s; border-radius:%(rsm)dpx; min-width:0; }
QPushButton#segBtn:hover { border-color:%(accent)s; }
QPushButton#segBtn:checked { background:%(accent)s; color:#ffffff; border-color:%(accent)s; font-weight:bold; }
QPushButton#segBtn:disabled { color:%(text_disabled)s; border-color:%(panel_line)s; }
QPushButton#pillAct { background:transparent; color:%(text_dim)s; border:none; padding:0 %(r)dpx;
    min-width:0; min-height:0; font-weight:bold; }
QPushButton#pillAct:hover { color:%(text)s; }
QPushButton#infoBtn { background:%(pill_bg)s; color:%(text_dim)s; border:%(px1)dpx solid %(pill_border)s;
    border-radius:%(rpill)dpx; padding:0; min-width:0; min-height:0; font-weight:bold; }
QPushButton#infoBtn:hover { color:%(text)s; border-color:%(accent)s; }
QPushButton#link { background:transparent; border:none; color:%(link)s; text-align:left; padding:0; min-width:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QListWidget { background:%(field)s; color:%(text)s; border:%(px1)dpx solid %(panel_line)s; border-radius:%(rsm)dpx;
    outline:0; selection-background-color:%(sel_bg)s; selection-color:%(sel_fg)s; }
QListWidget::item { padding:0 %(hpad)dpx; min-height:%(row_h)dpx; height:%(row_h)dpx; border-radius:%(r)dpx; }
QListWidget::item:hover { background:%(hover_list)s; }
QListWidget::item:selected, QListWidget::item:selected:hover, QListWidget::item:selected:!active {
    background:%(sel_bg)s; color:%(sel_fg)s; }
QLineEdit, QComboBox { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    border-radius:%(rsm)dpx; padding:%(pad)s; selection-background-color:%(accent)s; }
QLineEdit:focus, QComboBox:focus { border-color:%(field_border_focus)s; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; selection-background-color:%(selected)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QTextEdit#planText { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    border-radius:%(rsm)dpx; }
QProgressBar { background:%(panel_line)s; border:none; border-radius:%(r)dpx; height:%(r)dpx; }
QProgressBar::chunk { background:%(accent)s; border-radius:%(r)dpx; }
""" % d