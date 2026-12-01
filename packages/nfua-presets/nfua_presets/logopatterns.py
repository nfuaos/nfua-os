"""Start button patterns and program rules: the data side of the "Start button" tab.

The format belongs to the taskbar (its contract v1, README "Start button logo patterns"); this
configurator is the file's only writer, the taskbar reads and watches it.
  ~/.config/nfua/taskbar/logo-patterns.json
  {"version": 1,
   "patterns": {"<id>": {"name": 1-60 chars,
                         "squares": [9 x "#rrggbb" | "ink" | "accent" | "off" | "base"],   # row by row
                         "off": "hidden" (default) | "dark",
                         "glow": {"colour": "#rrggbb" | "accent", "strength": 0..100, "size": 40..100 (%)} | null,
                         "anim": "none" | "pulse" | "breathe", "period_ms": 600..10000 (default 2400)}},
   "rules": [{"program": {"by": "process" | "exe" | "wm_class", "value": text}, "when": "running" | "front",
              "pattern": "<id>" | "builtin:<name>", "enabled": bool (default true)}]}  # first match wins
Ids: 1-40 letters / digits / - _ . ; "builtin:" is reserved. Keys this side does not know are kept
when the file is rewritten (the taskbar may add optional keys within v1).

The off switch is NOT in the file: the taskbar settings start.logo_effects (false = the plain
logo, nothing on it) and PRIVACY_KEY (with effects off: still show the microphone / camera
signals), written with `nfua-taskbar --set KEY=VALUE`.

Built-ins (base, Game Mode, mic, camera, clock, preset glow ...) come from `nfua-taskbar
--logo-patterns --json`; BUILTINS below is only the fallback while the taskbar lacks it. The
preview asks `nfua-taskbar --logo-render ... --button` (the whole Start button, pixel exact);
without it the tab draws an approximate picture and says so.
"""
import copy
import json
import os
import re
import tempfile
import weakref

from nfua_common import config, paths
from nfua_presets import fence

VERSION = 1
TASKBAR = "nfua-taskbar"
EFFECTS_KEY = "start.logo_effects"
PRIVACY_KEY = "start.logo_privacy"        # taskbar key (user, 2026-11-20)
LOW_CONTRAST_KEY = "start.logo_low_contrast"
LOW_CONTRASTS = ("outline", "shade", "as-is")
# logical px per taskbar size (contract v1): logo / Start button w x h
SIZES = {"classic": {"small": (12, 38, 30), "normal": (16, 50, 40), "large": (20, 60, 48)},
         "modern": {"small": (12, 28, 30), "normal": (20, 44, 48), "large": (24, 54, 60)}}
SIZE_TITLES = {"small": "Small", "normal": "Medium", "large": "Large"}
WORDS = ("ink", "accent", "off", "base")
BYS = ("process", "exe", "wm_class")
WHENS = ("running", "front")
ANIMS = ("none", "pulse", "breathe")
OFFS = ("hidden", "dark")
ACCENT = "#0078d7"                         # only for the approximate preview
LAYER_ORDER = ["Off switch: a plain logo, nothing on it (optionally still the microphone / camera signals)",
               "Time is up (Clock)", "Camera in use", "Microphone in use",
               "Program rules (this list, top first)", "Game Mode", "Preset glow", "Clock timer", "Base logo"]
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")

_G = "#16c60c"
BUILTINS = {
    "builtin:base": {"name": "Plain logo", "squares": ["base"] * 9, "glow": None, "anim": "none", "priority": 0},
    "builtin:preset-max-fps": {"name": "Preset glow: Max FPS", "squares": ["base"] * 9,
                               "glow": {"colour": "#ff6978", "strength": 60, "size": 70}, "anim": "none",
                               "priority": 45},
    "builtin:game": {"name": "Game Mode", "squares": ["off", _G, "off", _G, "off", _G, "off", _G, "off"], "off": "dark",
                     "glow": None, "anim": "none", "priority": 50},
    "builtin:mic": {"name": "Microphone in use", "squares": ["base"] * 4 + ["#e81123"] + ["base"] * 4, "glow": None,
                    "anim": "none", "priority": 80},
    "builtin:camera": {"name": "Camera in use", "squares": ["base"] * 3 + ["#008080", "base", "#008080"] + ["base"] * 3,
                       "glow": None, "anim": "none", "priority": 81},
}
NO_RULES = ("builtin:mic", "builtin:camera", "builtin:clock", "builtin:clock-ringing")   # signals, not for rules


def path():
    return paths.config_dir("taskbar", "logo-patterns.json")


def empty():
    return {"version": VERSION, "patterns": {}, "rules": []}


def _square(v):
    if isinstance(v, str) and (re.match(r"^#[0-9a-fA-F]{6}$", v) or v in WORDS):
        return v.lower() if v.startswith("#") else v
    raise ValueError("a square is #rrggbb, ink, accent, off or base")


def check_pattern(pid, p):
    """A cleaned copy (unknown keys kept), or raise ValueError."""
    if not isinstance(p, dict):
        raise ValueError("pattern %s is not an object" % pid)
    out = copy.deepcopy(p)
    name = str(p.get("name") or "").strip()
    if not name or len(name) > 60:
        raise ValueError("pattern %s: a name of 1 to 60 characters" % pid)
    sq = p.get("squares")
    if not isinstance(sq, list) or len(sq) != 9:
        raise ValueError("pattern %s: exactly 9 squares" % name)
    off = p.get("off", "hidden")
    if off not in OFFS:
        raise ValueError("pattern %s: off is hidden or dark" % name)
    glow = p.get("glow")
    if glow is not None:
        if not isinstance(glow, dict):
            raise ValueError("pattern %s: glow is an object or null" % name)
        col, st, size = glow.get("colour"), glow.get("strength", 60), glow.get("size", 100)
        if not (col == "accent" or (isinstance(col, str) and re.match(r"^#[0-9a-fA-F]{6}$", col))):
            raise ValueError("pattern %s: glow colour #rrggbb or accent" % name)
        if not (isinstance(st, int) and not isinstance(st, bool) and 0 <= st <= 100):
            raise ValueError("pattern %s: glow strength 0..100" % name)
        if not (isinstance(size, int) and not isinstance(size, bool) and 40 <= size <= 100):
            raise ValueError("pattern %s: glow size 40..100 %%" % name)
        glow = dict(glow, colour=col.lower(), strength=st, size=size)
    anim = p.get("anim") or "none"
    if anim not in ANIMS:
        raise ValueError("pattern %s: anim none, pulse or breathe" % name)
    per = p.get("period_ms", 2400)
    if not (isinstance(per, int) and not isinstance(per, bool) and 600 <= per <= 10000):
        raise ValueError("pattern %s: period 600..10000 ms" % name)
    out.update(name=name, squares=[_square(v) for v in sq], off=off, glow=glow, anim=anim, period_ms=per)
    return out


def check(data, builtins=None):
    """A cleaned copy of the file's data (unknown keys kept), or raise ValueError."""
    builtins = BUILTINS if builtins is None else builtins
    if not isinstance(data, dict):
        raise ValueError("not an object")
    if data.get("version", VERSION) != VERSION:
        raise ValueError("version %r (this editor writes 1)" % data.get("version"))
    out = copy.deepcopy(data)
    out.pop("effects_off", None)             # an old draft key: the off switch is a taskbar setting
    out["version"] = VERSION
    pats = data.get("patterns") or {}
    if not isinstance(pats, dict):
        raise ValueError("patterns is an object")
    out["patterns"] = {}
    for pid, p in pats.items():
        if not ID_RE.match(str(pid)) or str(pid).startswith("builtin:"):
            raise ValueError("pattern id %r: 1-40 letters, digits, - _ . (builtin: is reserved)" % pid)
        out["patterns"][pid] = check_pattern(pid, p)
    rules = data.get("rules") or []
    if not isinstance(rules, list) or len(rules) > 64:
        raise ValueError("rules: a list of up to 64")
    out["rules"] = []
    for i, r in enumerate(rules):
        if not isinstance(r, dict):
            raise ValueError("rule %d is not an object" % (i + 1))
        prog = r.get("program") or {}
        by, value = prog.get("by"), str(prog.get("value") or "").strip()
        if by not in BYS or not value or len(value) > 256:
            raise ValueError("rule %d: program by process / exe / wm_class and a value" % (i + 1))
        when = r.get("when") or "running"
        if when not in WHENS:
            raise ValueError("rule %d: when running or front" % (i + 1))
        pat = r.get("pattern")
        if pat not in out["patterns"] and pat not in builtins:
            raise ValueError("rule %d: no pattern %r" % (i + 1, pat))
        en = r.get("enabled", True)
        if not isinstance(en, bool):
            raise ValueError("rule %d: enabled true or false" % (i + 1))
        rr = copy.deepcopy(r)
        rr.update(program=dict(prog, by=by, value=value), when=when, pattern=pat, enabled=en)
        out["rules"].append(rr)
    return out


def load(builtins=None):
    """(data, error): the file's data when valid, else an empty set and the reason."""
    try:
        with open(path(), encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return empty(), None
    except (OSError, ValueError) as e:
        return empty(), "logo-patterns.json cannot be read (%s): starting empty" % e
    try:
        return check(raw, builtins), None
    except ValueError as e:
        return empty(), "logo-patterns.json is not valid (%s): starting empty" % e


def save(data, builtins=None, ctx=None):
    """Check (ours, then the taskbar's --logo-check when it has it), then write atomically."""
    clean = check(data, builtins)
    if ctx is not None:
        bad = taskbar_check(ctx, clean)
        if bad:
            raise ValueError("the taskbar refuses it: " + bad)
    p = path()
    fence.check_path(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, clean)
    return clean


def new_id(data, name, builtins=None):
    builtins = BUILTINS if builtins is None else builtins
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "pattern"
    pid, n = base, 2
    while pid in data["patterns"] or pid in builtins:
        pid, n = "%s-%d" % (base, n), n + 1
    return pid


# ---- the taskbar's commands (contract draft) --------------------------------------------------
def _taskbar(ctx):
    return ctx.command(TASKBAR)


def taskbar_builtins(ctx):
    """({id: pattern}, "taskbar" | "fallback"): the built-ins from `--logo-patterns --json`."""
    cmd = _taskbar(ctx)
    if cmd:
        try:
            rc, out, _e = ctx.run([cmd, "--logo-patterns", "--json"], timeout=5)
            if rc == 0:
                got = json.loads(out)
                items = got if isinstance(got, list) else (got or {}).get("patterns")
                if isinstance(items, dict):
                    items = [dict(v, id=k, builtin=True) for k, v in items.items()]
                pats = {}
                for it in items or []:
                    if isinstance(it, dict) and it.get("builtin") and str(it.get("id", "")).startswith("builtin:"):
                        pats[it["id"]] = {k: v for k, v in it.items() if k not in ("id", "builtin")}
                if pats:
                    return pats, "taskbar"
        except (ValueError, TypeError, fence.Refused):
            pass
    return copy.deepcopy(BUILTINS), "fallback"


def taskbar_check(ctx, data):
    """The taskbar's own check of DATA (`--logo-check FILE`): None when fine or when this taskbar
    has no --logo-check, else its problem lines joined."""
    cmd = _taskbar(ctx)
    if not cmd:
        return None
    d = tempfile.mkdtemp(prefix="nfua-presets-check-")
    f = os.path.join(d, "logo-patterns.json")
    try:
        with open(f, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        rc, out, err = ctx.run([cmd, "--logo-check", f], timeout=5)
    except fence.Refused:
        return None
    finally:
        try:
            os.remove(f)
            os.rmdir(d)
        except OSError:
            pass
    if rc == 0:
        return None
    text = (out + err).strip()
    if rc == 1 and text and "unknown option" not in text.lower():
        return "; ".join(l.strip() for l in text.splitlines() if l.strip())
    return None                                   # no --logo-check yet


def get_setting(ctx, key, default):
    """A taskbar setting through `--get KEY` (JSON), or DEFAULT."""
    cmd = _taskbar(ctx)
    if not cmd:
        return default
    try:
        rc, out, _e = ctx.run([cmd, "--get", key], timeout=5)
        return json.loads(out) if rc == 0 and out.strip() else default
    except (ValueError, fence.Refused):
        return default


def set_setting(ctx, key, value):
    """(ok, detail): `nfua-taskbar --set KEY=VALUE` (the Settings row writes the same key)."""
    cmd = _taskbar(ctx)
    if not cmd:
        return False, "the taskbar is not installed"
    try:
        rc, out, err = ctx.run([cmd, "--set", "%s=%s" % (key, json.dumps(value))], timeout=10)
    except fence.Refused as e:
        return False, str(e)
    return rc == 0, (err or out).strip()[-200:]


def taskbar_windows(ctx):
    """[{process, exe, wm_class, ...}] of the open windows (`--windows --json`), or None."""
    cmd = _taskbar(ctx)
    if not cmd:
        return None
    try:
        rc, out, _e = ctx.run([cmd, "--windows", "--json"], timeout=5)
        got = json.loads(out) if rc == 0 else None
        return got if isinstance(got, list) else None
    except (ValueError, fence.Refused):
        return None


class Renderer:
    """Pictures of a pattern from the taskbar's own renderer (`--logo-render`), or None when this
    taskbar has none (the tab then draws an approximate picture itself)."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.cmd = None
        self.why = ""
        rt = ctx.env.get("XDG_RUNTIME_DIR") or ""
        base = os.path.join(rt, "nfua", "presets") if rt and os.path.isdir(rt) else None
        if base:
            try:
                os.makedirs(base, mode=0o700, exist_ok=True)
            except OSError:
                base = None
        try:
            self._tmp_obj = tempfile.TemporaryDirectory(prefix="nfua-presets-logo-", dir=base)
        except OSError:
            self._tmp_obj = tempfile.TemporaryDirectory(prefix="nfua-presets-logo-")
        self.tmp = self._tmp_obj.name
        self._finalizer = weakref.finalize(self, self._tmp_obj.cleanup)
        cmd = _taskbar(ctx)
        if not cmd:
            self.why = "the taskbar is not installed"
            return
        # probe: draw the plain built-in logo once (the taskbar has no --logo-render --help)
        src = os.path.join(self.tmp, "probe.json")
        out = os.path.join(self.tmp, "probe.png")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"builtin": "base"}, f)
        # --ignore-effects: the editor shows the pattern even while start.logo_effects is off (a
        # taskbar without that option draws without it)
        self.extra = []
        for extra in (["--ignore-effects"], []):
            try:
                rc, _out, _err = ctx.run([cmd, "--logo-render", src, "--size", "16", "--scale", "1", "--look",
                                          "dark", "--out", out] + extra, timeout=10)
            except fence.Refused as e:
                self.why = str(e)
                return
            if rc == 0 and os.path.isfile(out):
                self.cmd, self.extra = cmd, extra
                return
        self.why = "this taskbar has no --logo-render yet"

    def cleanup(self):
        """Remove the temporary preview directory created for logo rendering."""
        self._finalizer()

    def png(self, pattern, style, bar, scale, look, phase=None, tag=None):
        """Path of a PNG of the whole Start button with PATTERN (its glow as the bar draws it), or
        None. PATTERN: a pattern object or {"builtin": "<name>"}."""
        if not self.cmd:
            return None
        sfx = ("-%s" % tag) if tag is not None else ""
        src = os.path.join(self.tmp, "pattern%s.json" % sfx)
        out = os.path.join(self.tmp, "logo-%s-%s-%s-%s%s.png" % (style, bar, scale, look, sfx))
        with open(src, "w", encoding="utf-8") as f:
            json.dump(pattern, f)
        argv = [self.cmd, "--logo-render", src, "--size", str(SIZES[style][bar][0]), "--scale", str(scale),
                "--look", look, "--out", out, "--button", "--style", style, "--bar-size", bar] + self.extra
        if phase is not None:
            argv += ["--phase", str(phase)]
        try:
            rc, _o, _err = self.ctx.run(argv, timeout=10)
        except fence.Refused:
            return None
        finally:
            try:
                os.remove(src)
            except OSError:
                pass
        return out if rc == 0 and os.path.isfile(out) else None


def running_programs(proc="/proc"):
    """Sorted process names of the user's own running programs (for the rule picker), read only."""
    names = set()
    uid = os.getuid()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return []
    for pid in pids:
        d = os.path.join(proc, pid)
        try:
            if os.stat(d).st_uid != uid:
                continue
            with open(os.path.join(d, "cmdline"), "rb") as f:
                if not f.read(1):
                    continue                   # kernel threads / zombies
            with open(os.path.join(d, "comm")) as f:
                n = f.read().strip()
        except OSError:
            continue
        if n:
            names.add(n)
    return sorted(names, key=str.lower)
