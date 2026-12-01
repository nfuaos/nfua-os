"""Schedules in plain wording (standard library only).

systemd time spans and calendar expressions (OnCalendar=), the monotonic timer settings
(OnBootSec= ...) and cron lines are turned into the trigger texts the classic Task Scheduler
shows ("At 03:00 every day", "At system startup - After triggered, repeat every 5 minutes
indefinitely."). Anything that does not fit such a sentence is shown as it is
("On a schedule: <expression>"), never guessed. Times of day and dates go through
nfua_common.fmt (the shell-wide regional format).

cron: next run times are computed here (standard cron rules: day of month and day of week
are OR'ed when both are restricted)."""

import datetime as _dt
import re
import time as _time

from nfua_common import fmt

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DAY_ABBR = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")

# ------------------------------------------------------------------ time spans
_SPAN_UNITS = [
    (("usec", "us", "µs"), 1e-6), (("msec", "ms"), 1e-3),
    (("seconds", "second", "sec", "s"), 1), (("minutes", "minute", "min", "m"), 60),
    (("hours", "hour", "hr", "h"), 3600), (("days", "day", "d"), 86400),
    (("weeks", "week", "w"), 604800), (("months", "month", "M"), 2629800),
    (("years", "year", "y"), 31557600),
]
_UNIT = {}
for names, mult in _SPAN_UNITS:
    for n in names:
        _UNIT[n] = mult


def parse_span(text):
    """systemd time span -> seconds (float), None when it is not one ("infinity" -> None)."""
    t = (text or "").strip()
    if not t or t == "infinity":
        return None
    total = 0.0
    pos = 0
    t = t.replace(" ", "")
    for m in re.finditer(r"(\d+(?:\.\d+)?)([a-zA-Zµ]*)", t):
        if m.start() != pos:
            return None
        pos = m.end()
        unit = m.group(2) or "s"
        if unit not in _UNIT:
            return None
        total += float(m.group(1)) * _UNIT[unit]
    if pos != len(t):
        return None
    return total


def span_words(seconds):
    """3600 -> '1 hour', 5400 -> '1 hour 30 minutes', 300 -> '5 minutes'."""
    if seconds is None:
        return ""
    s = int(round(seconds))
    if s <= 0:
        return "0 seconds"
    out = []
    for name, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        n, s = divmod(s, size)
        if n:
            out.append("%d %s%s" % (n, name, "" if n == 1 else "s"))
    return " ".join(out)


def span_text(seconds):
    """seconds -> a systemd span ('1h 30min', '5min', '45s', '2d')."""
    s = int(round(seconds))
    if s <= 0:
        return "0"
    out = []
    for name, size in (("d", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        n, s = divmod(s, size)
        if n:
            out.append("%d%s" % (n, name))
    return " ".join(out)


# ------------------------------------------------------------------ times of day
def _clock(h, m, s=0):
    """A time of day in the regional format (fmt.time of a moment today)."""
    t = _time.mktime(_dt.datetime.now().replace(hour=h, minute=m, second=s, microsecond=0).timetuple())
    return fmt.time(t, long=bool(s))


def day_list(nums):
    """[0, 2] -> 'Monday, Wednesday'"""
    return ", ".join(DAYS[i] for i in nums)


# ------------------------------------------------------------------ OnCalendar
_SHORT = {
    "minutely": "*-*-* *:*:00", "hourly": "*-*-* *:00:00", "daily": "*-*-* 00:00:00",
    "weekly": "Mon *-*-* 00:00:00", "monthly": "*-*-01 00:00:00", "yearly": "*-01-01 00:00:00",
    "annually": "*-01-01 00:00:00", "quarterly": "*-01,04,07,10-01 00:00:00",
    "semiannually": "*-01,07-01 00:00:00",
}


def _values(field, lo, hi):
    """'1,3..5' -> [1, 3, 4, 5]; '*' -> None; anything with / or ~ -> 'complex'."""
    if field == "*":
        return None
    out = []
    for part in field.split(","):
        if "/" in part or "~" in part:
            return "complex"
        if ".." in part:
            a, b = part.split("..", 1)
            if not (a.isdigit() and b.isdigit()):
                return "complex"
            out.extend(range(int(a), int(b) + 1))
        elif part.isdigit():
            out.append(int(part))
        else:
            return "complex"
    if any(v < lo or v > hi for v in out):
        return "complex"
    return sorted(set(out))


def _dow(field):
    """'Mon,Wed' / 'Mon..Fri' -> [0, 2] / [0..4]; None when not a day list."""
    out = []
    for part in field.split(","):
        names = part.split("..")
        try:
            idx = [DAY_ABBR.index(n[:3].capitalize()) for n in names]
        except ValueError:
            return None
        if len(idx) == 1:
            out.append(idx[0])
        elif len(idx) == 2:
            a, b = idx
            out.extend(range(a, b + 1) if a <= b else list(range(a, 7)) + list(range(0, b + 1)))
        else:
            return None
    return sorted(set(out))


def split_calendar(expr):
    """OnCalendar text -> dict(dow, date, time, tz) of the raw parts (normalised a little)."""
    e = " ".join((expr or "").split())
    if e.lower() in _SHORT:
        e = _SHORT[e.lower()]
    parts = e.split(" ")
    dow = date = tm = None
    tz = None
    for p in parts:
        if dow is None and date is None and tm is None and re.match(r"^[A-Za-z]", p) and ":" not in p:
            dow = p
        elif ":" in p and tm is None:
            tm = p
        elif ("-" in p or "~" in p) and date is None and tm is None:
            date = p
        elif re.match(r"^[A-Za-z]", p):
            tz = p
        else:
            return None
    if date is None:
        date = "*-*-*"
    if tm is None:
        tm = "00:00:00"
    return {"dow": dow, "date": date, "time": tm, "tz": tz}


def calendar_text(expr):
    """plain wording of an OnCalendar expression."""
    raw = (expr or "").strip()
    p = split_calendar(raw)
    if not p:
        return "On a schedule: " + raw
    tparts = p["time"].split(":")
    if len(tparts) == 2:
        tparts.append("00")
    if len(tparts) != 3:
        return "On a schedule: " + raw
    hh, mm, ss = tparts
    ss = ss.split(".")[0]
    tail = " (%s)" % p["tz"] if p["tz"] else ""
    every = _repeat_text(hh, mm, ss)
    last_day = False
    if "~" in p["date"]:
        m = re.match(r"^(?:(\*|[\d,.]+)-)?(\*|[\d,.]+)~0*1$", p["date"])
        if not m:
            return "On a schedule: " + raw
        last_day = True
        y, mo, d = (m.group(1) or "*"), m.group(2), "*"
    else:
        dparts = p["date"].split("-")
        if len(dparts) == 2:
            dparts = ["*"] + dparts
        if len(dparts) != 3:
            return "On a schedule: " + raw
        y, mo, d = dparts
    dow = None
    if p["dow"]:
        dow = _dow(p["dow"])
        if dow is None:
            return "On a schedule: " + raw
    if every is not None:
        if y == "*" and mo == "*" and d == "*" and not last_day and not dow:
            return every + tail
        return "On a schedule: " + raw
    hours = _values(hh, 0, 23) if not hh.isdigit() else [int(hh)]
    if hours in (None, "complex") or not (mm.isdigit() and ss.isdigit()):
        return "On a schedule: " + raw
    clock = ", ".join(_clock(h, int(mm), int(ss)) for h in hours)
    if len(hours) > 3 and len(set(b - a for a, b in zip(hours, hours[1:]))) == 1:
        step = hours[1] - hours[0]
        clock = "%s - After triggered, repeat every %s for a duration of %s." % (
            _clock(hours[0], int(mm), int(ss)), span_words(step * 3600),
            span_words((hours[-1] - hours[0]) * 3600))
        if y == "*" and mo == "*" and d == "*" and not last_day and not p["dow"]:
            return "At %s every day%s" % (clock.split(" - ")[0], tail) + " - " + clock.split(" - ", 1)[1]
    yv, mv, dv = _values(y, 1970, 2200), _values(mo, 1, 12), (None if last_day else _values(d, 1, 31))
    if "complex" in (yv, mv, dv):
        return "On a schedule: " + raw
    if yv and len(yv) == 1 and mv and len(mv) == 1 and dv and len(dv) == 1 and not dow:
        try:
            t = _time.mktime(_dt.datetime(yv[0], mv[0], dv[0], int(hh), int(mm), int(ss)).timetuple())
        except ValueError:
            return "On a schedule: " + raw
        return "At %s on %s%s" % (clock, fmt.date(t), tail)
    if yv:
        return "On a schedule: " + raw
    if dow and not mv and not dv and not last_day:
        if len(dow) == 7:
            return "At %s every day%s" % (clock, tail)
        return "At %s every %s of every week%s" % (clock, day_list(dow), tail)
    if dow:
        return "On a schedule: " + raw
    if not mv and not dv and not last_day:
        return "At %s every day%s" % (clock, tail)
    months = "every month" if not mv else ", ".join(MONTHS[i - 1] for i in mv)
    if last_day:
        days = "the last day"
    else:
        days = "day " + ", ".join(str(v) for v in dv) if dv else "every day"
    if not dv and not last_day:
        return "At %s every day of %s%s" % (clock, months, tail)
    return "At %s on %s of %s%s" % (clock, days, months, tail)


def _repeat_text(hh, mm, ss):
    """'*:00:00' -> 'Every hour', '*:0/15:00' -> 'Every 15 minutes', None for a fixed time."""
    def step(f, unit_max):
        if f == "*":
            return 1
        m = re.match(r"^(\d+)/(\d+)$", f)
        if m and int(m.group(1)) < int(m.group(2)) and unit_max % int(m.group(2)) == 0:
            return int(m.group(2))
        return None
    if hh.isdigit():
        return None
    hs = step(hh, 24)
    if hs is None:
        return None
    if mm.isdigit() and ss in ("00", "0"):
        if hs == 1:
            return "Every hour" if mm in ("00", "0") else "Every hour at %d minutes past" % int(mm)
        return "Every %d hours" % hs if mm in ("00", "0") else None
    if hh == "*":
        ms = step(mm, 60)
        if ms and ss in ("00", "0"):
            return "Every minute" if ms == 1 else "Every %d minutes" % ms
    return None


# ------------------------------------------------------------------ timer units
MONO = ("OnActiveSec", "OnBootSec", "OnStartupSec", "OnUnitActiveSec", "OnUnitInactiveSec")


def timer_triggers(timer, user=True):
    """[(text, raw)] of a [Timer] section {key: [values]} in plain wording.

    Repetition (OnUnitActiveSec / OnUnitInactiveSec) belongs to the trigger before it, as
    the classic console writes it: 'At system startup - After triggered, repeat every 5 minutes
    indefinitely.'"""
    out = []
    repeat = []
    for v in timer.get("OnUnitActiveSec", []):
        repeat.append(("After triggered, repeat every %s indefinitely." % span_words(parse_span(v)),
                       "OnUnitActiveSec=" + v))
    for v in timer.get("OnUnitInactiveSec", []):
        repeat.append(("After each run, repeat %s after it ended, indefinitely." % span_words(parse_span(v)),
                       "OnUnitInactiveSec=" + v))
    for v in timer.get("OnCalendar", []):
        out.append([calendar_text(v), "OnCalendar=" + v])
    for v in timer.get("OnBootSec", []):
        sec = parse_span(v)
        txt = "At system startup"
        if sec:
            txt += " (delay %s)" % span_words(sec)
        out.append([txt, "OnBootSec=" + v])
    for v in timer.get("OnStartupSec", []):
        sec = parse_span(v)
        txt = "At log on" if user else "At system startup"
        if sec:
            txt += " (delay %s)" % span_words(sec)
        out.append([txt, "OnStartupSec=" + v])
    for v in timer.get("OnActiveSec", []):
        sec = parse_span(v)
        txt = "At task creation/modification"
        if sec:
            txt += " (delay %s)" % span_words(sec)
        out.append([txt, "OnActiveSec=" + v])
    if repeat:
        if out:
            first = out[0]
            first[0] = first[0] + " - " + " ".join(r[0] for r in repeat)
            first[1] = first[1] + "; " + "; ".join(r[1] for r in repeat)
        else:
            for txt, raw in repeat:
                out.append(["After the task first runs: " + txt[0].lower() + txt[1:], raw])
    return [tuple(x) for x in out]


def triggers_summary(trigs):
    """The Triggers column: the first trigger, '+ N more' like the classic 'Multiple triggers defined'."""
    if not trigs:
        return ""
    if len(trigs) == 1:
        return trigs[0][0]
    return "Multiple triggers defined"


# ------------------------------------------------------------------ cron
_CRON_SHORT = {"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *",
               "@weekly": "0 0 * * 0", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
               "@hourly": "0 * * * *"}
_CRON_NAMES = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
               "sep": 9, "oct": 10, "nov": 11, "dec": 12,
               "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}


def cron_field(f, lo, hi):
    """'*/5' -> set; raises ValueError for a bad field. Returns (set, restricted)."""
    vals = set()
    for part in f.lower().split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = int(s)
            if step < 1:
                raise ValueError(f)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            a, b = int(_CRON_NAMES.get(a, a)), int(_CRON_NAMES.get(b, b))
        else:
            a = int(_CRON_NAMES.get(part, part))
            b = hi if step > 1 else a
        if a < lo or b > hi + (1 if hi == 6 else 0) or a > b:
            raise ValueError(f)
        vals.update(range(a, b + 1, step))
    if hi == 6 and 7 in vals:          # 7 = Sunday too
        vals.discard(7)
        vals.add(0)
    return vals, f != "*"


def parse_cron(spec):
    """'0 3 * * *' or '@daily' -> dict(minute, hour, dom, mon, dow, dom_r, dow_r) or {'reboot': True}."""
    s = spec.strip()
    if s == "@reboot":
        return {"reboot": True}
    s = _CRON_SHORT.get(s, s)
    f = s.split()
    if len(f) != 5:
        raise ValueError(spec)
    mi, _ = cron_field(f[0], 0, 59)
    hr, _ = cron_field(f[1], 0, 23)
    dom, dom_r = cron_field(f[2], 1, 31)
    mon, _ = cron_field(f[3], 1, 12)
    dow, dow_r = cron_field(f[4], 0, 6)
    return {"minute": mi, "hour": hr, "dom": dom, "mon": mon, "dow": dow,
            "dom_r": dom_r, "dow_r": dow_r, "fields": f}


def _cron_day_ok(c, d):
    wd = (d.weekday() + 1) % 7           # cron: 0 = Sunday
    if c["dom_r"] and c["dow_r"]:
        return d.day in c["dom"] or wd in c["dow"]
    if c["dom_r"]:
        return d.day in c["dom"]
    if c["dow_r"]:
        return wd in c["dow"]
    return True


def cron_next(spec, after=None):
    """Next run (epoch seconds, local time) of a cron schedule after `after`; None for
    @reboot or when nothing matches within 5 years."""
    c = parse_cron(spec)
    if c.get("reboot"):
        return None
    now = _dt.datetime.fromtimestamp(after if after is not None else _time.time())
    start = now.replace(second=0, microsecond=0) + _dt.timedelta(minutes=1)
    day = start.date()
    for _ in range(366 * 5):
        if day.month in c["mon"] and _cron_day_ok(c, day):
            for h in sorted(c["hour"]):
                for m in sorted(c["minute"]):
                    t = _dt.datetime(day.year, day.month, day.day, h, m)
                    if t >= start:
                        return _time.mktime(t.timetuple())
        day += _dt.timedelta(days=1)
    return None


def cron_text(spec):
    """plain wording of a cron schedule."""
    s = spec.strip()
    if s == "@reboot":
        return "At system startup"
    try:
        c = parse_cron(s)
    except (ValueError, IndexError):
        return "On a schedule: " + s
    f = c["fields"]
    mi, hr = f[0], f[1]
    whole = not c["dom_r"] and not c["dow_r"] and f[3] == "*"
    if mi.isdigit() and hr == "*" and whole:
        return "Every hour" if int(mi) == 0 else "Every hour at %d minutes past" % int(mi)
    m = re.match(r"^\*/(\d+)$", mi)
    if (mi == "*" or m) and hr == "*" and whole:
        n = int(m.group(1)) if m else 1
        return "Every minute" if n == 1 else "Every %d minutes" % n
    m = re.match(r"^\*/(\d+)$", hr)
    if mi.isdigit() and m and whole:
        return "Every %d hours" % int(m.group(1))
    if not (mi.isdigit() and hr.isdigit()):
        return "On a schedule: " + s
    clock = _clock(int(hr), int(mi))
    if whole:
        return "At %s every day" % clock
    if c["dow_r"] and not c["dom_r"] and f[3] == "*":
        days = sorted((d - 1) % 7 for d in c["dow"])      # Monday = 0
        if len(days) == 7:
            return "At %s every day" % clock
        return "At %s every %s of every week" % (clock, day_list(days))
    if c["dom_r"] and not c["dow_r"]:
        months = "every month" if f[3] == "*" else ", ".join(MONTHS[i - 1] for i in sorted(c["mon"]))
        return "At %s on day %s of %s" % (clock, ", ".join(str(v) for v in sorted(c["dom"])), months)
    return "On a schedule: " + s


# ------------------------------------------------------------------ calendar building (wizard)
def build_calendar(kind, hour, minute, second=0, days=(), months=(), monthdays=(), last_day=False,
                   date=None):
    """The OnCalendar expression of a wizard trigger.

    kind: 'daily' | 'weekly' (days = weekday numbers, Monday = 0) | 'monthly' (months 1-12,
    empty = every month; monthdays 1-31 and/or last_day) | 'once' (date = (y, m, d))."""
    tm = "%02d:%02d:%02d" % (hour, minute, second)
    if kind == "daily":
        return "*-*-* " + tm
    if kind == "weekly":
        if not days:
            raise ValueError("choose at least one day of the week")
        return ",".join(DAY_ABBR[d] for d in sorted(set(days))) + " *-*-* " + tm
    if kind == "monthly":
        mo = "*" if not months or len(set(months)) == 12 else ",".join("%02d" % m for m in sorted(set(months)))
        out = []
        if monthdays:
            out.append("*-%s-%s %s" % (mo, ",".join("%02d" % d for d in sorted(set(monthdays))), tm))
        if last_day:
            out.append("*-%s~01 %s" % (mo, tm))
        if not out:
            raise ValueError("choose at least one day of the month")
        return out
    if kind == "once":
        y, m, d = date
        return "%04d-%02d-%02d %s" % (y, m, d, tm)
    raise ValueError(kind)
