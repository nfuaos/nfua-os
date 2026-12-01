"""Hotkey text: `Alt+F10`, `ctrl+shift+r`, `<Alt>F9` -> one canonical form, and its parts for the
raw-key helper (modifier bits + X keysym name)."""
import re

MODS = (("Ctrl", 4), ("Shift", 1), ("Alt", 8), ("Super", 64))       # X modifier bits (Mod1 = Alt, Mod4 = Super)
_ALIASES = {"control": "Ctrl", "ctrl": "Ctrl", "primary": "Ctrl", "shift": "Shift", "alt": "Alt",
            "mod1": "Alt", "super": "Super", "win": "Super", "meta": "Super", "mod4": "Super"}
_NAMED = {"esc": "Escape", "escape": "Escape", "space": "space", "enter": "Return", "return": "Return",
          "tab": "Tab", "pause": "Pause", "home": "Home", "end": "End", "insert": "Insert",
          "delete": "Delete", "pgup": "Prior", "pageup": "Prior", "pgdn": "Next", "pagedown": "Next",
          "scrolllock": "Scroll_Lock", "scroll_lock": "Scroll_Lock", "backspace": "BackSpace",
          "grave": "grave", "`": "grave", "minus": "minus", "equal": "equal", "comma": "comma",
          "period": "period", "slash": "slash", "backslash": "backslash", "semicolon": "semicolon",
          "up": "Up", "down": "Down", "left": "Left", "right": "Right"}
# Keys the desktop keeps (the NVIDIA-style overlay keys Alt+Z and Alt+F1 were handed to the overlay on
# 2026-11-19: brightness keeps Alt+Q, the Start menu its Super key; the Key Binder's live list is
# checked as well when a key is changed).
TAKEN = {"Alt+Q": "brightness", "Alt+F2": "Run box",
         "Alt+F3": "window menu", "Alt+F4": "close window", "Print": "Snip", "Super+G": "Game Mode",
         "Ctrl+Alt+Delete": "Ctrl+Alt+Delete window"}
# Alt+Shift+F2 is the overlay's default benchmark key so it never collides with MangoHud's own
# Shift+F2 frame-log key or casual chords.


def normal(text):
    """Canonical text of a hotkey ('' stays ''); ValueError for what cannot be a hotkey."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise ValueError("needs text like Alt+F10")
    t = text.strip()
    if not t:
        return ""
    t = re.sub(r"<([A-Za-z0-9]+)>", r"\1+", t)            # <Alt>F9 -> Alt+F9
    parts = [p for p in re.split(r"\s*\+\s*", t) if p]
    if not parts:
        raise ValueError("needs a key")
    mods, key = set(), None
    for p in parts:
        m = _ALIASES.get(p.lower())
        if m:
            mods.add(m)
            continue
        if key is not None:
            raise ValueError("more than one key in %r" % text)
        key = p
    if key is None:
        raise ValueError("needs a key besides %s" % "+".join(sorted(mods)))
    k = key
    if re.fullmatch(r"[fF]([1-9]|1[0-9]|2[0-4])", k):
        k = k.upper()
    elif len(k) == 1 and k.isalpha():
        k = k.upper()
    elif k.lower() in _NAMED:
        k = _NAMED[k.lower()]
    elif len(k) == 1 and k.isdigit():
        pass
    elif not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", k):
        raise ValueError("unknown key %r" % key)
    if not mods and not re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])|Pause|Scroll_Lock|Insert", k):
        raise ValueError("a letter or digit key needs Ctrl, Alt, Shift or Super (games use it)")
    return "+".join([m for m, _b in MODS if m in mods] + [k])


def parts(text):
    """(modifier bits, X keysym name) of a canonical hotkey, or None for ''."""
    t = normal(text)
    if not t:
        return None
    items = t.split("+")
    bits = 0
    for m, b in MODS:
        if m in items[:-1]:
            bits |= b
    key = items[-1]
    if len(key) == 1 and key.isalpha():
        key = key.lower()                                 # X keysym of the plain letter
    return bits, key


def conflicts(bindings):
    """{action: text} -> list of (action, other) where two actions share a key, or a key is taken."""
    out, seen = [], {}
    for action, text in bindings.items():
        if not text:
            continue
        if text in TAKEN:
            out.append((action, TAKEN[text]))
        if text in seen:
            out.append((action, seen[text]))
        seen[text] = action
    return out
