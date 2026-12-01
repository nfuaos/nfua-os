"""Look shared by the Event Viewer windows: dark (same palette as the Explorer) and light, following
the shell-wide app mode (nfua_common.theme; see T and set_mode).  Fonts by role (nfua_common.fonts),
symbols by slot (nfua_common.assets: the library's shared symbol slots + assets/slots.json)."""

import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QIcon, QIconEngine, QPainter, QPainterPath, QPalette, QPen, QPixmap,
                         QPolygonF)
from PyQt6.QtWidgets import QApplication

HERE = os.path.dirname(os.path.abspath(__file__))
SLOTS = os.path.join(HERE, "assets", "slots.json")
_manifest = None


def manifest():
    """This app's icon slots (assets/slots.json)."""
    global _manifest
    if _manifest is None:
        from nfua_common import assets
        _manifest = assets.load(SLOTS)
    return _manifest


def ui_family():
    """The interface font: the shell's "ui" role (never a family named here)."""
    from nfua_common import fonts
    return fonts.family("ui")


def mono_family():
    """The monospace font: the shell's "mono" role (never a family named here)."""
    try:
        from nfua_common import fonts
        return fonts.family("mono").replace("'", "")
    except Exception:              # noqa: BLE001  a broken roles file: the generic family
        return "monospace"


def app_icon_file(size):
    """Picture file of slot eventviewer.app for SIZE: the user's set picture carried in icons/app
    (appicon.py), the exact PNG for that size, else the nearest larger one."""
    import appicon
    return appicon.path(size)

# Every interface colour, one value per mode: role -> (dark, light).  Dark = the look before the
# shell-wide switch (byte for byte); light = the classic light console look.  Picture colours (level
# marks, folders) are not here: they read on both.
T = {
    "nav": ("#191919", "#ffffff"), "bg": ("#202020", "#ffffff"), "chrome": ("#202020", "#f0f0f0"),
    "panel": ("#2b2b2b", "#f0f0f0"), "sel_inactive": ("#333333", "#d9d9d9"), "sel": ("#777777", "#cce8ff"),
    "hover": ("#4d4d4d", "#e5f3ff"), "border": ("#535353", "#adadad"), "text": ("#ffffff", "#000000"),
    "dim": ("#dedede", "#333333"), "grey": ("#9a9a9a", "#6d6d6d"), "blue": ("#4cc2ff", "#0066b4"),
    "disabled": ("#6d6d6d", "#6d6d6d"), "accent": ("#0078d7", "#0078d7"), "on_accent": ("#ffffff", "#ffffff"),
    "tip_border": ("#767676", "#767676"), "bar_hover": ("#414141", "#e5f3ff"), "bar_press": ("#4d4d4d", "#cce8ff"),
    "menu": ("#2b2b2b", "#f2f2f2"), "menu_border": ("#a0a0a0", "#cccccc"), "menu_sel": ("#414141", "#91c9f7"),
    "menu_sep": ("#808080", "#cccccc"), "menu_dis": ("#8a8a8a", "#6d6d6d"),
    "track": ("#171717", "#f0f0f0"), "handle": ("#4d4d4d", "#c2c2c2"), "handle_hover": ("#7a7a7a", "#a6a6a6"),
    "head_text": ("#dedede", "#000000"), "head_line_r": ("#636363", "#e5e5e5"), "head_line_b": ("#3a3a3a", "#e5e5e5"),
    "head_hover": ("#434343", "#d9ebf9"), "head_press": ("#838383", "#bcdcf4"), "splitter": ("#2b2b2b", "#e5e5e5"),
    "box_border": ("#c8c8c8", "#333333"), "box_bg": ("#1a1a1a", "#ffffff"), "box_hover": ("#ffffff", "#0078d7"),
    "box_dis": ("#555555", "#bfbfbf"), "box_dis_bg": ("#2b2b2b", "#f0f0f0"),
    "button": ("#333333", "#e1e1e1"), "button_border": ("#9b9b9b", "#adadad"), "button_hover": ("#3d3d3d", "#e5f1fb"),
    "button_hover_border": ("#d6d6d6", "#0078d7"), "button_press": ("#666666", "#cce4f7"),
    "field": ("#1a1a1a", "#ffffff"), "field_border": ("#7a7a7a", "#7a7a7a"), "field_dis": ("#4a4a4a", "#cccccc"),
    "tab_hover": ("#3a3a3a", "#e5f3ff"), "tool_hover": ("#3d3d3d", "#e5f3ff"), "tool_hover_border": ("#5a5a5a", "#cce8ff"),
    "tool_press": ("#555555", "#cce8ff"), "line": ("#3a3a3a", "#d9d9d9"), "filter_bar": ("#262626", "#f7f7f7"),
    "section_hover": ("#333333", "#e5f3ff"), "section_text": ("#cfcfcf", "#333333"),
    "alt_base": ("#262626", "#f7f7f7"), "placeholder": ("#a0a0a0", "#6d6d6d"), "mid": ("#555555", "#a0a0a0"),
    "dark": ("#1a1a1a", "#a0a0a0"), "light": ("#555555", "#ffffff"), "midlight": ("#444444", "#e3e3e3"),
    "shadow": ("#000000", "#696969"),
    # glyphs and drawn icons
    "glyph": ("#ffffff", "#000000"), "chevron": ("#b8b8b8", "#606060"), "g_green": ("#7fd37f", "#107c10"),
    "g_blue": ("#9fd0ff", "#0063b1"), "g_grey": ("#9a9a9a", "#6d6d6d"), "g_yellow": ("#f2c94c", "#b88600"),
    "g_log": ("#7fb7e8", "#0063b1"), "g_unit": ("#9fd59f", "#107c10"), "g_saved": ("#e8b77f", "#ca5010"),
    "doc_edge": ("#d8d8d8", "#606060"), "doc_fill": ("#2b2b2b", "#ffffff"), "screen": ("#1f3b57", "#cce8ff"),
}
MODE = "dark"


def colours(mode=None):
    """{role: "#rrggbb"} of a mode (default: the one in force)."""
    i = 1 if (mode or MODE) == "light" else 0
    return {k: v[i] for k, v in T.items()}


def c(role):
    """A role's colour in the mode in force; anything that is not a role passes through."""
    v = T.get(role)
    return v[1 if MODE == "light" else 0] if v else role


def q(role):
    return QColor(c(role))


def _set_globals():
    g = globals()
    for name, role in (("C_NAV", "nav"), ("C_BG", "bg"), ("C_PANEL", "panel"), ("C_SEL", "sel_inactive"),
                       ("C_SELF", "sel"), ("C_HOVER", "hover"), ("C_BORDER", "border"), ("C_TEXT", "text"),
                       ("C_DIM", "dim"), ("C_GREY", "grey"), ("C_BLUE", "blue")):
        g[name] = q(role)


def set_mode(mode):
    """Switch the table; drawn icons follow at their next paint (their engine reads MODE)."""
    global MODE
    MODE = "light" if mode == "light" else "dark"
    _set_globals()


_set_globals()

STYLE_TEMPLATE = """
* { font-family:'%(ui_font)s'; font-size:9pt; }
QMainWindow, QWidget#central { background:%(chrome)s; }
QToolTip { background:%(panel)s; color:%(text)s; border:1px solid %(tip_border)s; padding:2px 4px; }
QMenuBar { background:%(chrome)s; color:%(text)s; border:none; padding:0 2px; }
QMenuBar::item { background:transparent; padding:3px 8px; }
QMenuBar::item:selected { background:%(bar_hover)s; }
QMenuBar::item:pressed { background:%(bar_press)s; }
QMenu { background:%(menu)s; color:%(text)s; border:1px solid %(menu_border)s; padding:2px 0; }
QMenu::item { padding:4px 34px 4px 32px; background:transparent; }
QMenu::item:selected { background:%(menu_sel)s; }
QMenu::item:disabled { color:%(disabled)s; }
QMenu::separator { height:1px; background:%(menu_sep)s; margin:3px 0 3px 30px; }
QMenu::icon { padding-left:8px; }
QMenu::indicator { width:14px; height:14px; left:9px; }
QMenu::right-arrow { margin-right:8px; }
QScrollBar:vertical { background:%(track)s; width:17px; margin:0; }
QScrollBar:horizontal { background:%(track)s; height:17px; margin:0; }
QScrollBar::handle:vertical { background:%(handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:horizontal { background:%(handle)s; min-width:24px; margin:1px 0; }
QScrollBar::handle:hover { background:%(handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(track)s; }
QAbstractScrollArea::corner { background:%(track)s; }
QTreeView, QListView, QTreeWidget { background:%(bg)s; color:%(text)s; border:none; outline:0;
    selection-background-color:%(sel)s; selection-color:%(text)s; }
QTreeView::item { height:22px; border:none; padding-left:2px; }
QTreeView::item:hover { background:%(hover)s; }
QTreeView::item:selected { background:%(sel)s; color:%(text)s; }
QTreeView::item:selected:!active { background:%(sel_inactive)s; }
QTableView { background:%(bg)s; color:%(text)s; border:none; outline:0; gridline-color:%(bg)s;
    selection-background-color:%(sel)s; selection-color:%(text)s; }
QTableView::item { border:none; padding-left:4px; }
QTableView::item:selected { background:%(sel)s; color:%(text)s; }
QTableView::item:selected:!active { background:%(sel_inactive)s; }
QTreeView#nav { background:%(nav)s; }
QTreeView#nav::item { height:24px; }
QTreeView::branch { background:transparent; }
QTreeView::branch:has-children:closed { image:url(%(closed)s); }
QTreeView::branch:has-children:open { image:url(%(open)s); }
QHeaderView { background:%(bg)s; border:none; }
QHeaderView::section { background:%(bg)s; color:%(head_text)s; border:none;
    border-right:1px solid %(head_line_r)s; border-bottom:1px solid %(head_line_b)s; padding:3px 6px 4px 6px; }
QHeaderView::section:hover { background:%(head_hover)s; }
QHeaderView::section:pressed { background:%(head_press)s; }
QSplitter::handle { background:%(splitter)s; }
QDialog, QMessageBox, QInputDialog { background:%(panel)s; color:%(text)s; }
QLabel { color:%(text)s; }
QLabel:disabled { color:%(disabled)s; }
QLabel[role="dim"] { color:%(dim)s; }
QLabel[role="dim"]:disabled { color:%(disabled)s; }
QLabel#evtop { background:%(panel)s; padding:4px 8px; color:%(text)s; }
QLabel#evfilt { background:%(filter_bar)s; padding:3px 8px; color:%(dim)s; border-top:1px solid %(line)s; }
QLabel#msgpage { color:%(dim)s; padding:30px; }
QWidget#previewhead { background:%(panel)s; }
QPushButton { background:%(button)s; color:%(text)s; border:1px solid %(button_border)s; padding:3px 16px; min-width:52px; min-height:15px; }
QPushButton:hover { border-color:%(button_hover_border)s; background:%(button_hover)s; }
QPushButton:default { border:2px solid %(accent)s; }
QPushButton:pressed { background:%(button_press)s; }
QPushButton:disabled { color:%(disabled)s; border-color:%(box_dis)s; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QDateTimeEdit, QSpinBox {
    background:%(field)s; color:%(text)s; border:1px solid %(field_border)s; selection-background-color:%(accent)s; }
QLineEdit { padding:2px 4px; }
QLineEdit:disabled, QComboBox:disabled { color:%(disabled)s; border-color:%(field_dis)s; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QDateTimeEdit:focus { border-color:%(accent)s; }
QComboBox { padding:2px 4px; }
QComboBox::drop-down { border:none; width:18px; }
QComboBox::down-arrow { image:url(%(open)s); width:9px; height:9px; }
QComboBox QAbstractItemView { background:%(menu)s; color:%(text)s; border:1px solid %(menu_border)s;
    selection-background-color:%(menu_sel)s; outline:0; }
QTabWidget::pane { border:1px solid %(border)s; top:-1px; background:%(bg)s; }
QTabBar::tab { background:%(panel)s; color:%(dim)s; border:1px solid %(border)s; padding:3px 12px; margin-right:-1px; }
QTabBar::tab:selected { background:%(bg)s; color:%(text)s; border-bottom-color:%(bg)s; }
QTabBar::tab:hover:!selected { background:%(tab_hover)s; }
QGroupBox { color:%(text)s; border:1px solid %(border)s; margin-top:8px; padding-top:6px; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 3px; }
QToolBar { background:%(chrome)s; border:none; spacing:0; padding:1px 2px; }
QToolButton { background:transparent; border:1px solid transparent; padding:2px; color:%(text)s; }
QToolButton:hover { background:%(tool_hover)s; border-color:%(tool_hover_border)s; }
QToolButton:pressed { background:%(tool_press)s; }
QToolButton:disabled { color:%(disabled)s; }
QStatusBar { background:%(chrome)s; color:%(dim)s; }
QFrame#line { background:%(line)s; }
"""


def indicators(folder, mode=None):
    """Check boxes and radio buttons (also the ticks in lists): nfua_common's shared accent form
    (0.1.21), in this app's own colours; the mark pictures are drawn into `folder`."""
    from nfua_common import theme
    from nfua_common.qt import marks
    k = colours(mode)
    c = dict(theme.colours((mode or MODE) == "light"), text=k["text"], text_disabled=k["disabled"],
             accent=k["accent"], accent_text=k["on_accent"], box_border=k["box_border"], box_bg=k["box_bg"],
             box_hover=k["box_hover"], box_disabled=k["box_dis"], box_disabled_bg=k["box_dis_bg"])
    return theme.indicator_qss(c, **marks.for_sheet(c, theme.METRICS["indicator"], folder=folder))


def style_sheet(imgs, mode=None):
    return STYLE_TEMPLATE % dict(colours(mode), ui_font=ui_family(), **imgs) + indicators(os.path.dirname(imgs["closed"]), mode)


def palette(mode=None):
    k = colours(mode)
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, col in ((R.Window, "panel"), (R.WindowText, "text"), (R.Base, "bg"),
                      (R.AlternateBase, "alt_base"), (R.Text, "text"), (R.Button, "button"),
                      (R.ButtonText, "text"), (R.BrightText, "text"), (R.Highlight, "accent"),
                      (R.HighlightedText, "on_accent"), (R.ToolTipBase, "panel"), (R.ToolTipText, "text"),
                      (R.PlaceholderText, "placeholder"), (R.Link, "blue"), (R.Mid, "mid"),
                      (R.Dark, "dark"), (R.Light, "light"), (R.Midlight, "midlight"), (R.Shadow, "shadow")):
        p.setColor(role, QColor(k[col]))
    for role in (R.Text, R.WindowText, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(k["disabled"]))
    return p


STYLE = STYLE_TEMPLATE % dict(colours("dark"), ui_font="%(ui_font)s", **{k: f"%({k})s" for k in ("closed", "open")})


def dark_palette():
    return palette("dark")


# ---------------------------------------------------------------- symbols (by slot)
# Every symbol is a shared slot of the library (nfua_common 0.2.13: the user's System UI Line set, tinted;
# a Fluent stand-in for a gap). The ones this app once kept as its own glyph slots are the shared slots
# that replace their old icon-font code points (assets.slot_for_code); this file never names a font.
from nfua_common import assets as _assets  # noqa: E402

G_BACK, G_FWD, G_REFRESH, G_FIND, G_SAVE = "symbol.back", "symbol.forward", "symbol.refresh", "symbol.search", "symbol.save"
G_CLOSE, G_COPY, G_GEAR, G_POWER = "symbol.cancel", "symbol.copy", "symbol.settings", "symbol.power"
G_CHEVRON_R, G_CHEVRON_D, G_UP = "symbol.chevron-right", "symbol.chevron-down", "symbol.chevron-up"
G_FILTER, G_HELP, G_OPEN, G_EYE, G_PAGE = (_assets.slot_for_code(c) for c in (0xE71C, 0xE897, 0xED25, 0xE7B3, 0xE8A1))
G_PANE_OPEN, G_PANE_CLOSE = (_assets.slot_for_code(c) for c in (0xE8A0, 0xE89F))


def draw_glyph(p, slot, cx, cy, size, color):
    """Symbol SLOT `size` px large centred on (cx, cy) in COLOR (qt.assets.draw_slot); False when
    nothing resolves."""
    from nfua_common.qt import assets as qassets
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


def dpr():
    app = QApplication.instance()
    return app.devicePixelRatio() if app else 1.0


def _canvas(w, h):
    r = dpr()
    pm = QPixmap(int(round(w * r)), int(round(h * r)))
    pm.setDevicePixelRatio(r)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, p


_icons = {}
_engines = []


class _DrawnIcon(QIconEngine):
    """An icon drawn at paint time in the colours of the mode in force: a QIcon made once stays
    right after a dark/light change (the next paint redraws it; pixmaps cached per mode)."""

    def __init__(self, draw):
        super().__init__()
        self.draw = draw                  # draw(painter, size, disabled)
        self.cache = {}

    def pixmap(self, size, mode, state):
        r = dpr()
        dis = mode == QIcon.Mode.Disabled
        key = (MODE, size.width(), size.height(), dis, r)
        pm = self.cache.get(key)
        if pm is None:
            w, h = size.width(), size.height()
            pm = QPixmap(max(1, int(round(w * r))), max(1, int(round(h * r))))
            pm.setDevicePixelRatio(r)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.scale(w / 16.0, h / 16.0)
            self.draw(p, 16, dis)
            p.end()
            self.cache[key] = pm
        return pm

    def paint(self, p, rect, mode, state):
        p.drawPixmap(rect, self.pixmap(rect.size(), mode, state))

    def clone(self):
        return _DrawnIcon(self.draw)


def drawn_icon(key, draw):
    ic = _icons.get(key)
    if ic is None:
        eng = _DrawnIcon(draw)
        _engines.append(eng)
        ic = _icons[key] = QIcon(eng)
    return ic


def glyph_icon(code, color="glyph", size=16, em=None, disabled=None):
    """A symbol slot; colours are roles of T (or plain "#rrggbb"), read at paint time."""
    def draw(p, _s, dis):
        col = c(disabled or "disabled") if dis else c(color)
        k = 16.0 / size
        if not draw_glyph(p, code, 8, 8, (em or size * 0.9) * k, col):
            p.setPen(QPen(QColor(col), 1.2))
            p.drawRect(QRectF(3, 3, 10, 10))
    return drawn_icon(("g", code, color, size, em, disabled), draw)


# ---------------------------------------------------------------- level icons (drawn in code, our own)
LEVEL_COLORS = {1: "#c50f1f", 2: "#e81123", 3: "#ffb900", 4: "#2b88d8"}


def level_pixmap(level, size=16):
    key = ("lvl", level, size, dpr())
    pm = _icons.get(key)
    if pm is not None:
        return pm
    pm, p = _canvas(size, size)
    c = size / 2
    col = QColor(LEVEL_COLORS.get(level, "#2b88d8"))
    if level == 3:
        tri = QPolygonF([QPointF(c, 1.2), QPointF(size - 0.8, size - 1.6), QPointF(0.8, size - 1.6)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(tri)
        p.setBrush(QColor("#1a1a1a"))
        p.drawRoundedRect(QRectF(c - 0.9, 5.2, 1.8, 5.2), 0.8, 0.8)
        p.drawEllipse(QPointF(c, 12.1), 1.05, 1.05)
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawEllipse(QRectF(0.8, 0.8, size - 1.6, size - 1.6))
        p.setBrush(QColor("#ffffff"))
        if level == 4:                      # i
            p.drawEllipse(QPointF(c, 4.6), 1.1, 1.1)
            p.drawRoundedRect(QRectF(c - 0.95, 6.6, 1.9, 5.6), 0.6, 0.6)
        elif level == 1:                    # ! on dark red, with a ring: critical
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ff9aa2"), 1.0))
            p.drawEllipse(QRectF(1.3, 1.3, size - 2.6, size - 2.6))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawRoundedRect(QRectF(c - 1.0, 3.6, 2.0, 5.8), 0.8, 0.8)
            p.drawEllipse(QPointF(c, 11.6), 1.15, 1.15)
        else:                               # x
            p.setPen(QPen(QColor("#ffffff"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            d = 3.1
            p.drawLine(QPointF(c - d, c - d), QPointF(c + d, c + d))
            p.drawLine(QPointF(c + d, c - d), QPointF(c - d, c + d))
    p.end()
    _icons[key] = pm
    return pm


def level_icon(level):
    key = ("lvlicon", level, dpr())
    ic = _icons.get(key)
    if ic is None:
        pm = level_pixmap(level)
        ic = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
            ic.addPixmap(pm, mode)                 # no selection tint
        _icons[key] = ic
    return ic


# ---------------------------------------------------------------- tree icons (drawn)
def folder_icon(open_=False):
    key = ("folder", open_, dpr())
    ic = _icons.get(key)
    if ic is None:
        pm, p = _canvas(16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#c99a2e"))
        path = QPainterPath()
        path.moveTo(1, 3)
        path.lineTo(6, 3)
        path.lineTo(7.5, 4.5)
        path.lineTo(15, 4.5)
        path.lineTo(15, 13.5)
        path.lineTo(1, 13.5)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(QColor("#f2c94c"))
        if open_:
            p.drawPolygon(QPolygonF([QPointF(3, 7), QPointF(15.6, 7), QPointF(14, 13.5), QPointF(1, 13.5)]))
        else:
            p.drawRect(QRectF(1, 6, 14, 7.5))
        p.end()
        ic = _icons[key] = QIcon(pm)
    return ic


def log_icon(color="g_log"):
    def draw(p, _s, _dis):
        p.setPen(QPen(q("doc_edge"), 1))
        p.setBrush(q("doc_fill"))
        p.drawRect(QRectF(2.5, 1.5, 11, 13))
        p.setPen(QPen(q(color), 1))
        for y in (4.5, 7.5, 10.5):
            p.drawLine(QPointF(4.5, y), QPointF(11.5, y))
    return drawn_icon(("log", color), draw)


def root_icon():
    def draw(p, _s, _dis):
        p.setPen(QPen(q("doc_edge"), 1))
        p.setBrush(q("screen"))
        p.drawRect(QRectF(1.5, 2.5, 13, 9))
        p.drawLine(QPointF(8, 11.5), QPointF(8, 13.5))
        p.drawLine(QPointF(4.5, 14.5), QPointF(11.5, 14.5))
        p.setPen(QPen(QColor("#ffb900"), 1.2))
        p.drawPolyline(QPolygonF([QPointF(3, 9), QPointF(5.5, 6), QPointF(8, 8), QPointF(10.5, 4.5), QPointF(13, 7)]))
    return drawn_icon(("root",), draw)


def filter_icon():
    return glyph_icon(G_FILTER, "g_blue", 16, 13)


def branch_images(tmpdir, mode=None):
    """Small chevron PNGs (1x and @2x) for the style sheet, in the colours of `mode` (dark ones
    straight in tmpdir as before, light ones in tmpdir/light); {closed, open}. The tick and radio
    dot come from nfua_common.qt.marks (see indicators)."""
    from PyQt6.QtGui import QImage
    mode = mode or MODE
    k = colours(mode)
    if mode == "light":
        tmpdir = os.path.join(tmpdir, "light")
    os.makedirs(tmpdir, exist_ok=True)
    out = {}
    for name, rot in (("closed", 0), ("open", 90)):
        base = os.path.join(tmpdir, f"chevron_{name}")
        for scale, suffix in ((1, ""), (2, "@2x")):
            path = f"{base}{suffix}.png"
            if os.path.exists(path):
                continue
            img = QImage(16 * scale, 16 * scale, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.scale(scale, scale)
            p.translate(8, 8)
            p.rotate(rot)
            p.setPen(QPen(QColor(k["chevron"]), 1.1))
            p.drawPolyline(QPolygonF([QPointF(-1.75, -3.5), QPointF(1.75, 0), QPointF(-1.75, 3.5)]))
            p.end()
            img.save(path)
        out[name] = base + ".png"
    return out


