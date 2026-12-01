"""Sizes, colours and the style sheet of the Fonts folder and the Font Viewer.

Model B of nfua_common.scale: Qt's own scaling is off, every size is a design size at 100 %
times the desktop scale, the UI text is the ui font role at 12 px (9 pt) drawn 1:1 without smoothing. Font
SAMPLES are drawn the way this PC draws text (smooth.py: the shell-wide smoothing setting).

The Control Panel roles (cp_*) are the Settings app's values for its classic Control Panel
window (the Settings app's look.py), so the Fonts folder sits next to it without a seam."""

from nfua_common import theme
from nfua_common.qt import crisp

# role: (dark, light)
PAIRS = {
    "cp_bg": ("#202020", "#ffffff"),
    "cp_bar": ("#191919", "#ffffff"),
    "cp_bar_text": ("#ffffff", "#000000"),
    "cp_field": ("#191919", "#ffffff"),
    "cp_field_border": ("#535353", "#d9d9d9"),
    "cp_field_hover": ("#7a7a7a", "#7eb4ea"),
    "cp_heading": ("#8ab4ff", "#1e43ad"),
    "cp_link": ("#4cc2ff", "#1e64c8"),
    "cp_link_hover": ("#99dcff", "#3399ff"),
    "cp_dim": ("#a6a6a6", "#6d6d6d"),
    "cp_rule": ("#3c3c3c", "#deecf9"),
    "cp_glyph": ("#ffffff", "#000000"),
    "cp_glyph_off": ("#6d6d6d", "#b0b0b0"),
    "pane_bg": ("#202020", "#ffffff"),            # the task pane on the left
    "cmdbar": ("#2b2b2b", "#f5f6f7"),             # Organize / Preview / Delete / Hide
    "cmdbar_line": ("#3c3c3c", "#e3e3e3"),
    "cmd_hover": ("#414141", "#e5f3ff"),
    "cmd_hover_border": ("#5a5a5a", "#cce8ff"),
    "item_hover": ("#353535", "#e5f3ff"),          # Explorer's item states
    "item_sel": ("#777777", "#cce8ff"),
    "item_sel_border": ("#8c8c8c", "#99d1ff"),
    "item_sel_inactive": ("#4a4a4a", "#d9d9d9"),
    "item_text": ("#ffffff", "#000000"),
    "item_text_hidden": ("#8a8a8a", "#8a8a8a"),
    "details_bg": ("#2b2b2b", "#f0f0f0"),         # the details pane at the bottom
    "details_label": ("#a6a6a6", "#6d6d6d"),
    "page": ("#ffffff", "#ffffff"),               # a font tile is a sheet of paper in both looks
    "page_edge": ("#8c8c8c", "#b4b4b4"),
    "page_shadow": ("#101010", "#e0e0e0"),
    "page_ink": ("#000000", "#000000"),
    "doc_bg": ("#191919", "#ffffff"),             # the Font Viewer's sheet
    "doc_text": ("#ffffff", "#000000"),
    "doc_dim": ("#a6a6a6", "#555555"),
    "doc_rule": ("#3c3c3c", "#d9d9d9"),
    "note_bg": ("#2d3b4a", "#fff4ce"),            # a plain information strip
    "note_text": ("#ffffff", "#000000"),
    "header_line": ("#3c3c3c", "#e5e5e5"),
}

MODE = {"now": "dark"}
C = {}


def table(mode):
    out = dict(theme.LIGHT if mode == "light" else theme.DARK)
    out.update({k: v[1 if mode == "light" else 0] for k, v in PAIRS.items()})
    return out


def use(mode):
    mode = "light" if mode == "light" else "dark"
    MODE["now"] = mode
    C.clear()
    C.update(table(mode))
    return C


use("dark")


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def pt_px(self, pt):
        """A size in points as device pixels (96 dpi at 100 %): 12 pt = 16 px x scale."""
        return max(1, int(round(pt * 96.0 / 72.0 * self.s)))

    def qss(self):
        px = self.px
        m = dict(theme.METRICS)
        m.update({"scrollbar": px(17), "scroll_handle_min": px(24),
                  "menu_row_pad": (px(4), px(34), px(4), px(32)),
                  "menu_separator_margin": (px(3), 0, px(3), px(30)),
                  "tooltip_pad": (px(2), px(4)), "button_pad": (px(3), px(10)),
                  "button_min": (px(75) - 2 * px(10), px(15))})
        try:
            from nfua_common.qt import marks
            mk = marks.for_sheet(C, px(13))
            base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m,
                                     indicators=True, **mk)
        except (ImportError, TypeError):
            base = theme.style_sheet(font=None, light=MODE["now"] == "light", metrics=m)
        d = dict(C, p1=max(1, px(1)), p2=px(2), p3=px(3), p4=px(4), p6=px(6), p8=px(8),
                 p10=px(10), p12=px(12), p16=px(16), p20=px(20), p24=px(24), p28=px(28),
                 p30=px(30), p34=px(34))
        return base + """
QMainWindow, QWidget#central, QWidget#content { background:%(cp_bg)s; color:%(text)s; }
QWidget#navbar { background:%(cp_bar)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#heading { color:%(cp_heading)s; }
QLabel#dim, QLabel#count { color:%(cp_dim)s; }
QLabel#note { background:%(note_bg)s; color:%(note_text)s; padding:%(p4)dpx %(p8)dpx; }
QWidget#taskpane { background:%(pane_bg)s; }
QLabel#paneTitle { color:%(cp_dim)s; }
QPushButton#link { background:transparent; border:none; color:%(cp_link)s; text-align:left;
    padding:%(p2)dpx 0; min-height:0; min-width:0; }
QPushButton#link:hover { color:%(cp_link_hover)s; text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QWidget#cmdbar { background:%(cmdbar)s; border-top:%(p1)dpx solid %(cmdbar_line)s;
    border-bottom:%(p1)dpx solid %(cmdbar_line)s; }
QToolButton#cmd { background:transparent; color:%(text)s; border:%(p1)dpx solid transparent;
    padding:%(p3)dpx %(p8)dpx; }
QToolButton#cmd:hover { background:%(cmd_hover)s; border-color:%(cmd_hover_border)s; }
QToolButton#cmd:pressed { background:%(item_sel)s; }
QToolButton#cmd:disabled { color:%(text_disabled)s; }
QToolButton#cmd::menu-indicator { image:none; width:0; }
QToolButton#nav { background:transparent; border:none; padding:%(p4)dpx; }
QToolButton#nav:hover { background:%(cmd_hover)s; }
QLineEdit#address, QLineEdit#search { background:%(cp_field)s; color:%(cp_bar_text)s;
    border:%(p1)dpx solid %(cp_field_border)s; padding:%(p3)dpx %(p6)dpx;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QWidget#addressStrip { background:%(cp_field)s; border:%(p1)dpx solid %(cp_field_border)s; }
QWidget#addressStrip:hover { border-color:%(cp_field_hover)s; }
QToolButton#crumb { background:transparent; color:%(cp_bar_text)s; border:%(p1)dpx solid transparent;
    padding:%(p1)dpx %(p4)dpx; }
QToolButton#crumb:hover { background:%(cmd_hover)s; border-color:%(cmd_hover_border)s; }
QLabel#crumbSep { color:%(cp_bar_text)s; padding:0 %(p1)dpx; }
QLineEdit#address:focus { border-color:%(accent)s; }
QLineEdit#address:hover, QLineEdit#search:hover { border-color:%(cp_field_hover)s; }
QLineEdit#search:focus { border-color:%(accent)s; }
QListView#tiles, QTreeView#details { background:%(cp_bg)s; color:%(item_text)s; border:none; outline:0; }
QTreeView#details::item { padding:0 %(p4)dpx; min-height:%(p24)dpx; border:none; }
QTreeView#details::item:hover { background:%(item_hover)s; }
QTreeView#details::item:selected { background:%(item_sel)s; color:%(item_text)s; }
QTreeView#details::item:selected:!active { background:%(item_sel_inactive)s; }
QHeaderView::section { background:%(cp_bg)s; color:%(cp_dim)s; border:none;
    border-right:%(p1)dpx solid %(header_line)s; padding:%(p4)dpx %(p6)dpx; }
QHeaderView::section:hover { background:%(item_hover)s; }
QWidget#detailsPane { background:%(details_bg)s; border-top:%(p1)dpx solid %(cmdbar_line)s; }
QLabel#detailsLabel { color:%(details_label)s; }
QWidget#doc, QScrollArea#docScroll { background:%(doc_bg)s; }
QWidget#viewerBar { background:%(cmdbar)s; border-bottom:%(p1)dpx solid %(cmdbar_line)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QWidget#strip { background:%(dialog_strip)s; border-top:%(p1)dpx solid %(dialog_strip_line)s; }
QComboBox { background:%(field)s; color:%(field_text)s; border:%(p1)dpx solid %(field_border)s; padding:%(p2)dpx %(p6)dpx; }
QComboBox:hover { border-color:%(field_border_hover)s; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:%(p1)dpx solid %(list_border)s;
    selection-background-color:%(hover)s; outline:0; }
QProgressBar { background:%(field)s; border:%(p1)dpx solid %(border)s; height:%(p16)dpx; text-align:center; color:%(text)s; }
QProgressBar::chunk { background:#06b025; }
QSplitter::handle { background:%(cmdbar_line)s; }
""" % d
