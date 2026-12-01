"""Dark / light look of the Action Center, its toasts, menus and tray glyph (2026-11-15).

Contract: <notes>/theme-mode.md, key "shell". No theme
file = dark = exactly the look before the switch existed. Every interface colour is in ONE
paired table below; the painted widgets keep reading the module constants of panel.py and
toasts.py (C_BG, C_TEXT ...), which `apply(mode)` recolours IN PLACE (QColor.setRgba), so
nothing is fixed when a widget is built and an open panel / showing toast simply repaints.

The tray glyph is drawn for the TASKBAR's background, which follows "shell" too.
"""

from PyQt6.QtGui import QColor

# role: (dark, light).  Light modelled on the classic light notification panel.
PANEL = {
    "C_BG": ("#1f1f1f", "#e4e4e4"),
    "C_EDGE": ("#3c3c3c", "#a8a8a8"),
    "C_CARD": ("#2b2b2b", "#f5f5f5"),
    "C_CARD_HOVER": ("#383838", "#ffffff"),
    "C_CARD_DOWN": ("#444444", "#d6d6d6"),
    "C_TEXT": ("#ffffff", "#000000"),
    "C_DIM": ("#a8a8a8", "#4f4f4f"),
    "C_LINK": ("#ffffff", "#000000"),
    "C_LINK_HOVER": ("#c8c8c8", "#404040"),
    "C_TILE": ("#3a3a3a", "#cdcdcd"),
    "C_TILE_HOVER": ("#4a4a4a", "#bdbdbd"),
    "C_TILE_DOWN": ("#2e2e2e", "#adadad"),
    "C_ACCENT": ("#0078d7", "#0078d7"),
    "C_ACCENT_HOVER": ("#1a88e0", "#006cc1"),
    "C_ACCENT_DOWN": ("#005fa8", "#005a9e"),
    "C_ON_ACCENT": ("#ffffff", "#ffffff"),      # text and glyphs on the accent / critical red
    "C_DISABLED": ("#7a7a7a", "#7a7a7a"),
    "C_BTN": ("#454545", "#cdcdcd"),
    "C_BTN_HOVER": ("#5a5a5a", "#bdbdbd"),
    "C_SB": ("#8a8a8a", "#8a8a8a"),
    "C_TRACK": ("#8a8a8a", "#8a8a8a"),
    "C_URL": ("#4cc2ff", "#005a9e"),
    "C_URL_HOVER": ("#99ebff", "#003e73"),
    "C_WARN": ("#ffb900", "#7a4900"),
    "C_CRIT": ("#c42b1c", "#c42b1c"),
    "C_THUMB_HOT": ("#f0f0f0", "#1a1a1a"),      # slider thumb under the pointer
    "C_DRAG": ("#28ffffff", "#28000000"),       # tile being dragged in edit mode (#aarrggbb)
    "C_MORE": ("#252525", "#ebebeb"),           # "N older" row of a stack
}

TOASTS = {
    "C_BG": ("#242424", "#f2f2f2"),
    "C_BG_HOVER": ("#2d2d2d", "#ffffff"),
    "C_HEAD": ("#1b1b1b", "#e0e0e0"),
    "C_EDGE": ("#505050", "#a0a0a0"),
    "C_ACCENT": ("#0078d7", "#0078d7"),
    "C_ACCENT_HOVER": ("#1a88e0", "#006cc1"),
    "C_ON_ACCENT": ("#ffffff", "#ffffff"),
    "C_TRACK": ("#3a3a3a", "#cdcdcd"),
    "C_TEXT": ("#ffffff", "#000000"),
    "C_DIM": ("#a8a8a8", "#4f4f4f"),
    "C_BTN": ("#3a3a3a", "#d4d4d4"),
    "C_BTN_HOVER": ("#4f4f4f", "#c2c2c2"),
    "C_CLOSE_HOVER": ("#4f4f4f", "#cfcfcf"),
    "C_CLOSE": ("#8a8a8a", "#505050"),
    "C_CRIT": ("#c42b1c", "#c42b1c"),
}

MENU = {
    "bg": ("#2b2b2b", "#f2f2f2"),
    "text": ("#ffffff", "#000000"),
    "border": ("#a0a0a0", "#cccccc"),
    "selected": ("#414141", "#dadada"),
    "disabled": ("#7a7a7a", "#6d6d6d"),
    "separator": ("#808080", "#cccccc"),
}

TRAY = {"glyph": ("#ffffff", "#1a1a1a"), "badge": ("#0078d7", "#0078d7"),
        "badge_text": ("#ffffff", "#ffffff")}

MENU_QSS = """
QMenu {{ background:{bg}; color:{text}; border:1px solid {border}; padding:2px 0;
        font-family:"{family}"; font-size:9pt; }}
QMenu::item {{ padding:5px 30px 5px 14px; background:transparent; }}
QMenu::item:selected {{ background:{selected}; }}
QMenu::item:disabled {{ color:{disabled}; }}
QMenu::separator {{ height:1px; background:{separator}; margin:3px 0; }}
"""

current = "dark"


def pick(table, mode):
    i = 1 if mode == "light" else 0
    return {k: v[i] for k, v in table.items()}


def menu_style(mode=None):
    import crisp
    fam = crisp.family().replace('"', "")
    qss = MENU_QSS.format(family=fam or "sans-serif", **pick(MENU, mode or current))
    return qss


def amp(text):
    """TEXT for a menu entry: a '&' in an app's name, a link or a tile title is shown, not taken as
    an access key."""
    return str(text).replace("&", "&&")


def tray_colours(mode=None):
    return {k: QColor(v) for k, v in pick(TRAY, mode or current).items()}


def _recolour(module, table, mode):
    for name, value in pick(table, mode).items():
        c = getattr(module, name, None)
        if isinstance(c, QColor):
            c.setRgba(QColor(value).rgba())       # in place: every holder sees it
        else:
            setattr(module, name, QColor(value))


def apply(mode):
    """Recolour panel.py / toasts.py constants and the menu style for `mode`."""
    global current
    import panel
    import toasts
    current = "light" if mode == "light" else "dark"
    _recolour(panel, PANEL, current)
    _recolour(toasts, TOASTS, current)
    panel.MENU_STYLE = menu_style(current)
    return current
