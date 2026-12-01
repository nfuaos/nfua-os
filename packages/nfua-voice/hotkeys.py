"""The keyboard shortcuts that start this app: Xfce keyboard shortcuts (`commands/custom`).

    hotkeys.parse("<Super>h, Scroll_Lock")       ["<Super>h", "Scroll_Lock"] (ValueError when wrong)
    hotkeys.plan(keys, names)                    [{"keys", "do": bind | keep | taken, "now", "prop"}]
    hotkeys.apply(ins, keys, command, names)     the same list, done through an nfua_common Installer
    hotkeys.label("<Super>Return")               "Super+Enter" (for the pill and the docs)

The app's `keys` setting lists them, first the one every keyboard has (Dictation: <Super>h,
Voice Commands: <Super>c), then the old key (Scroll_Lock, Menu). install.py and `--set keys` bind
each combination that is FREE, keep one that already runs this app under any of its names (the
old command too, so a PC's existing Scroll Lock / Menu shortcut stays exactly as it is), and never
take over a combination that runs something else (reported as "taken"). The window manager's
own shortcuts (`xfwm4/custom`) count as taken too. A binding goes through the Installer's state
file, so `install.py --undo` puts back exactly what was there; a combination removed from the
setting is put back the same way. Key Binder lists and rebinds them like every Xfce shortcut.
No Xfce settings service (another desktop, a test without one): nothing is bound, and the result
says so. Standard library + nfua_common.
"""
import ctypes
import ctypes.util
import os
import re
import shlex
import subprocess

import wire

CHANNEL = "xfce4-keyboard-shortcuts"
PREFIXES = ("/commands/custom/", "/xfwm4/custom/")
MODS = {"super": "Super", "mod4": "Super", "primary": "Primary", "control": "Primary", "ctrl": "Primary",
        "alt": "Alt", "mod1": "Alt", "shift": "Shift"}
MOD_ORDER = ("Primary", "Shift", "Alt", "Super")
MOD_TEXT = {"Primary": "Ctrl", "Shift": "Shift", "Alt": "Alt", "Super": "Super"}
KEY_TEXT = {"Scroll_Lock": "Scroll Lock", "Return": "Enter", "KP_0": "Num 0", "KP_Insert": "Num 0",
            "KP_Delete": "Del", "KP_Decimal": "Del", "Delete": "Del", "Menu": "Menu", "Multi_key": "Menu",
            "Pause": "Pause", "Insert": "Ins", "space": "Space", "Escape": "Esc", "Print": "PrtSc"}
_ONE = re.compile(r"^((?:<[A-Za-z0-9]+>)*)([A-Za-z0-9_]+)$")
_X = None


def _x11():
    global _X
    if _X is None:
        try:
            lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            lib.XStringToKeysym.argtypes = [ctypes.c_char_p]
            lib.XStringToKeysym.restype = ctypes.c_ulong
            _X = lib
        except OSError:
            _X = False
    return _X


def keysym(name):
    """The X keysym of a key name (0 = unknown); no display needed. Without libX11: 1 (accepted)."""
    lib = _x11()
    return lib.XStringToKeysym(name.encode()) if lib else 1


def split(accel):
    """"<Super><Shift>h" -> (("Shift", "Super"), "h"); ValueError when it is not a combination."""
    one = re.sub(r"\s+", "", accel or "")
    m = _ONE.match(one)
    if not m:
        raise ValueError("%r is not a key combination (write it as Xfce does: <Super>h, Scroll_Lock)" % accel.strip())
    mods = set()
    for mod in re.findall(r"<([A-Za-z0-9]+)>", m.group(1)):
        if mod.lower() not in MODS:
            raise ValueError("unknown modifier <%s> in %r (Super, Primary, Alt, Shift)" % (mod, accel.strip()))
        mods.add(MODS[mod.lower()])
    return tuple(x for x in MOD_ORDER if x in mods), m.group(2)


def canon(accel):
    """One spelling per combination, for comparing ("<Shift><Super>H" == "<Super><Shift>h")."""
    mods, key = split(accel)
    return "".join("<%s>" % x for x in mods) + (key.lower() if len(key) == 1 else key)


def parse(text):
    """The combinations of a `keys` value (comma separated), checked and in one spelling each."""
    if isinstance(text, (list, tuple)):
        text = ",".join(text)
    if not isinstance(text, str):
        raise ValueError("needs key combinations, comma separated")
    out = []
    for raw in text.split(","):
        if not raw.strip():
            continue
        mods, key = split(raw)
        if not keysym(key):
            raise ValueError("unknown key %r (an X key name: h, Scroll_Lock, Menu, F9)" % key)
        accel = "".join("<%s>" % x for x in mods) + key
        if canon(accel) not in {canon(a) for a in out}:
            out.append(accel)
    return out


def label(accel):
    """How a person reads it: "<Super>h" -> "Super+H", "Scroll_Lock" -> "Scroll Lock"."""
    try:
        mods, key = split(accel)
    except ValueError:
        return accel
    name = KEY_TEXT.get(key) or (key.upper() if len(key) == 1 else key.replace("_", " "))
    return "+".join([MOD_TEXT[m] for m in mods] + [name])


def labels(accels, most=3):
    """Labels without repeats (KP_0 and KP_Insert are one key), at most MOST."""
    out = []
    for a in accels:
        t = label(a)
        if t not in out:
            out.append(t)
    return out[:most]


# --------------------------------------------------------------------------- xfconf --
def _xq(*args):
    try:
        return subprocess.run(["xfconf-query", "-c", CHANNEL, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None


def available():
    """True when the Xfce settings service answers (the shortcuts can be read and bound)."""
    r = _xq("-l")
    return r is not None and r.returncode == 0


def bound():
    """{canon(combination): (property, command)} of every Xfce command and window-manager shortcut."""
    r = _xq("-l", "-v")
    out = {}
    if r is None or r.returncode != 0:
        return out
    for line in r.stdout.splitlines():
        prop, _, value = line.partition(" ")
        for prefix in PREFIXES:
            if prop.startswith(prefix) and "/" not in prop[len(prefix):] and prop[len(prefix):] != "override":
                try:
                    out.setdefault(canon(prop[len(prefix):]), (prop, value.strip()))
                except ValueError:
                    pass
    return out


def runs(command, names):
    """True when the shortcut's command runs one of NAMES (any path, `env VAR=… cmd` too)."""
    try:
        words = shlex.split(command or "")
    except ValueError:
        words = (command or "").split()
    return any(os.path.basename(w) in names for w in words if not ("=" in w and not w.startswith("/")))


def plan(keys, names, now=None):
    """What `apply` would do with each combination (read-only)."""
    now = bound() if now is None else now
    out = []
    for accel in keys:
        hit = now.get(canon(accel))
        if hit is None:
            out.append({"keys": accel, "do": "bind", "now": None, "prop": "/commands/custom/" + accel})
        elif hit[0].startswith(PREFIXES[0]) and runs(hit[1], names):
            out.append({"keys": accel, "do": "keep", "now": hit[1], "prop": hit[0]})
        else:
            out.append({"keys": accel, "do": "taken", "now": hit[1], "prop": hit[0]})
    return out


def _put_back(prop, before):
    for p, v, kind in ((prop, before.get("command"), "string"),
                       (prop + "/startup-notify", before.get("startup_notify"), "bool")):
        if v is None:
            _xq("-p", p, "-r")
        else:
            _xq("-p", p, "-n", "-t", kind, "-s", v)
            _xq("-p", p, "-s", v)


def apply(ins, keys, command, names):
    """Bind the free combinations of KEYS to COMMAND through the Installer INS (its state file
    remembers what was there), keep the ones already running this app, skip the taken ones, and
    put back the ones this app bound earlier that KEYS no longer lists. Returns plan() + "done"."""
    if not available():
        return [{"keys": k, "do": "skipped", "now": None, "why": "no Xfce settings service"} for k in keys]
    result = plan(keys, names)
    for item in result:
        if item["do"] == "bind":
            ins.xfce_hotkey(item["keys"], command)
            item["done"] = True
    wanted = {canon(k) for k in keys}
    state = ins.state.get("hotkeys", {})
    for prop, rec in list(state.items()):
        try:
            gone = canon(prop.rsplit("/", 1)[1]) not in wanted
        except ValueError:
            continue
        r = _xq("-p", prop) if gone else None
        if r is not None and r.returncode == 0 and r.stdout.rstrip("\n") == rec.get("ours"):
            _put_back(prop, rec.get("before") or {})
            del state[prop]
            result.append({"keys": prop.rsplit("/", 1)[1], "do": "removed", "now": (rec.get("before") or {}).get("command"),
                           "prop": prop, "done": True})
    if not state:
        ins.state.pop("hotkeys", None)
    ins.finish()
    return result


def summary(result):
    """One line per combination for a person."""
    words = {"bind": "bound", "keep": "already runs it (kept)", "taken": "taken by %s (left alone)",
             "skipped": "not bound (%s)", "removed": "put back to %s"}
    out = []
    for r in result:
        w = words.get(r["do"], r["do"])
        if "%s" in w:
            w = w % (r.get("why") or r.get("now") or "nothing")
        out.append("%s: %s" % (label(r["keys"]), w))
    return out


def ins():
    """The Installer instance for this app's shortcuts and launcher state."""
    from nfua_common import installer, paths
    return installer.Installer(wire.APP, here=wire.HERE,
                               state_file=paths.config_dir(wire.FILES, "install-state.json"))


def names():
    """Every command name a shortcut may run this app by (the new one and the old ones)."""
    return {wire.APP, *wire.old_names()}


def bind(i, keys_text, command=None):
    """Bind `keys_text` through Installer `i` (free shortcuts only). Defaults to the user
    launcher when present, else the command on PATH, else the app name."""
    if command is None:
        from nfua_common import apps
        local = i.bin(wire.APP)
        command = local if os.path.lexists(local) else (apps.command(wire.APP) or wire.APP)
    return apply(i, parse(keys_text), command, names())
