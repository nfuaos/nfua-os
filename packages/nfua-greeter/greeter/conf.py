"""Settings of the login screen (INI, section [greeter]):
- this PC's install (install.py --trial / switch): /usr/local/share/nfua-greeter/nfua-greeter.conf, in
  the greeter's own folder, not in /etc: the trial must touch only /usr/local;
- the package (code in /usr/lib/nfua/nfua-greeter): /etc/xdg/nfua/greeter/nfua-greeter.conf, the
  package's defaults (a conffile: an admin's edits are kept on updates).

Written by install.py; a missing or broken file, a missing key or a bad value means the default:
the greeter never fails because of its settings. $NFUA_GREETER_CONF points elsewhere (tests).
"""
import configparser
import os
import sys

INSTALL_DIR = "/usr/local/share/nfua-greeter"
PACKAGE_DIR = "/usr/lib/nfua/nfua-greeter"
PACKAGE_CONF = "/etc/xdg/nfua/greeter/nfua-greeter.conf"
# The distro's sign-in picture (package nfua-backgrounds, a Recommends; M3 W-DEFAULTS): only the
# package's settings name it; while it is not installed the greeter draws the built-in blue.
DISTRO_PICTURE = "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"
HERE = os.path.dirname(os.path.realpath(__file__))


def _paths_mod():
    try:
        from nfua_common import paths
        return paths
    except ImportError:
        cands = [
            os.path.join(os.path.dirname(os.path.dirname(HERE)), "nfua-common"),
            os.environ.get("NFUA_COMMON") or "",
        ]
        for cand in cands:
            if cand and os.path.isdir(os.path.join(cand, "nfua_common")) and cand not in sys.path:
                sys.path.insert(0, cand)
                break
        try:
            from nfua_common import paths
            return paths
        except ImportError:
            return None


def allow_test_switches():
    """True only when running from a non-/usr checkout inside an active test harness."""
    if os.path.realpath(__file__).startswith("/usr/"):
        return False
    p = _paths_mod()
    return bool(p is not None and p.allow_test_switches())


def test_env(name, default=""):
    """Return test env var NAME only when allow_test_switches() is True."""
    if os.path.realpath(__file__).startswith("/usr/"):
        return default
    p = _paths_mod()
    if p is None:
        return default
    return p.test_env(name, default)


def default_path(here=HERE):
    """The settings file of the copy in folder HERE: the package's in /etc/xdg/nfua/greeter for the
    packaged copy, else the one in this PC's greeter folder."""
    return PACKAGE_CONF if os.path.normpath(here) == PACKAGE_DIR else INSTALL_DIR + "/nfua-greeter.conf"


PATH = default_path()

# key: (default, kind, meaning)
KEYS = {
    "picture":        ("", "path", "lock picture (a file the user lightdm can read); empty = the built-in blue"),
    "signin-picture": (True, "bool", "blurred picture behind the sign-in view (false = accent colour)"),
    "clock-24h":      (True, "bool", "24-hour clock"),
    "show-date":      (True, "bool", "date under the clock"),
    "smooth-text":    (True, "bool", "smooth text like the lock screen (false = hard pixels)"),
    "scale":          ("auto", "scale", "auto (from the primary screen's size and DPI) or 1 .. 4"),
    "show-power":     (True, "bool", "power button (Sleep only when the PC can suspend)"),
    "show-network":   (False, "bool", "network icon"),
    "show-users":     ("auto", "tristate", "user list bottom left: auto (when more than one), true, false"),
    "numlock":        (False, "bool", "NumLock on at start (off by default: laptop keypads would type digits)"),
    "cursor-theme":   ("NFUA-Cursors", "word", "X cursor theme (the desktop's; install.py ships a copy when only the user has it)"),
    "cursor-size":    ("auto", "size", "cursor size in px; auto = 30 x scale"),
    "idle-seconds":   (60, "int", "back to the clock after this long without a key (10 .. 600)"),
    "font-family":    ("sans-serif", "family", "interface font family (install.py writes the shell's \"ui\" font role)"),
    "font-dir":       ("", "path", "extra font folder only the greeter sees; empty = the system fonts only"),
    "session":        ("", "word", "session for everyone; empty = the user's own, else LightDM's default"),
    "resettable":     (False, "bool", "true = LightDM keeps this greeter while a session runs and resets it for the "
                                      "next sign-in (the session then gets its own X server: :1 when the greeter "
                                      "holds :0); false (default, off everywhere for now) = LightDM ends it and "
                                      "runs the session on its X server, as before"),
}


def _value(kind, raw, default):
    raw = raw.strip()
    if kind == "bool":
        low = raw.lower()
        if low in ("true", "yes", "on", "1"):
            return True
        if low in ("false", "no", "off", "0"):
            return False
        return default
    if kind == "tristate":
        low = raw.lower()
        if low == "auto":
            return "auto"
        b = _value("bool", raw, None)
        return default if b is None else b
    if kind == "int":
        try:
            return max(10, min(600, int(raw)))
        except ValueError:
            return default
    if kind in ("scale", "size"):
        if raw.lower() == "auto":
            return "auto"
        try:
            v = float(raw)
        except ValueError:
            return default
        if kind == "scale":
            return min(4.0, max(1.0, round(v * 4) / 4))
        return max(16, min(256, int(v)))
    if kind == "family":
        return raw if raw and len(raw) <= 64 and all(c.isalnum() or c in " -_." for c in raw) else default
    if kind == "word":
        return raw if raw and all(c.isalnum() or c in "-_." for c in raw) else default
    return raw                                   # path


def path():
    return test_env("NFUA_GREETER_CONF") or PATH


def load(p=None):
    """{key: value} for every key in KEYS."""
    out = {k: d for k, (d, _kind, _m) in KEYS.items()}
    cp = configparser.ConfigParser(interpolation=None)
    try:
        with open(p or path(), encoding="utf-8") as f:
            cp.read_file(f)
    except (OSError, configparser.Error, UnicodeDecodeError):
        return out
    if cp.has_section("greeter"):
        for k, (d, kind, _m) in KEYS.items():
            if cp.has_option("greeter", k):
                out[k] = _value(kind, cp.get("greeter", k), d)
    return out


HEAD = ["# NFUA login screen (nfua-greeter). Written by nfua-greeter's install.py.",
        "# Read at every greeter start; a broken value means its default."]


def render(values, head=None):
    """The file text install.py writes (every key, with its meaning as a comment)."""
    lines = list(head or HEAD) + ["[greeter]"]
    for k, (d, _kind, meaning) in KEYS.items():
        v = values.get(k, d)
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, float) and v == int(v):
            v = int(v)
        lines.append("# %s (default %s)" % (meaning, ("true" if d is True else "false" if d is False else d)))
        lines.append("%s=%s" % (k, v))
    return "\n".join(lines) + "\n"


def lockview_cfg(c):
    """The cfg dict lockui.LockView reads."""
    pic = c["picture"]
    return {"background": "picture" if pic else "blue", "picture": pic, "slideshow_folder": "",
            "slideshow_minutes": 30, "signin_picture": c["signin-picture"], "clock_24h": c["clock-24h"],
            "show_date": c["show-date"], "user_picture": "", "smooth_text": c["smooth-text"],
            "show_network": c["show-network"], "show_power": c["show-power"], "show_switch_user": False,
            "idle_minutes": 0, "signin_idle_seconds": c["idle-seconds"]}
