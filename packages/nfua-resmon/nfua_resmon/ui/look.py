"""Colours, sizes, fonts and the style sheet (dark / light, model B: Qt's own scaling is off and
every size is multiplied by the session scale here). Graph colours per resource are the Task
Manager's (its theme table), so both programs show CPU, memory, disk and network alike."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

# resource colours: dark = the Task Manager's Performance colours; light = the classic Resource
# Monitor: green (activity) and blue (the second measure) lines on a black graph area
RESOURCE = {
    "cpu": ("#3aa0dd", "#117dbb"), "cpu2": ("#24648a", "#0b4e75"),
    "mem": ("#b14fd6", "#8b12ae"), "mem2": ("#8b3fb0", "#6a0d86"),
    "disk": ("#6cc22e", "#4da60c"), "disk2": ("#3f7a17", "#2f6b05"),
    "net": ("#e08a3c", "#a74f01"), "net2": ("#8f5524", "#6b3301"),
}
OVERRIDES = {
    "dark": {"graph_bg": "#191919", "graph_grid": "#333333", "graph_frame": "#535353", "graph_text": "#dedede",
             "table": "#191919", "table_text": "#ffffff", "header_bar": "#2b2b2b", "header_bar_hover": "#353535",
             "header_text": "#ffffff", "header_dim": "#c8c8c8", "header_line": "#444444",
             "row_sel": "#0078d7", "row_sel_text": "#ffffff", "ticked_row": "#22303a", "ended": "#808080",
             "suspended": "#9a9a9a", "warn_red": "#ff6b5b", "chevron": "#c8c8c8", "pane_bg": "#202020"},
    "light": {"graph_bg": "#000000", "graph_grid": "#00602a", "graph_frame": "#8c8c8c", "graph_text": "#000000",
              "table": "#ffffff", "table_text": "#000000", "header_bar": "#e3e3e3", "header_bar_hover": "#d6e4f2",
              "header_text": "#000000", "header_dim": "#2b2b2b", "header_line": "#c4c4c4", "col_header": "#f5f5f5",
              "row_sel": "#3399ff", "row_sel_text": "#ffffff", "ticked_row": "#eef6fc", "ended": "#8a8a8a",
              "suspended": "#6d6d6d", "warn_red": "#c42b1c", "chevron": "#4a4a4a", "pane_bg": "#ffffff"},
}
OVERRIDES["dark"]["col_header"] = OVERRIDES["dark"]["table"]
# classic Resource Monitor graph colours (light look only)
CLASSIC = {"cpu": "#00d000", "cpu2": "#1e90ff", "mem": "#00d000", "mem2": "#1e90ff",
           "disk": "#00d000", "disk2": "#1e90ff", "net": "#00d000", "net2": "#1e90ff"}
MODE = {"now": "dark"}
C = {}


def table(mode):
    light = mode == "light"
    c = dict(theme.LIGHT if light else theme.DARK, **OVERRIDES["light" if light else "dark"])
    for k, (d, l) in RESOURCE.items():
        c[k] = CLASSIC[k] if light else d
    return c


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
        d = dict(C, px1=max(1, px(1)), item_h=px(18), tb=px(2), mb=px(7), pad="%dpx %dpx" % (px(2), px(5)),
                 tabpad="%dpx %dpx" % (px(4), px(12)), hdr_pad="%dpx %dpx %dpx %dpx" % (px(1), px(14), px(1), px(5)))
        return base + """
QAbstractItemView::indicator:selected { border-color:%(row_sel_text)s; background:transparent; }
QAbstractItemView::indicator:checked:selected { border-color:%(row_sel_text)s; background:%(accent)s; }
QMainWindow, QWidget#central { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(tb)dpx; }
QMenuBar::item { background:transparent; padding:%(tb)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QTabWidget::pane { border:none; border-top:%(px1)dpx solid %(line)s; background:%(window)s; }
QTabBar::tab { background:%(window)s; color:%(text)s; padding:%(tabpad)s; border:%(px1)dpx solid transparent;
    border-bottom:none; }
QTabBar::tab:selected { background:%(pane_bg)s; border-color:%(line)s; }
QTabBar::tab:hover:!selected { background:%(hover)s; }
QSplitter::handle { background:%(window)s; }
QWidget#leftpane, QWidget#rightpane, QScrollArea#graphs, QWidget#graphsInner { background:%(window)s; }
QTreeView { background:%(table)s; color:%(table_text)s; border:%(px1)dpx solid %(border)s; outline:0;
    alternate-background-color:%(table)s; }
QHeaderView::section { background:%(col_header)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(hdr_pad)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#note { color:%(text_dim)s; }
QLabel#warnText { color:%(warn_red)s; }
QToolButton#views { color:%(text)s; background:%(button)s; border:%(px1)dpx solid %(button_border)s; padding:%(pad)s; }
QToolButton#views::menu-indicator { image:none; width:0; }
QToolButton#views:hover { background:%(button_hover)s; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; padding:%(pad)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:focus { border-color:%(field_border_focus)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QPushButton:default { border:%(tb)dpx solid %(accent)s; }
QTextEdit#chain { background:%(table)s; color:%(table_text)s; border:%(px1)dpx solid %(border)s; }
""" % d


def amp(text):
    """Dynamic text (process names, search text, error texts) for a plain QLabel / button / menu title: "&"
    doubled, so the shell's access-key style never eats it ("R&D tool" stays as it is)."""
    return str(text).replace("&", "&&")
