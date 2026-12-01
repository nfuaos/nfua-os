"""Dry run of a change: `COMBO=ACTION` -> what would be written where, what it replaces, the
conflicts and the safety class. Nothing is changed here (writers come in milestone 3).

ACTION forms:
  program:COMMAND     run a command (a program)
  shell:ID            a shell action of data/actions.json (start-menu, search, volume-up ...)
  wm:ACTION           a window manager action (close_window_key, tile_left_key ...)
  key:KEYSYM          the key gives another key (a key -> key remap; COMBO must be one key)
  none                do nothing (disabled)
  default             back to the desktop's default"""
import re

from . import catalog, combo, gate
from .model import SHOWN

# combinations that touch input itself: red warning + 15 s keep-or-revert (brief)
CRITICAL_COMBOS = {
    (frozenset({"ctrl", "alt"}), "Delete"): "the Ctrl+Alt+Del screen",
    (frozenset({"alt"}), "Tab"): "switching windows",
    (frozenset({"alt", "shift"}), "Tab"): "switching windows",
    (frozenset(), "XF86PowerOff"): "the power button",
    (frozenset({"super"}), "l"): "locking the screen",
}
# keys games use without a modifier: binding one of them alone takes it away from every game
GAME_KEYSYMS = {"space", "Tab", "Escape", "Return", "Shift_L", "Shift_R", "Control_L", "Control_R",
                "Alt_L", "Caps_Lock", "Up", "Down", "Left", "Right"}
# what a key may give in a key -> key remap (the editor's list; any keysym works on the command line)
REMAP_TARGETS = ["Delete", "BackSpace", "Escape", "Return", "Tab", "Insert", "Home", "End", "Prior",
                 "Next", "Menu", "Caps_Lock", "Num_Lock", "Scroll_Lock", "Print", "Pause", "Super_L",
                 "Control_L", "Shift_L", "Alt_L", "ISO_Level3_Shift", "Multi_key",
                 "XF86AudioMute", "XF86AudioLowerVolume", "XF86AudioRaiseVolume", "XF86AudioPlay",
                 "XF86AudioPrev", "XF86AudioNext"] + ["F%d" % i for i in range(1, 25)]
CRITICAL_KEYSYMS = {"Super_L", "Super_R", "Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R",
                    "Return", "Escape", "BackSpace"}


def parse_combo(text):
    """'Ctrl+Alt+K' / '<Primary>k' / 'super+shift+s' -> (mods, keysym)."""
    text = text.strip()
    if text.startswith("<"):
        p = combo.parse_accel(text)
        if p is None:
            raise ValueError("cannot read the combination %r" % text)
        return p
    parts = [x for x in re.split(r"\+(?=.)", text) if x]
    if not parts:
        raise ValueError("empty combination")
    *mods, key = parts
    m = combo.layer_from_text("+".join(mods))
    names = {v.lower(): k for k, v in combo.KEY_TEXT.items()}
    keysym = names.get(key.lower(), key)
    if len(keysym) == 1:
        keysym = keysym.lower()
    elif re.fullmatch(r"[fF]\d{1,2}", keysym):
        keysym = keysym.upper()
    return m, keysym


def parse_action(text):
    t = text.strip()
    if t in ("none", "nothing", "disable"):
        return {"type": "none"}
    if t == "default":
        return {"type": "default"}
    if ":" not in t:
        raise ValueError("action must be program:CMD, shell:ID, wm:ACTION, key:KEYSYM, none or default")
    kind, val = t.split(":", 1)
    val = val.strip()
    if not val:
        raise ValueError("empty action value")
    if kind == "program":
        return {"type": "program", "command": val}
    if kind == "shell":
        a = catalog.action_by_id(val)
        if not a:
            raise ValueError("unknown shell action %r" % val)
        return {"type": "shell", "id": val, "label": a["label"]}
    if kind == "wm":
        return {"type": "wm", "action": val, "label": catalog.wm_label(val)}
    if kind == "key":
        return {"type": "remap", "keysym": val}
    raise ValueError("unknown action kind %r" % kind)


def make(spec, result):
    """The plan as a dict (raises ValueError for a bad spec)."""
    if "=" not in spec:
        raise ValueError('a plan is "COMBO=ACTION"')
    left, right = spec.split("=", 1)
    mods, keysym = parse_combo(left)
    action = parse_action(right)
    accel = combo.to_accel(mods, keysym)
    km = result.keymap
    keys = km.find(keysym) if km else []
    on_combo = [b for b in result.bindings if b.mods == mods and b.state in SHOWN
                and b.keysym and (b.keysym == keysym or (km and keys and set(b.keys) & set(keys)))
                and b.source["id"] != "xkb"]
    writes, notes = [], []
    own_remap = False
    if action["type"] == "remap":
        if mods:
            raise ValueError("a key remap takes one key without modifiers")
        writes.append({"where": "own XKB symbols file + setxkbmap (keeping the options %s)" %
                       ",".join(result.spec.option_list if result.spec else []),
                       "key": keys, "to": action["keysym"]})
    elif action["type"] == "wm":
        writes.append({"where": "xfce4-keyboard-shortcuts /xfwm4/custom/%s" % accel, "value": action["action"]})
    elif action["type"] in ("program", "shell", "none"):
        value = action.get("command", "")
        if action["type"] == "shell":
            from .apply import shell_command
            a = catalog.action_by_id(action["id"])
            value, how = shell_command(action["id"])
            if value is None:
                notes.append("cannot be applied now: %s" % how)
                value = "<%s: not installed>" % a["program"]
            elif "older name" in how:
                notes.append("%s still runs under its older name until its rename: the command found now is written" % a["program"])
        writes.append({"where": "xfce4-keyboard-shortcuts /commands/custom/%s" % accel, "value": value})
    elif any(b.source["id"] == "remaps" for b in result.bindings if set(b.keys) & set(keys)) and not mods:
        own_remap = True
        writes.append({"where": "own remap table: the remap of %s goes" % ",".join(keys)})
    else:  # default
        writes.append({"where": "xfce4-keyboard-shortcuts: the own entry for %s goes, the default comes back" % accel})
    for b in on_combo:
        if b.source["id"].startswith("watcher:"):
            if b.state == "planned":
                notes.append("%s is reserved by %s (%s), which is not installed yet: once it is, both act" % (
                    b.combo, b.source["label"], b.label))
            else:
                notes.append("%s is also taken by %s (%s): that one is changed only in its own settings" % (
                    b.combo, b.source["label"], b.label))
    critical = CRITICAL_COMBOS.get((mods, keysym))
    if action["type"] == "remap" or keysym in CRITICAL_KEYSYMS:
        critical = critical or "a key of the keyboard itself"
    game = None
    if not mods and action["type"] not in ("default",) and (
            keysym in GAME_KEYSYMS or (len(keysym) == 1 and keysym.isalnum()) or re.fullmatch(r"F\d{1,2}", keysym)):
        game = "games use %s alone: a binding without a modifier takes it from every game" % combo.key_text(keysym)
    conflict = [{"label": b.label, "source": b.source["label"], "own_settings": b.source["id"].startswith("watcher:"),
                 "planned": b.state == "planned", "same": _same(b, action)} for b in on_combo]
    conflict = [c for c in conflict if not c["same"]]
    ok, why = gate.writes_allowed(needs_display=action["type"] == "remap" or own_remap)
    return {"combo": combo.text(mods, keysym), "accel": accel, "keys": keys, "action": action,
            "replaces": [{"label": b.label, "source": b.source["label"], "where": b.where} for b in on_combo],
            "writes": writes, "notes": notes, "conflict": conflict, "own_remap": own_remap, "game_warning": game,
            "safety": ({"level": "red", "why": "touches %s" % critical, "keep_or_revert_s": 15}
                       if critical else {"level": "normal"}),
            "would_write_here": ok, "why_not": why, "changed": False}


def restore_remap(key, result):
    """Restore default of the own remap on the physical KEY: the plan of "<its own keysym>=default",
    pinned to KEY. By keysym alone another key that gives the same symbol (Caps Lock with caps:menu
    and the Menu key both give Menu) could be found first, and the plan would then remove an Xfce
    shortcut instead of the remap."""
    from . import store
    if key not in store.read_remaps():
        raise ValueError("no own remap on %s" % key)
    km = result.keymap
    sym = (km.sym(key, 0, 0) if km else None) or key
    p = make("%s=default" % sym, result)
    p["keys"] = [key]
    p["own_remap"] = True
    p["writes"] = [{"where": "own remap table: the remap of %s goes" % key}]
    p["replaces"] = [{"label": b.label, "source": b.source["label"], "where": b.where}
                     for b in result.bindings if b.source["id"] == "remaps" and key in b.keys]
    p["conflict"] = []
    from .readers import physical_name
    p["combo"] = physical_name(km, key)
    p["would_write_here"], p["why_not"] = gate.writes_allowed(needs_display=True)
    return p


def _same(b, action):
    """Does binding B already do ACTION?"""
    t = action["type"]
    a = b.action
    if t == "shell":
        return a.get("shell") == action["id"]
    if t == "program":
        return a.get("type") == "command" and a.get("value") == action["command"]
    if t == "wm":
        return a.get("type") == "wm" and a.get("value") == action["action"]
    if t == "none":
        return b.kind == "disabled"
    return False


def restore_all(result):
    """What "Restore all" would do to the Xfce shortcut lists: every own entry back to its default
    (or removed when there is none), every default your own list hid comes back. Watchers and
    XKB remaps are not part of it (they have their own reset)."""
    back, removed, returns = [], [], []
    for b in result.bindings:
        if not b.source["id"].startswith("xfconf-"):
            continue
        if b.state == "active" and b.changed:
            if b.default:
                back.append({"combo": b.combo, "now": b.label, "default": b.default["label"], "where": b.where})
            else:
                removed.append({"combo": b.combo, "now": b.label, "where": b.where})
        elif b.state == "inactive" and ":default:" in b.id:
            returns.append({"combo": b.combo, "default": b.label, "where": b.where})
    ok, why = gate.writes_allowed()
    return {"back_to_default": back, "removed": removed, "defaults_back": returns,
            "counts": {"back_to_default": len(back), "removed": len(removed), "defaults_back": len(returns)},
            "safety": {"level": "red", "why": "changes many keys at once, Ctrl+Alt+Del and Alt+Tab among them",
                       "keep_or_revert_s": 15},
            "would_write_here": ok, "why_not": why, "changed": False}
