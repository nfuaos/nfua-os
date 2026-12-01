"""Unit files: reading any timer / service file, and writing the app's own pair
(standard library only).

A task the app creates is a user timer + service pair in ~/.config/systemd/user named
`nfua-task-<slug>.timer` / `.service`. Both files start with the MARKER line, and the timer
carries the whole task as one JSON comment line (`# nfua-tasksched-task: {...}`), so the app
can tell its own tasks from every other timer and read them back exactly. Only such a pair can
be edited or deleted in the app.

Tasks made before the rename keep their unit names (the old prefix) and stay the app's own:
the old prefix and the old first words of the marker / spec lines come from the shell's
transition table (wire.old_names). Editing such a task keeps its unit names and writes the new
marker lines.

A task (`spec`) is a plain dict:

    {"name", "description", "author", "created" (epoch),
     "triggers": [{"kind": "daily" | "weekly" | "monthly" | "once" | "boot" | "logon",
                   "time": "HH:MM[:SS]", "days": [0..6 Monday first], "months": [1..12],
                   "monthdays": [1..31], "last_day": bool, "date": "YYYY-MM-DD",
                   "delay": seconds, "repeat": seconds}],
     "actions": [{"program", "arguments", "start_in"}],
     "settings": {"persistent": bool, "random_delay": seconds, "timeout": seconds (0 = none),
                  "ac_power": bool},
     "enabled": bool}
"""

import json
import os
import re
import shlex
import shutil

import sched
import wire

PREFIX = wire.TASK_PREFIX
PREFIXES = tuple(wire.task_prefixes())
MARKER = "# %s: created by Task Scheduler (%s); edit or delete it there." % (wire.APP, wire.APP)
SPEC_TAG = "# %s-task: " % wire.APP
# what a task file made under an old name starts with: "# <old name>: created by ..."
OLD_MARKER_HEADS = tuple("# %s: created by " % n for n in wire.old_names())
SPEC_TAGS = (SPEC_TAG,) + tuple("# %s-task: " % n for n in wire.old_names())


def is_marker(line):
    line = line.rstrip("\n").strip()
    return line == MARKER or (bool(OLD_MARKER_HEADS) and line.startswith(OLD_MARKER_HEADS))


def split_unit(unit):
    """(prefix, slug) of an own unit name (either prefix), or (None, None)."""
    for p in PREFIXES:
        if unit.startswith(p):
            stem = unit[len(p):]
            for ext in (".timer", ".service"):
                if stem.endswith(ext):
                    return p, stem[:-len(ext)]
    return None, None
KINDS = ("daily", "weekly", "monthly", "once", "boot", "logon")
DEFAULT_SETTINGS = {"persistent": True, "random_delay": 0, "timeout": 72 * 3600, "ac_power": False}


# ------------------------------------------------------------------ reading
def parse(text, keep_reset=False):
    """Unit file text -> {section: {key: [values]}} (later values after an empty assignment
    reset the list, as systemd does). keep_reset (drop-ins): an empty assignment stays in the
    list as None, so merge() can reset the unit file's values at that point."""
    out = {}
    sec = None
    lines = (text or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        while line.endswith("\\") and i < len(lines):
            line = line[:-1] + " " + lines[i].strip()
            i += 1
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = out.setdefault(line[1:-1], {})
            continue
        if sec is None or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if v == "":
            if keep_reset:
                sec.setdefault(k, []).append(None)
            else:
                sec[k] = []
        else:
            sec.setdefault(k, []).append(v)
    return out


def merge(base, *dropins):
    out = {s: {k: list(v) for k, v in d.items()} for s, d in base.items()}
    for d in dropins:
        for s, kv in d.items():
            tgt = out.setdefault(s, {})
            for k, v in kv.items():
                if not v:
                    tgt[k] = []
                    continue
                cur = tgt.setdefault(k, [])
                for x in v:
                    if x is None:
                        cur = tgt[k] = []
                    else:
                        cur.append(x)
    return out


def read_spec(text):
    """The task JSON of an own timer file, or None when the file is not the app's."""
    lines = (text or "").splitlines()
    if not lines or not is_marker(lines[0]):
        return None
    for line in lines[1:6]:
        tag = next((t for t in SPEC_TAGS if line.startswith(t)), None)
        if tag:
            try:
                spec = json.loads(line[len(tag):])
            except ValueError:
                return None
            return spec if isinstance(spec, dict) else None
    return None


def is_own_file(path):
    """True for an own task file (either prefix) whose first line is the marker."""
    if not os.path.basename(path).startswith(PREFIXES):
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return is_marker(f.readline())
    except OSError:
        return False


# ------------------------------------------------------------------ names
def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return (s[:40].strip("-")) or "task"


def unit_names(slug_, prefix=PREFIX):
    return prefix + slug_ + ".timer", prefix + slug_ + ".service"


def free_slug(name, unit_dir):
    base = slug(name)
    s, n = base, 2
    while any(os.path.exists(os.path.join(unit_dir, u)) for p in PREFIXES for u in unit_names(s, p)):
        s = "%s-%d" % (base, n)
        n += 1
    return s


# ------------------------------------------------------------------ writing
def _esc_spec(text):
    """% is a specifier in unit files, newlines end the value."""
    return " ".join(str(text or "").split()).replace("%", "%%")


def quote_word(w):
    """One ExecStart word: quoted when it needs it; % and $ escaped."""
    w = w.replace("%", "%%").replace("$", "$$")
    if w and re.match(r"^[A-Za-z0-9_@%+=:,./-]+$", w):
        return w
    return '"' + w.replace("\\", "\\\\").replace('"', '\\"') + '"'


def exec_line(action):
    prog = (action.get("program") or "").strip()
    if not prog:
        raise ValueError("the action needs a program")
    if not os.path.isabs(prog):
        found = shutil.which(os.path.expanduser(prog))
        if found:
            prog = found
        elif prog.startswith("~"):
            prog = os.path.expanduser(prog)
    try:
        args = shlex.split(action.get("arguments") or "")
    except ValueError as e:
        raise ValueError("the arguments cannot be read: %s" % e)
    return " ".join(quote_word(w) for w in [prog] + args)


def _calendar_lines(t):
    hh, mm, ss = (list(map(int, (t.get("time") or "00:00").split(":"))) + [0, 0])[:3]
    k = t["kind"]
    if k == "once":
        y, mo, d = map(int, t["date"].split("-"))
        return [sched.build_calendar("once", hh, mm, ss, date=(y, mo, d))]
    if k == "daily":
        return [sched.build_calendar("daily", hh, mm, ss)]
    if k == "weekly":
        return [sched.build_calendar("weekly", hh, mm, ss, days=t.get("days") or [])]
    if k == "monthly":
        return sched.build_calendar("monthly", hh, mm, ss, months=t.get("months") or [],
                                    monthdays=t.get("monthdays") or [], last_day=bool(t.get("last_day")))
    return []


def _validate_start_in(start_in):
    """Reject unit-file control characters / trailing line-continuation backslash in start_in."""
    if not start_in:
        return ""
    if any(ch in start_in for ch in ("\n", "\r", "\0")):
        raise ValueError("Start in folder cannot contain newlines or NUL bytes.")
    if start_in.endswith("\\"):
        raise ValueError("Start in folder cannot end with a backslash.")
    return start_in


def check(spec):
    """ValueError with a sentence for the user when the task cannot be written."""
    if not (spec.get("name") or "").strip():
        raise ValueError("Enter a name for the task.")
    trig = spec.get("triggers") or []
    if not trig:
        raise ValueError("A task needs at least one trigger.")
    for t in trig:
        if t.get("kind") not in KINDS:
            raise ValueError("Unknown trigger %r." % t.get("kind"))
        _calendar_lines(t)
        if t["kind"] in ("daily", "weekly", "monthly", "once"):
            if not re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", t.get("time") or ""):
                raise ValueError("Enter the time of day as HH:MM.")
            hh, mm = map(int, t["time"].split(":")[:2])
            if hh > 23 or mm > 59:
                raise ValueError("Enter the time of day as HH:MM.")
        if t["kind"] == "once" and not re.match(r"^\d{4}-\d{2}-\d{2}$", t.get("date") or ""):
            raise ValueError("Enter the date of the one-time trigger.")
    acts = spec.get("actions") or []
    if not acts:
        raise ValueError("A task needs at least one action.")
    for a in acts:
        exec_line(a)
        _validate_start_in(a.get("start_in"))


def render(spec, slug_, prefix=PREFIX):
    """(timer_name, timer_text, service_name, service_text) of a task (an old task keeps its
    prefix: pass it)."""
    check(spec)
    timer_name, service_name = unit_names(slug_, prefix)
    st = dict(DEFAULT_SETTINGS, **(spec.get("settings") or {}))
    keep = {k: spec.get(k) for k in ("name", "description", "author", "created", "triggers",
                                     "actions", "settings", "enabled")}
    keep["settings"] = st
    name = _esc_spec(spec["name"])
    tl = [MARKER, SPEC_TAG + json.dumps(keep, ensure_ascii=True, separators=(",", ":")),
          "[Unit]", "Description=" + name]
    tl += ["", "[Timer]"]
    calendar = False
    repeat = None
    for t in spec["triggers"]:
        k = t["kind"]
        for c in _calendar_lines(t):
            tl.append("OnCalendar=" + c)
            calendar = True
        if k == "boot":
            tl.append("OnBootSec=" + sched.span_text(t.get("delay") or 0))
        if k == "logon":
            tl.append("OnStartupSec=" + sched.span_text(t.get("delay") or 0))
        if t.get("repeat") and repeat is None:
            repeat = t["repeat"]
    if repeat:
        tl.append("OnUnitActiveSec=" + sched.span_text(repeat))
    if calendar and st.get("persistent"):
        tl.append("Persistent=true")
    if st.get("random_delay"):
        tl.append("RandomizedDelaySec=" + sched.span_text(st["random_delay"]))
    tl.append("Unit=" + service_name)
    tl += ["", "[Install]", "WantedBy=timers.target", ""]

    sl = [MARKER, "[Unit]", "Description=" + name]
    if st.get("ac_power"):
        sl.append("ConditionACPower=true")
    sl += ["", "[Service]", "Type=oneshot"]
    for a in spec["actions"]:
        sl.append("ExecStart=" + exec_line(a))
    start_in = _validate_start_in(next((a.get("start_in") for a in spec["actions"] if a.get("start_in")), ""))
    if start_in:
        # systemd WorkingDirectory= does not parse quotes (config_parse_unit_path_printf treats '"' literally).
        sl.append("WorkingDirectory=" + os.path.expanduser(start_in).replace("%", "%%"))
    else:
        sl.append("WorkingDirectory=%h")
    sl.append("TimeoutStartSec=" + (sched.span_text(st["timeout"]) if st.get("timeout") else "infinity"))
    sl.append("")
    return timer_name, "\n".join(tl), service_name, "\n".join(sl)


def spec_from_args(opts):
    """The task of `--create` options (dict of strings) -> spec; ValueError for bad input."""
    kind = opts.get("trigger", "daily")
    t = {"kind": kind, "time": opts.get("time", "03:00")}
    if kind == "weekly":
        days = []
        for d in (opts.get("days") or "").split(","):
            d = d.strip()[:3].capitalize()
            if d:
                if d not in sched.DAY_ABBR:
                    raise ValueError("unknown day %r (Mon..Sun)" % d)
                days.append(sched.DAY_ABBR.index(d))
        t["days"] = days
    if kind == "monthly":
        md = opts.get("monthdays") or "1"
        t["monthdays"] = [int(x) for x in md.split(",") if x.strip().isdigit()]
        t["last_day"] = "last" in md.lower()
        t["months"] = [int(x) for x in (opts.get("months") or "").split(",") if x.strip().isdigit()]
    if kind == "once":
        t["date"] = opts.get("date", "")
    if kind in ("boot", "logon"):
        t["delay"] = sched.parse_span(opts.get("delay") or "0") or 0
    if opts.get("repeat"):
        r = sched.parse_span(opts["repeat"])
        if not r:
            raise ValueError("--repeat needs a time span such as 15min")
        t["repeat"] = r
    st = dict(DEFAULT_SETTINGS)
    if opts.get("random-delay"):
        st["random_delay"] = sched.parse_span(opts["random-delay"]) or 0
    if opts.get("timeout"):
        st["timeout"] = sched.parse_span(opts["timeout"]) or 0
    if "no-persistent" in opts:
        st["persistent"] = False
    if "ac-power" in opts:
        st["ac_power"] = True
    spec = {"name": opts.get("name", ""), "description": opts.get("description", ""),
            "author": opts.get("author") or _user(), "created": None, "triggers": [t],
            "actions": [{"program": opts.get("program", ""), "arguments": opts.get("arguments", ""),
                         "start_in": opts.get("start-in", "")}],
            "settings": st, "enabled": "disabled" not in opts}
    check(spec)
    return spec


def _user():
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())
