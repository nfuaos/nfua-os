"""Colours, sizes, fonts and style sheets (dark / light; model B: Qt's own scaling is off and
every size is multiplied by the session scale here).

A note has a coloured strip at the top and a body: in the light look the body is a pale tint of
the note's colour; in the dark look (the default of the shell) the body is dark and the colour
stays in the strip and the edge.
"""
from nfua_common import fonts, theme
from nfua_common.qt import crisp, marks

# per colour: (strip, body) light; (strip, body, edge) dark
NOTE_LIGHT = {
    "yellow": ("#fff1a6", "#fff9d6"), "green": ("#c9efc3", "#e6f8e2"),
    "pink": ("#ffcce4", "#ffe6f2"), "purple": ("#e5d0ff", "#f3e9ff"),
    "blue": ("#c8e5ff", "#e5f2ff"), "grey": ("#dedede", "#f2f2f2"),
}
NOTE_DARK = {
    "yellow": ("#d8b42a", "#2b2a24"), "green": ("#4ea852", "#25291f"),
    "pink": ("#d0559a", "#2c2328"), "purple": ("#9370d0", "#28242f"),
    "blue": ("#3d8ed8", "#22272e"), "grey": ("#8a8a8a", "#2a2a2a"),
}
OVERRIDES = {
    "dark": {"note_text": "#f0f0f0", "note_dim": "#9a9a9a", "strip_icon": "#141414", "card": "#2b2b2b",
             "card_hover": "#353535", "card_sel": "#404040", "warn": "#ff6b5b", "tool_on": "#4a4a4a",
             "tool_hover": "#3a3a3a"},
    "light": {"note_text": "#1b1b1b", "note_dim": "#5e5e5e", "strip_icon": "#262626", "card": "#ffffff",
              "card_hover": "#eef5fc", "card_sel": "#d9eaf8", "warn": "#c42b1c", "tool_on": "#00000026",
              "tool_hover": "#00000014"},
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


def note_colours(colour):
    """{"strip", "body", "edge", "text", "dim", "icon"} of a note in the look shown now."""
    if MODE["now"] == "light":
        strip, body = NOTE_LIGHT.get(colour, NOTE_LIGHT["yellow"])
        edge = strip
    else:
        strip, body = NOTE_DARK.get(colour, NOTE_DARK["yellow"])
        edge = strip
    return {"strip": strip, "body": body, "edge": edge, "text": C["note_text"], "dim": C["note_dim"],
            "icon": C["strip_icon"]}


def swatch_edge(colour):
    """The outline of a colour swatch (dot in the Colour menu, bar in the notes list) that keeps
    its shape >= 3:1 on the menu, a hovered menu row and the list card: the pale light-look colours
    alone are 1.1-1.4:1 there (invisible), so they get a darker ring of the same hue; the dark
    look's colours are 2.6-3:1 on a hovered dark row, so they get a lighter one."""
    from PyQt6.QtGui import QColor
    if MODE["now"] == "light":
        return QColor(NOTE_LIGHT.get(colour, NOTE_LIGHT["yellow"])[0]).darker(260).name()
    return QColor(NOTE_DARK.get(colour, NOTE_DARK["yellow"])[0]).lighter(150).name()


use("dark")


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def note_font(self, size):
        return crisp.px_font(self.px(size), family=fonts.family("ui"))

    def note_qss(self, colour):
        """The style sheet of one note window."""
        n = note_colours(colour)
        px = self.px
        d = dict(n, px1=max(1, px(1)), r=px(3), pad=px(8), sel=C["accent"], th=px(1),
                 tool_on=C["tool_on"], tool_hover=C["tool_hover"],
                 scroll=n["strip"], sw=px(8))
        return """
QWidget#noteRoot { background:%(body)s; border:%(px1)dpx solid %(edge)s; }
QWidget#strip { background:%(strip)s; }
QWidget#bar { background:%(body)s; }
QTextEdit#body { background:%(body)s; color:%(text)s; border:none; padding:0 %(pad)dpx;
    selection-background-color:%(sel)s; selection-color:#ffffff; }
QToolButton#stripBtn { background:transparent; border:none; padding:%(th)dpx; }
QToolButton#stripBtn:hover { background:rgba(0,0,0,0.12); }
QToolButton#stripBtn:pressed { background:rgba(0,0,0,0.22); }
QToolButton#fmt { background:transparent; color:%(text)s; border:none; padding:%(th)dpx; border-radius:%(r)dpx; }
QToolButton#fmt:hover { background:%(tool_hover)s; }
QToolButton#fmt:checked { background:%(tool_on)s; }
QScrollBar:vertical { background:transparent; width:%(sw)dpx; margin:0; }
QScrollBar::handle:vertical { background:%(scroll)s; min-height:%(sw)dpx; border-radius:%(r)dpx; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
QSizeGrip { background:transparent; }
QLabel#hint { color:%(icon)s; background:transparent; padding:0 %(pad)dpx; }
""" % d

    def qss(self):
        """The application style sheet (notes list, menus, dialogs)."""
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), tb=px(2), pad="%dpx %dpx" % (px(4), px(6)),
                 bpad="%dpx %dpx" % (px(4), px(12)), tabpad="%dpx %dpx" % (px(5), px(14)), r=px(4))
        return base + """
QWidget#listRoot { background:%(window)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#dim { color:%(text_dim)s; }
QLabel#warn { color:%(warn)s; }
QTabBar::tab { background:%(window)s; color:%(text)s; padding:%(tabpad)s; border:none;
    border-bottom:%(tb)dpx solid transparent; }
QTabBar::tab:selected { border-bottom-color:%(accent)s; }
QTabBar::tab:hover:!selected { background:%(hover)s; }
QPushButton { padding:%(bpad)s; }
QPushButton#primary { background:%(accent_text_bg)s; color:%(accent_text)s; border:%(px1)dpx solid %(accent_text_bg)s; }
QPushButton#primary:hover { background:%(accent_hover)s; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    padding:%(pad)s; selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:focus { border-color:%(field_border_focus)s; }
QListView#notes { background:%(window)s; border:none; outline:0; }
""" % d
