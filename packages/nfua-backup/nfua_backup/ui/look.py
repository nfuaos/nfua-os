"""Colours, sizes and the style sheet (dark / light, model B: Qt's own scaling is off and every
size is multiplied by the session scale here). Every colour comes from the library's table plus
the few of this window below, one value per mode."""
from nfua_common import paths, theme
from nfua_common.qt import crisp, marks

from . import spinlook

OWN = {
    "dark": {"nav": "#2b2b2b", "nav_hover": "#3a3a3a", "nav_sel": "#0078d7", "nav_sel_text": "#ffffff",
             "heading": "#ffffff", "warn": "#ff6b5b", "good": "#6cc24a", "box": "#252525", "box_line": "#3a3a3a",
             "bar_bg": "#3a3a3a", "bar": "#06b025"},
    "light": {"nav": "#f0f4f9", "nav_hover": "#dce8f5", "nav_sel": "#cce4f7", "nav_sel_text": "#000000",
              "heading": "#1e3287", "warn": "#c42b1c", "good": "#107c10", "box": "#ffffff", "box_line": "#d9d9d9",
              "bar_bg": "#e6e6e6", "bar": "#06b025"},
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

    def qss(self, spin=True):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), pad="%dpx %dpx" % (px(3), px(6)), navpad="%dpx %dpx" % (px(5), px(12)),
                 h1=px(20), h2=px(14), barh=px(16), r=px(2), gpad=px(10))
        return base + """
QMainWindow, QWidget#central, QStackedWidget, QWidget#page, QScrollArea#pageScroll { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; }
QMenuBar::item { background:transparent; padding:%(pad)s; }
QMenuBar::item:selected { background:%(hover)s; }
QListWidget#nav { background:%(nav)s; color:%(text)s; border:none; outline:0; padding-top:%(gpad)dpx; }
QListWidget#nav::item { padding:%(navpad)s; border:none; }
QListWidget#nav::item:hover { background:%(nav_hover)s; }
QListWidget#nav::item:selected { background:%(nav_sel)s; color:%(nav_sel_text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#h1 { color:%(heading)s; font-size:%(h1)dpx; }
QLabel#h2 { color:%(heading)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#dim, QLabel#key { color:%(text_dim)s; }
QLabel#warn { color:%(warn)s; }
QLabel#warnBig { color:%(warn)s; font-size:%(h2)dpx; font-weight:bold; }
QLabel#good { color:%(good)s; }
QFrame#box { background:%(box)s; border:%(px1)dpx solid %(box_line)s; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(box_line)s; margin-top:%(h2)dpx; padding:%(gpad)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(gpad)dpx; padding:0 %(r)dpx; color:%(heading)s; }
QProgressBar { background:%(bar_bg)s; border:%(px1)dpx solid %(box_line)s; height:%(barh)dpx; text-align:center;
    color:%(text)s; }
QProgressBar::chunk { background:%(bar)s; }
QTreeView, QListWidget, QTableWidget { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s;
    outline:0; selection-background-color:%(selected)s; selection-color:%(text)s; }
QListWidget#nav { border:none; }
QHeaderView::section { background:%(list)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(pad)s; }
QLineEdit, QSpinBox, QTimeEdit, QComboBox { background:%(field)s; color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s; padding:%(pad)s; selection-background-color:%(accent)s; }
QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus { border-color:%(field_border_focus)s; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; }
QDialog, QMessageBox { background:%(dialog)s; color:%(text)s; }
QPushButton#link { background:transparent; border:none; color:%(link)s; text-align:left; padding:0; }
QPushButton#link:hover { text-decoration:underline; }
QPushButton#link:disabled { color:%(text_disabled)s; }
QTextEdit#preview { background:%(list)s; color:%(text)s; border:%(px1)dpx solid %(list_border)s; }
""" % d + (self.spin_css() if spin else "")

    def spin_css(self):
        """Clear up / down buttons on every number and time box (spinlook)."""
        return spinlook.spin_css(C, scale=self.s, font_px=self.px(12),
                                 folder=paths.cache_dir("backup", "arrows"))
