"""Start logo patterns and per-program rules (contract v1, written by the configurator, read here).

File: $XDG_CONFIG_HOME/nfua/taskbar/logo-patterns.json (NFUA_LOGO_PATTERNS = another file, for tests):
  {"version": 1,
   "patterns": {id: {"name", "squares": [9 x "#rrggbb" | ink | accent | off | base], "off": hidden | dark,
                     "glow": null | {"colour": "#rrggbb" | accent, "strength": 0-100, "size": 40-100},
                     "anim": none | pulse | breathe, "period_ms": 600-10000}},
   "rules": [{"program": {"by": process | exe | wm_class, "value": text}, "when": running | front,
              "pattern": id | "builtin:...", "enabled": true}]}        (list order = priority)
The whole contract with examples: README, section "Start logo patterns". A bad file is refused as a
whole (check() lists every problem); the taskbar then keeps the last good one.

No GTK in this file: the command line (--logo-check, --logo-patterns) uses it without a display.
"""
import json
import os

import startlogo

VERSION = 1
ANIMS = ("none", "pulse", "breathe")
BYS = ("process", "exe", "wm_class")
WHENS = ("running", "front")
RULE_PRIORITY = 60              # between Game Mode (50) and the microphone (80)

# today's looks as built-in patterns (read-only; the logo states of logostate.py and the preset glow)
BUILTINS = {
    "builtin:base": {"name": "Plain logo", "squares": ["base"] * 9, "priority": 0},
    "builtin:clock": {"name": "Clock timer running", "squares": ["accent"] * 4 + ["#ffd400"] + ["accent"] * 4, "priority": 40},
    "builtin:preset-max-fps": {"name": "Preset: Max FPS", "squares": ["base"] * 9, "priority": 45,
                               "glow": {"colour": "#ff374b", "strength": 60, "size": 100}},
    "builtin:preset-max-smoothness": {"name": "Preset: Max Smoothness", "squares": ["base"] * 9, "priority": 45,
                                      "glow": {"colour": "#a855f7", "strength": 60, "size": 100}},
    "builtin:preset-max-beauty": {"name": "Preset: Max Beauty", "squares": ["base"] * 9, "priority": 45,
                                  "glow": {"colour": "#38bdf8", "strength": 60, "size": 100}},
    "builtin:game": {"name": "Game Mode", "squares": ["off", "green", "off", "green", "off", "green", "off", "green", "off"],
                     "off": "hidden", "priority": 50},
    "builtin:mic": {"name": "Microphone in use", "squares": ["base"] * 4 + ["red"] + ["base"] * 4, "priority": 80},
    "builtin:camera": {"name": "Camera in use", "squares": ["base"] * 3 + ["#008080", "base", "#008080"] + ["base"] * 3,
                       "priority": 81},
    "builtin:clock-ringing": {"name": "Clock: time is up", "squares": ["accent"] * 9, "priority": 90},
}


def path():
    return os.environ.get("NFUA_LOGO_PATTERNS") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "nfua", "taskbar", "logo-patterns.json")


def _id_ok(i):
    return isinstance(i, str) and 0 < len(i) <= 40 and all(c.isalnum() or c in "-_." for c in i)


def check_pattern(p, where="pattern"):
    """A pattern object, checked and filled in: {name, squares, off, glow, anim, period_ms}. Raises
    ValueError with every problem (one per line)."""
    bad = []
    if not isinstance(p, dict):
        raise ValueError("%s: an object" % where)
    name = p.get("name", "")
    if not isinstance(name, str) or len(name) > 60:
        bad.append("%s: name: text up to 60 characters" % where)
    sq = p.get("squares")
    if not isinstance(sq, list) or len(sq) != 9:
        bad.append("%s: squares: 9 entries" % where)
        sq = ["base"] * 9
    out_sq = []
    for k, s in enumerate(sq):
        try:
            out_sq.append(startlogo.square_spec(s, layer=True))
        except (ValueError, TypeError):
            bad.append("%s: squares[%d]: %r is not #rrggbb / ink / accent / off / base" % (where, k, s))
    off = p.get("off", "hidden")
    if off not in ("hidden", "dark"):
        bad.append("%s: off: hidden or dark" % where)
    glow = p.get("glow")
    if glow is not None:
        if not isinstance(glow, dict):
            bad.append("%s: glow: null or an object" % where)
            glow = None
        else:
            c = glow.get("colour")
            if not (c == "accent" or (isinstance(c, str) and len(c) == 7 and c.startswith("#")
                                      and all(x in "0123456789abcdefABCDEF" for x in c[1:]))):
                bad.append("%s: glow.colour: #rrggbb or accent" % where)
            for k, lo, hi, dflt in (("strength", 0, 100, 60), ("size", 40, 100, 100)):
                v = glow.get(k, dflt)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                    bad.append("%s: glow.%s: %d to %d" % (where, k, lo, hi))
            glow = {"colour": str(c).lower() if isinstance(c, str) else c,
                    "strength": glow.get("strength", 60), "size": glow.get("size", 100)}
    anim = p.get("anim", "none")
    if anim not in ANIMS:
        bad.append("%s: anim: none, pulse or breathe" % where)
    period = p.get("period_ms", 2400)
    if isinstance(period, bool) or not isinstance(period, int) or not 600 <= period <= 10000:
        bad.append("%s: period_ms: 600 to 10000" % where)
    if bad:
        raise ValueError("\n".join(bad))
    return {"name": name, "squares": out_sq, "off": off, "glow": glow, "anim": anim, "period_ms": period}


def check(data):
    """The whole file, checked: {"patterns": {id: pattern}, "rules": [rule]}. Raises ValueError with
    every problem, one per line."""
    if not isinstance(data, dict):
        raise ValueError("the file holds one object")
    bad = []
    if data.get("version") != VERSION:
        bad.append("version: %d (this taskbar reads version %d)" % (VERSION, VERSION)
                   if not isinstance(data.get("version"), int) else
                   "version %s: this taskbar reads version %d" % (data.get("version"), VERSION))
    pats = data.get("patterns", {})
    out_p = {}
    if not isinstance(pats, dict):
        bad.append("patterns: an object {id: pattern}")
        pats = {}
    for pid, p in pats.items():
        if not _id_ok(pid) or pid.startswith("builtin:"):
            bad.append("pattern id %r: 1-40 letters, digits, - _ . (builtin: is reserved)" % pid)
            continue
        try:
            out_p[pid] = check_pattern(p, "pattern %s" % pid)
        except ValueError as e:
            bad.append(str(e))
    rules = data.get("rules", [])
    out_r = []
    if not isinstance(rules, list):
        bad.append("rules: a list")
        rules = []
    for n, r in enumerate(rules):
        where = "rule %d" % (n + 1)
        if not isinstance(r, dict):
            bad.append("%s: an object" % where)
            continue
        prog = r.get("program")
        if not isinstance(prog, dict) or prog.get("by") not in BYS or not isinstance(prog.get("value"), str) \
                or not 0 < len(prog.get("value").strip()) <= 260:
            bad.append("%s: program: {by: process / exe / wm_class, value: text}" % where)
            continue
        if r.get("when", "running") not in WHENS:
            bad.append("%s: when: running or front" % where)
        pat = r.get("pattern")
        if not (pat in out_p or pat in BUILTINS):
            bad.append("%s: pattern %r: none of that id" % (where, pat))
        if not isinstance(r.get("enabled", True), bool):
            bad.append("%s: enabled: true or false" % where)
        out_r.append({"by": prog["by"], "value": prog["value"].strip().lower(), "when": r.get("when", "running"),
                      "pattern": pat, "enabled": r.get("enabled", True)})
    if bad:
        raise ValueError("\n".join(bad))
    return {"patterns": out_p, "rules": out_r}


def read(file=None):
    """(checked data or None, error text or None) of the file; missing = empty, no error."""
    file = file or path()
    try:
        with open(file, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {"patterns": {}, "rules": []}, None
    except (OSError, ValueError) as e:
        return None, "%s: %s" % (file, e)
    try:
        return check(raw), None
    except ValueError as e:
        return None, str(e)


def builtin(pid):
    b = BUILTINS[pid]
    return {"name": b["name"], "squares": list(b["squares"]), "off": b.get("off", "hidden"),
            "glow": b.get("glow"), "anim": "none", "period_ms": 2400}


def listing(data):
    """--logo-patterns --json: the built-ins, then the file's own."""
    out = []
    for pid, b in BUILTINS.items():
        out.append(dict(builtin(pid), id=pid, priority=b["priority"], builtin=True))
    for pid, p in (data or {}).get("patterns", {}).items():
        out.append(dict(p, id=pid, priority=RULE_PRIORITY, builtin=False))
    return out


def pattern(data, pid):
    if pid in BUILTINS:
        return builtin(pid)
    return ((data or {}).get("patterns") or {}).get(pid)


def matches(rule, prog):
    """Does a rule match a program {process, exe, cmdline, wm_class, instance, front}?"""
    v = rule["value"]
    if rule["by"] == "process":
        hit = (prog.get("process") or "").lower() == v[:15]
    elif rule["by"] == "exe":
        exe = (prog.get("exe") or "").lower()
        hit = exe == v or os.path.basename(exe) == v or (
            "/" not in v and any(os.path.basename(a.replace("\\", "/")).lower() == v for a in prog.get("cmdline") or []))
    else:
        hit = v in ((prog.get("wm_class") or "").lower(), (prog.get("instance") or "").lower())
    return hit and (rule["when"] == "running" or prog.get("front"))


def winner(data, programs):
    """(rule index, pattern id) of the first enabled rule that matches one of the programs, or None."""
    for n, r in enumerate((data or {}).get("rules") or []):
        if r["enabled"] and any(matches(r, p) for p in programs):
            return n, r["pattern"]
    return None


def program_of(pid, wm_class="", instance="", front=False):
    """What a rule can match of a window's program (from /proc; a process we cannot read: class only)."""
    out = {"pid": pid, "wm_class": wm_class or "", "instance": instance or "", "front": bool(front),
           "process": "", "exe": "", "cmdline": []}
    if pid and pid > 0:
        try:
            with open("/proc/%d/comm" % pid) as f:
                out["process"] = f.read().strip()
        except OSError:
            pass
        try:
            out["exe"] = os.readlink("/proc/%d/exe" % pid)
        except OSError:
            pass
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                out["cmdline"] = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a][:64]
        except OSError:
            pass
    return out
