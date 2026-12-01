"""The Esports look of the Game Library: carbon panels, chamfered corners (cut top-left and
bottom-right, like the user's Esports folder set), a thin gold line on cards, the shell's
accent (NFUA Blue by default) for selection and focus, gold for Play.

Model B: Qt's own scaling is off; every size is multiplied by the session scale here. Colours
come in a dark and a light table (house rule); the accent follows the shell-wide accent.
"""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from nfua_common import fonts, theme
from nfua_common.qt import crisp, marks

OVERRIDES = {
    "dark": {
        "window": "#0a0e15", "nav": "#0d121c", "panel": "#0f1520", "card": "#131b28", "card_top": "#182233",
        "card_border": "#263247", "line": "#1d2738", "text": "#e8edf6", "text_dim": "#8d9bb3",
        "text_faint": "#5b6880", "gold": "#fbbf24", "gold_fill": "#f5a70b", "gold_hover": "#fcc93f",
        "gold_text": "#14110a", "gold_line": "#c99a1d", "glow": "#38bdf8", "running": "#22ff78",
        "danger": "#ff374b", "field": "#0b111b", "field_text": "#e8edf6", "field_border": "#2a3850",
        "field_border_focus": "#38bdf8", "chip": "#0b1019", "chip_text": "#cfd8e6", "hover_tile": "#38bdf8",
        "carbon_a": "#0f1520", "carbon_b": "#121a26", "tile_a": "#1d2738", "tile_b": "#0c1119",
        "shade": "#000000", "seg": "#0b111b", "seg_on_text": "#ffffff", "nav_hover": "#151d2b",
        "note": "#ffb35a", "play_top": "#fbbf24", "play_hover": "#fcd34d", "play_bottom": "#f59e0b",
        "tile_gold": "#fbbf24",
    },
    "light": {
        "window": "#e9edf3", "nav": "#dfe5ee", "panel": "#f4f6fa", "card": "#ffffff", "card_top": "#ffffff",
        "card_border": "#c3cedd", "line": "#d3dbe6", "text": "#0f1723", "text_dim": "#4a5568",
        "text_faint": "#7f8a9c", "gold": "#b86e00", "gold_fill": "#f5a70b", "gold_hover": "#fbbf24",
        "gold_text": "#14110a", "gold_line": "#d9921a", "glow": "#0ea5e9", "running": "#0f9d58",
        "danger": "#d1243a", "field": "#ffffff", "field_text": "#0f1723", "field_border": "#b7c3d4",
        "field_border_focus": "#0078d7", "chip": "#0b1019", "chip_text": "#e8edf6", "hover_tile": "#0ea5e9",
        "carbon_a": "#e3e8f0", "carbon_b": "#e9edf3", "tile_a": "#2a3445", "tile_b": "#121822",
        "shade": "#000000", "seg": "#ffffff", "seg_on_text": "#ffffff", "nav_hover": "#d3dbe6",
        "note": "#9a5b00", "play_top": "#fbbf24", "play_hover": "#fcd34d", "play_bottom": "#f59e0b",
        "tile_gold": "#fbbf24",
    },
}
MODE = {"now": "dark"}
C = {}


def table(mode):
    light = mode == "light"
    t = dict(theme.LIGHT if light else theme.DARK, **OVERRIDES["light" if light else "dark"])
    return theme.with_accent(t, "light" if light else "dark")


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))
    return C


use("dark")


def qc(name, alpha=None):
    c = QColor(C.get(name, name))
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


def chamfer_path(r, cut, corners="tl,br"):
    """A rectangle with the named corners cut at 45° (tl tr br bl)."""
    r = QRectF(r)
    cs = set(corners.split(","))
    c = float(cut)
    p = QPainterPath()
    p.moveTo(r.left() + (c if "tl" in cs else 0), r.top())
    p.lineTo(r.right() - (c if "tr" in cs else 0), r.top())
    if "tr" in cs:
        p.lineTo(r.right(), r.top() + c)
    p.lineTo(r.right(), r.bottom() - (c if "br" in cs else 0))
    if "br" in cs:
        p.lineTo(r.right() - c, r.bottom())
    p.lineTo(r.left() + (c if "bl" in cs else 0), r.bottom())
    if "bl" in cs:
        p.lineTo(r.left(), r.bottom() - c)
    p.lineTo(r.left(), r.top() + (c if "tl" in cs else 0))
    p.closeSubpath()
    return p


def carbon_brush(s):
    """A faint carbon-weave tile (2 x 2 blocks of diagonal strokes), drawn at scale S."""
    n = max(4, int(round(6 * s)))
    pm = QPixmap(2 * n, 2 * n)
    pm.fill(qc("carbon_a"))
    p = QPainter(pm)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(qc("carbon_b"))
    p.drawRect(0, 0, n, n)
    p.drawRect(n, n, n, n)
    pen = QPen(qc("shade", 0.18 if MODE["now"] == "dark" else 0.05))
    pen.setWidth(max(1, int(s)))
    p.setPen(pen)
    for i in range(0, n, max(2, int(round(2 * s)))):
        p.drawLine(i, 0, i, n)
        p.drawLine(n, n + i, 2 * n, n + i)
    p.end()
    return QBrush(pm)


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold, family=fonts.family("ui"))

    def heading(self, size=12, spacing=1.5):
        """Esports headings: bold capitals with a little letter spacing."""
        from PyQt6.QtGui import QFont
        f = crisp.px_font(self.px(size), bold=True, family=fonts.family("ui"))
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(1, self.px(spacing)))
        return f

    def cut(self, v=10):
        return max(2, self.px(v))

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 14}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), px2=px(2), pad="%dpx %dpx" % (px(4), px(8)),
                 bpad="%dpx %dpx" % (px(6), px(14)), fs=px(12), fs_small=px(11))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QWidget#nav { background:%(nav)s; }
QWidget#panel, QScrollArea#panelScroll, QWidget#panelInner { background:%(panel)s; }
QScrollArea#gridScroll, QWidget#gridInner { background:%(window)s; border:none; }
QScrollArea { border:none; }
QLabel { color:%(text)s; background:transparent; }
QLabel#dim { color:%(text_dim)s; }
QLabel#faint { color:%(text_faint)s; }
QLabel#note { color:%(note)s; }
QLabel#statValue { color:%(text)s; }
QLabel#statLabel { color:%(text_dim)s; }
QLabel#path { color:%(text_dim)s; }
QLineEdit, QSpinBox, QComboBox { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    padding:%(pad)s; border-radius:0; selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color:%(field_border_focus)s; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color:%(text_faint)s; }
QLineEdit#readonly { color:%(text_dim)s; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; outline:0; }
QPushButton { background:%(card)s; color:%(text)s; border:%(px1)dpx solid %(card_border)s; padding:%(bpad)s;
    border-radius:0; }
QPushButton:hover { border-color:%(glow)s; }
QPushButton:pressed { background:%(line)s; }
QPushButton:disabled { color:%(text_faint)s; border-color:%(line)s; }
QPushButton:focus { border-color:%(field_border_focus)s; }
QPushButton#primary { background:%(play_top)s; color:%(gold_text)s; border:%(px1)dpx solid %(play_bottom)s; font-weight:bold; }
QPushButton#primary:hover { background:%(play_hover)s; }
QPushButton#primary:focus { border-color:%(field_border_focus)s; }
QToolButton { background:transparent; color:%(text)s; border:%(px1)dpx solid transparent; padding:%(px2)dpx; border-radius:0; }
QToolButton:hover { border-color:%(glow)s; background:%(nav_hover)s; }
QToolButton:checked { border-color:%(accent)s; }
QLineEdit QToolButton { background:transparent; border:none; padding:0; }
QCheckBox { color:%(text)s; spacing:%(px2)dpx; }
QTreeView#gameList { background:%(window)s; alternate-background-color:%(panel)s; color:%(text)s; border:none;
    outline:0; selection-background-color:%(accent)s; selection-color:#ffffff; }
QTreeView#gameList::item { padding:0 %(px2)dpx; border:none; }
QTreeView#gameList::item:selected { background:%(accent)s; color:#ffffff; }
QTreeView#gameList::item:hover:!selected { background:%(nav_hover)s; }
QTreeView#gameList QHeaderView::section { background:%(nav)s; color:%(text_dim)s; border:none;
    border-bottom:%(px1)dpx solid %(gold_line)s; border-right:%(px1)dpx solid %(line)s; padding:%(pad)s; font-weight:bold; }
QTreeView#gameList QHeaderView::section:hover { color:%(text)s; }
""" % d + self.spin_css()

    def spin_css(self):
        from nfua_common.qt import spinbox_css
        try:
            return spinbox_css(C, scale=self.s, font_px=self.px(12))
        except Exception:
            return ""
