"""Where Key Binder keeps and writes things.

- the Xfce shortcut channel, through `xfconf-query` on the session bus (the owner's own path);
- its own folder `~/.config/nfua/keybinder/`: `changes.jsonl` (the journal), `backups/`,
  `remaps.json` + `xkb/symbols/nfua-keybinder` (key -> key remaps);
- the autostart entry that re-applies the remaps after sign-in.
Every function here writes; callers go through `apply.py`, which asks the gate first."""
import datetime
import json
import os
import shutil
import subprocess

from . import lib  # noqa: F401
from . import APP
from nfua_common import paths

CHANNEL = "xfce4-keyboard-shortcuts"
GROUP_ROOTS = ("/commands/custom", "/xfwm4/custom")
AUTOSTART_NAME = "nfua-keybinder-remaps.desktop"


class WriteError(RuntimeError):
    pass


def folder(*parts, create=False):
    return paths.config_dir("keybinder", *parts, create=create)


def now_stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ xfconf

def prop_type(path):
    return "bool" if path.endswith("/override") or path.endswith("/startup-notify") else "string"


def _xq(*args, timeout=10):
    exe = shutil.which("xfconf-query")
    if not exe:
        raise WriteError("xfconf-query is not installed")
    try:
        return subprocess.run([exe, "-c", CHANNEL, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise WriteError("xfconf-query did not answer") from None


def xf_get(path):
    """The value (text) or None when the property does not exist."""
    r = _xq("-p", path)
    if r.returncode != 0:
        return None
    return r.stdout[:-1] if r.stdout.endswith("\n") else r.stdout


def xf_set(path, value, typ=None):
    typ = typ or prop_type(path)
    r = _xq("-p", path, "-n", "-t", typ, "-s", value)
    if r.returncode != 0:
        raise WriteError("xfconf-query could not set %s: %s" % (path, r.stderr.strip()))


def xf_remove(path):
    r = _xq("-p", path, "-r", "-R")
    if r.returncode != 0 and xf_get(path) is not None:
        raise WriteError("xfconf-query could not remove %s: %s" % (path, r.stderr.strip()))


def xf_all():
    """{path: value} of the whole channel (live)."""
    from . import readers
    v = readers.query_channel()
    if v is None:
        raise WriteError("the shortcut settings (xfconf) do not answer")
    return v


# ------------------------------------------------------------------ remaps

def remaps_file():
    return os.path.join(folder(), "remaps.json")


def symbols_dir():
    return os.path.join(folder(), "xkb")


def read_remaps():
    try:
        with open(remaps_file(), encoding="utf-8") as f:
            d = json.load(f)
        return {str(k): str(v) for k, v in d.get("remaps", {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


MOD_MAP = {"Control_L": "Control", "Control_R": "Control", "Shift_L": "Shift", "Shift_R": "Shift",
           "Alt_L": "Mod1", "Alt_R": "Mod1", "Super_L": "Mod4", "Super_R": "Mod4", "Num_Lock": "Mod2"}


def symbols_text(remaps):
    lines = ["// Key Binder (%s): key -> key remaps. Written by the program; edit them in its window." % APP,
             "default partial alphanumeric_keys modifier_keys",
             'xkb_symbols "remaps" {']
    for key in sorted(remaps):
        lines.append('    key <%s> { type= "ONE_LEVEL", symbols[Group1]= [ %s ] };' % (key, remaps[key]))
    for key in sorted(remaps):
        m = MOD_MAP.get(remaps[key])
        if m:
            lines.append("    modifier_map %s { <%s> };" % (m, key))
    lines.append("};")
    return "\n".join(lines) + "\n"


def write_remaps(remaps):
    os.makedirs(os.path.join(symbols_dir(), "symbols"), exist_ok=True)
    tmp = remaps_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "remaps": remaps}, f, indent=1, sort_keys=True)
    os.replace(tmp, remaps_file())
    sym = os.path.join(symbols_dir(), "symbols", "nfua-keybinder")
    with open(sym + ".tmp", "w", encoding="utf-8") as f:
        f.write(symbols_text(remaps))
    os.replace(sym + ".tmp", sym)


# ------------------------------------------------------------------ autostart

def autostart_path():
    user = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(user, "autostart", AUTOSTART_NAME)


def launcher():
    """How to start Key Binder: the installed command, else this checkout's run.py."""
    p = shutil.which(APP)
    if p:
        return p
    return os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "run.py")


def autostart_text():
    return ("[Desktop Entry]\nType=Application\nName=Key Binder key remaps\n"
            "Comment=Applies the key remaps made in Key Binder after sign-in (after the keyboard setup)\n"
            "Exec=%s --apply-remaps --after-login\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n" % launcher())


def read_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def write_file(path, text):
    if text is None:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
