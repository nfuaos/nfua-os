"""Reading and writing lengths of time (standard library only).

parse("5m") = 300, parse("1:30") = 90, parse("1h20m") = 4800, parse("90s") = 90,
parse("5") = 300 (a bare number is minutes), parse("2.5 min") = 150, parse("1:02:03") = 3723.
"""
import math
import re

UNITS = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1}
MAX = 7 * 24 * 3600          # a week: longer is surely a typing slip
_PART = re.compile(r"(\d+(?:[.,]\d+)?)\s*([a-z]+)")


def parse(text):
    """Seconds (int) of TEXT, or ValueError with a reason."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        secs = float(text)
    else:
        t = str(text).strip().lower()
        if not t:
            raise ValueError("no length given")
        if re.fullmatch(r"\d+(?:[.,]\d+)?", t):
            secs = float(t.replace(",", ".")) * 60
        elif re.fullmatch(r"\d+(?::\d{1,2}){1,2}", t):
            parts = [int(p) for p in t.split(":")]
            if any(p >= 60 for p in parts[1:]):
                raise ValueError("minutes and seconds after a colon go up to 59")
            secs = 0
            for p in parts:
                secs = secs * 60 + p
        else:
            rest = t
            secs = 0.0
            seen = set()
            for m in _PART.finditer(t):
                unit = m.group(2)
                if unit not in UNITS:
                    raise ValueError("unknown unit %r (use h, m or s)" % unit)
                if UNITS[unit] in seen:
                    raise ValueError("a unit is given twice")
                seen.add(UNITS[unit])
                secs += float(m.group(1).replace(",", ".")) * UNITS[unit]
                rest = rest.replace(m.group(0), "", 1)
            if not seen or rest.strip(" ,and"):
                raise ValueError("not a length of time: %r (e.g. 5m, 1:30, 90s, 1h20m)" % str(text))
    secs = int(round(secs))
    if secs < 1:
        raise ValueError("the length must be at least one second")
    if secs > MAX:
        raise ValueError("the length must be at most a week")
    return secs


def clock_text(secs, up=True):
    """'4:59', '1:04:59'. up=True rounds up (a countdown shows 0:01 until the very end)."""
    s = max(0, int(math.ceil(secs - 1e-6)) if up else int(math.floor(secs + 1e-6)))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def stopwatch_text(secs):
    """'0:07.25', '12:00.00', '1:02:03.40' (hundredths, rounded down)."""
    cs = max(0, int(math.floor(secs * 100 + 1e-6)))
    s, cs = divmod(cs, 100)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return ("%d:%02d:%02d.%02d" % (h, m, s, cs)) if h else ("%d:%02d.%02d" % (m, s, cs))


def human(secs):
    """'5 min', '1 h 30 min', '90 s' -> '1 min 30 s' (for labels and notifications)."""
    s = int(round(secs))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    out = []
    if h:
        out.append("%d h" % h)
    if m:
        out.append("%d min" % m)
    if s or not out:
        out.append("%d s" % s)
    return " ".join(out)


def short(secs):
    """Preset button text: '1m', '25m', '1h30m', '45s'."""
    s = int(round(secs))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return "".join(("%dh" % h if h else "", "%dm" % m if m else "", "%ds" % s if s else "")) or "0s"
