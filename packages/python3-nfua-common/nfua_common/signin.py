"""The sign-in step of the shell-wide scale (0.1.23): `nfua-scale-signin`.

~/.xsessionrc runs it inside its Xfce case, AFTER today's export line (which stays as the fallback):

    [ -x "$HOME/.local/bin/nfua-scale-signin" ] && eval "$("$HOME/.local/bin/nfua-scale-signin" --sh 2>/dev/null)"

From S = scale.shell_scale() (~/.config/nfua/shell/scale.json; missing or broken = the screen's
default, scale.default_shell_scale()) it makes:
  env      QT_SCREEN_SCALE_FACTORS='S;S;S;S;S;S;S;S' (once per screen slot, 0.2.37: Qt reads one factor
           per screen, a lone S scaled only the first monitor), XCURSOR_SIZE = the cursor size,
           WINIT_X11_SCALE_FACTOR = S (0.2.54: Rust/winit/egui apps on HiDPI X11) (+ QT_FONT_DPI=96
           for a fractional S) (printed as `export` lines for eval)
  cursor   32*S snapped to the nearest size the active cursor theme ships (0.2.40; its Xcursor
           files' table of contents; 64 at 2 with NFUA Cursors), the exact 32*S when it cannot be
           read (until 0.2.39: 30*S, sizes no theme of ours had: 38 / 45 / 52 at 125 / 150 / 175 %)
  xsettings /Gdk/WindowScalingFactor = floor(S), /Gtk/CursorThemeSize = the cursor size,
           /Xft/DPI = 96*S/floor(S) in plain dpi (xfsettingsd itself multiplies by 1024 for the
           XSETTINGS value) ONLY for a fractional S; at a whole S it is left as it is (today an empty
           property = 96), and put back from the saved original after a fractional S
  xfwm4    /general/theme = NFUA (S = 2) / NFUA-<percent>, only when the current theme is one of
           ours (either name family). When that folder is not installed (0.2.32): the current
           family's theme for S, else the NEAREST installed scale theme of ours (a tie takes the
           larger), so a 1.75 sign-in with only NFUA-100 and NFUA installed gets NFUA, never the
           stale theme of an earlier scale. Nothing of ours installed: left as it is.
           signin.theme_choice() says which and why (also in --status / the plan).

Timing: ~/.xsessionrc runs before xfce4-session, so xfsettingsd and xfwm4 are not running yet; they
read the values fresh when they start. Values go only through xfconf-query (xfconfd, which may still
be alive from an earlier sign-in; never into its XML files), and only the keys that differ.

First the XML files are compared (no program started): when every key already has its target (a
sign-in at today's scale), xfconf is not contacted at all, so xfconfd is not started early.

Any failure in --sh prints nothing: today's exports stay. Exit codes: 0, 2 usage, 3 refused.
"""
import json
import math
import os
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from nfua_common import scale
from nfua_common import legacy

LAUNCHER_MARK = "NFUA_SCALE_LAUNCHER"
TOOL = "nfua-scale-signin"
CURSOR_BASE = 32                              # 0.2.40: 32 x S snapped to the active theme's sizes (was 30 x S)
OUR_THEME = "NFUA"                            # the window theme (xfwm4) of NFUA OS (old names: the legacy table)
STATE_FILE = "scale-signin.json"
DPI_KEY = ("xsettings", "/Xft/DPI")


def our_bases():
    """Names of our window theme: the new one, then its old names while the move is not
    finished (nfua_common.legacy). A sign-in accepts either family and moves to the NFUA name
    for the scale when that theme is installed (wanted_theme)."""
    return legacy.all_names("name", OUR_THEME)


def base_of(name):
    """The base name of our theme NAME (base or base-<percent>, with optional -Alt), else None."""
    if not isinstance(name, str) or not name:
        return None
    if name.endswith("-Alt"):
        name = name[:-4]
    for b in our_bases():
        if name == b:
            return b
        rest = name.partition(b + "-")[2]
        if name.startswith(b + "-") and rest.isdigit():
            return b
    return None


def theme_for(s, base=None):
    base = base or OUR_THEME
    return base if s == 2 else "%s-%d" % (base, round(s * 100))


def _exact_theme_for(base, s, current):
    """Exact theme for scale S in family BASE: keep CURRENT when it is the -Alt slot and
    installed, else prefer the base name, else its -Alt slot."""
    target = theme_for(s, base)
    alt = target + "-Alt"
    if current == alt and theme_exists(alt):
        return alt
    if theme_exists(target):
        return target
    if theme_exists(alt):
        return alt
    return None


def theme_choice(s, current):
    """(theme, why) for scale S when CURRENT is one of ours (either name family, including -Alt
    reload slots), else (None, "not ours").
    why: "exact" (the NFUA theme for S is installed), "current family" (the old family's theme for S
    is installed), "nearest installed" (0.2.32: neither is; the installed theme of ours whose scale
    is nearest to S, a tie takes the larger; NFUA family first), "none installed" (the NFUA name for S,
    which targets() does not write)."""
    if not is_our_theme(current):
        return None, "not ours"
    hit = _exact_theme_for(OUR_THEME, s, current)
    if hit:
        return hit, "exact"
    fam = base_of(current)
    if fam != OUR_THEME:
        hit = _exact_theme_for(fam, s, current)
        if hit:
            return hit, "current family"
    best = None
    for rank, b in enumerate(dict.fromkeys((OUR_THEME, fam))):
        for pct in range(100, 401, 25):
            base_name = theme_for(pct / 100.0, b)
            for name in (base_name, base_name + "-Alt"):
                if theme_exists(name):
                    alt_rank = 0 if name == current else (1 if name == base_name else 2)
                    key = (abs(pct / 100.0 - s), -pct, rank, alt_rank)
                    if best is None or key < best[0]:
                        best = (key, name)
    if best:
        return best[1], "nearest installed"
    return theme_for(s, OUR_THEME), "none installed"


def wanted_theme(s, current):
    """The theme for scale S when CURRENT is one of ours (either name family), else None: see
    theme_choice() (0.2.32: falls back to the nearest installed scale theme)."""
    return theme_choice(s, current)[0]


def is_our_theme(name):
    return base_of(name) is not None


def _num(v):
    return "%g" % v


# Qt reads QT_SCREEN_SCALE_FACTORS as one factor PER SCREEN in Qt's screen order: a single "1.5"
# scales only the first screen and leaves a second monitor at 1.0. The factor is therefore written
# once per screen slot, more slots than any desk has; Qt ignores the entries without a screen
# without a word and gives a screen plugged in later its slot's factor (checked with Qt 6.10 on a
# two-monitor private Xvfb + a monitor added while the program ran, 2026-11-26). One screen: the same
# factor as the old single value.
SCREEN_SLOTS = 8


def qt_screen_factors(s, slots=SCREEN_SLOTS):
    """"2;2;2;2;2;2;2;2" for S = 2: the factor once per screen slot (0.2.37; before: "2")."""
    return ";".join([_num(s)] * max(1, int(slots)))


# ------------------------------------------------------------------------------ the cursor size
# libXcursor loads the picture of the size nearest to the one asked for and, with its resizing
# off (the default; measured on a private Xvfb: asked 60 -> the 64 px picture), shows it as it is;
# toolkits that scale it to the asked size themselves make it blurry. Until 0.2.40 the sign-in
# asked for 30 x S (30 / 38 / 45 / 52 / 60), sizes no NFUA cursor theme had. Now it asks for
# 32 x S snapped to a size the ACTIVE theme really holds (read from its Xcursor files), so every
# program gets that theme's own picture at that size; the exact value when the theme cannot be read.
XCURSOR_IMAGE = 0xFFFD0002
CURSOR_PROBES = ("default", "left_ptr", "arrow")      # the files whose table of contents is read


def cursor_path(environ=None):
    """libXcursor's search path: `$XCURSOR_PATH`, else its built-in ~/.icons:/usr/share/icons:
    /usr/share/pixmaps (it does not search ~/.local/share/icons)."""
    e = os.environ if environ is None else environ
    raw = e.get("XCURSOR_PATH") or "~/.icons:/usr/share/icons:/usr/share/pixmaps"
    home = e.get("HOME") or _home()
    return [(home + d[1:]) if d.startswith("~") else d for d in raw.split(":") if d]


def xcursor_sizes(path):
    """The nominal sizes of the pictures in one Xcursor file (its table of contents), [] when it
    is not one. Reads the header and the table only."""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(16)
            if len(head) < 16 or head[:4] != b"Xcur":
                return []
            hsize, _version, ntoc = struct.unpack("<III", head[4:16])
            if ntoc > 4096 or hsize < 16:
                return []
            f.seek(hsize)
            toc = f.read(12 * ntoc)
    except OSError:
        return []
    out = set()
    for i in range(len(toc) // 12):
        kind, sub, _pos = struct.unpack("<III", toc[12 * i:12 * i + 12])
        if kind == XCURSOR_IMAGE and 0 < sub <= 1024:
            out.add(sub)
    return sorted(out)


def _inherits(theme_dir):
    try:
        with open(os.path.join(theme_dir, "index.theme"), encoding="utf-8", errors="replace") as f:
            for line in f:
                k, sep, v = line.partition("=")
                if sep and k.strip() == "Inherits":
                    return [x.strip() for x in v.replace(";", ",").split(",") if x.strip()]
    except OSError:
        pass
    return []


def theme_cursor_sizes(name, environ=None, _depth=0, _seen=None):
    """The sizes the cursor theme NAME ships, as libXcursor finds it: the first folder of that name
    on `cursor_path()` with a cursors/ picture, else the themes it inherits (index.theme). []
    when it cannot be read."""
    seen = set() if _seen is None else _seen
    if not name or name in seen or _depth > 4 or "/" in name:
        return []
    seen.add(name)
    inherit = []
    for d in cursor_path(environ):
        tdir = os.path.join(d, name)
        for probe in CURSOR_PROBES:
            sizes = xcursor_sizes(os.path.join(tdir, "cursors", probe))
            if sizes:
                return sizes
        if not inherit:
            inherit = _inherits(tdir)
    for parent in inherit:
        sizes = theme_cursor_sizes(parent, environ, _depth + 1, seen)
        if sizes:
            return sizes
    return []


def active_cursor_theme(environ=None):
    """The cursor theme in use: xsettings /Gtk/CursorThemeName (what Settings > Mouse sets; read
    from the XML file), else `$XCURSOR_THEME`, else libXcursor's "default"."""
    e = os.environ if environ is None else environ
    v = xml_value("xsettings", "/Gtk/CursorThemeName")
    if v and v[0] == "string" and v[1]:
        return v[1]
    return e.get("XCURSOR_THEME") or "default"


def cursor_choice(s, theme=None, sizes=None):
    """(size, why) of the cursor at scale S: 32 x S snapped to the nearest size the active cursor
    theme ships (a tie takes the larger), the exact 32 x S when the theme cannot be read."""
    want = CURSOR_BASE * float(s)
    exact = max(1, int(math.floor(want + 0.5)))
    theme = active_cursor_theme() if theme is None else theme
    sizes = theme_cursor_sizes(theme) if sizes is None else sorted(sizes)
    if not sizes:
        return exact, "%d (32 x %s; theme %s not readable: exact)" % (exact, _num(s), theme)
    best = min(sizes, key=lambda z: (abs(z - want), -z))
    return best, "%d (32 x %s = %s, nearest of %s's %s)" % (best, _num(s), _num(want), theme,
                                                           "/".join(map(str, sizes)))


def cursor_size(s):
    return cursor_choice(s)[0]


def env_values(s):
    """{"QT_SCREEN_SCALE_FACTORS": "2;2;2;2;2;2;2;2", "XCURSOR_SIZE": "64",
    "WINIT_X11_SCALE_FACTOR": "2"} for S = 2 (0.2.40: the cursor size is `cursor_size(s)`, 64
    with NFUA Cursors and without a readable theme; 0.2.54: WINIT_X11_SCALE_FACTOR for
    Rust/winit/egui apps on HiDPI X11)."""
    out = {
        "QT_SCREEN_SCALE_FACTORS": qt_screen_factors(s),
        "XCURSOR_SIZE": str(cursor_size(s)),
        "WINIT_X11_SCALE_FACTOR": _num(s),
    }
    if s != math.floor(s):
        out["QT_FONT_DPI"] = "96"
    return out


def _plain_numbers(v):
    """Digits with at most one point, or such numbers joined by ";": nothing for the shell to read."""
    return all(part.replace(".", "", 1).isdigit() for part in v.split(";"))


def sh_lines(s):
    out = []
    for k, v in env_values(s).items():
        if not _plain_numbers(v):                         # plain numbers only, nothing for the shell to read
            raise ValueError("not a number: %r" % v)
        out.append("export %s='%s'" % (k, v) if ";" in v else "export %s=%s" % (k, v))    # ";" quoted for eval
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------ where things are
def _home():
    return os.path.expanduser("~")


def xfconf_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config"),
                        "xfce4", "xfconf", "xfce-perchannel-xml")


SYSTEM_XFCONF_DIR = "/etc/xdg/xdg-nfua/xfce4/xfconf/xfce-perchannel-xml"
ENV_SYSTEM_XFCONF_DIR = "NFUA_SYSTEM_XFCONF_DIR"


def system_xfconf_dir():
    v = os.environ.get(ENV_SYSTEM_XFCONF_DIR)
    return v if v is not None else SYSTEM_XFCONF_DIR


def state_file():
    from nfua_common import paths
    return paths.shell_file(STATE_FILE, "state")


def theme_dirs():
    out = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share"), "themes"),
           os.path.join(_home(), ".themes")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            out.append(os.path.join(d, "themes"))
    return out


def theme_exists(name):
    return any(os.path.isfile(os.path.join(d, name, "xfwm4", "themerc")) for d in theme_dirs())


# ------------------------------------------------------------------------------ reading
def _xml_value_in(folder, channel, prop):
    p = os.path.join(folder, channel + ".xml")
    try:
        node = ET.parse(p).getroot()
    except (OSError, ET.ParseError):
        return None
    for part in prop.strip("/").split("/"):
        node = next((c for c in node.findall("property") if c.get("name") == part), None)
        if node is None:
            return None
    t = node.get("type")
    return ("empty", None) if t == "empty" else (t, node.get("value"))


def xml_value(channel, prop, folder=None):
    """(type, value) of a property in the channel's XML file, ("empty", None) for a typed-empty
    one, None when the file or the property is missing. When `folder` is None and the user's
    file lacks the property, falls back to `/etc/xdg/xdg-nfua/...` session defaults."""
    if folder is not None:
        return _xml_value_in(folder, channel, prop)
    v = _xml_value_in(xfconf_dir(), channel, prop)
    if v is not None:
        return v
    sys_dir = system_xfconf_dir()
    return _xml_value_in(sys_dir, channel, prop) if sys_dir else None


def _run(argv, timeout=3.0):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)


def xfconfd_running():
    """Does org.xfce.Xfconf have an owner on the session bus? (NameHasOwner does not start it.) A
    running xfconfd may hold values it has not saved to the XML files yet; then the files are not
    the truth and xfconf is asked."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return None
    rc, out, _ = _run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                       "org.freedesktop.DBus.NameHasOwner", "string:org.xfce.Xfconf"], timeout=2.0)
    return None if rc != 0 else ("boolean true" in out)


def xfconf_value(channel, prop):
    """The value through xfconfd as text, None when the property has none."""
    rc, out, _ = _run(["xfconf-query", "-c", channel, "-p", prop])
    return out.strip() if rc == 0 else None


# ------------------------------------------------------------------------------ the plan
def _state():
    try:
        with open(state_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def targets(s, current_theme, state=None):
    """{(channel, prop): (type, value-text) | ("remove", None)} for scale S."""
    state = _state() if state is None else state
    f = math.floor(s)
    t = {("xsettings", "/Gdk/WindowScalingFactor"): ("int", str(f)),
         ("xsettings", "/Gtk/CursorThemeSize"): ("int", str(cursor_size(s)))}
    if s != f:
        t[DPI_KEY] = ("int", str(int(round(96.0 * s / f))))
    elif state.get("dpi_written"):
        orig = state.get("dpi_before")
        t[DPI_KEY] = ("remove", None) if not orig or orig[0] == "empty" else (orig[0], orig[1])
    want = wanted_theme(s, current_theme)
    if want and current_theme != want and theme_exists(want):
        t[("xfwm4", "/general/theme")] = ("string", want)
    return t


def _same(cur, tgt):
    """cur = (type, value) from the XML / xfconf, tgt = (type, value) or ("remove", None)."""
    if tgt[0] == "remove":
        return cur is None or cur[0] == "empty"
    return cur is not None and cur[1] == tgt[1]


def plan(s=None):
    """What a sign-in at S does, from the XML files only (no program started)."""
    s = scale.shell_scale() if s is None else s
    theme = xml_value("xfwm4", "/general/theme")
    tg = targets(s, theme[1] if theme else None)
    files = {k: xml_value(*k) for k in tg}
    todo = {"%s:%s" % k: tg[k] for k in tg if not _same(files[k], tg[k])}
    return {"scale": s, "env": env_values(s), "theme_now": theme[1] if theme else None,
            "theme_choice": theme_choice(s, theme[1] if theme else None)[1],
            "theme_for_scale": wanted_theme(s, theme[1] if theme else None) or theme_for(s, base_of(theme[1] if theme else None)),
            "theme_folder_exists": theme_exists(wanted_theme(s, theme[1] if theme else None) or theme_for(s, base_of(theme[1] if theme else None))),
            "cursor_size": cursor_choice(s)[1],
            "targets": {"%s:%s" % k: v for k, v in tg.items()}, "differs_in_files": todo}


# ------------------------------------------------------------------------------ writing
def _log(line):
    try:
        p = os.path.join(os.path.dirname(state_file()), "scale-signin.log")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except OSError:
        pass


def _save_state(d):
    p = state_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, p)


def apply(s=None):
    """Set the xfconf part of scale S. Returns {"xfconf": "not contacted" | "checked" | "written",
    "written": {...}, "errors": [...]}."""
    s = scale.shell_scale() if s is None else s
    p = plan(s)
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=%s/bus" % (
            os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid())
    if not p["differs_in_files"] and xfconfd_running() is False:
        return {"scale": s, "xfconf": "not contacted", "written": {}, "errors": []}
    # through xfconfd from here on: it is the truth (an xfconfd of an earlier sign-in may hold values)
    state = _state()
    theme = xfconf_value("xfwm4", "/general/theme")
    if theme is None:
        fallback = xml_value("xfwm4", "/general/theme")
        theme = fallback[1] if fallback else None
    tg = targets(s, theme, state)
    choice = theme_choice(s, theme)
    if choice[1] == "nearest installed":
        _log("scale %g: frame theme %s is not installed, using the nearest installed: %s" % (s, theme_for(s), choice[0]))
    written, errors = {}, []
    for (ch, prop), (typ, val) in tg.items():
        cur = xfconf_value(ch, prop)
        if typ == "remove":
            if cur is None:
                continue
            argv = ["xfconf-query", "-c", ch, "-p", prop, "-r"]
        else:
            if cur == val:
                continue
            if (ch, prop) == DPI_KEY and not state.get("dpi_written"):
                before = xml_value(*DPI_KEY)
                state.update(dpi_before=list(before) if before else None, dpi_written=True)
                _save_state(state)                         # before the first DPI write: what to put back
            argv = ["xfconf-query", "-c", ch, "-p", prop, "-n", "-t", typ, "-s", val]
        rc, _, err = _run(argv)
        if rc == 0:
            written["%s:%s" % (ch, prop)] = val if typ != "remove" else None
        else:
            errors.append("%s:%s: %s" % (ch, prop, err.strip()))
    if (DPI_KEY in tg and tg[DPI_KEY][0] in ("remove", "int") and s == math.floor(s)
            and not any(e.startswith("xsettings:/Xft/DPI") for e in errors)):
        state.update(dpi_written=False)
        state.pop("dpi_before", None)
        _save_state(state)
    return {"scale": s, "xfconf": "written" if written else "checked", "written": written, "errors": errors,
            "theme_choice": choice[1]}


# ------------------------------------------------------------------------------ the command
def guard(env=None):
    from nfua_common import fonts
    env = os.environ if env is None else env
    where = fonts.guard(env, mark=LAUNCHER_MARK, tool=TOOL)
    if where == "real":
        marks = [k for k in (scale.ENV_SCALE_PIN, scale.ENV_SCALE_FILE) if legacy.getenv(k, None, env)]
        if marks:
            raise fonts.Refused("refusing to change the real session from a test (%s set)" % ", ".join(marks))
    return where


USAGE = """nfua-scale-signin: the sign-in step of the shell-wide scale (nfua_common.signin, 0.1.23)
  nfua-scale-signin --sh        set xsettings / the frame theme for scale.json's scale, then print
                                `export` lines (Qt factor, cursor size) for ~/.xsessionrc to eval;
                                prints nothing on any failure
  nfua-scale-signin --status    the scale, the targets, what the XML files hold (JSON; starts nothing)
  nfua-scale-signin --dry-run   what --sh would write (JSON; starts nothing)
Exit codes: 0 done, 2 usage, 3 refused (a test against the real session, or a sandbox mixed with it).
"""


SH_TIMEOUT = 8


class SignInTimeout(BaseException):                  # not an OSError: nothing on the way may swallow it
    pass


def _timeout(*_):
    raise SignInTimeout("took longer than %d s" % SH_TIMEOUT)


def main(argv):
    from nfua_common import fonts
    if argv == ["--sh"]:
        signal.signal(signal.SIGALRM, _timeout)
        signal.alarm(SH_TIMEOUT)
        try:
            guard()
        except BaseException:                             # refused: nothing printed, nothing written (no log)
            signal.alarm(0)
            return 3
        try:
            s = scale.shell_scale()
            text = sh_lines(s)
        except BaseException as e:                        # scale/env failed: nothing printed
            signal.alarm(0)
            _log("failed: %s: %s" % (type(e).__name__, e))
            return 1
        try:
            r = apply(s)
            signal.alarm(0)
            _log("scale %s: xfconf %s %s%s" % (_num(s), r["xfconf"], json.dumps(r["written"]),
                                                (" errors " + "; ".join(r["errors"])) if r["errors"] else ""))
        except BaseException as e:                        # xfconf failed/timed out: still emit sh_lines(s)!
            signal.alarm(0)
            _log("xfconf failed (exports kept): %s: %s" % (type(e).__name__, e))
        sys.stdout.write(text)
        return 0
    try:
        if argv in ([], ["--status"]):
            out = dict(plan(), setting=scale.shell_scale_setting(), state=_state())
        elif argv == ["--dry-run"]:
            guard()
            out = plan()
        elif argv[:1] in (["-h"], ["--help"]):
            print(USAGE, end="")
            return 0
        else:
            print(USAGE, end="", file=sys.stderr)
            return 2
    except fonts.Refused as e:
        print("%s: %s" % (TOOL, e), file=sys.stderr)
        return 3
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
