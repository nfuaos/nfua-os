"""Every global key binding of this desktop: read, review, change (the back end of Devices >
Keyboard shortcuts; no Qt).

    live()            {path: value} of the Xfce channel xfce4-keyboard-shortcuts: /commands/custom/<accel>
                      (a command) and /xfwm4/custom/<accel> (a window manager action)
    defaults()        this shell's defaults: the replayable record <apps>/xfce-move/bin/apply-hotkeys.sh
                      (its `cmd` / `wm` / `del` lines), never written here
    overlay           the user's changes, ~/.config/nfua/settings/hotkeys.json
                      {"version": 1, "set": {path: value}, "removed": [path]}, written on Apply only
    held()            keys that our own programs hold (Alt+Tab, the lone Win tap, Print, Ctrl+Shift, Caps Lock,
                      the wheel with a modifier): read-only rows, part of every conflict check
    review()          bindings set elsewhere (a Chrome extension, mouse buttons): shown for review only
    rows()            all of it as one list, each with its keys, what it does, where it comes from
    conflicts(accel)  who already has these keys
    apply(set, removed)   write the live channel (xfconf-query) AND the overlay, together
    restore_defaults()    overlay kept as a backup and emptied, the user's own keys removed, the record replayed
    replay(check)     `nfua-settings --apply-hotkeys`: the overlay onto the live channel after the record
                      (apply-hotkeys.sh calls it at its end); --check: JSON of every command, for the doctor

Design approved by the coordinator 2026-11-16 ("C: overlay"). A test runs against a stand-in
xfconf-query in its sandbox; tool() refuses a tool outside the sandbox while $NFUA_SETTINGS_CALLS is set.
"""
import json
import os
import re
import shlex
import shutil
import time

import store

CHANNEL = "xfce4-keyboard-shortcuts"
CMD, WM = "/commands/custom/", "/xfwm4/custom/"
SCRIPT = lambda: store.project("xfce-move", "bin", "apply-hotkeys.sh")          # noqa: E731
OVERLAY = lambda: store.own_config("hotkeys.json")            # noqa: E731

MOD_NAMES = {"primary": "Ctrl", "control": "Ctrl", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "mod1": "Alt",
             "super": "Win", "mod4": "Win", "meta": "Win", "hyper": "Hyper"}
MOD_ORDER = ("Ctrl", "Win", "Alt", "Shift", "Hyper")
MOD_GTK = {"Ctrl": "<Primary>", "Win": "<Super>", "Alt": "<Alt>", "Shift": "<Shift>", "Hyper": "<Hyper>"}
KEY_NAMES = {"grave": "`", "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "minus": "-", "equal": "=",
             "semicolon": ";", "apostrophe": "'", "bracketleft": "[", "bracketright": "]", "space": "Space",
             "Escape": "Esc", "Scroll_Lock": "ScrollLock", "Page_Up": "PgUp", "Page_Down": "PgDn", "Print": "PrtScn",
             "Return": "Enter", "Delete": "Del", "Insert": "Ins", "Menu": "Menu (Caps Lock)", "Pause": "Pause",
             "BackSpace": "Backspace", "XF86AudioRaiseVolume": "Volume up", "XF86AudioLowerVolume": "Volume down",
             "XF86AudioMute": "Mute", "XF86Display": "Display key", "XF86Mail": "Mail key", "XF86WWW": "Web key",
             "HomePage": "Home page key"}
WM_WORDS = {"close_window_key": "Close the window", "popup_menu_key": "Window menu", "show_desktop_key": "Show the desktop",
            "tile_left_key": "Snap the window to the left half", "tile_right_key": "Snap the window to the right half",
            "tile_up_key": "Snap the window to the top half", "tile_down_key": "Snap the window to the bottom half",
            "maximize_window_key": "Maximise the window", "hide_window_key": "Minimise the window",
            "cycle_windows_key": "Switch windows", "cycle_reverse_windows_key": "Switch windows backwards",
            "switch_window_key": "Switch between the windows of one app", "move_window_key": "Move the window",
            "resize_window_key": "Resize the window", "raise_window_key": "Raise the window",
            "lower_window_key": "Lower the window", "cancel_key": "Cancel (in a move or resize)",
            "up_key": "Move up (in a move or resize)", "down_key": "Move down (in a move or resize)",
            "left_key": "Move left (in a move or resize)", "right_key": "Move right (in a move or resize)",
            "fullscreen_key": "Full screen", "shade_window_key": "Roll the window up"}
WM_ACTIONS = sorted(WM_WORDS)


class ShortcutError(Exception):
    pass


# ------------------------------------------------------------------ keys
def parse_accel(accel):
    """'<Primary><Shift>Escape' -> (('Ctrl', 'Shift'), 'Escape'); modifiers in a fixed order."""
    mods = set()
    rest = accel.strip()
    while rest.startswith("<") and ">" in rest:
        name, rest = rest[1:].split(">", 1)
        mods.add(MOD_NAMES.get(name.lower(), name.capitalize()))
    return tuple(m for m in MOD_ORDER if m in mods) + tuple(sorted(mods - set(MOD_ORDER))), rest


def make_accel(mods, key):
    return "".join(MOD_GTK.get(m, "<%s>" % m) for m in MOD_ORDER if m in mods) + key


def shown(accel):
    """Keys in readable notation: 'Ctrl+Shift+Esc'."""
    mods, key = parse_accel(accel)
    k = KEY_NAMES.get(key, key)
    if len(k) == 1:
        k = k.upper()
    elif k.startswith("KP_"):
        k = "Num " + k[3:]
    return "+".join(mods + (k,))


def canon(accel):
    """The same keys however they are written ('<Control>a' = '<Primary>A')."""
    mods, key = parse_accel(accel)
    return frozenset(mods), key.lower()


# ------------------------------------------------------------------ tools
def tool(name):
    """A program on PATH; in a test run only one inside the sandbox."""
    p = store.which(name)
    if p and os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not w or not os.path.realpath(p).startswith(os.path.realpath(w) + os.sep):
            raise ShortcutError("%s outside the test sandbox is never used by a test" % name)
    if not p:
        raise ShortcutError("%s is not installed" % name)
    return p


def _xfq(*args):
    rc, out = store.run([tool("xfconf-query"), "-c", CHANNEL] + list(args), timeout=10)
    return rc, out


# ------------------------------------------------------------------ the live channel
def live():
    """{path: value} of the custom commands and window manager keys (no child properties, no 'override')."""
    rc, out = _xfq("-lv")
    if rc != 0:
        raise ShortcutError("xfconf-query -c %s -lv failed: %s" % (CHANNEL, (out.splitlines() or ["?"])[-1]))
    res = {}
    for ln in out.splitlines():
        parts = ln.split(None, 1)
        if not parts:
            continue
        path, val = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        for root in (CMD, WM):
            if path.startswith(root):
                accel = path[len(root):]
                if accel and "/" not in accel and accel != "override":
                    res[path] = val
    return res


# ------------------------------------------------------------------ the record (defaults)
def defaults():
    """(sets {path: value}, dels [path]) from apply-hotkeys.sh; ({}, []) when it is not there."""
    try:
        with open(SCRIPT(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {}, []
    var = {}
    sets, dels = {}, []
    for ln in text.splitlines():
        s = ln.strip()
        m = re.match(r"^([A-Z_]+)=(\S+)$", s)
        if m:
            var[m.group(1)] = m.group(2)
            continue
        try:
            words = shlex.split(s, comments=True)
        except ValueError:
            continue
        if len(words) == 3 and words[0] in ("cmd", "wm"):
            val = re.sub(r"\$\{?([A-Z_]+)\}?", lambda mm: var.get(mm.group(1), mm.group(0)), words[2])
            sets[(CMD if words[0] == "cmd" else WM) + words[1]] = val
        elif len(words) == 2 and words[0] == "del":
            dels.append(words[1])
            sets.pop(words[1], None)
    return sets, dels


# ------------------------------------------------------------------ the overlay (the user's changes)
def overlay():
    try:
        with open(OVERLAY(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d.get("set"), dict) and isinstance(d.get("removed"), list):
            return {"version": 1, "set": dict(d["set"]), "removed": list(d["removed"])}
    except (OSError, ValueError, AttributeError):
        pass
    return {"version": 1, "set": {}, "removed": []}


def _save_overlay(d):
    store.atomic_write(OVERLAY(), json.dumps(d, indent=1, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ keys held by our own programs
def held():
    """[{accel, keys, what, owner, why}] the shell's own programs hold (never written here)."""
    out = []

    def add(keys, what, owner, why, accel=None):
        out.append({"accel": accel, "keys": keys, "what": what, "owner": owner, "why": why})
    for a, k, w in (("<Alt>Tab", "Alt+Tab", "Switch windows"), ("<Alt><Shift>Tab", "Alt+Shift+Tab", "Switch windows backwards"),
                    ("<Primary><Alt>Tab", "Ctrl+Alt+Tab", "Switch windows, the switcher stays open"),
                    ("<Super>Tab", "Win+Tab", "Task View")):
        add(k, w, "nfua-alttab", "its own key grab", a)
    add("Win (alone)", "Open Start", "nfua-keys", "a lone tap of the Start key (Super)", "Super_L")
    add("PrtScn", "Snip (screenshot)", "snip-print-watch", "watches the key itself", "Print")
    add("Ctrl+Shift (released)", "Switch the keyboard layout", "ctrl-shift-layout",
        "on release, when no other key was pressed")
    add("Caps Lock", "Works as the Menu key (then opens AI assistant)", "keyboard option caps:menu",
        "set by ~/.local/bin/xfce-keyboard-setup at log-in")
    add("Ctrl / Shift / Alt / Win + wheel", "Scroll once per notch (zoom, sideways)", "nfua-scroll",
        "Mouse page: \"Scroll once per notch while Ctrl, Shift, Alt or Win is held\"")
    return out


def review():
    """Bindings set inside other programs: shown for review, changed there."""
    return [{"keys": "Alt+D (on YouTube)", "what": "Download the video in best quality to ~/Downloads",
             "owner": "Chrome extension YouTube Enhancer", "why": "set in the extension"},
            {"keys": "Mouse forward / back button (YouTube, mpv)", "what": "+10 s / full screen",
             "owner": "YouTube Enhancer, mpv input.conf", "why": "set in those programs"}]


# ------------------------------------------------------------------ all of it
def describe(path, value):
    if path.startswith(WM):
        return WM_WORDS.get(value, value.replace("_key", "").replace("_", " ").capitalize())
    try:
        words = shlex.split(value)
    except ValueError:
        words = value.split()
    while words and (words[0] == "env" or "=" in words[0].split("/")[-1]):
        words = words[1:]
    if words and os.path.basename(words[0]).startswith("python"):
        words = words[1:]
    if not words:
        return value
    name = os.path.basename(words[0])
    if name == "run.py" and len(words[0].split("/")) > 1:
        name = words[0].split("/")[-2]
    if name.endswith(".py"):
        name = name[:-3]
    return " ".join([name] + words[1:3])


def rows(cur=None):
    """Every binding: [{group, path, accel, keys, what, run, source, editable, owner, why}]."""
    cur = live() if cur is None else cur
    dset, _dels = defaults()
    ov = overlay()
    out = []
    for path in sorted(cur, key=lambda p: (not p.startswith(CMD), shown(p.split("/")[-1]).lower())):
        accel = path.rsplit("/", 1)[1]
        val = cur[path]
        if path in ov["set"]:
            source = "your change" if path in dset else "added by you"
        elif path in dset:
            source = "this shell's default" if dset[path] == val else "changed outside Settings"
        else:
            source = "Xfce"
        out.append({"group": "commands" if path.startswith(CMD) else "wm", "path": path, "accel": accel,
                    "keys": shown(accel), "what": describe(path, val), "run": val, "source": source,
                    "editable": True, "owner": "", "why": ""})
    for h in held():
        out.append(dict(h, group="held", path="", run="", source=h["owner"], editable=False,
                        keys=h["keys"], accel=h.get("accel") or ""))
    for r in review():
        out.append(dict(r, group="review", path="", accel="", run="", source=r["owner"], editable=False))
    return out


def conflicts(accel, ignore=(), cur=None):
    """Rows that already use these keys (the program-held ones included)."""
    want = canon(accel)
    hits = []
    for r in rows(cur):
        if r["path"] in ignore or not r["accel"]:
            continue
        if canon(r["accel"]) == want:
            hits.append(r)
    return hits


# ------------------------------------------------------------------ writing
def _write_live(sets, removed):
    for path in removed:
        _xfq("-p", path, "-r")
    for path, val in sets.items():
        rc, out = _xfq("-p", path, "-n", "-t", "string", "-s", val)
        if rc != 0:
            raise ShortcutError("xfconf-query could not set %s: %s" % (shown(path.rsplit("/", 1)[1]),
                                                                       (out.splitlines() or ["?"])[-1]))


def apply(sets=None, removed=None):
    """The user's Apply: write the live channel and keep the overlay in step. Returns a line to show."""
    sets, removed = dict(sets or {}), list(removed or [])
    for path in list(sets) + removed:
        if not (path.startswith(CMD) or path.startswith(WM)) or "/" in path.split("/", 3)[-1]:
            raise ShortcutError("not a shortcut path: %s" % path)
    for path, val in sets.items():
        if path.startswith(WM) and val not in WM_WORDS:
            raise ShortcutError("unknown window manager action %r" % val)
        if path.startswith(CMD) and not val.strip():
            raise ShortcutError("a shortcut needs a command")
    cur = live()
    for path in sets:
        others = [r for r in conflicts(path.rsplit("/", 1)[1], ignore=removed + [path], cur=cur)]
        if others:
            o = others[0]
            raise ShortcutError("%s is already used by %s (%s)" % (shown(path.rsplit("/", 1)[1]), o["what"], o["source"]))
    dset, _d = defaults()
    ov = overlay()
    store.backup_once(OVERLAY()) if os.path.exists(OVERLAY()) else None
    _write_live(sets, removed)
    for path in removed:
        ov["set"].pop(path, None)
        if path in dset and path not in ov["removed"]:
            ov["removed"].append(path)
    for path, val in sets.items():
        if path in ov["removed"]:
            ov["removed"].remove(path)
        if dset.get(path) == val:
            ov["set"].pop(path, None)
        else:
            ov["set"][path] = val
    _save_overlay(ov)
    store.log_change("keyboard shortcuts", None, {"set": sets, "removed": removed}, store.tilde(OVERLAY()))
    n = len(sets) + len(removed)
    return "%d change%s applied; kept in %s for the next log-in." % (n, "" if n == 1 else "s", store.tilde(OVERLAY()))


def restore_defaults():
    """Back to this shell's defaults: overlay backed up and emptied, the user's added keys removed,
    the record replayed. Returns a line to show."""
    ov = overlay()
    dset, dels = defaults()
    if os.path.exists(OVERLAY()):
        shutil.copy2(OVERLAY(), OVERLAY() + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    added = [p for p in ov["set"] if p not in dset]
    _write_live({}, added + [p for p in dels])
    _write_live(dset, [])
    _save_overlay({"version": 1, "set": {}, "removed": []})
    store.log_change("keyboard shortcuts restore defaults", None, len(dset), store.tilde(SCRIPT()))
    return "This shell's defaults are back (%d shortcuts from apply-hotkeys.sh); your changes are kept in a backup." % len(dset)


def replay(check=False):
    """`nfua-settings --apply-hotkeys [--check]`. Returns (exit code, text)."""
    ov = overlay()
    if check:
        cmds = []
        for path, val in ov["set"].items():
            if path.startswith(CMD):
                try:
                    first = shlex.split(val)[0]
                except (ValueError, IndexError):
                    first = val
                if first == "env":
                    words = [w for w in shlex.split(val)[1:] if "=" not in w]
                    first = words[0] if words else first
                exe = first if os.path.isabs(first) else (shutil.which(first) or first)
                cmds.append({"path": path, "keys": shown(path.rsplit("/", 1)[1]), "command": val, "program": exe,
                             "exists": bool(os.path.isabs(exe) and os.access(exe, os.X_OK))})
        return 0, json.dumps({"overlay": store.tilde(OVERLAY()), "set": ov["set"], "removed": ov["removed"],
                              "commands": cmds}, indent=1, ensure_ascii=False)
    if not ov["set"] and not ov["removed"]:
        return 0, "no changes of yours to replay (%s)" % store.tilde(OVERLAY())
    try:
        _write_live(ov["set"], ov["removed"])
    except ShortcutError as e:
        return 1, str(e)
    return 0, "replayed %d set, %d removed from %s" % (len(ov["set"]), len(ov["removed"]), store.tilde(OVERLAY()))


def export_text(all_rows=None):
    """The whole list as plain text (the page's "Export list")."""
    lines = []
    titles = {"commands": "Shortcuts that start programs", "wm": "Window manager keys",
              "held": "Keys held by the shell's own programs", "review": "Set in other programs"}
    for g in ("commands", "wm", "held", "review"):
        mine = [r for r in (all_rows or rows()) if r["group"] == g]
        if mine:
            lines.append(titles[g])
            for r in mine:
                lines.append("  %-28s %-46s %s" % (r["keys"], r["what"], r["source"]))
            lines.append("")
    return "\n".join(lines)
