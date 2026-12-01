"""Key combinations: the Xfce accelerator form (`<Primary><Alt>Delete`) <-> modifiers + keysym."""
import re

MODS = ("ctrl", "shift", "alt", "super")          # display order
MOD_TEXT = {"ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "super": "Super"}
ACCEL_OF = {"ctrl": "<Primary>", "shift": "<Shift>", "alt": "<Alt>", "super": "<Super>"}
_ALIASES = {"primary": "ctrl", "control": "ctrl", "ctrl": "ctrl", "ctl": "ctrl",
            "shift": "shift", "alt": "alt", "mod1": "alt",
            "super": "super", "mod4": "super", "meta": "super", "hyper": "super"}
# keysyms of the modifier keys themselves
MOD_KEYSYMS = {"ctrl": ("Control_L", "Control_R"), "shift": ("Shift_L", "Shift_R"),
               "alt": ("Alt_L", "Alt_R"), "super": ("Super_L", "Super_R")}

# readable names of keysyms that are not one printable character
KEY_TEXT = {
    "Escape": "Esc", "BackSpace": "Backspace", "Return": "Enter", "KP_Enter": "Num Enter",
    "Prior": "Page Up", "Page_Up": "Page Up", "Next": "Page Down", "Page_Down": "Page Down",
    "Scroll_Lock": "Scroll Lock", "Caps_Lock": "Caps Lock", "Num_Lock": "Num Lock",
    "Print": "Print Screen", "Sys_Req": "SysRq", "Pause": "Pause", "Break": "Break",
    "Insert": "Insert", "Delete": "Delete", "Home": "Home", "End": "End",
    "Left": "Left", "Right": "Right", "Up": "Up", "Down": "Down", "space": "Space",
    "Tab": "Tab", "ISO_Left_Tab": "Tab", "Menu": "Menu", "Multi_key": "Compose",
    "grave": "`", "asciitilde": "~", "minus": "-", "equal": "=", "bracketleft": "[",
    "bracketright": "]", "backslash": "\\", "semicolon": ";", "apostrophe": "'",
    "comma": ",", "period": ".", "slash": "/", "less": "<", "greater": ">", "plus": "+",
    "XF86AudioMute": "Mute", "XF86AudioLowerVolume": "Volume Down",
    "XF86AudioRaiseVolume": "Volume Up", "XF86AudioPlay": "Play/Pause",
    "XF86AudioPause": "Pause media", "XF86AudioStop": "Stop media",
    "XF86AudioPrev": "Previous track", "XF86AudioNext": "Next track",
    "XF86AudioMicMute": "Mic Mute", "XF86MonBrightnessUp": "Brightness Up",
    "XF86MonBrightnessDown": "Brightness Down", "XF86HomePage": "Home Page",
    "HomePage": "Home Page", "XF86Mail": "Mail", "XF86WWW": "Web", "XF86Search": "Search",
    "XF86Calculator": "Calculator", "XF86Display": "Display", "XF86PowerOff": "Power",
    "XF86Sleep": "Sleep", "XF86Explorer": "My Computer", "XF86Favorites": "Favourites",
    "XF86Tools": "Media Player", "XF86Back": "Back", "XF86Forward": "Forward",
    "Super_L": "Super", "Super_R": "Super", "Control_L": "Ctrl", "Control_R": "Ctrl",
    "Shift_L": "Shift", "Shift_R": "Shift", "Alt_L": "Alt", "Alt_R": "Alt",
    "ISO_Level3_Shift": "AltGr",
}


def key_text(keysym):
    """`Alt+S`-style name of one keysym."""
    if keysym is None:
        return ""
    if keysym in KEY_TEXT:
        return KEY_TEXT[keysym]
    if keysym.startswith("KP_"):
        rest = keysym[3:]
        return "Num " + KEY_TEXT.get(rest, rest)
    if len(keysym) == 1:
        return keysym.upper()
    if keysym.startswith("XF86"):
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", keysym[4:])
    return keysym


def parse_accel(accel):
    """`<Primary><Alt>Delete` -> (frozenset({'ctrl','alt'}), 'Delete'); unknown modifiers are kept
    out (None when one is not understood, so the caller can list the raw form)."""
    mods = set()
    pos = 0
    for m in re.finditer(r"<([^<>]+)>", accel):
        if m.start() != pos:
            break
        name = _ALIASES.get(m.group(1).strip().lower())
        if name is None:
            return None
        mods.add(name)
        pos = m.end()
    key = accel[pos:]
    if not key:
        return None
    return frozenset(mods), key


def to_accel(mods, keysym):
    return "".join(ACCEL_OF[m] for m in MODS if m in mods) + (keysym or "")


def text(mods, keysym=None, trigger=None):
    """`Ctrl+Alt+Delete`; modifier-only chords end with the last modifier."""
    parts = [MOD_TEXT[m] for m in MODS if m in mods]
    if keysym is not None:
        parts.append(key_text(keysym))
    s = "+".join(parts)
    if trigger == "tap":
        s += " (tap)"
    elif trigger == "release":
        s += " (on release)"
    return s


def layer_name(mods):
    return "+".join(MOD_TEXT[m] for m in MODS if m in mods) or "none"


def layer_from_text(s):
    """'ctrl+alt' / 'none' / '' -> frozenset."""
    out = set()
    for part in re.split(r"[+, ]+", (s or "").strip().lower()):
        if not part or part == "none":
            continue
        name = _ALIASES.get(part)
        if name is None:
            raise ValueError("unknown modifier: %s" % part)
        out.add(name)
    return frozenset(out)


def all_layers():
    """Every modifier combination, none first, then by size."""
    import itertools
    out = []
    for n in range(len(MODS) + 1):
        for c in itertools.combinations(MODS, n):
            out.append(frozenset(c))
    return out
