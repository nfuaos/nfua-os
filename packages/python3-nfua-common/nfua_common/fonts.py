"""Shell-wide font smoothing: the setting, how apps follow it, and the system's font layers.

Contract (0.1.22): one file, ~/.config/nfua/shell/fonts.json:
    {"smoothing": "off" | "on"}
"off" = hard-pixel text (the look of this PC since 2026-11-13). Without a valid file (missing,
unreadable, another value; 0.2.11): the user's own fontconfig answer when fonts.conf assigns
antialias (false -> "off", true -> "on": a PC that chose hard pixels stays so even if the file
is lost), else "on" (DEFAULT: the distro ships smooth text, hintslight). Only the `nfua-fonts` command writes it (Settings >
Personalization > Fonts calls the command); apps read it and follow a change live:

    from nfua_common import fonts
    fonts.smoothing()             # "off" or "on"; cheap (one stat), fine on a paint path
    fonts.is_smooth()             # True when "on"
    stop = fonts.on_change(cb)    # cb() soon after the file changed (Qt app or GLib); stop() ends it
    fonts.status_fields()         # {"font_smoothing": "off"} for an app's --status
    fonts.qt_font(f)              # a QFont copy with the antialias / hinting of the setting

The text helpers of `nfua_common.qt.crisp` follow it by themselves: hard device pixels while
"off" (as before 0.1.22), Qt's smooth text with slight hinting while "on".

The system layers (`layers()` reads them; the command `nfua-fonts` switches them together):
  1. fontconfig  ~/.config/fontconfig/fonts.conf   antialias false / true, hintstyle hintfull / hintslight
                                                   (0.2.41; rgba and every other block kept)
  2. xsettings   xfconf channel xsettings          /Xft/Antialias 0 / 1, /Xft/HintStyle hintfull / hintslight
  3. X resources Xft.antialias, Xft.hintstyle      written by xfsettingsd from 2 (merged by hand only if not)
Standard library only (the Qt and GLib parts are imported when used).
"""

import json
import os
import re
import subprocess
from nfua_common import legacy

VALUES = ("off", "on")
APP = "shell"                          # nfua_common.paths app folder of the shell-wide files
FILE = "fonts.json"
KEY = "smoothing"
ENV_FILE = "NFUA_SHELL_FONTS_FILE"          # another file (tests)
ENV_PIN = "NFUA_SHELL_FONT_SMOOTHING"       # pin "off" / "on": no file is read (test harnesses pin "off")

_cache = {"sig": None, "pin": None, "value": None, "written": None}
_watch = {"callbacks": [], "impl": None, "seen": None, "path": None}


# ------------------------------------------------------------------------------ the setting
def setting_file():
    """`$NFUA_SHELL_FONTS_FILE`, else `$XDG_CONFIG_HOME/nfua/shell/fonts.json` (nfua_common.paths)."""
    from nfua_common import paths
    return legacy.getenv(ENV_FILE) or paths.shell_file(FILE)


def _signature(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino, p)
    except OSError:
        return (None, p)


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    v = d.get(KEY) if isinstance(d, dict) else None
    return v if isinstance(v, str) else None


DEFAULT = "on"                                  # 0.2.11: no file and no fontconfig choice = smooth text


def _valid(v):
    return v if v in VALUES else "off"


def _fallback():
    """("off" | "on", why) when fonts.json gives nothing: the user's fonts.conf antialias, else DEFAULT."""
    try:
        with open(fontconfig_file(), encoding="utf-8") as f:
            aa = fontconfig_values(f.read()).get("antialias")
    except OSError:
        aa = None
    if aa in ("false", "true"):
        return ("off" if aa == "false" else "on"), "fontconfig"
    return DEFAULT, "default"


def smoothing():
    """"off" or "on": the setting in force. The file is stat'ed on every call (cached read)."""
    pin = legacy.getenv(ENV_PIN)
    c = _cache
    if pin:
        if pin != c["pin"] or c["value"] is None:
            c.update(pin=pin, sig=None, written=pin, value=_valid(pin))
        return c["value"]
    p = setting_file()
    sig = (_signature(p), _signature(fontconfig_file()))
    if sig != c["sig"] or c["pin"] or c["value"] is None:
        w = _read(p)
        if w in VALUES:
            c.update(pin=None, sig=sig, written=w, value=w, why="file")
        else:
            v, why = _fallback()
            c.update(pin=None, sig=sig, written=w, value=v, why=why)
    return c["value"]


def is_smooth():
    return smoothing() == "on"


def setting():
    """{"smoothing": in force, "written": as in the file (None = missing / unreadable), "file": path,
    "pinned": bool, "from": "file" | "fontconfig" | "default" | "pin"}."""
    v = smoothing()
    return {"smoothing": v, "written": _cache["written"], "file": setting_file(),
            "pinned": bool(legacy.getenv(ENV_PIN)), "from": "pin" if legacy.getenv(ENV_PIN) else _cache.get("why", "file")}


def status_fields():
    """What an app adds to its `--status`: {"font_smoothing": "off" | "on"}."""
    return {"font_smoothing": smoothing()}


def set_smoothing(value):
    """FOR THE nfua-fonts COMMAND ONLY (it also switches the system layers): write the setting.
    Atomic, other keys kept. ValueError for anything but "off" / "on"."""
    if value not in VALUES:
        raise ValueError("fonts.set_smoothing: 'off' or 'on', not %r" % (value,))
    from . import config as _config
    p = setting_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _config.merge_write(p, {KEY: value}, replace_broken={KEY: value})
    _cache.update(sig=None)
    return setting()


# ------------------------------------------------------------------------------ Qt fonts
def qt_font(font, smooth=None):
    """A copy of QFont `font` with the antialiasing and hinting of the setting (or of `smooth`):
    off = NoAntialias + full hinting (hard pixels), on = PreferAntialias + vertical (slight)
    hinting. For apps that set their fonts' strategy themselves (model B)."""
    from PyQt6.QtGui import QFont
    f = QFont(font)
    smooth = is_smooth() if smooth is None else smooth
    if smooth:
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    else:
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


# ------------------------------------------------------------------------------ change notice
def on_change(callback):
    """Call `callback()` (no arguments, on the main loop) soon after the setting file changed.
    Needs a running Qt application (PyQt6) or GLib; call it on the main thread. Returns a
    function that removes the callback again; nothing is called after it. Same rules as
    `theme.on_change` (call `fonts.rewatch()` after moving the file with the env variables)."""
    if callback not in _watch["callbacks"]:
        _watch["callbacks"].append(callback)
    if _watch["impl"] is None:
        _watch["impl"] = _start_watch()
    elif _watch["path"] != setting_file():
        rewatch()
    return lambda: off_change(callback)


def off_change(callback):
    if callback in _watch["callbacks"]:
        _watch["callbacks"].remove(callback)
    if not _watch["callbacks"] and _watch["impl"] is not None:
        stop, _watch["impl"] = _watch["impl"], None
        _watch["path"] = None
        stop()


def rewatch():
    if _watch["impl"] is None:
        return None
    if _watch["path"] != setting_file():
        seen = _watch["seen"]
        stop, _watch["impl"] = _watch["impl"], None
        stop()
        _watch["impl"] = _start_watch()
        _watch["seen"] = seen
    _fire()
    return _watch["path"]


def _fire():
    now = (_signature(setting_file()), legacy.getenv(ENV_PIN))
    if now == _watch["seen"]:
        return
    _watch["seen"] = now
    for cb in list(_watch["callbacks"]):
        try:
            cb()
        except Exception:
            import traceback
            traceback.print_exc()


def _start_watch():
    import sys
    from . import theme
    p = setting_file()
    folder = os.path.dirname(p)
    _watch["seen"] = (_signature(p), legacy.getenv(ENV_PIN))
    _watch["path"] = p
    qtcore = sys.modules.get("PyQt6.QtCore")
    os.makedirs(folder, exist_ok=True)
    if qtcore is not None and qtcore.QCoreApplication.instance() is not None:
        return theme._QtModeWatch(qtcore, p, folder, fire=_fire).stop     # stop-safe since 0.1.19
    return theme._glib_watch(p, folder, _fire)


# ------------------------------------------------------------------------------ font roles (0.2.0)
# Code asks for a ROLE and never names a family itself:
#     fonts.family("ui")       -> "Arial" on this PC (the desktop's font), "Liberation Sans" elsewhere
#     fonts.resolve("mono")    -> {"role", "chosen", "source", "family", "how"}
# The chosen family of a role: font-roles.json in the shell folder ({"ui": "...", "mono": ...};
# written by Settings later), else the desktop's own setting (xsettings /Gtk/FontName for ui,
# /Gtk/MonospaceFontName for mono), else none. Then, first that applies:
#   chosen     the chosen family is installed;
#   twin       a free metric-compatible stand-in of it is installed (data/font-twins.txt);
#   generic    the choice is a generic name (Monospace, Sans, Serif): fontconfig's answer;
#   free       the role's free default is installed (FREE);
#   fallback   fontconfig's answer for the role's generic name (GENERIC);
#   none       nothing (the symbol role without a symbol font).
ROLES = ("ui", "mono", "serif", "symbol")
ROLES_FILE = "font-roles.json"
ENV_ROLES_FILE = "NFUA_SHELL_FONT_ROLES_FILE"
TWINS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "font-twins.txt")
FREE = {"ui": ("Liberation Sans", "Selawik"), "mono": ("Noto Mono", "Liberation Mono"),
        "serif": ("Liberation Serif",), "symbol": ()}   # symbol: the Fluent fallback is per slot (assets)
# The distro's look with free fonts only: ui Liberation Sans (fonts-liberation2; 0.2.42, plan Q5:
# the first choice for M3, no nfua-fonts package; 0.2.11 to 0.2.41 had Selawik first), mono
# Noto Mono (fonts-noto-mono; 0.2.54, R19; 0.2.11 to 0.2.53 had Cascadia Mono first) else
# Liberation Mono, serif Liberation Serif. Only a role whose chosen family (roles file / desktop
# font) and its twins are all missing reaches this list, so a PC whose desktop font is installed
# (this development PC: Arial) is unchanged.
GENERIC = {"ui": "sans-serif", "mono": "monospace", "serif": "serif", "symbol": None}
GENERIC_NAMES = {"sans": "sans-serif", "sans-serif": "sans-serif", "serif": "serif",
                 "monospace": "monospace", "mono": "monospace", "system-ui": "sans-serif"}
DESKTOP_KEYS = {"ui": "/Gtk/FontName", "mono": "/Gtk/MonospaceFontName"}
_fc_cache = {}


def roles_file():
    """`$NFUA_SHELL_FONT_ROLES_FILE`, else font-roles.json in the shell folder (nfua_common.paths)."""
    from nfua_common import paths
    return legacy.getenv(ENV_ROLES_FILE) or paths.shell_file(ROLES_FILE)


def _check_role(role):
    if role not in ROLES:
        raise ValueError("fonts: unknown role %r (one of %s)" % (role, ", ".join(ROLES)))


def twins(family, path=None):
    """The free stand-ins of FAMILY, best first ([] when the table has none)."""
    try:
        with open(path or TWINS_FILE, encoding="utf-8") as f:
            for line in f:
                body = line.split("#", 1)[0]
                if "|" not in body:
                    continue
                name, _, rest = body.partition("|")
                if name.strip().lower() == (family or "").strip().lower():
                    return [x.strip() for x in rest.replace("|", ",").split(",") if x.strip()]
    except OSError:
        pass
    return []


def installed(family):
    """True when fontconfig knows FAMILY (exact family name; cached; `refresh()` forgets)."""
    if not family:
        return False
    key = ("have", family.lower())
    if key not in _fc_cache:
        _rc, out, _err = _run(["fc-list", ":family=" + family.replace("-", r"\-").replace(":", r"\:"), "family"])
        names = set()
        for line in (out or "").splitlines():
            names.update(n.strip().lower() for n in line.split(","))
        _fc_cache[key] = family.lower() in names
    return _fc_cache[key]


def generic_family(name):
    """fontconfig's family for a generic name (sans-serif, serif, monospace), or None."""
    if not name:
        return None
    key = ("match", name)
    if key not in _fc_cache:
        _rc, out, _err = _run(["fc-match", "-f", "%{family[0]}", name])
        _fc_cache[key] = (out or "").strip() or None
    return _fc_cache[key]


def refresh():
    _fc_cache.clear()


# The style words of a font description ("Family [STYLE...] [SIZE]", the desktop's /Gtk/FontName
# format): weight, style, variant, stretch and gravity names, compared without "-" and case.
STYLE_WORDS = frozenset(w.replace("-", "") for w in (
    "thin ultra-light extra-light light semi-light demi-light book regular normal medium semi-bold demi-bold "
    "bold ultra-bold extra-bold heavy black ultra-heavy ultra-black extra-black "
    "roman oblique italic small-caps all-small-caps petite-caps all-petite-caps unicase title-caps "
    "ultra-condensed extra-condensed condensed semi-condensed semi-expanded expanded extra-expanded ultra-expanded "
    "not-rotated south upside-down north rotated-left east rotated-right west").split())


def parse_font_name(text):
    """(family, size or None) of a font description such as "Sans Bold Italic 10" or
    "Family Name, Medium 9" (0.2.41: the style words at the end are not part of the family, as the
    desktop's own reading has it; until 0.2.40 "X Regular 9" gave the family "X Regular", which no
    font has). A comma ends the family list: its first entry is the family, nothing in it is cut."""
    text = (text or "").strip()
    if not text:
        return None, None
    size = None
    m = re.match(r"^(.*?)\s+(\d+(?:\.\d+)?)(px)?$", text)
    if m and m.group(1).strip():
        text, size = m.group(1).strip(), (None if m.group(3) else float(m.group(2)))
    if "," in text:
        fam = text.split(",")[0].strip()
        return fam or None, size
    words = text.split()
    while len(words) > 1 and words[-1].lower().replace("-", "") in STYLE_WORDS:
        words.pop()
    return " ".join(words) or None, size


def desktop_font(role="ui"):
    """(family, size or None) of the desktop's own font setting for ROLE (xsettings XML file,
    no program started), or (None, None). Style words at the end are dropped (`parse_font_name`)."""
    key = DESKTOP_KEYS.get(role)
    if not key:
        return None, None
    try:
        from nfua_common import signin
        v = signin.xml_value("xsettings", key)
    except Exception:
        v = None
    return parse_font_name((v[1] if v else "") or "")


def _roles_data():
    try:
        with open(roles_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(v):
    """(family, size) of a file entry: "Family" or {"family": "Family", "size": N} (0.2.5)."""
    if isinstance(v, str) and v.strip():
        return v.strip(), None
    if isinstance(v, dict) and isinstance(v.get("family"), str) and v["family"].strip():
        size = v.get("size")
        return v["family"].strip(), size if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0 else None
    return None, None


def choices():
    """{role: (family or None, source)}: source "file", "desktop" or None."""
    out = {}
    data = _roles_data()
    for role in ROLES:
        fam, _size = _entry(data.get(role))
        if fam:
            out[role] = (fam, "file")
            continue
        fam, _size = desktop_font(role)
        out[role] = (fam, "desktop") if fam else (None, None)
    return out


def resolve(role, chosen=None):
    """How ROLE is drawn here: {"role", "chosen", "source", "family", "how"} (see above).
    `chosen` overrides the choice (to ask "what would X give")."""
    _check_role(role)
    source = "given"
    if chosen is None:
        chosen, source = choices()[role]
    res = {"role": role, "chosen": chosen, "source": source, "family": None, "how": "none"}
    if chosen:
        generic = GENERIC_NAMES.get(chosen.lower())
        if generic:
            fam = generic_family(generic)
            if fam:
                res.update(family=fam, how="generic")
                return res
        elif installed(chosen):
            res.update(family=chosen, how="chosen")
            return res
        else:
            for t in twins(chosen):
                if installed(t):
                    res.update(family=t, how="twin")
                    return res
    for f in FREE[role]:
        if installed(f):
            res.update(family=f, how="free")
            return res
    fam = generic_family(GENERIC[role])
    if fam:
        res.update(family=fam, how="fallback")
    return res


def family(role):
    """The family to use for ROLE ("" when there is none: the symbol role without a symbol font)."""
    return resolve(role)["family"] or ""


def size(role):
    """The point size chosen for ROLE in the roles file (0.2.5), or None (the app's own size)."""
    _check_role(role)
    return _entry(_roles_data().get(role))[1]


def set_role(role, family, size=None):
    """Write the family (and optionally the point size) of ROLE to the roles file; family None =
    back to the desktop's setting / the free default (the role is removed). Atomic; the other
    roles and unknown keys are kept. A plain "Family" is written when no size is given (the form
    older readers know). ValueError for an unknown role, an empty family or a bad size. Returns
    `choices()`."""
    from nfua_common import config
    _check_role(role)
    if family is not None and (not isinstance(family, str) or not family.strip() or "\n" in family):
        raise ValueError("fonts.set_role: a family name or None, not %r" % (family,))
    if size is not None and (isinstance(size, bool) or not isinstance(size, (int, float)) or not 1 <= size <= 200):
        raise ValueError("fonts.set_role: size must be a number of points (1..200), not %r" % (size,))
    data = _roles_data()
    if family is None:
        data.pop(role, None)
    else:
        data[role] = family.strip() if size is None else {"family": family.strip(), "size": size}
    config.atomic_write(roles_file(), data)
    _fc_cache.clear()
    return choices()


def reset_roles():
    """Every role back to the desktop's setting / the free default (unknown keys are kept)."""
    data = _roles_data()
    if any(r in data for r in ROLES):
        from nfua_common import config
        config.atomic_write(roles_file(), {k: v for k, v in data.items() if k not in ROLES})
    return choices()


def role_table():
    """[resolve(role) for every role] (for --status and the Settings page)."""
    return [resolve(r) for r in ROLES]


# ------------------------------------------------------------------------------ the system layers (read)
FC_KEYS = ("antialias", "hinting", "hintstyle", "rgba")
XS_KEYS = {"Antialias": "/Xft/Antialias", "Hinting": "/Xft/Hinting", "HintStyle": "/Xft/HintStyle", "RGBA": "/Xft/RGBA"}
XR_KEYS = ("Xft.antialias", "Xft.hinting", "Xft.hintstyle", "Xft.rgba")
# What each layer holds for each setting (only these keys are ever written)
# 0.2.41: fontconfig gets the hint style too: hintfull while "off" (hard pixels need full hinting, or
# the stems of digits at 100 % come out 1 px in one glyph and 2 px in the next), hintslight while
# "on". Until 0.2.40 only antialias was written and the file kept its hintslight under "off".
WANT = {"off": {"fontconfig": {"antialias": "false", "hintstyle": "hintfull"}, "xsettings": {"Antialias": "0", "HintStyle": "hintfull"},
                "xresources": {"Xft.antialias": "0", "Xft.hintstyle": "hintfull"}},
        "on": {"fontconfig": {"antialias": "true", "hintstyle": "hintslight"}, "xsettings": {"Antialias": "1", "HintStyle": "hintslight"},
               "xresources": {"Xft.antialias": "1", "Xft.hintstyle": "hintslight"}}}
FC_DEFAULTS = {"hintstyle": "hintslight"}       # what fontconfig's own files give a key the user's file does not set


def fontconfig_file():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
                        "fontconfig", "fonts.conf")


# An unconditional block that assigns one property: <match target="font"> <edit mode="assign" name="X"> <bool|const>V
_FC_BLOCK = r'<match\s+target="font"\s*>\s*<edit\s+mode="assign"\s+name="%s"\s*>\s*<(bool|const|int|double)>([^<]*)</\1>'


def fontconfig_values(text):
    """{"antialias": "false", "hintstyle": "hintslight", …} from the unconditional assign blocks of a
    fonts.conf text (the last block of a name wins, as in fontconfig). Keys without a block are absent."""
    out = {}
    for k in FC_KEYS:
        found = re.findall(_FC_BLOCK % k, text or "")
        if found:
            out[k] = found[-1][1].strip()
    return out


def fontconfig_with(text, values):
    """`text` with the values of the unconditional assign blocks set (the last block of each name
    is edited in place, every other byte kept); a missing block is added before </fontconfig>,
    a missing file (text None) becomes a minimal file."""
    kinds = {"antialias": "bool", "hinting": "bool", "hintstyle": "const", "rgba": "const"}
    if text is None:
        text = "<?xml version='1.0'?>\n<!DOCTYPE fontconfig SYSTEM 'fonts.dtd'>\n<fontconfig>\n</fontconfig>\n"
    for k, v in values.items():
        ms = list(re.finditer(_FC_BLOCK % k, text))
        if ms:
            m = ms[-1]
            text = text[:m.start(2)] + v + text[m.end(2):]
            continue
        block = (' <match target="font">\n  <edit mode="assign" name="%s">\n   <%s>%s</%s>\n  </edit>\n </match>\n'
                 % (k, kinds[k], v, kinds[k]))
        i = text.rfind("</fontconfig>")
        if i < 0:
            raise ValueError("fonts.conf has no </fontconfig>: not touched")
        text = text[:i] + block + text[i:]
    return text


def _run(argv, timeout=3.0):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)


def xsettings_values():
    """{"Antialias": "0", …} from xfconf (None when xfconf cannot be asked)."""
    out = {}
    for k, prop in XS_KEYS.items():
        rc, so, _ = _run(["xfconf-query", "-c", "xsettings", "-p", prop])
        if rc is None:
            return None
        if rc == 0:
            out[k] = so.strip()
    return out


def xresources_values():
    """{"Xft.antialias": "0", …} from the display's RESOURCE_MANAGER (None without a display)."""
    if not os.environ.get("DISPLAY"):
        return None
    rc, so, _ = _run(["xrdb", "-query"])
    if rc != 0:
        return None
    out = {}
    for line in so.splitlines():
        k, _, v = line.partition(":")
        if k.strip() in XR_KEYS:
            out[k.strip()] = v.strip()
    return out


def _same_session(pid):
    """True when process `pid` runs on this DISPLAY (read from its environment)."""
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
    except OSError:
        return False
    return _display_key(env.get(b"DISPLAY", b"").decode(errors="replace")) == _display_key(os.environ.get("DISPLAY", ""))


def _display_key(d):
    """":0.0", ":0" and "unix:0" are the same display."""
    host, _, rest = (d or "").rpartition(":")
    return ("" if host in ("", "unix", "localhost") else host, rest.split(".")[0])


def xfsettingsd_running():
    """True when an xfsettingsd of this user runs on this DISPLAY (it carries xsettings to GTK and
    to the Xft X resources)."""
    uid = os.getuid()
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if os.stat("/proc/" + d).st_uid != uid:
                continue
            with open("/proc/%s/comm" % d) as f:
                if f.read().strip() != "xfsettingsd":
                    continue
        except OSError:
            continue
        if _same_session(int(d)):
            return True
    return False


def layers():
    """Every layer's current values, and whether they agree with the setting.
    {"setting": …, "fontconfig": {"file", "values", "agree"}, "xsettings": {…, "xfsettingsd"},
     "xresources": {…}, "agree": bool}. A layer that cannot be read has "values": None and does not count."""
    s = smoothing()
    want = WANT[s]
    out = {"setting": setting()}
    p = fontconfig_file()
    try:
        with open(p, encoding="utf-8") as f:
            txt = f.read()
    except OSError:
        txt = None
    fc = fontconfig_values(txt) if txt is not None else {}
    out["fontconfig"] = {"file": p, "exists": txt is not None, "values": fc,
                         "agree": all(fc.get(k, FC_DEFAULTS.get(k)) == v for k, v in want["fontconfig"].items())}
    xs = xsettings_values()
    out["xsettings"] = {"values": xs, "xfsettingsd": xfsettingsd_running(),
                        "agree": None if xs is None else all(xs.get(k) == v for k, v in want["xsettings"].items())}
    xr = xresources_values()
    out["xresources"] = {"values": xr,
                         "agree": None if xr is None else all(xr.get(k) == v for k, v in want["xresources"].items())}
    out["agree"] = all(out[k]["agree"] is not False for k in ("fontconfig", "xsettings", "xresources"))
    return out


# ------------------------------------------------------------------------------ the system layers (write)
# Only the `nfua-fonts` command calls these. A run either changes the REAL session (real HOME, started
# through the launcher, no test marker in the environment) or a SANDBOX (another HOME, a private
# display, a private bus); any mix is refused before anything is read or written (guard()).
XS_TYPES = {"Antialias": "int", "HintStyle": "string"}
LAUNCHER_MARK = "NFUA_FONTS_LAUNCHER"            # set by ~/.local/bin/nfua-fonts
TEST_MARKS = ("NFUA_COMMON_RESTART_TEST", "W", "NFUA_LOOK", "NFUA_SHELL_THEME", ENV_PIN, ENV_FILE, "NFUA_HARNESS")
# Programs that keep their own look whatever the setting says (Chrome / Chromium: Skia, always
# smooth; qBittorrent: its own fontconfig via qbittorrent-launch; the lock screen: its own setting).
# Matched on the program's exact name (comm, argv[0] or a Python program's script / module).
FIXED = {"chrome": "Chrome", "chromium": "Chromium", "chromium-browser": "Chromium",
         "qbittorrent": "qBittorrent", "nfua-lockscreen": "lock screen"}


def _prog_name(argv, comm):
    """The name a person knows a process by: the binary, or for Python the script / module / -c
    program's own name argument; and the folder of a script (a project's name)."""
    base = os.path.basename(argv[0]) if argv else comm
    if not base.startswith("python"):
        return base, ""
    rest = argv[1:]
    while rest and rest[0].startswith("-") and rest[0] not in ("-m", "-c"):
        rest = rest[1:]
    if rest[:1] == ["-m"] and len(rest) > 1:
        return rest[1], ""
    if rest[:1] == ["-c"]:
        return (rest[2] if len(rest) > 2 else "python3 -c"), ""
    if rest:
        return os.path.basename(rest[0]), os.path.basename(os.path.dirname(os.path.abspath(rest[0])))
    return base, ""


class Refused(Exception):
    pass


def _real_home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the guard compares with the real home)


def _real_bus(addr):
    return (not addr) or ("/run/user/%d/" % os.getuid()) in addr


def guard(env=None, mark=None, tool="nfua-fonts"):
    """"real" or "sandbox", or Refused with the reason. `mark` / `tool`: another command's launcher
    variable and name (nfua-scale-signin uses the same rules, 0.1.23)."""
    env = os.environ if env is None else env
    mark = mark or LAUNCHER_MARK
    home = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
    real = os.path.realpath(_real_home())
    display = _display_key(env.get("DISPLAY", ""))
    if home == real or home.startswith(real + "/.config") or home.startswith(real + "/.local"):
        marks = [k for k in TEST_MARKS if legacy.getenv(k, None, env)]
        if marks:
            raise Refused("refusing to change the real session from a test (%s set)" % ", ".join(marks))
        if legacy.getenv(mark, None, env) != "1":
            raise Refused("refusing: the real session is changed only through the %s launcher" % tool)
        if env.get("XDG_CONFIG_HOME") and os.path.realpath(env["XDG_CONFIG_HOME"]) != os.path.join(real, ".config"):
            raise Refused("refusing: real HOME with another XDG_CONFIG_HOME")
        return "real"
    if display == _display_key(":0"):
        raise Refused("refusing: a sandbox HOME (%s) on the real screen :0" % home)
    if _real_bus(env.get("DBUS_SESSION_BUS_ADDRESS")):
        raise Refused("refusing: a sandbox HOME (%s) on the real session bus" % home)
    cfg = os.path.realpath(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"))
    if cfg == os.path.join(real, ".config") or cfg.startswith(os.path.join(real, ".config") + "/"):
        raise Refused("refusing: a sandbox HOME with the real config folder")
    return "sandbox"


def backup_root():
    from nfua_common import paths
    return os.path.join(paths.shell_dir("state"), "fonts-backup")


def _read_bytes(p):
    try:
        with open(p, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _write_atomic(p, data):
    import tempfile
    target = os.path.realpath(p) if os.path.islink(p) else p
    folder = os.path.dirname(target) or "."
    os.makedirs(folder, exist_ok=True)
    mode = 0o644
    try:
        mode = os.stat(target).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".%s.nfua-fonts." % (os.path.basename(target) or "f"), dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
        dir_fd = os.open(folder, flags)
    except OSError:
        dir_fd = None
    if dir_fd is not None:
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            os.close(dir_fd)


def snapshot():
    """Everything a change overwrites: fonts.conf and fonts.json bytes, the two xsettings, the two
    X resources (None = absent / not readable)."""
    xs = xsettings_values() if xfsettingsd_running() else None
    xr = xresources_values()
    return {"fontconfig": _read_bytes(fontconfig_file()), "setting": _read_bytes(setting_file()),
            "xsettings": None if xs is None else {k: xs.get(k) for k in XS_TYPES},
            "xresources": None if xr is None else {k: xr.get(k) for k in ("Xft.antialias", "Xft.hintstyle")}}


def _save(folder, snap):
    os.makedirs(folder, exist_ok=True)
    for name, key in (("fonts.conf", "fontconfig"), ("fonts.json", "setting")):
        if snap[key] is not None:
            _write_atomic(os.path.join(folder, name), snap[key])
    meta = {"fontconfig_file": fontconfig_file(), "setting_file": setting_file(),
            "fontconfig_exists": snap["fontconfig"] is not None, "setting_exists": snap["setting"] is not None,
            "xsettings": snap["xsettings"], "xresources": snap["xresources"]}
    # Write state.json atomically LAST so an interrupted save never leaves a partial manifest
    _write_atomic(os.path.join(folder, "state.json"), (json.dumps(meta, indent=1) + "\n").encode("utf-8"))


def _load(folder):
    with open(os.path.join(folder, "state.json"), encoding="utf-8") as f:
        meta = json.load(f)
    if not isinstance(meta, dict):
        raise ValueError("backup state.json is not an object")
    for req in ("fontconfig_file", "setting_file", "fontconfig_exists", "setting_exists", "xsettings", "xresources"):
        if req not in meta:
            raise KeyError(req)
    for opt in ("xsettings", "xresources"):
        if meta[opt] is not None and not isinstance(meta[opt], dict):
            raise TypeError("%s must be dict or None" % opt)
    snap = {"xsettings": meta["xsettings"], "xresources": meta["xresources"]}
    for name, key in (("fonts.conf", "fontconfig"), ("fonts.json", "setting")):
        if meta[key + "_exists"]:
            with open(os.path.join(folder, name), "rb") as bf:
                snap[key] = bf.read()
        else:
            snap[key] = None
    return meta, snap


def backups():
    """The change backups, newest first (today/ and undone ones not included)."""
    root = backup_root()
    try:
        names = sorted((n for n in os.listdir(root) if n[:1].isdigit() and not n.endswith(".undone")), reverse=True)
    except OSError:
        return []
    return [os.path.join(root, n) for n in names]


def _xfconf_set(key, value):
    if value is None:
        argv = ["xfconf-query", "-c", "xsettings", "-p", XS_KEYS[key], "-r"]
    else:
        argv = ["xfconf-query", "-c", "xsettings", "-p", XS_KEYS[key], "-n", "-t", XS_TYPES[key], "-s", str(value)]
    rc, _, err = _run(argv, timeout=5)
    return rc == 0, err.strip()


def _xresources_follow(want, wait_s=2.0):
    """Wait for xfsettingsd to carry xsettings into the X resources; merge the two keys by hand
    when it did not. Returns "follows" / "merged by hand" / "no display" / "merge failed: …"."""
    import time
    if not os.environ.get("DISPLAY"):
        return "no display"
    end = time.time() + wait_s
    while True:
        xr = xresources_values() or {}
        if all(xr.get(k) == v for k, v in want.items() if v is not None):
            return "follows"
        if time.time() > end:
            break
        time.sleep(0.05)
    data = "".join("%s: %s\n" % (k, v) for k, v in want.items() if v is not None)
    try:
        r = subprocess.run(["xrdb", "-merge", "-nocpp"], input=data, capture_output=True, text=True, timeout=5)
        return "merged by hand" if r.returncode == 0 else "merge failed: " + r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return "merge failed: %s" % e


def _write_layers(fc_bytes, xs, xr, setting_bytes):
    """Write the four parts; None for fc_bytes / setting_bytes removes the file. Returns notes."""
    notes = {}
    p = fontconfig_file()
    if fc_bytes != _read_bytes(p):
        if fc_bytes is None:
            os.remove(p)
        else:
            _write_atomic(p, fc_bytes)
        notes["fontconfig"] = "written"
    else:
        notes["fontconfig"] = "unchanged"
    if xs is None:
        notes["xsettings"] = "nothing to restore"
    elif not xfsettingsd_running():
        notes["xsettings"] = "not running"
    else:
        cur = xsettings_values() or {}
        errs = []
        for k, v in xs.items():
            if cur.get(k) != v:
                ok, err = _xfconf_set(k, v)
                if not ok:
                    errs.append("%s: %s" % (k, err))
        notes["xsettings"] = ("failed: " + "; ".join(errs)) if errs else "written"
    notes["xresources"] = "nothing to restore" if xr is None else _xresources_follow(xr)
    sp = setting_file()
    if setting_bytes != _read_bytes(sp):
        if setting_bytes is None:
            os.remove(sp)
        else:
            _write_atomic(sp, setting_bytes)
    _cache.update(sig=None)
    return notes


def _qt_programs():
    """Running programs of this user on this display: (restart: Qt programs), (fixed: the exceptions)."""
    restart, fixed = [], []
    me, uid = os.getpid(), os.getuid()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me:
            continue
        try:
            if os.stat("/proc/" + d).st_uid != uid:
                continue
            with open("/proc/%s/cmdline" % d, "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
            with open("/proc/%s/comm" % d) as f:
                comm = f.read().strip()
        except OSError:
            continue
        if not argv or not _same_session(int(d)):
            continue
        name, folder = _prog_name(argv, comm)
        hit = FIXED.get(comm) or FIXED.get(name) or FIXED.get(os.path.splitext(name)[0]) or FIXED.get(folder)
        if hit:
            if not any(x["what"] == hit for x in fixed):
                fixed.append({"what": hit, "pid": int(d)})
            continue
        try:
            with open("/proc/%s/maps" % d) as f:
                qt = "libQt6Gui" in f.read() or False
        except OSError:
            continue
        if qt:
            restart.append({"pid": int(d), "name": name})
    return sorted(restart, key=lambda x: x["name"]), fixed


def switch(value, dry_run=False):
    """Switch every layer to `value` ("off" / "on"). Returns the report (a dict)."""
    if value not in VALUES:
        raise ValueError("nfua-fonts: 'off' or 'on', not %r" % (value,))
    where = guard()
    before = snapshot()
    want = WANT[value]
    fc_text = before["fontconfig"].decode("utf-8") if before["fontconfig"] is not None else None
    fc_new = fontconfig_with(fc_text, want["fontconfig"]).encode("utf-8")
    try:
        d = json.loads(before["setting"] or b"{}")
        d = d if isinstance(d, dict) else {}
    except ValueError:
        d = {}
    d[KEY] = value
    set_new = (json.dumps(d, indent=1) + "\n").encode("utf-8")
    report = {"smoothing": value, "where": where, "dry_run": dry_run,
              "plan": {"fontconfig": {"file": fontconfig_file(), "antialias": want["fontconfig"]["antialias"],
                                      "hintstyle": want["fontconfig"]["hintstyle"],
                                      "changes": fc_new != before["fontconfig"]},
                       "xsettings": want["xsettings"] if before["xsettings"] is not None else "not running",
                       "xresources": want["xresources"], "setting": {"file": setting_file(), KEY: value}}}
    if dry_run:
        return report
    import datetime
    root = backup_root()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    today = os.path.join(root, "today")
    if not os.path.exists(today):
        _save(today, before)                       # never overwritten: the values before the first change
    _save(os.path.join(root, stamp), before)
    report["backup"] = os.path.join(root, stamp)
    report["done"] = _write_layers(fc_new, want["xsettings"] if before["xsettings"] is not None else None,
                                   want["xresources"], set_new)
    if before["xsettings"] is None:
        report["done"]["xsettings"] = "not running"
    return _finish(report)


def _undo_errors(notes):
    """Failed layer restorations from `_write_layers` notes (empty when all succeeded)."""
    ok = {
        "fontconfig": {"written", "unchanged"},
        "xsettings": {"written", "nothing to restore"},
        "xresources": {"follows", "merged by hand", "nothing to restore", "no display"},
    }
    errs = []
    for k, allowed in ok.items():
        val = notes.get(k)
        if val is not None and val not in allowed:
            errs.append("%s: %s" % (k, val))
    return errs


def undo():
    """Put back what the newest valid change overwrote (exact bytes and values); that backup is
    marked `.undone` only when every layer restored cleanly so failed restores keep the backup."""
    where = guard()
    skipped = []
    chosen = meta = snap = None
    for cand in backups():
        try:
            meta, snap = _load(cand)
            chosen = cand
            break
        except (OSError, ValueError, KeyError, TypeError):
            skipped.append(cand)
    if chosen is None:
        res = {"undo": None, "where": where, "note": "nothing to undo"}
        if skipped:
            res["skipped"] = skipped
        return res
    if meta["fontconfig_file"] != fontconfig_file() or meta["setting_file"] != setting_file():
        raise Refused("refusing: the backup %s is of other files" % chosen)
    report = {"undo": chosen, "where": where}
    if skipped:
        report["skipped"] = skipped
    notes = _write_layers(snap["fontconfig"], snap["xsettings"], snap["xresources"], snap["setting"])
    report["done"] = notes
    errs = _undo_errors(notes)
    if errs:
        report["partial"] = True
        report["errors"] = errs
    else:
        os.rename(chosen, chosen + ".undone")
    report["smoothing"] = smoothing()
    return _finish(report)


def _finish(report):
    restart, fixed = _qt_programs()
    report["restart_needed"] = restart
    report["follow_live"] = ["GTK programs (xsettings)", "shell apps that use nfua_common.qt.crisp / fonts.on_change"]
    report["fixed"] = fixed
    report["layers"] = layers()
    return report


# ------------------------------------------------------------------------------ the command
USAGE = """nfua-fonts: shell-wide font smoothing (nfua_common.fonts, 0.1.22)
  nfua-fonts --status              the setting and every layer's values as JSON, "agree": true|false
  nfua-fonts --smoothing on|off    switch fontconfig, xsettings (live), the Xft X resources and the
                                   setting together; backs up what it overwrites first
  nfua-fonts --smoothing on|off --dry-run    what it would write; writes nothing
  nfua-fonts --undo                put back what the newest change overwrote (exact bytes / values)
Backups: ~/.local/state/nfua/shell/fonts-backup/<time>/, and today/ = before the first change (never
overwritten). The report names the running programs that change only after a restart.
Exit codes: 0 done, 2 usage, 3 refused (a test against the real session, or a sandbox mixed with it).
"""


def main(argv):
    try:
        if argv[:1] in ([], ["--status"]):
            out = layers()
        elif argv[:1] in (["-h"], ["--help"]):
            print(USAGE, end="")
            return 0
        elif argv[:1] == ["--smoothing"] and len(argv) >= 2 and argv[1] in VALUES and set(argv[2:]) <= {"--dry-run"}:
            out = switch(argv[1], dry_run="--dry-run" in argv[2:])
        elif argv == ["--undo"]:
            out = undo()
        else:
            print(USAGE, end="", file=__import__("sys").stderr)
            return 2
    except Refused as e:
        print("nfua-fonts: %s" % e, file=__import__("sys").stderr)
        return 3
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
