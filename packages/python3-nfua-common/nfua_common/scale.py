"""How much the desktop is enlarged, and the two ways apps deal with it (standard library only).

Two models exist in the apps (SURVEY.md, section 5):
  A. "Qt scales": the app keeps Qt's own x2 (QT_SCREEN_SCALE_FACTORS=2 from the session) and
     works in logical pixels. Hard-pixel text then needs `nfua_common.qt.crisp`.
  B. "own metrics": the app turns Qt scaling off, reads the factor once and multiplies its own
     metrics (`Metrics.px`). Calculator, Alt+Tab, Twin Commander's pixel mode.

    s = scale.desktop_scale()                    # 2.0 on the 4K screen at 200 %
    scale.qt_scaling_off(app="nfua-calc")        # model B: call BEFORE creating QApplication
    subprocess.Popen(argv, env=scale.child_env())   # model B apps: ALWAYS start programs with this
    m = scale.Metrics(scale.app_scale("nfua-calc"));  m.px(34)

Model: nfua-calc/run.py `scale_from_env` + `main`, nfua-alttab `desktop_scale`.
"""

import json
import os
import subprocess
import threading

from nfua_common.instance import env_name
from nfua_common import legacy

QT_SCALE_VARS = ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR")
SAVED = "NFUA_COMMON_ENV_SAVED"      # JSON {name: value before, or null}: what qt_scaling_off changed


def _first_number(text):
    """'2', '2;2', 'HDMI-0=2;DP-1=1.5' -> 2.0; None when there is no number."""
    for part in (text or "").replace(";", " ").replace(",", " ").split():
        try:
            v = float(part.rpartition("=")[2])
        except ValueError:
            continue
        if v > 0:
            return v
    return None


def from_qt_env(env=None):
    env = os.environ if env is None else env
    for k in QT_SCALE_VARS:
        v = _first_number(env.get(k, ""))
        if v:
            return v
    return None


def from_gdk_env(env=None):
    try:
        v = int((os.environ if env is None else env)["GDK_SCALE"])
        return float(v) if v > 0 else None
    except (KeyError, ValueError):
        return None


def _xfconf_number(prop, timeout):
    """An xsettings value as a number through xfconf-query, or None (missing, not a number, no answer)."""
    try:
        r = subprocess.run(["xfconf-query", "-c", "xsettings", "-p", prop],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    try:
        v = float(r.stdout.strip())
    except ValueError:
        return None
    return v if v > 0 else None


def from_xfconf(timeout=1.0):
    """Xfce's scale: the window scaling factor (a whole number) times /Xft/DPI / 96 when the DPI
    is set. At a fractional shell scale the sign-in step (nfua_common.signin) writes the whole part
    as the factor and the rest as the DPI (150 %: factor 1, DPI 144 = 1.5; 250 %: 2 and 120); the
    factor alone was wrong there before 0.2.37 (1 at 150 %). 200 % here: factor 2, DPI 96 (or none) = 2.
    No factor: None. Starts `xfconf-query` (twice), which asks xfconfd over the session bus: about
    10 ms each normally, up to `timeout` seconds each when the bus does not answer. Not for an app's
    start path unless nothing else says the scale."""
    f = _xfconf_number("/Gdk/WindowScalingFactor", timeout)
    if not f or f != int(f):
        return None
    dpi = _xfconf_number("/Xft/DPI", timeout)
    return f * dpi / 96.0 if dpi else f


def desktop_scale(env=None, ask_xfconf=True, default=1.0, lo=1.0, hi=4.0):
    """The session's scale: Qt's variables, then GDK_SCALE, then (ask_xfconf) xfconf, then
    the shell setting
    (`scale.json`, only when the file exists or is pinned; since 0.1.23), then `default`. The xfconf step runs a program (see from_xfconf): daemons that have neither
    variable (started outside the session) want it, windows on a start path do not."""
    v = from_qt_env(env) or from_gdk_env(env) or (from_xfconf() if ask_xfconf else None) \
        or shell_scale_if_set() or default
    return max(lo, min(hi, v))


def app_scale(app, env=None, configured=None, ask_xfconf=False, **kw):
    """The scale an app should use: `$<APP>_SCALE` (tests, and what qt_scaling_off stored),
    then its own config value, then the desktop's from the environment. No program is started
    unless `ask_xfconf=True` (since 0.1.1; 0.1.0 asked xfconf by default)."""
    e = os.environ if env is None else env
    v = _first_number(e.get(env_name(app, "SCALE"), ""))
    if not v and configured:
        try:
            v = float(configured)
        except (TypeError, ValueError):
            v = None
    return max(1.0, min(4.0, v)) if v else desktop_scale(env, ask_xfconf=ask_xfconf, **kw)


def guess_from_screen(width_px):
    """Last resort when nothing says the scale: 2 for a screen at least 3000 px wide."""
    return 2.0 if width_px >= 3000 else 1.0


def screen_or_shell(width_px):
    """The shell setting when `scale.json` exists (or is pinned), else the screen guess (0.1.23:
    `guess_from_screen` is no longer the last word once the user picked a scale in Settings)."""
    return shell_scale_if_set() or guess_from_screen(width_px)


def qt_scaling_off(app=None, env=None):
    """Model B. Stores the session's factor in `$<APP>_SCALE` (when `app` is given and it is
    not set yet), then makes Qt draw 1:1 in device pixels. Call before QApplication exists.
    Returns the factor found (None when the session gave none).

    This changes os.environ, which every program the app starts would inherit (a started Qt
    program would come up unscaled). What it changed is remembered in `$NFUA_COMMON_ENV_SAVED`:
    start programs with `env=scale.child_env()` (or `restart.launch`)."""
    e = os.environ if env is None else env
    found = from_qt_env(e)
    try:
        saved = json.loads(legacy.getenv(SAVED, None, e) or "{}")
    except ValueError:
        saved = {}

    def change(name, value):                 # remember the first original of everything touched
        saved.setdefault(name, e.get(name))
        if value is None:
            e.pop(name, None)
        else:
            e[name] = value

    if app:
        name = env_name(app, "SCALE")
        if not e.get(name) and found:
            change(name, repr(found) if found != int(found) else str(int(found)))
    change("QT_ENABLE_HIGHDPI_SCALING", "0")
    for k in QT_SCALE_VARS + ("QT_AUTO_SCREEN_SCALE_FACTOR",):
        change(k, None)
    e[SAVED] = json.dumps(saved)
    return found


def original_env(env=None):
    """The environment as it was before `qt_scaling_off` changed it: Qt's scale variables are
    back, QT_ENABLE_HIGHDPI_SCALING and `$<APP>_SCALE` are as they were (normally absent).
    Works in the process that called qt_scaling_off and in any process started from it (the
    originals travel in `$NFUA_COMMON_ENV_SAVED`). A copy: os.environ is not touched."""
    out = dict(os.environ if env is None else env)
    try:
        saved = json.loads(out.pop(SAVED, None) or "{}")
    except ValueError:
        saved = {}
    for name, value in saved.items():
        if value is None:
            out.pop(name, None)
        else:
            out[name] = value
    return out


def child_env(env=None, drop_prefixes=(), extra=None):
    """The environment for a program this app STARTS (a document's viewer, a terminal, any
    launched app): the session's own, without what the app set for itself. That is
    `original_env()` (Qt scaling as the session has it, so a started Qt program is not tiny on
    the 4K screen) through `restart.clean_env` (no agent-session markers, no systemd per-unit variables),
    minus startup-notification ids and `drop_prefixes` (the app's own `NFUA_X_` variables),
    plus `extra`.

        subprocess.Popen(argv, env=scale.child_env(drop_prefixes=("NFUA_X_",)), ...)

    An app that never calls qt_scaling_off gets its own environment back, cleaned: harmless,
    so every launcher can use it. `restart.launch(argv)` does exactly this."""
    from nfua_common import restart
    out = restart.clean_env(original_env(env), drop_prefixes=tuple(drop_prefixes) +
                            ("DESKTOP_STARTUP_ID", "XDG_ACTIVATION_TOKEN"))
    if extra:
        out.update(extra)
    return out


class Metrics:
    """Model B arithmetic: logical sizes times the factor, in whole device pixels."""

    def __init__(self, scale=1.0):
        self.s = max(1.0, float(scale))

    def px(self, v):
        """Logical -> device pixels, never below 1."""
        return max(1, int(round(v * self.s)))

    def logical(self, v):
        return v / self.s

    def quantize(self, size):
        """A device-pixel font size snapped to whole logical pixels (few distinct sizes while a
        window is resized, so glyphs come from the cache)."""
        return max(6, int(size / self.s) * self.s)


# ------------------------------------------------------------------------------ the shell setting (0.1.23)
# One file, ~/.config/nfua/shell/scale.json  {"scale": S}. Missing, unreadable or not a number =
# the screen's default (0.2.15, `default_shell_scale()`: from the monitor's EDID size by the login
# screen's rule, 0.2.33: 1.5 on a 32" 4K screen, 1 on a 1366x768 laptop; 1 when no monitor is found:
# headless, a VM, no EDID and no xrandr; 0.2.32). S is clamped to 1..4 and rounded to 0.25 steps. Only
# Settings writes it (set_shell_scale, on the user's click); it takes effect at the next sign-in,
# where `nfua-scale-signin` (nfua_common.signin) turns it into the Qt variable, xsettings, the cursor
# size and the frame theme. Apps keep reading their scale as before (desktop_scale / app_scale).
APP = "shell"                          # nfua_common.paths app folder of the shell-wide files
SCALE_FILE = "scale.json"
SCALE_KEY = "scale"
DEFAULT_SHELL_SCALE = 1.0              # 0.2.32: no monitor found (headless, VM, no EDID): 1, was 2
STEPS = tuple(x / 4.0 for x in range(4, 13))  # 0.2.33: 1.0, 1.25 .. 3.0: what Settings offers (100 to 300 %)
STAGE1 = STEPS                         # the old name; (1.0, 2.0) until 0.2.32, while the taskbar drew whole scales only
FIT_MIN_HEIGHT = 720                   # default_shell_scale never leaves fewer logical pixels in height
ENV_SCALE_FILE = "NFUA_SHELL_SCALE_FILE"  # another file (tests)
ENV_SCALE_PIN = "NFUA_SHELL_SCALE"        # pin a value: no file is read (tests)
ENV_SCALE_DEFAULT = "NFUA_SHELL_SCALE_DEFAULT"   # 0.2.15: the no-file default without reading the screen (harnesses: 2)

_scache = {"sig": None, "pin": None, "value": None, "written": None, "exists": False}
_swatch = {"callbacks": [], "impl": None, "seen": None, "path": None}


# ------------------------------------------------------------------------------ the screen's default (0.2.15)
_sdefault = {}
_default_tls = threading.local()


def edid_size(data):
    """(width px, height px, width mm, height mm) of an EDID block's preferred mode, or None."""
    if not data or len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    dt = data[54:72]
    if dt[0] == 0 and dt[1] == 0:                 # not a timing descriptor
        return None
    w = dt[2] | ((dt[4] & 0xF0) << 4)
    h = dt[5] | ((dt[7] & 0xF0) << 4)
    wmm = dt[12] | ((dt[14] & 0xF0) << 4)
    hmm = dt[13] | ((dt[14] & 0x0F) << 8)
    if not wmm or not hmm:                        # some write only the cm fields
        wmm, hmm = data[21] * 10, data[22] * 10
    return (w, h, wmm, hmm) if w and h else None


def screens():
    """[(width px, height px, width mm, height mm)] of the connected monitors, from the kernel's
    EDID copies (/sys/class/drm/*/edid; $NFUA_SYSROOT in tests), else from xrandr. Read only."""
    from nfua_common import hw
    out = []
    base = hw.path("/sys/class/drm")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(base, n)
        try:
            with open(os.path.join(d, "status")) as f:
                if f.read().strip() != "connected":
                    continue
            with open(os.path.join(d, "edid"), "rb") as f:
                size = edid_size(f.read())
        except OSError:
            continue
        if size:
            out.append(size)
    if not out:
        for m in hw.displays(include_scale=False, current_only=True):
            if m.get("width"):
                mm = m.get("mm") or (0, 0)
                out.append((m["width"], m["height"], mm[0], mm[1]))
    return out


def screen_scale(found=None):
    """The scale the widest monitor asks for, 1..4 in 0.25 steps: its pixel density / 96 dpi
    (a 32" 4K screen: 140 dpi -> 1.5; 24" 1080p: 92 dpi -> 1.0; a 14" 2880 px laptop: 2.5).
    Without a physical size: 2 for a screen at least 3000 px wide, else 1. None without a monitor."""
    found = screens() if found is None else found
    if not found:
        return None
    w, _h, wmm, _hmm = max(found, key=lambda m: m[0])
    if wmm and wmm >= 100:                         # under 10 cm is a placeholder (projectors, VMs)
        return valid_shell_scale(w / (wmm / 25.4) / 96.0)
    return guess_from_screen(w)


def _believable_dpi(w, h, wmm, hmm):
    """Pixels per inch across the width, or None when the monitor gives no believable size (no size,
    a placeholder like 16 x 9 mm or a 160 x 90 cm "TV", width and height densities > 20 % apart)."""
    if not wmm or not hmm or not w or not h:
        return None
    d, dv = w * 25.4 / wmm, h * 25.4 / hmm
    if not (50 <= d <= 600) or abs(d - dv) > 0.2 * d:
        return None
    return d


def fit_scale(w, h, wmm=0, hmm=0):
    """The scale a monitor of W x H pixels and WMM x HMM millimetres asks for (0.2.33, H-22): density /
    96 dpi in 0.25 steps (a step from 0.05 below it), 1 .. 3, never so large that fewer than 720 logical
    pixels stay in height. The SAME rule as the login screen's "auto" scale (nfua-greeter
    greeter/screens.py auto_scale), so a fresh user's session matches the login screen: 24" 1080p 1,
    27" 1440p 1, 15.6" 1080p 1.5, 14" 1920x1200 1.5, 27" 4K 1.75, 32" 4K 1.5, 13" 2560x1600 2 (2.25
    would leave < 720 px), 1366x768 1. Without a believable size: 2 from 2000 px high, else 1."""
    if not w or not h:
        return 1.0
    d = _believable_dpi(w, h, wmm, hmm)
    if d is None:
        s = 2.0 if h >= 2000 else 1.0
    else:
        s = int((d / 96.0 + 0.05) * 4) / 4.0
    s = max(STEPS[0], min(STEPS[-1], s))
    while s > 1.0 and h / s < FIT_MIN_HEIGHT:
        s -= 0.25
    return s


def _active_with_source():
    from nfua_common import hw
    use_xrandr = bool(os.environ.get(hw.ENV_XRANDR)) or (not hw.root() and bool(os.environ.get("DISPLAY")))
    if use_xrandr:
        outs = []
        for m in hw.displays(include_scale=False, current_only=True):
            if m.get("width") and m.get("height"):
                mm = m.get("mm") or (0, 0)
                outs.append({
                    "name": m.get("name", ""), "x": m.get("x", 0), "y": m.get("y", 0),
                    "w": m["width"], "h": m["height"], "mm_w": mm[0], "mm_h": mm[1],
                    "primary": bool(m.get("primary")),
                })
        if outs:
            return outs, True
    return [
        {"name": "drm-%d" % i, "x": 0, "y": 0, "w": w, "h": h, "mm_w": wmm, "mm_h": hmm, "primary": False}
        for i, (w, h, wmm, hmm) in enumerate(screens())
    ], False


def active_screens():
    """Active CRTC outputs [{name, x, y, w, h, mm_w, mm_h, primary}] from RandR when an X
    display (or $NFUA_HW_XRANDR stand-in) is available, else falling back to sysfs EDIDs."""
    return _active_with_source()[0]


def pick_primary(outs):
    """Primary output first, else the one at (0, 0), else the first output in OUTS."""
    for test in (
            lambda o: bool(o.get("primary")),
            lambda o: (o.get("x", 0), o.get("y", 0)) == (0, 0),
            lambda o: True,
    ):
        for o in outs:
            if test(o):
                return o
    return None


def fit_outputs(outs):
    """Shared active-CRTC scale (0.2.45, AUD-37): fit_scale of pick_primary(outs), stepped down so
    every active monitor keeps at least FIT_MIN_HEIGHT logical pixels."""
    if not outs:
        return DEFAULT_SHELL_SCALE
    prim = pick_primary(outs)
    s = fit_scale(prim.get("w", 0), prim.get("h", 0), prim.get("mm_w", 0), prim.get("mm_h", 0))
    while s > 1.0 and any(o["h"] / s < FIT_MIN_HEIGHT for o in outs if o.get("h")):
        s -= 0.25
    return s


def default_shell_scale(found=None):
    """The shell scale of a fresh user (no scale.json): uses active RandR outputs (primary first,
    clamped so all active outputs keep >= FIT_MIN_HEIGHT), falling back to sysfs DRM EDIDs when
    headless / without X. `$NFUA_SHELL_SCALE_DEFAULT` pins a test default; with no monitor at all:
    DEFAULT_SHELL_SCALE = 1. A user with a scale.json is not affected."""
    pinned = valid_shell_scale(legacy.getenv(ENV_SCALE_DEFAULT) or "")
    if pinned:
        return pinned
    if found is None and "value" in _sdefault:
        return _sdefault["value"]
    if found is not None:
        if not found:
            return DEFAULT_SHELL_SCALE
        if isinstance(found[0], dict):
            return fit_outputs(found)
        return fit_scale(*max(found, key=lambda m: m[0]))
    if getattr(_default_tls, "active", False):
        return DEFAULT_SHELL_SCALE
    _default_tls.active = True
    try:
        outs, from_xrandr = _active_with_source()
        if not outs:
            v = DEFAULT_SHELL_SCALE
        elif from_xrandr:
            v = fit_outputs(outs)
        else:
            w = max(outs, key=lambda o: o["w"])
            v = fit_scale(w["w"], w["h"], w["mm_w"], w["mm_h"])
        _sdefault["value"] = v
        return v
    finally:
        _default_tls.active = False


def shell_scale_file():
    """`$NFUA_SHELL_SCALE_FILE`, else `$XDG_CONFIG_HOME/nfua/shell/scale.json` (nfua_common.paths)."""
    from nfua_common import paths
    return legacy.getenv(ENV_SCALE_FILE) or paths.shell_file(SCALE_FILE)


def valid_shell_scale(v):
    """A number 1..4 in 0.25 steps, or None (bool, text, NaN, 0 and the like)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not f == f or f <= 0 or f in (float("inf"),):
        return None
    return max(1.0, min(4.0, round(f * 4) / 4))


def _ssig(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino, p)
    except OSError:
        return (None, p)


def shell_scale():
    """The shell's scale (float): the file's value; when it is missing or broken, the screen's
    default (`default_shell_scale()`: the monitor's fit_scale in 25 % steps, 1.0 with no monitor found). One stat
    per call (cached read); `$NFUA_SHELL_SCALE` pins a value for tests."""
    c = _scache
    pin = legacy.getenv(ENV_SCALE_PIN)
    if pin:
        if pin != c["pin"] or c["value"] is None:
            v = valid_shell_scale(pin)
            c.update(pin=pin, sig=None, written=pin, exists=True, value=v or default_shell_scale())
        return c["value"]
    p = shell_scale_file()
    sig = _ssig(p)
    if sig != c["sig"] or c["pin"] or c["value"] is None:
        written, v = None, None
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            written = d.get(SCALE_KEY) if isinstance(d, dict) else None
            v = valid_shell_scale(written)
        except (OSError, ValueError):
            pass
        c.update(pin=None, sig=sig, written=written, exists=sig[0] is not None, value=v or default_shell_scale())
    return c["value"]


def shell_scale_if_set():
    """shell_scale() when the file exists (or a pin is set), else None: for callers that have
    their own fallback (desktop_scale, screen_or_shell)."""
    v = shell_scale()
    return v if _scache["exists"] else None


def shell_scale_setting():
    """{"scale": in force, "written": as in the file, "exists": bool, "file": path, "pinned": bool}."""
    v = shell_scale()
    return {"scale": v, "written": _scache["written"], "exists": _scache["exists"],
            "file": shell_scale_file(), "pinned": bool(legacy.getenv(ENV_SCALE_PIN))}


def set_shell_scale(value):
    """FOR SETTINGS (on the user's click): write the scale for the next sign-in. Atomic, other keys
    kept, a broken file replaced (kept once as .broken). ValueError for anything that is not a
    number 1..4; the value is stored rounded to 0.25 steps (whole numbers as ints: {"scale": 2})."""
    v = valid_shell_scale(value)
    if v is None:
        raise ValueError("scale.set_shell_scale: a number 1..4, not %r" % (value,))
    from . import config as _config
    p = shell_scale_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    stored = int(v) if v == int(v) else v
    _config.merge_write(p, {SCALE_KEY: stored}, replace_broken={SCALE_KEY: stored})
    _scache.update(sig=None)
    return shell_scale_setting()


def status_fields():
    """What an app adds to its `--status`: {"shell_scale": 2.0} (the setting, not the session's)."""
    return {"shell_scale": shell_scale()}


def on_change(callback):
    """Call `callback()` (no arguments, on the main loop) soon after scale.json changed (Settings'
    "sign out to apply" line). Apps do not re-scale live. Needs a running Qt application or GLib;
    returns a function that removes the callback. Same rules as `theme.on_change`."""
    if callback not in _swatch["callbacks"]:
        _swatch["callbacks"].append(callback)
    if _swatch["impl"] is None:
        _swatch["impl"] = _start_swatch()
    elif _swatch["path"] != shell_scale_file():
        rewatch()
    return lambda: off_change(callback)


def off_change(callback):
    if callback in _swatch["callbacks"]:
        _swatch["callbacks"].remove(callback)
    if not _swatch["callbacks"] and _swatch["impl"] is not None:
        stop, _swatch["impl"] = _swatch["impl"], None
        _swatch["path"] = None
        stop()


def rewatch():
    if _swatch["impl"] is None:
        return None
    if _swatch["path"] != shell_scale_file():
        seen = _swatch["seen"]
        stop, _swatch["impl"] = _swatch["impl"], None
        stop()
        _swatch["impl"] = _start_swatch()
        _swatch["seen"] = seen
    _sfire()
    return _swatch["path"]


def _sfire():
    now = (_ssig(shell_scale_file()), legacy.getenv(ENV_SCALE_PIN))
    if now == _swatch["seen"]:
        return
    _swatch["seen"] = now
    for cb in list(_swatch["callbacks"]):
        try:
            cb()
        except Exception:
            import traceback
            traceback.print_exc()


def _start_swatch():
    import sys
    from . import theme
    p = shell_scale_file()
    folder = os.path.dirname(p)
    _swatch["seen"] = (_ssig(p), legacy.getenv(ENV_SCALE_PIN))
    _swatch["path"] = p
    qtcore = sys.modules.get("PyQt6.QtCore")
    os.makedirs(folder, exist_ok=True)
    if qtcore is not None and qtcore.QCoreApplication.instance() is not None:
        return theme._QtModeWatch(qtcore, p, folder, fire=_sfire).stop
    return theme._glib_watch(p, folder, _sfire)
