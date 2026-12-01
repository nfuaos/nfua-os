"""Dark/Light palette, accent sync, and crisp scaled QSS for `nfua-polkit-agent`."""
from nfua_common import theme
from nfua_common.qt import crisp, marks

OWN = {
    "dark": {
        "card": "#262626",
        "card_line": "#3d3d3d",
        "details_bg": "#1c1c1c",
        "banner_warn": "#b45309",
        "banner_warn_border": "#d97706",
        "banner_warn_sub": "#fef3c7",
        "banner_ink": "#ffffff",
        "banner_sub": "#e6f2ff",
        "caps_bg": "#3f2e0e",
        "caps_border": "#d97706",
        "caps_text": "#fcd34d",
        "err_bg": "#47191d",
        "err_border": "#dc2626",
        "err_text": "#fca5a5",
        "pill_bg": "#333333",
        "pill_hover": "#424242",
        "pill_border": "#575757",
    },
    "light": {
        "card": "#ffffff",
        "card_line": "#d6d6d6",
        "details_bg": "#f7f7f7",
        "banner_warn": "#b45309",
        "banner_warn_border": "#92400e",
        "banner_warn_sub": "#fef3c7",
        "banner_ink": "#ffffff",
        "banner_sub": "#e6f2ff",
        "caps_bg": "#fffbeb",
        "caps_border": "#d97706",
        "caps_text": "#92400e",
        "err_bg": "#fef2f2",
        "err_border": "#dc2626",
        "err_text": "#991b1b",
        "pill_bg": "#ebebeb",
        "pill_hover": "#dedede",
        "pill_border": "#bdbdbd",
    },
}

MODE = {"now": "dark"}
C = {}


def table(mode):
    light = mode == "light"
    return dict(theme.LIGHT if light else theme.DARK, **OWN["light" if light else "dark"])


def use(mode, colours=None):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(colours if colours is not None else table(MODE["now"]))
    return C


use("dark")


class Look:
    """Model A (Qt scales): crisp un-multiplied logical px; Qt handles DPR."""

    def __init__(self, s=1.0, dpr=None):
        self.s = 1.0
        self.dpr = max(1.0, float(dpr or s or 1.0))

    def px(self, v):
        if v <= 0:
            return 0
        return max(1, int(round(v)))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.METRICS
        base = theme.style_sheet(
            font=None,
            light=MODE["now"] == "light",
            buttons=False,
            metrics={"scrollbar": 14},
            indicators=True,
            **marks.for_sheet(C, m["indicator"]),
        )
        d = dict(
            C,
            px1=px(1),
            px2=px(2),
            r4=px(4),
            r6=px(6),
            r8=px(8),
            r10=px(10),
            f_title=px(14),
            f_sub=px(11),
            f_msg=px(12),
            f_body=px(12),
            f_small=px(11),
            bpad="0px %dpx" % px(16),
            fpad="0px %dpx" % px(10),
            pillpad="0px %dpx" % px(10),
            errpad="%dpx %dpx" % (px(6), px(10)),
            minbw=px(84),
            minpw=px(38),
        )
        return base + """
QDialog#polkitDialog {
    background:%(window)s;
    color:%(text)s;
}
QLabel {
    color:%(text)s;
    background:transparent;
    font-size:%(f_body)dpx;
}
QFrame#banner {
    background:%(accent_text_bg)s;
    border-bottom:%(px1)dpx solid %(accent_pressed)s;
}
QFrame#banner[destructive="true"] {
    background:%(banner_warn)s;
    border-bottom:%(px1)dpx solid %(banner_warn_border)s;
}
QLabel#bannerTitle {
    color:%(banner_ink)s;
    font-size:%(f_title)dpx;
    font-weight:bold;
}
QLabel#bannerSub {
    color:%(banner_sub)s;
    font-size:%(f_small)dpx;
}
QFrame#banner[destructive="true"] QLabel#bannerSub {
    color:%(banner_warn_sub)s;
}
QFrame#actionCard {
    background:%(card)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r8)dpx;
}
QLabel#appBadge {
    color:%(accent)s;
    font-size:%(f_small)dpx;
    font-weight:bold;
}
QFrame#actionCard[destructive="true"] QLabel#appBadge {
    color:%(banner_warn)s;
}
QLabel#actionMessage {
    color:%(text)s;
    font-size:%(f_msg)dpx;
    font-weight:bold;
}
QLabel#polkitMessage {
    color:%(text)s;
    font-size:%(f_small)dpx;
}
QLabel#requesterLabel, QLabel#commandLabel {
    color:%(text_dim)s;
    font-size:%(f_small)dpx;
}
QLabel#dimLabel {
    color:%(text_dim)s;
    font-size:%(f_small)dpx;
}
QLabel#userLabel {
    color:%(text)s;
    font-size:%(f_body)dpx;
    font-weight:bold;
}
QFrame#cardRule {
    background:%(card_line)s;
    max-height:%(px1)dpx;
    min-height:%(px1)dpx;
}
QPushButton#detailsToggle {
    background:transparent;
    color:%(link)s;
    border:none;
    padding:%(px2)dpx 0;
    min-width:0;
    min-height:0;
    text-align:left;
    font-size:%(f_small)dpx;
    font-weight:bold;
}
QPushButton#detailsToggle:hover {
    text-decoration:underline;
}
QFrame#detailsPane {
    background:%(details_bg)s;
    border:%(px1)dpx solid %(card_line)s;
    border-radius:%(r6)dpx;
}
QLabel#detailKey {
    color:%(text_dim)s;
    font-size:%(f_small)dpx;
    font-weight:bold;
}
QLabel#detailVal {
    color:%(text)s;
    font-size:%(f_small)dpx;
}
QLabel#promptLabel {
    color:%(text)s;
    font-size:%(f_body)dpx;
    font-weight:bold;
}
QLineEdit#secretInput {
    background:%(field)s;
    color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s;
    border-radius:%(r6)dpx;
    padding:%(fpad)s;
    font-size:%(f_body)dpx;
}
QLineEdit#secretInput:hover {
    border-color:%(field_border_hover)s;
}
QLineEdit#secretInput:focus {
    border:%(px2)dpx solid %(field_border_focus)s;
}
QToolButton#eyeBtn, QPushButton#kbdPill {
    background:%(pill_bg)s;
    color:%(text)s;
    border:%(px1)dpx solid %(pill_border)s;
    border-radius:%(r6)dpx;
    padding:%(pillpad)s;
    min-width:%(minpw)dpx;
    font-size:%(f_small)dpx;
    font-weight:bold;
}
QToolButton#eyeBtn {
    padding:0;
    min-width:0;
}
QToolButton#eyeBtn:hover, QPushButton#kbdPill:hover {
    background:%(pill_hover)s;
    border-color:%(button_border_hover)s;
}
QToolButton#eyeBtn:checked {
    border-color:%(accent)s;
}
QComboBox#identityCombo {
    background:%(field)s;
    color:%(field_text)s;
    border:%(px1)dpx solid %(field_border)s;
    border-radius:%(r6)dpx;
    padding:%(px2)dpx %(r8)dpx;
    font-size:%(f_body)dpx;
}
QLabel#capsWarn {
    background:%(caps_bg)s;
    color:%(caps_text)s;
    border:%(px1)dpx solid %(caps_border)s;
    border-radius:%(r6)dpx;
    padding:%(px2)dpx %(r8)dpx;
    font-size:%(f_small)dpx;
    font-weight:bold;
}
QLabel#errorBanner {
    background:%(err_bg)s;
    color:%(err_text)s;
    border:%(px1)dpx solid %(err_border)s;
    border-radius:%(r6)dpx;
    padding:%(errpad)s;
    font-size:%(f_small)dpx;
}
QLabel#infoBanner {
    color:%(text_dim)s;
    font-size:%(f_small)dpx;
}
QPushButton#primary {
    background:%(accent_text_bg)s;
    color:%(accent_text)s;
    border:%(px1)dpx solid %(accent)s;
    border-radius:%(r6)dpx;
    padding:%(bpad)s;
    min-width:%(minbw)dpx;
    font-size:%(f_body)dpx;
    font-weight:bold;
}
QPushButton#primary:hover {
    background:%(accent_hover)s;
    border-color:%(accent_hover)s;
}
QPushButton#primary:pressed {
    background:%(accent_pressed)s;
}
QPushButton#primary:disabled {
    background:%(button)s;
    color:%(text_disabled)s;
    border-color:%(button_border_disabled)s;
}
QPushButton#secondary {
    background:%(button)s;
    color:%(text)s;
    border:%(px1)dpx solid %(button_border)s;
    border-radius:%(r6)dpx;
    padding:%(bpad)s;
    min-width:%(minbw)dpx;
    font-size:%(f_body)dpx;
}
QPushButton#secondary:hover {
    background:%(button_hover_dialog)s;
    border-color:%(button_border_hover)s;
}
QPushButton#secondary:pressed {
    background:%(pressed)s;
}
""" % d
