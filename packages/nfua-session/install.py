#!/usr/bin/env python3
"""nfua-session staged install: the NFUA OS desktop session as files for the distro package.

    install.py --system --destdir DIR [--hotkeys FILE.json]
        write the package's installed layout under DIR (DIR/usr/..., DIR/etc/...), nothing else:
        no network, no sudo, no home folder, no running program touched. Exit 0; 2 = usage error,
        bad hotkey file or a key two packages (or a package and the window manager) both want.
    install.py --help

There is no user-space install: this package exists only on NFUA OS (never on a development PC).

--hotkeys FILE.json: [{"package": "nfua-run", "key": "<Super>r", "command": "nfua-run",
"startup_notify": false}, ...], collected by the image pipeline from every package's
packaging/package.toml [[hotkey]] rows. They become the session's keyboard shortcut table
/etc/xdg/xdg-nfua/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml. Without the
option the table has no program keys (only the window manager's).

xfconf merges a channel across every XDG_CONFIG_DIRS folder, the first folder winning per property,
and a property of type "empty" in a folder hides the value of the same property in the folders
after it (measured with xfconfd 4.20 on a private bus; README "xfconf merge"). The NFUA session's
folder /etc/xdg/xdg-nfua comes before /etc/xdg, so the table below hides each of the base file's
own keys (libxfce4ui 4.20) that NFUA does not use, instead of relying on the base file being absent.
Standard library only.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.join(HERE, "tree")
SHORTCUTS = "etc/xdg/xdg-nfua/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml"
EXECUTABLE = {"usr/libexec/nfua/nfua-session-start"}
HOTKEY_FIELDS = {"package", "key", "command", "startup_notify"}

# The base file's program keys (/commands/default in libxfce4ui-common 4.20's
# /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml): each one NFUA does not
# define itself is hidden (Xfce's panel menu, app finder, file manager, screenshooter ... are not
# part of NFUA OS). True = the base entry has a startup-notify child.
BASE_COMMAND_KEYS = {
    "<Alt>F1": False, "<Alt>F2": True, "<Alt>F3": True, "<Primary><Alt>Delete": False,
    "<Primary><Alt>l": False, "<Primary><Alt>t": False, "XF86Display": False, "<Super>p": False,
    "<Primary>Escape": False, "XF86WWW": False, "HomePage": False, "XF86Mail": False, "Print": False,
    "<Alt>Print": False, "<Shift>Print": False, "<Super>e": False, "<Primary><Alt>f": False,
    "<Primary><Alt>Escape": False, "<Primary><Shift>Escape": False, "<Super>r": True,
    "<Alt><Super>s": False,
}

# The window manager's keys (/xfwm4/default of the same base file), kept as they are except the
# window cycling ones, which the NFUA task switcher owns (Alt+Tab, Alt+Shift+Tab; Super+Tab opens
# its Task View and it grabs that key only while xfwm4 does not).
XFWM4_KEYS = (
    ("<Alt>Insert", "add_workspace_key"), ("Escape", "cancel_key"), ("Left", "left_key"),
    ("Right", "right_key"), ("Up", "up_key"), ("Down", "down_key"),
    ("<Alt>Tab", "cycle_windows_key"), ("<Alt><Shift>Tab", "cycle_reverse_windows_key"),
    ("<Alt>Delete", "del_workspace_key"), ("<Primary><Alt>Down", "down_workspace_key"),
    ("<Primary><Alt>Left", "left_workspace_key"), ("<Shift><Alt>Page_Down", "lower_window_key"),
    ("<Alt>F4", "close_window_key"), ("<Alt>F6", "stick_window_key"), ("<Alt>F7", "move_window_key"),
    ("<Alt>F8", "resize_window_key"), ("<Alt>F9", "hide_window_key"), ("<Alt>F10", "maximize_window_key"),
    ("<Alt>F11", "fullscreen_key"), ("<Alt>F12", "above_key"),
    ("<Primary><Shift><Alt>Left", "move_window_left_key"), ("<Primary><Alt>End", "move_window_next_workspace_key"),
    ("<Primary><Alt>Home", "move_window_prev_workspace_key"), ("<Primary><Shift><Alt>Right", "move_window_right_key"),
    ("<Primary><Shift><Alt>Up", "move_window_up_key"),
) + tuple(("<Primary><Alt>KP_%d" % n, "move_window_workspace_%d_key" % n) for n in range(1, 10)) + (
    ("<Alt>space", "popup_menu_key"), ("<Shift><Alt>Page_Up", "raise_window_key"),
    ("<Primary><Alt>Right", "right_workspace_key"), ("<Primary><Alt>d", "show_desktop_key"),
    ("<Primary><Alt>Up", "up_workspace_key"), ("<Super>Tab", "switch_window_key"),
) + tuple(("<Primary>F%d" % n, "workspace_%d_key" % n) for n in range(1, 13)) + (
    ("<Super>KP_Left", "tile_left_key"), ("<Super>KP_Right", "tile_right_key"),
    ("<Super>KP_Down", "tile_down_key"), ("<Super>KP_Up", "tile_up_key"),
    ("<Super>KP_Page_Up", "tile_up_right_key"), ("<Super>KP_Home", "tile_up_left_key"),
    ("<Super>KP_End", "tile_down_left_key"), ("<Super>KP_Next", "tile_down_right_key"),
)
XFWM4_CLEARED = ("cycle_windows_key", "cycle_reverse_windows_key", "switch_window_key")

# NFUA window/desktop shortcuts added to /xfwm4/default and /xfwm4/custom alongside the kept
# base keys above (matching the desktop layout; <Super>e / <Super>l / <Super>p belong to apps).
NFUA_XFWM4_KEYS = (
    ("<Super>d", "show_desktop_key"),
    ("<Super>Left", "tile_left_key"),
    ("<Super>Right", "tile_right_key"),
    ("<Super>Up", "tile_up_key"),
    ("<Super>Down", "tile_down_key"),
    ("<Super>Page_Up", "maximize_window_key"),
    ("<Super>Page_Down", "hide_window_key"),
)

# Command hotkeys excluded from the shipped session shortcuts even if a package's [[hotkey]]
# still names them:
# - XF86MonBrightnessUp / XF86MonBrightnessDown: nfua-power already grabs both on the root window,
#   so binding them in xfsettingsd causes duplicate-grab errors every session.
# - Menu / Scroll_Lock / <Super>h / <Super>c: speech hotkeys (nfua-welcome enables them only when
#   the user turns on speech extras; Menu keeps its normal context-menu role by default).
IGNORED_HOTKEY_NAMES = (
    "XF86MonBrightnessUp",
    "XF86MonBrightnessDown",
    "Menu",
    "Scroll_Lock",
    "<Super>h",
    "<Super>c",
)

MODS = {"primary": "Primary", "control": "Primary", "ctrl": "Primary", "shift": "Shift", "alt": "Alt",
        "mod1": "Alt", "super": "Super", "mod4": "Super", "meta": "Meta", "hyper": "Hyper"}
KEY_RE = re.compile(r"((?:<[A-Za-z0-9]+>)*)([A-Za-z0-9_]+)")


class UsageError(Exception):
    pass


def norm_key(key):
    """(modifiers, key name) of an xfconf accelerator, for comparing: modifier order and aliases
    (Control = Primary, Mod4 = Super ...) and a single letter's case do not matter."""
    m = KEY_RE.fullmatch(key) if isinstance(key, str) else None
    if not m:
        raise UsageError("not an accelerator: %r (xfconf syntax, e.g. <Super>r)" % (key,))
    mods = set()
    for mod in re.findall(r"<([^>]+)>", m.group(1)):
        if mod.lower() not in MODS:
            raise UsageError("unknown modifier <%s> in %r" % (mod, key))
        mods.add(MODS[mod.lower()])
    name = m.group(2)
    return tuple(sorted(mods)), name.lower() if len(name) == 1 else name


def load_hotkeys(path):
    """The rows of FILE.json, checked. Raises UsageError (exit 2) for a bad file or a duplicate key."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError) as e:
        raise UsageError("hotkeys file %s: %s" % (path, e))
    if not isinstance(rows, list):
        raise UsageError("hotkeys file %s: a JSON list of objects expected" % path)
    ignored = {norm_key(k) for k in IGNORED_HOTKEY_NAMES}
    owners = {norm_key(k): "nfua-session (window manager: %s)" % a
              for k, a in tuple(x for x in XFWM4_KEYS if x[1] not in XFWM4_CLEARED) + NFUA_XFWM4_KEYS}
    out = []
    for i, r in enumerate(rows):
        where = "hotkeys file %s, row %d" % (path, i + 1)
        if not isinstance(r, dict):
            raise UsageError(where + ": not an object")
        extra = set(r) - HOTKEY_FIELDS
        if extra:
            raise UsageError(where + ": unknown field(s) %s" % ", ".join(sorted(extra)))
        for k in ("package", "key", "command"):
            if not isinstance(r.get(k), str) or not r[k].strip() or "\n" in r[k]:
                raise UsageError(where + ": %r must be a non-empty one-line string" % k)
        sn = r.get("startup_notify", False)
        if not isinstance(sn, bool):
            raise UsageError(where + ": startup_notify must be true or false")
        try:
            nk = norm_key(r["key"])
        except UsageError as e:
            raise UsageError("%s (%s): %s" % (where, r["package"], e))
        if nk in ignored:
            continue
        if nk in owners:
            raise UsageError("duplicate key %s: wanted by %s and by %s" % (r["key"], owners[nk], r["package"]))
        owners[nk] = r["package"]
        out.append({"package": r["package"], "key": r["key"], "command": r["command"], "startup_notify": sn})
    return sorted(out, key=lambda r: (r["key"], r["package"]))


def _attr(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _prop(name, typ, value=None, children=(), indent=0):
    pad = "  " * indent
    head = '%s<property name="%s" type="%s"' % (pad, _attr(name), typ)
    if value is not None:
        head += ' value="%s"' % _attr(value)
    if not children:
        return [head + "/>"]
    lines = [head + ">"]
    for c in children:
        lines += c(indent + 1)
    return lines + [pad + "</property>"]


def P(name, typ, value=None, *children):
    return lambda indent: _prop(name, typ, value, children, indent)


def shortcuts_xml(hotkeys):
    """The session's xfce4-keyboard-shortcuts channel: /commands (the packages' keys, base keys
    hidden) and /xfwm4 (the window manager's keys without window cycling), each as `default` (what
    "Reset to Defaults" gives) and `custom` with override = true (what is in force; the shortcut
    daemon then never copies the base defaults into the account)."""
    ours = {norm_key(h["key"]) for h in hotkeys}

    def command(h):
        return P(h["key"], "string", h["command"],
                 P("startup-notify", "bool", "true" if h["startup_notify"] else "false"))

    hidden_cmds = []
    for key, has_sn in BASE_COMMAND_KEYS.items():
        if norm_key(key) not in ours:
            hidden_cmds.append(P(key, "empty", None, *([P("startup-notify", "empty")] if has_sn else [])))
    kept = [P(k, "string", a) for k, a in XFWM4_KEYS if a not in XFWM4_CLEARED] + [
        P(k, "string", a) for k, a in NFUA_XFWM4_KEYS]
    hidden_wm = [P(k, "empty") for k, a in XFWM4_KEYS if a in XFWM4_CLEARED]
    cmds = [command(h) for h in hotkeys]
    override = P("override", "bool", "true")
    root = [
        P("commands", "empty", None,
          P("default", "empty", None, *(cmds + hidden_cmds)),
          P("custom", "empty", None, *(cmds + [override]))),
        P("xfwm4", "empty", None,
          P("default", "empty", None, *(kept + hidden_wm)),
          P("custom", "empty", None, *(kept + [override]))),
    ]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             "<!--",
             "  NFUA session keyboard shortcuts (generated by nfua-session install.py at package build time",
             "  from the packages' [[hotkey]] rows; %d program key(s)). Properties of type \"empty\" hide the" % len(hotkeys),
             "  base file's keys of the same name (xfconf merges this folder over /etc/xdg per property).",
             "-->",
             '<channel name="xfce4-keyboard-shortcuts" version="1.0">']
    for node in root:
        lines += node(1)
    return "\n".join(lines + ["</channel>"]) + "\n"


def tree_files():
    """Relative paths of the static files under tree/ (sorted)."""
    out = []
    for d, dirs, files in os.walk(TREE):
        dirs.sort()
        for f in sorted(files):
            if f.endswith((".pyc", "~")) or f == "__pycache__":
                continue
            out.append(os.path.relpath(os.path.join(d, f), TREE))
    return sorted(out)


def _under(dest, rel):
    p = os.path.normpath(os.path.join(dest, rel))
    if not p.startswith(dest + os.sep):
        raise UsageError("refusing a path outside the destination: %s" % rel)
    return p


def _write(dest, rel, data, mode):
    p = _under(dest, rel)
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    tmp = p + ".nfua-stage"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, p)


def stage(dest, hotkeys):
    """Write every file of the package under DEST. Returns the relative paths written."""
    written = []
    for rel in tree_files():
        with open(os.path.join(TREE, rel), "rb") as f:
            data = f.read()
        _write(dest, rel, data, 0o755 if rel in EXECUTABLE else 0o644)
        written.append(rel)
    _write(dest, SHORTCUTS, shortcuts_xml(hotkeys).encode("utf-8"), 0o644)
    written.append(SHORTCUTS)
    for d, dirs, _files in os.walk(dest):
        for x in dirs:
            os.chmod(os.path.join(d, x), 0o755)
    return sorted(written)


def parse(argv):
    if argv in (["--help"], ["-h"]):
        return None
    if "--system" not in argv:
        raise UsageError("nfua-session has no user-space install: use install.py --system --destdir DIR")
    opts, rest = {}, [a for a in argv if a != "--system"]
    if argv.count("--system") != 1:
        raise UsageError("--system given twice")
    while rest:
        a = rest.pop(0)
        if a in ("--destdir", "--hotkeys") and rest and a not in opts:
            opts[a] = rest.pop(0)
        else:
            raise UsageError("unknown or repeated argument: %s" % a)
    if "--destdir" not in opts:
        raise UsageError("--system needs --destdir DIR")
    dest = opts["--destdir"]
    if not dest:
        raise UsageError("--destdir is empty")
    dest = os.path.realpath(os.path.abspath(dest))
    if dest == os.sep:
        raise UsageError("refusing --destdir / (a staged install never writes the live system)")
    return dest, opts.get("--hotkeys")


def main(argv):
    try:
        args = parse(argv)
        if args is None:
            print(__doc__.strip())
            return 0
        dest, hk = args
        hotkeys = load_hotkeys(hk) if hk else []
        os.makedirs(dest, mode=0o755, exist_ok=True)
        files = stage(dest, hotkeys)
    except UsageError as e:
        print("nfua-session install.py: %s" % e, file=sys.stderr)
        return 2
    print("staged %d files under %s (%d program key(s))" % (len(files), dest, len(hotkeys)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
