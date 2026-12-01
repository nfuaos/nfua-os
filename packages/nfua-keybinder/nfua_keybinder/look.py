"""Key Binder's two looks (gamer dark, gamer light) and the user's choice between them.

ONE colour table is in force: `COLOURS` (the same dict object all the time; `use(mode)` fills it
again, so every module that imported it paints with the mode in force). No Qt here.

The choice ("follow" = the shell's apps mode, "dark", "light") lives in the app's own config
folder (`look.json`); the window's Theme button changes it, the overlay reads the same one.
The shell's apps mode comes from nfua_common.theme (contract: notes/theme-mode.md)."""
import json
import os

from . import lib  # noqa: F401
from . import store

DARK = {
    "bg": "#090b10", "board": "#0f121a", "board_line": "#1c2230",
    "key_top": "#232a38", "key_bottom": "#171c26", "key_edge": "#2d3546", "key_edge_hi": "#3a4458",
    "text": "#d5deef", "text_dim": "#66728a", "text_count": "#ffffff",
    "hover": "#55627e", "select": "#00ffc6", "search": "#ffd23f", "layer_mod": "#00b8ff",
    "conflict": "#ff3b5c", "missing": "#ff3b5c", "remap_text": "#ff6fa5",
    "program": "#22c7ff", "shell": "#b26bff", "window": "#ffb020", "remap": "#ff4f8b",
    "disabled": "#6b7385",
    # window / dialog sheet
    "alt_row": "#121621", "sel_row": "#1d3a4a", "tooltip_bg": "#151a24",
    "mod_on_bg": "rgba(0,184,255,0.25)", "on_checked": "#ffffff",
    # how strongly the kind colours shade a key (0-255) and the other-layer corner mark
    "shade_alpha": 150, "corner_alpha": 110, "board_alpha": 170, "veil_alpha": 150,
}

# Gamer light: light board and caps, dark legends; the same accents, deep enough to read on
# white (every colour used as text >= 4.5:1 on the panels, every outline >= 3:1: tests/test_view.py).
LIGHT = dict(DARK, **{
    "bg": "#e8ecf3", "board": "#f7f9fc", "board_line": "#c5cdda",
    "key_top": "#ffffff", "key_bottom": "#e2e7ef", "key_edge": "#a2adbf", "key_edge_hi": "#97a3b6",
    "text": "#111722", "text_dim": "#566074", "text_count": "#0b0f17",
    "hover": "#76839c", "select": "#008a6c", "search": "#8a6300", "layer_mod": "#006cb0",
    "conflict": "#d1123a", "missing": "#d1123a", "remap_text": "#c2185b",
    "program": "#0072b8", "shell": "#7a2ee0", "window": "#a35a00", "remap": "#c8124f",
    "disabled": "#646d80",
    "alt_row": "#eef1f6", "sel_row": "#cfe9f7", "tooltip_bg": "#ffffff",
    "mod_on_bg": "rgba(0,108,176,0.14)", "on_checked": "#111722",
    "shade_alpha": 120, "corner_alpha": 120, "board_alpha": 200, "veil_alpha": 170,
})

TABLES = {"dark": DARK, "light": LIGHT}
SETTINGS = ("follow", "dark", "light")
SETTING_TEXT = {"follow": "Follow the apps setting", "light": "Light", "dark": "Dark"}

COLOURS = dict(DARK)
_now = {"mode": "dark"}


def use(mode):
    """Make `mode` ("dark" / "light") the one in force; returns COLOURS."""
    mode = mode if mode in TABLES else "dark"
    COLOURS.clear()
    COLOURS.update(TABLES[mode])
    _now["mode"] = mode
    return COLOURS


def mode_now():
    return _now["mode"]


def settings_file():
    return os.path.join(store.folder(), "look.json")


def setting():
    """The user's choice: "follow" (default), "dark" or "light"."""
    try:
        with open(settings_file(), encoding="utf-8") as f:
            v = json.load(f).get("theme")
    except (OSError, ValueError, AttributeError):
        v = None
    return v if v in SETTINGS else "follow"


def save_setting(value):
    """Write the choice (gated like every write: an automation session only reads)."""
    from . import gate
    if value not in SETTINGS:
        raise ValueError("theme must be one of %s" % ", ".join(SETTINGS))
    ok, why = gate.writes_allowed()
    if not ok:
        raise PermissionError(why)
    os.makedirs(store.folder(), exist_ok=True)
    tmp = settings_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"theme": value}, f, indent=1)
    os.replace(tmp, settings_file())
    return value


def wanted(choice=None):
    """The mode the app shows for a choice (None = the saved one)."""
    from nfua_common import theme
    return theme.mode_for(setting() if choice is None else choice, "apps")


def status_fields():
    from nfua_common import theme
    d = theme.status_fields("apps", has_light=True, setting=setting())
    d["theme_has_light"] = True
    return d


def library_table(mode=None):
    """The library's table of the mode (menus, scroll bars, check boxes)."""
    from nfua_common import theme
    return theme.LIGHT if (mode or mode_now()) == "light" else theme.DARK


# ---- contrast (WCAG), for the tests and anyone tuning the tables
def _lum(colour):
    c = colour.lstrip("#")
    out = []
    for i in (0, 2, 4):
        v = int(c[i:i + 2], 16) / 255
        out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
