"""Settings' own icons, the part without Qt (the page list and --get / --set load it): the Home tiles, the left pane's page icons, Back and Home (the user's two looks, assigned
2026-11-19: "NFUA concepts/Settings/Line" and "NFUA concepts/Settings Sharp", their svg-tintable files copied
into settingsicons/line and settingsicons/sharp; slots settings.icon.line.<name> / settings.icon.sharp.<name>).

    style() / set_style("line" | "sharp")    Settings' own key `icon_style` (config.json), default line, live
    accent() / set_accent("#rrggbb" | None)   the shell-wide accent (nfua_common.theme 0.2.5+); None = default
    pixmap(name, px, dpr)                     the icon drawn with currentColor = the accent, rendered by Qt's SVG
                                              image reader straight at the device size (px x dpr), never scaled
    Icon(name, fallback_code, px)            a widget: that picture, or the old glyph when the set has no such
                                              icon (or the file cannot be drawn); all Icons repaint on a change

Cache: one picture per (style, name, device size, colour). The accent and the style can change while Settings
runs: changed() drops nothing it still needs (the key has the colour) and repaints every Icon.
"""
import os

import store
import wire  # noqa: F401  (finds the library)
from model import SetError
from nfua_common import theme

HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER = os.path.join(HERE, "settingsicons")
STYLES = (("line", "Line"), ("sharp", "Sharp"))
DEFAULT_STYLE = "line"
LAYOUTS = (("side", "Icon beside the name"), ("stacked", "Icon above the name"))
DEFAULT_LAYOUT = "stacked"                    # the user's pick, 2026-11-19 (stacked at 64 px)
DEFAULT_ACCENT = "#0078d7"
# the accent swatches, the default blue first; Pure Black (#000000) at the end
SWATCHES = ["#0078d7", "#0063b1", "#8e8cd8", "#6b69d6", "#8764b8", "#744da9", "#b146c2", "#881798",
            "#e3008c", "#bf0077", "#c30052", "#e81123", "#ea005e", "#d13438", "#ca5010", "#da3b01",
            "#ef6950", "#ff8c00", "#f7630c", "#ffb900", "#10893e", "#107c10", "#00cc6a", "#00b294",
            "#018574", "#038387", "#00b7c3", "#0099bc", "#2d7d9a", "#567c73", "#486860", "#498205",
            "#69797e", "#515c6b", "#4c4a48", "#7a7574", "#000000"]

# category id -> Home tile icon; page id -> left-pane icon (pages without one keep their glyph)
CATEGORY = {"system": "settings-system", "devices": "settings-devices", "network": "settings-network",
            "personalisation": "settings-personalisation", "apps": "settings-apps", "accounts": "settings-accounts",
            "time": "settings-time-language", "gaming": "settings-gaming",
            "accessibility": "settings-ease-of-access", "phone": "settings-phone",
            "search": "settings-search", "update": "settings-update"}
PAGE = {"about": "page-about", "performance": "page-advanced-display",
        "display": "page-display", "advanced-display": "page-advanced-display",
        "alttab": "page-alttab", "background": "page-background", "clipboard": "page-clipboard",
        "colours": "page-colours", "defaultapps": "page-default-apps", "desktop-icons": "page-desktop-icons",
        "events": "page-events", "explorer": "page-explorer", "otherusers": "page-family",
        "defaultapps-filetype": "page-file-type", "fonts": "page-fonts", "keyboard-shortcuts": "page-keyboard-shortcuts",
        "language": "page-language", "lockscreen": "page-lockscreen", "mouse": "page-mouse",
        "multitasking": "page-multitasking", "network": "page-network-adapter", "notifications": "page-notifications",
        "search-permissions": "page-permissions", "powersleep": "page-power-sleep", "printers": "settings-devices",
        "defaultapps-protocol": "page-protocol", "region": "page-region", "security": "page-security",
        "signin": "page-signin", "sound": "page-sound", "start": "page-start", "startupapps": "page-startup",
        "storage": "page-storage", "taskbar": "page-taskbar", "typing": "page-typing",
        "window-frames": "page-window-frames",
        "gaming-gamemode": "settings-gaming", "gaming-latency": "page-advanced-display",
        "gaming-overlay": "page-display", "gaming-presets": "page-colours",
        "gaming-compat": "page-storage", "gaming-controllers": "page-sound",
        "a11y-vision": "page-display", "a11y-voice": "page-sound", "a11y-keyboard": "page-typing",
        "phone-link": "settings-phone",
        "bluetooth": "settings-devices"}       # no Bluetooth picture in the user's set yet: the Devices one
UI = {"back": "ui-back", "home": "ui-home", "gear": "ui-settings-gear"}

_listeners = []


# ------------------------------------------------------------------ the look and the colour
def style():
    v = store.own_get("icon_style", DEFAULT_STYLE)
    return v if v in dict(STYLES) else DEFAULT_STYLE


def set_style(value):
    if value not in dict(STYLES):
        raise SetError("icon_style is line or sharp, not %r" % (value,))
    old = style()
    try:
        store.own_set("icon_style", value)
    except OSError as e:
        raise SetError("could not write Settings' config.json: %s" % e)
    store.log_change("icon style", old, value, "~/.config/nfua/settings/config.json icon_style")
    changed()


def home_layout():
    v = store.own_get("home_layout", DEFAULT_LAYOUT)
    return v if v in dict(LAYOUTS) else DEFAULT_LAYOUT


def set_home_layout(value):
    if value not in dict(LAYOUTS):
        raise SetError("home_layout is side or stacked, not %r" % (value,))
    old = home_layout()
    try:
        store.own_set("home_layout", value)
    except OSError as e:
        raise SetError("could not write Settings' config.json: %s" % e)
    store.log_change("home layout", old, value, "~/.config/nfua/settings/config.json home_layout")
    changed()


def accent_supported():
    return hasattr(theme, "accent") and hasattr(theme, "set_accent")


def accent():
    if accent_supported():
        try:
            return theme.accent()
        except Exception:
            pass
    return DEFAULT_ACCENT


def accent_gate():
    """None, or why this process may not change the shell-wide accent (full-control rule: an automation session
    only reads). A test may change its own sandbox theme file when its own process carries no automation marker."""
    why = "started from an automation session: the accent colour is changed only from Settings opened on the desktop"
    from nfua_common import automation
    if automation.in_environ():
        return why
    w = os.environ.get("W", "")
    if w and os.environ.get("NFUA_SETTINGS_CALLS") and accent_supported():
        try:
            if os.path.realpath(theme.mode_file()).startswith(os.path.realpath(w) + os.sep):
                return None                              # the test's own sandbox theme file
        except Exception:
            pass
    try:
        import netedit
        if netedit._ancestors_env_automation():
            return why
    except Exception:
        pass
    return None


def set_accent(value):
    """"#rrggbb", or None for the default (Reset). Shell-wide, through the library."""
    if not accent_supported():
        raise SetError("this needs the shared library's accent colour (nfua_common 0.2.5 or newer)")
    why = accent_gate()
    if why:
        raise SetError(why)
    old = accent()
    try:
        theme.set_accent(value)
    except ValueError as e:
        raise SetError(str(e))
    except OSError as e:
        raise SetError("could not write the theme file: %s" % e)
    store.log_change("accent colour", old, value or DEFAULT_ACCENT, "nfua_common.theme.set_accent (theme.json)")
    changed()


def changed():
    """The look or the accent changed: tell whoever listens (settingsicons repaints its icons)."""
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


def on_change(fn):
    _listeners.append(fn)
