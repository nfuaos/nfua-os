"""Numbers, sizes, dates and times as the user chose to read them (standard library only).

House rule: an app never hard-codes a number or date format and never changes the process
locale to get one. It formats through this module, which follows the shell-wide regional
format the user sets on the Region page of Settings (contract: REGION.md in this project,
<apps>/notes/region-format.md):

    ~/.config/nfua/shell/region.json      {"numbers": "en_US", "dates": "system"}

Each value is a locale name as `locale -a` lists it, without the encoding (en_US, en_GB,
uk_UA), or "system" = the session's LC_NUMERIC / LC_TIME. No file = "system" for both.

    from nfua_common import fmt
    fmt.num(1234567)            '1,234,567'        (uk_UA: '1 234 567')
    fmt.num(1053.8)             '1,053.8'          fmt.num(4, 2)  '4.00'   (uk_UA: '4,00')
    fmt.size(1213486160)        '1.13 GB'          three digits, cut off, never rounded up
    fmt.size_kb(1263616)        '1,234 KB'         the Size column: whole KB, rounded up
    fmt.byte_count(1263616)     '1,263,616 bytes'
    fmt.rate(1536000)           '1.46 MB/s'        fmt.rate(1536000, bits=True)  '12.3 Mbps'
    fmt.percent(45.2)           '45%'              fmt.percent(0.452, 1, ratio=True)  '45.2%'
    fmt.date(t)                 '11/15/2026'       fmt.date(t, long=True)  'Sunday, November 15, 2026'
    fmt.time(t)                 '2:05 PM'          fmt.time(t, long=True)  '2:05:09 PM'
    fmt.datetime(t)             '11/15/2026 2:05 PM'
    fmt.region()                {'numbers': 'en_US', 'dates': 'uk_UA', 'settings': {...}, 'file': ...}
    fmt.Region("uk_UA", "uk_UA").num(1234.5)       a fixed format (the Settings page's samples)

`t` is None (now), seconds since 1970, a time.struct_time, or a datetime / date object.

The file is looked at on every call (one stat) and read again when it changed, so a running
app follows a change at its next refresh. `fmt.on_change(callback)` calls back at once (Qt or
GLib main loop). Only the Settings app writes the file: `fmt.set_region(...)`.

How the format of a locale is found: its data is read ONCE per name from `locale -k
LC_NUMERIC LC_TIME` run as a short child with LC_ALL=<name>; `setlocale` is never called, so
the process locale (and with it Qt's and Python's own parsing) is left alone. A small table
for en_US, en_GB, uk_UA and C stands in when that program cannot be run.

Tests: the harnesses of nfua_common.testing pin `NFUA_SHELL_REGION=en_US:en_US` (numbers:dates)
so a suite's texts do not depend on the machine; `$NFUA_SHELL_REGION_FILE` names another file.

What must not be used for anything on screen: `locale.format_string`, the `n` format type,
`time.strftime("%x %X %c %a %b")`, `QLocale()` / `QLocale.system()` `.toString(...)`,
`QLocale.setDefault`, and a spin box left on its default locale (for those:
`nfua_common.qt.widgets.region_numbers(widget)`).
"""

import datetime as _dt
import json
import os
import subprocess
import time as _time
from nfua_common import legacy

UNITS = ("bytes", "KB", "MB", "GB", "TB", "PB")
BIT_UNITS = ("Kbps", "Mbps", "Gbps", "Tbps")
APP = "shell"                          # nfua_common.paths app folder of the shell-wide files
FILE_NAME = "region.json"
ENV_FILE = "NFUA_SHELL_REGION_FILE"      # another file (tests of the Settings page)
ENV_PIN = "NFUA_SHELL_REGION"            # "en_US" or "en_US:uk_UA" (numbers:dates[:clock[:week_start]]): no file is read
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")     # first_weekday() 0..6
CLOCKS = ("system", "12", "24")           # 0.2.7: the clock setting (12 h / 24 h / as the dates region writes it)
WEEK_STARTS = ("system",) + WEEKDAYS      # 0.2.7: the first day of the week ("system" = the dates region's)
UNIT_SYSTEMS = ("", "metric", "us")        # 0.2.23: units ("" = the numbers format's own measurement)
EXTRA_KEYS = ("date_short", "date_long", "decimal", "group", "units", "country")   # 0.2.23 region.json keys

_EN = {"day": "Sunday;Monday;Tuesday;Wednesday;Thursday;Friday;Saturday",
       "abday": "Sun;Mon;Tue;Wed;Thu;Fri;Sat",
       "mon": "January;February;March;April;May;June;July;August;September;October;November;December",
       "abmon": "Jan;Feb;Mar;Apr;May;Jun;Jul;Aug;Sep;Oct;Nov;Dec"}
BUILTIN = {      # what `locale -k` says, for when it cannot be asked
    "C": dict(_EN, decimal_point=".", thousands_sep="", grouping="-1", d_fmt="%m/%d/%y", t_fmt="%H:%M:%S",
              am_pm="AM;PM", first_weekday="1", week="7;19971130;4", measurement="1"),
    "en_US": dict(_EN, decimal_point=".", thousands_sep=",", grouping="3", d_fmt="%m/%d/%Y", t_fmt="%r",
                  am_pm="AM;PM", first_weekday="1", week="7;19971130;1", measurement="2"),
    "en_GB": dict(_EN, decimal_point=".", thousands_sep=",", grouping="3", d_fmt="%d/%m/%y", t_fmt="%T",
                  am_pm="am;pm", first_weekday="2", week="7;19971130;4", measurement="1"),
    "uk_UA": dict(decimal_point=",", thousands_sep=" ", grouping="3", d_fmt="%d.%m.%y", t_fmt="%T", am_pm=";",
                  first_weekday="2", week="7;19971130;1",
                  day="неділя;понеділок;вівторок;середа;четвер;п'ятниця;субота", abday="нд;пн;вт;ср;чт;пт;сб",
                  mon="січня;лютого;березня;квітня;травня;червня;липня;серпня;вересня;жовтня;листопада;грудня",
                  alt_mon="січень;лютий;березень;квітень;травень;червень;липень;серпень;вересень;жовтень;листопад;грудень",
                  abmon="січ;лют;бер;кві;тра;чер;лип;сер;вер;жов;лис;гру"),
}
LONG_DATE = {"uk": "%-d %B %Y р."}       # by language, where the general rule is not what is written

_cache = {"installed": None, "data": {}, "sig": False, "settings": None, "pin": None, "region": None}
_watch = {"callbacks": [], "impl": None, "path": None}


# ------------------------------------------------------------------------------ locale data
def _installed():
    """{name without encoding: name to give LC_ALL}, UTF-8 locales only, from `locale -a`."""
    if _cache["installed"] is None:
        found = {}
        try:
            out = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=5,
                                 env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C"}).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        for line in out.split():
            name, _, enc = line.partition(".")
            if enc.lower().replace("-", "") == "utf8" and "@" not in line and name not in ("C", "POSIX"):
                found[name] = line
        _cache["installed"] = found
    return _cache["installed"]


def locales():
    """The names that can be chosen: installed UTF-8 locales, without the encoding, sorted."""
    return sorted(_installed())


def _data(name):
    """The `locale -k` keys of a locale name, as text values. None when it is not known."""
    if name in _cache["data"]:
        return _cache["data"][name]
    data = None
    full = "C.UTF-8" if name == "C" else _installed().get(name)
    if full:
        try:
            r = subprocess.run(["locale", "-k", "LC_NUMERIC", "LC_TIME", "LC_MEASUREMENT"], capture_output=True, timeout=5,
                               env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": full})
            got = {}
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                k, sep, v = line.partition("=")
                if sep:
                    got[k] = v[1:-1] if len(v) >= 2 and v[0] == v[-1] == '"' else v
            if "decimal_point" in got and "d_fmt" in got:
                data = got
        except (OSError, subprocess.SubprocessError):
            data = None
    if data is None:
        data = BUILTIN.get(name)
    _cache["data"][name] = data
    return data


def _session_name(category, env=None):
    """The session's locale for LC_NUMERIC / LC_TIME, without encoding: 'uk_UA', or 'C'."""
    e = os.environ if env is None else env
    v = e.get("LC_ALL") or e.get(category) or e.get("LANG") or "C"
    v = v.partition(".")[0].partition("@")[0]
    return "C" if v in ("", "POSIX", "C") else v


def _resolve(setting, category):
    """A setting ('system', a name, or anything else) -> a name whose data is known."""
    for name in (setting if setting != "system" else None, _session_name(category), "C"):
        if name and isinstance(name, str) and _data(name) is not None:
            return name
    return "C"


# ------------------------------------------------------------------------------ one format
def extra_problem(key, value):
    """Why VALUE is not allowed for the 0.2.23 key KEY (a sentence), or "" when it is ("" is always
    allowed: the format's own)."""
    if value in ("", None):
        return ""
    if not isinstance(value, str):
        return "%s must be text" % key
    if key in ("decimal", "group"):
        if len(value) != 1:
            return "%s must be one character, not %r" % (key, value)
        if value.isalnum() or value in "%-+\n\t":
            return "%s cannot be a letter, digit or %r" % (key, value)
        if key == "decimal" and value.isspace():
            return "decimal cannot be a space"
        return ""
    if key in ("date_short", "date_long"):
        if "%" not in value or len(value) > 64 or "\n" in value:
            return "%s must be a strftime pattern (with %% fields, at most 64 characters), not %r" % (key, value)
        return ""
    if key == "units":
        return "" if value in UNIT_SYSTEMS else "units must be one of metric, us or '', not %r" % (value,)
    if key == "country":
        return "" if (len(value) == 2 and value.isalpha() and value.isascii() and value.isupper()) else \
            "country must be an ISO 3166 code such as UA, not %r" % (value,)
    return "unknown key %s" % key


class Region:
    """One fixed regional format: `Region("uk_UA", "en_GB").num(1234.5)`. The module's own
    functions use the one the region file names; the Settings page uses this class for its
    sample block."""

    def __init__(self, numbers="system", dates="system", clock="system", week_start="system",
                 date_short="", date_long="", decimal="", group="", units="", country=""):
        clock = clock if clock in CLOCKS else "system"
        week_start = week_start if week_start in WEEK_STARTS else "system"
        extra = {"date_short": date_short, "date_long": date_long, "decimal": decimal, "group": group,
                 "units": units, "country": country}
        for k, v in list(extra.items()):                                 # 0.2.23: a bad value = the format's own
            if extra_problem(k, v):
                extra[k] = ""
        if extra["decimal"] and extra["decimal"] == extra["group"]:
            extra["group"] = ""
        self.settings = dict({"numbers": numbers, "dates": dates, "clock": clock, "week_start": week_start},
                             **{k: v for k, v in extra.items() if v})        # 0.2.23 keys only when set
        self.numbers = _resolve(numbers, "LC_NUMERIC")
        self.dates = _resolve(dates, "LC_TIME")
        n, d = _data(self.numbers), _data(self.dates)
        self.decimal = n.get("decimal_point") or "."
        # U+202F (narrow no-break space, glibc's Ukrainian, French...) is missing in the hard-pixel
        # UI fonts: the plain no-break space is what the classic desktop writes there
        self.group = (n.get("thousands_sep") or "").replace(" ", " ")
        self.grouping = []
        for part in (n.get("grouping") or "").split(";"):
            try:
                v = int(part)
            except ValueError:
                break
            if v <= 0 or v >= 127:
                break
            self.grouping.append(v)
        if not self.group:
            self.grouping = []
        if extra["decimal"]:                                              # 0.2.23: the user's own separators
            self.decimal = extra["decimal"]
        if extra["group"]:
            self.group = extra["group"].replace("\u202f", "\u00a0")
            self.grouping = self.grouping or [3]
        if self.group == self.decimal:
            self.group, self.grouping = "", []
        measurement = (n.get("measurement") or "1").strip()
        self.units = extra["units"] or ("us" if measurement == "2" else "metric")
        self.country = extra["country"]
        self._plain = self.decimal == "." and self.group == "," and self.grouping == [3]
        self.days = (d.get("day") or _EN["day"]).split(";")
        self.days_short = (d.get("abday") or _EN["abday"]).split(";")
        self.months = (d.get("mon") or _EN["mon"]).split(";")
        self.months_alone = (d.get("alt_mon") or d.get("mon") or _EN["mon"]).split(";")
        self.months_short = (d.get("abmon") or _EN["abmon"]).split(";")
        am_pm = (d.get("am_pm") or ";").split(";")
        t_fmt = d.get("t_fmt") or "%T"
        self.twelve_hour = bool(am_pm[0]) and (t_fmt == "%r" or any(x in t_fmt for x in ("%I", "%l", "%p", "%P")))
        if clock != "system":                                            # 0.2.7: the user's own choice
            self.twelve_hour = clock == "12"
        self.am_pm = ((am_pm + ["", ""])[:2] if am_pm[0] and am_pm[1:2] and am_pm[1] else ["AM", "PM"]) \
            if self.twelve_hour else ["", ""]
        d_fmt = (d.get("d_fmt") or "%Y-%m-%d").replace("%y", "%Y")        # four-digit year, as the classic desktop shows it
        self.patterns = {
            "date": d_fmt,
            "date_long": LONG_DATE.get(self.dates.partition("_")[0]) or
                         ("%A, %B %-d, %Y" if d_fmt.lstrip("%-_0EO").startswith("m") else "%-d %B %Y"),
            "time": "%-I:%M %p" if self.twelve_hour else "%H:%M",
            "time_long": "%-I:%M:%S %p" if self.twelve_hour else "%H:%M:%S",
        }
        if extra["date_short"]:                                           # 0.2.23
            self.patterns["date"] = extra["date_short"]
        if extra["date_long"]:
            self.patterns["date_long"] = extra["date_long"]
        try:
            first, base = int(d.get("first_weekday") or 2), (d.get("week") or "7;19971130;1").split(";")[1]
        except (ValueError, IndexError):
            first, base = 2, "19971130"
        self.first_weekday = (first - (1 if base == "19971201" else 2)) % 7      # 0 = Monday ... 6 = Sunday
        if week_start != "system":                                       # 0.2.7: the user's own choice
            self.first_weekday = WEEKDAYS.index(week_start)

    # ---- numbers
    def _dress(self, s, group=True):
        """ASCII digits ('-1234567.50') -> the region's form."""
        if self._plain and not group:
            return s
        sign = "-" if s.startswith("-") else ""
        whole, dot, frac = s.lstrip("-").partition(".")
        if group and self.grouping and len(whole) > self.grouping[0]:
            parts, sizes, i = [], list(self.grouping), 0
            while whole:
                n = sizes[min(i, len(sizes) - 1)]
                parts.append(whole[-n:])
                whole = whole[:-n]
                i += 1
            whole = self.group.join(reversed(parts))
        return sign + whole + (self.decimal + frac if dot else "")

    def num(self, value, decimals=None, group=True, max_decimals=2):
        """A number in the region's form (group=True: with the thousands mark).

        decimals=None: whole numbers as they are; other numbers rounded to `max_decimals`
        places with trailing zeros dropped (1053.8 -> '1,053.8', 2.0 -> '2'). decimals=N:
        exactly N places. None -> ''. Not a finite number: its text ('inf', 'nan')."""
        if value is None:
            return ""
        if isinstance(value, bool):
            value = int(value)
        if decimals is None and isinstance(value, int):
            return self._dress(str(value), group)
        try:
            v = float(value)
        except (TypeError, ValueError):
            return str(value)
        if v != v or v in (float("inf"), float("-inf")):
            return str(v)
        if decimals is not None:
            s = "%.*f" % (max(0, int(decimals)), v)
        else:
            s = "%.*f" % (max(0, int(max_decimals)), v)
            if "." in s:
                s = s.rstrip("0").rstrip(".")
        if s.startswith("-") and not s.strip("-0."):
            s = s[1:]                                    # no '-0'
        return self._dress(s, group)

    def _three_digits(self, n, div):
        h = n * 100 // div                               # hundredths, whole-number arithmetic
        if h >= 10000:
            return self._dress(str(h // 100))
        if h >= 1000:
            return self._dress("%d.%d" % (h // 100, h % 100 // 10))
        return self._dress("%d.%02d" % (h // 100, h % 100))

    def size(self, n, units=UNITS, step=1024):
        """A byte count the classic desktop way: '0 bytes', '1.00 KB', '14.9 GB', '662 GB', '0.97 MB'
        (three significant digits, cut off; the unit changes at 1,000). None -> ''."""
        if n is None:
            return ""
        n = int(n)
        if n < 0:
            return "-" + self.size(-n, units, step)
        if n < step:
            return "%d %s" % (n, units[0])
        div = step
        for unit in units[1:]:
            if n < 1000 * div or unit == units[-1]:
                return "%s %s" % (self._three_digits(n, div), unit)
            div *= step

    def size_kb(self, n):
        """The Size column of a file list: whole KB, rounded up, grouped: '1,234 KB'."""
        return "" if n is None else self._dress(str((int(n) + 1023) // 1024)) + " KB"

    def byte_count(self, n):
        """'1,263,616 bytes' (the long form in a Properties box)."""
        return "" if n is None else self._dress(str(int(n))) + " bytes"

    def rate(self, per_second, bits=False):
        """A transfer speed. Bytes (default): the size form plus '/s'. bits=True: the value is
        still BYTES per second and is shown in bits the Task Manager way, decimal units from
        Kbps up, one decimal below 100 ('0 Kbps', '8.5 Kbps', '104 Mbps')."""
        if per_second is None:
            return ""
        if not bits:
            return self.size(per_second) + "/s"
        v = max(0.0, float(per_second)) * 8 / 1000
        for unit in BIT_UNITS:
            if v < 999.5 or unit == BIT_UNITS[-1]:
                if v == 0:
                    return "0 " + unit
                return "%s %s" % (self.num(v, 1 if v < 99.95 else 0), unit)
            v /= 1000

    def temperature(self, celsius, decimals=0):
        """A temperature in the region's units (0.2.23): '21 °C', or '70 °F' with units "us".
        None -> ''."""
        if celsius is None:
            return ""
        v = float(celsius)
        if self.units == "us":
            return "%s °F" % self.num(v * 9 / 5 + 32, decimals)
        return "%s °C" % self.num(v, decimals)

    def percent(self, value, decimals=0, ratio=False):
        """'45%' (no space, the classic desktop way). ratio=True: `value` is 0..1."""
        if value is None:
            return ""
        return self.num(float(value) * (100 if ratio else 1), decimals) + "%"

    # ---- dates and times
    def strftime(self, pattern, t=None):
        """`pattern` (strftime letters, also glibc's %-d %_d %e %l %P %OB) filled in with the
        region's names. For an app's own special form; the ready forms are date / time."""
        tm = _struct(t)
        out, i, n = [], 0, len(pattern)
        while i < n:
            ch = pattern[i]
            i += 1
            if ch != "%" or i >= n:
                out.append(ch)
                continue
            flag = ""
            while i < n and pattern[i] in "-_0^#":
                flag = pattern[i]
                i += 1
            alt = ""
            if i < n and pattern[i] in "EO" and i + 1 < n:
                alt = pattern[i]
                i += 1
            c = pattern[i] if i < n else "%"
            i += 1
            out.append(self._field(c, flag, alt, tm))
        return "".join(out)

    def _field(self, c, flag, alt, tm):
        def two(v, pad="0"):
            if flag == "-":
                return str(v)
            return ("%2d" if (flag or pad) == "_" else "%02d") % v
        h12 = tm.tm_hour % 12 or 12
        if c == "d":
            return two(tm.tm_mday)
        if c == "e":
            return two(tm.tm_mday, "_")
        if c == "m":
            return two(tm.tm_mon)
        if c == "Y":
            return str(tm.tm_year)
        if c == "y":
            return "%02d" % (tm.tm_year % 100)
        if c == "C":
            return "%02d" % (tm.tm_year // 100)
        if c == "H":
            return two(tm.tm_hour)
        if c == "k":
            return two(tm.tm_hour, "_")
        if c == "I":
            return two(h12)
        if c == "l":
            return two(h12, "_")
        if c == "M":
            return two(tm.tm_min)
        if c == "S":
            return two(min(tm.tm_sec, 59))
        if c == "p":
            return self.am_pm[tm.tm_hour >= 12]
        if c == "P":
            return self.am_pm[tm.tm_hour >= 12].lower()
        if c == "A":
            return self.days[(tm.tm_wday + 1) % 7]
        if c == "a":
            return self.days_short[(tm.tm_wday + 1) % 7]
        if c == "B":
            return (self.months_alone if alt == "O" else self.months)[tm.tm_mon - 1]
        if c in "bh":
            return self.months_short[tm.tm_mon - 1]
        if c == "j":
            return "%03d" % tm.tm_yday
        if c == "u":
            return str(tm.tm_wday + 1)
        if c == "w":
            return str((tm.tm_wday + 1) % 7)
        if c == "Z":
            return tm.tm_zone or ""
        if c == "z":
            off = tm.tm_gmtoff or 0
            return "%s%02d%02d" % ("-" if off < 0 else "+", abs(off) // 3600, abs(off) % 3600 // 60)
        if c == "n":
            return "\n"
        if c == "t":
            return "\t"
        if c == "%":
            return "%"
        nested = {"T": "%H:%M:%S", "R": "%H:%M", "D": "%m/%d/%y", "F": "%Y-%m-%d", "r": "%I:%M:%S %p",
                  "x": self.patterns["date"], "X": self.patterns["time_long"],
                  "c": self.patterns["date"] + " " + self.patterns["time_long"]}.get(c)
        return self.strftime(nested, tm) if nested else "%" + c

    def date(self, t=None, long=False):
        """Short date ('11/15/2026', '15.11.2026') or long=True ('Sunday, November 15, 2026',
        '15 листопада 2026 р.')."""
        return self.strftime(self.patterns["date_long" if long else "date"], t)

    def time(self, t=None, long=False):
        """Short time ('2:05 PM', '14:05') or long=True, with seconds ('2:05:09 PM')."""
        return self.strftime(self.patterns["time_long" if long else "time"], t).strip()

    def datetime(self, t=None, long=False):
        """Date, a space, time; long=True: long date and the time with seconds."""
        tm = _struct(t)
        return self.date(tm, long) + " " + self.time(tm, long)

    def describe(self):
        """Everything another program needs to format the same way (see REGION.md)."""
        return {"numbers": self.numbers, "dates": self.dates, "settings": dict(self.settings),
                "decimal": self.decimal, "group": self.group, "grouping": list(self.grouping),
                "patterns": dict(self.patterns), "twelve_hour": self.twelve_hour, "am_pm": list(self.am_pm),
                "first_weekday": self.first_weekday, "units": self.units, "country": self.country, "days": self.days, "days_short": self.days_short,
                "months": self.months, "months_alone": self.months_alone, "months_short": self.months_short}


def _struct(t):
    if t is None:
        return _time.localtime()
    if isinstance(t, _time.struct_time):
        return t
    if isinstance(t, _dt.datetime):
        return _time.localtime(t.timestamp()) if t.tzinfo else t.timetuple()
    if isinstance(t, _dt.date):
        return t.timetuple()
    return _time.localtime(float(t))


# ------------------------------------------------------------------------------ the shell-wide setting
def region_file():
    """Where the setting lives: `$NFUA_SHELL_REGION_FILE`, else
    `$XDG_CONFIG_HOME/nfua/shell/region.json` (normally ~/.config/nfua/shell/region.json; see
    nfua_common.paths for the old folder during the move)."""
    from nfua_common import paths
    return legacy.getenv(ENV_FILE) or paths.shell_file(FILE_NAME)


def _signature(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino, p)
    except OSError:
        return (None, p)


def _read_settings(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    names = tuple(d.get(k) if isinstance(d.get(k), str) and d.get(k) else "system" for k in ("numbers", "dates"))
    clock = d.get("clock") if d.get("clock") in CLOCKS else "system"
    week = d.get("week_start") if d.get("week_start") in WEEK_STARTS else "system"
    extra = tuple(d.get(k) if isinstance(d.get(k), str) and not extra_problem(k, d.get(k)) else "" for k in EXTRA_KEYS)
    return names + (clock, week) + extra


def current():
    """The Region now in force (cached; the file is stat'ed on every call)."""
    pin = legacy.getenv(ENV_PIN)
    if pin:
        if pin != _cache["pin"] or _cache["region"] is None:
            parts = pin.split(":") + ["", "", ""]
            numbers, dates, clock, week = parts[0], parts[1] or parts[0], parts[2] or "system", parts[3] or "system"
            _cache.update(pin=pin, sig=False, region=Region(numbers, dates, clock, week))
        return _cache["region"]
    sig = _signature(region_file())
    if sig != _cache["sig"] or _cache["pin"] or _cache["region"] is None:
        settings = _read_settings(region_file())
        system = (_session_name("LC_NUMERIC"), _session_name("LC_TIME"))
        _cache.update(pin=None, sig=sig, settings=(settings, system), region=Region(*settings))
    elif "system" in _cache["settings"][0][:2] and \
            _cache["settings"][1] != (_session_name("LC_NUMERIC"), _session_name("LC_TIME")):
        _cache.update(sig=False)                         # the environment was changed in this process
        return current()
    return _cache["region"]


def region():
    """{"numbers": name in force, "dates": name in force, "clock": "12" | "24" in force,
    "week_start": "monday" ... "sunday" (the first day in force), "settings": {"numbers", "dates",
    "clock", "week_start": as written}, "file": path, "pinned": bool}. A written name that is not
    installed falls back to the session's, then to C: compare with "settings" to see it."""
    r = current()
    return {"numbers": r.numbers, "dates": r.dates, "clock": "12" if r.twelve_hour else "24",
            "week_start": WEEKDAYS[r.first_weekday], "decimal": r.decimal, "group": r.group,
            "date_short": r.patterns["date"], "date_long": r.patterns["date_long"], "units": r.units,
            "country": r.country, "settings": dict(r.settings), "file": region_file(),
            "pinned": bool(legacy.getenv(ENV_PIN))}



def set_region(numbers=None, dates=None, clock=None, week_start=None, date_short=None, date_long=None,
               decimal=None, group=None, units=None, country=None):
    """FOR THE SETTINGS APP'S REGION / DATE & TIME PAGES ONLY: write the choice ("system" or a
    name from `fmt.locales()`; clock one of CLOCKS, week_start one of WEEK_STARTS (0.2.7)); None
    leaves that value alone. Atomic, other keys of the file are kept. ValueError for a name that
    is not installed or a clock / week_start value that is not offered. Returns the new `region()`."""
    from nfua_common import config
    changes = {}
    extras = {"date_short": date_short, "date_long": date_long, "decimal": decimal, "group": group,
              "units": units, "country": country}
    if isinstance(country, str) and len(country) == 2:
        extras["country"] = country.upper()
    for key in EXTRA_KEYS:                                               # 0.2.23
        value = extras[key]
        if value is None:
            continue
        why = extra_problem(key, value)
        if why:
            raise ValueError("fmt.set_region: " + why)
        changes[key] = value
    dec = changes.get("decimal", current().settings.get("decimal", ""))       # (the 0.2.23 keys are in
    grp = changes.get("group", current().settings.get("group", ""))          # .settings only when set)
    if dec and dec == grp:
        raise ValueError("fmt.set_region: the decimal and group separators cannot be the same (%r)" % dec)
    for key, value, allowed in (("clock", clock, CLOCKS), ("week_start", week_start, WEEK_STARTS)):
        if value is None:
            continue
        if value not in allowed:
            raise ValueError("fmt.set_region: %s must be one of %s, not %r" % (key, ", ".join(allowed), value))
        changes[key] = value
    for key, value in (("numbers", numbers), ("dates", dates)):
        if value is None:
            continue
        if value != "system" and value not in _installed():
            raise ValueError("fmt.set_region: %r is not 'system' or an installed locale (%s)" %
                             (value, ", ".join(locales()) or "none found"))
        changes[key] = value
    if changes:
        p = region_file()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        config.merge_write(p, changes, indent=2, replace_broken=True)
        _cache["sig"] = False
    return region()


def num(value, decimals=None, group=True, max_decimals=2):
    return current().num(value, decimals, group, max_decimals)


def size(n, units=UNITS, step=1024):
    return current().size(n, units, step)


def size_kb(n):
    return current().size_kb(n)


def byte_count(n):
    return current().byte_count(n)


def rate(per_second, bits=False):
    return current().rate(per_second, bits)


def temperature(celsius, decimals=0):
    """A temperature in the region's units: '21 °C' or, with units "us", '70 °F' (0.2.23)."""
    return current().temperature(celsius, decimals)


def units():
    """"metric" or "us": the units in force (the region file's choice, else the numbers format's)."""
    return current().units


def percent(value, decimals=0, ratio=False):
    return current().percent(value, decimals, ratio)


def date(t=None, long=False):
    return current().date(t, long)


def time(t=None, long=False):
    return current().time(t, long)


def datetime(t=None, long=False):
    return current().datetime(t, long)


def strftime(pattern, t=None):
    return current().strftime(pattern, t)


def first_weekday():
    """0 = Monday ... 6 = Sunday: the user's week_start setting, else the dates region's (0.2.7)."""
    return current().first_weekday


def set_clock(value):
    """FOR THE SETTINGS APP ONLY: "system" | "12" | "24" (0.2.7). Returns the new region()."""
    return set_region(clock=value)


def set_week_start(value):
    """FOR THE SETTINGS APP ONLY: "system" | "monday" ... "sunday" (0.2.7). Returns the new region()."""
    return set_region(week_start=value)


def twelve_hour():
    """True when times are written with AM / PM: the user's clock setting, else the dates
    region's (0.2.7). A clock face or a time picker asks this; text goes through fmt.time()."""
    return current().twelve_hour


def am_pm():
    """["AM", "PM"] as the dates region writes them (empty strings on a 24 h clock)."""
    return list(current().am_pm)


for _f in (num, size, size_kb, byte_count, rate, percent, date, time, datetime, strftime):
    _f.__doc__ = getattr(Region, _f.__name__).__doc__


# ------------------------------------------------------------------------------ change notice
def on_change(callback):
    """Call `callback()` (no arguments, on the main loop) soon after the region file changed,
    so a window can redraw its numbers at once. Needs a running Qt application (PyQt6) or,
    without one, GLib (the GTK taskbar). The file watcher exists only while at least one
    callback is registered. Returns a function that removes this callback again
    (`fmt.off_change(callback)` does the same); nothing is called after it. 0.2.41: the same
    stop-safe watcher as `theme.on_change` (until 0.2.40 a stopped Qt watcher was only
    deleteLater'ed while its slots stayed connected: after gc.collect() a pending change ran on
    freed objects), and `fmt.rewatch()` after the file moved with the env variables."""
    if callback not in _watch["callbacks"]:
        _watch["callbacks"].append(callback)
    if _watch["impl"] is None:
        _watch["impl"] = _start_watch()
    elif _watch.get("path") != region_file():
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
    """Watch the folder of `region_file()` as it is NOW (after `$NFUA_SHELL_REGION_FILE` or
    `$XDG_CONFIG_HOME` changed while callbacks listen) and call the callbacks if the region file
    is another one or has changed (0.2.41). Does nothing while nobody listens. Returns the path
    watched, or None."""
    if _watch["impl"] is None:
        return None
    if _watch.get("path") != region_file():
        seen = _watch.get("seen")
        stop, _watch["impl"] = _watch["impl"], None
        stop()
        _watch["impl"] = _start_watch()
        _watch["seen"] = seen                            # so the move itself counts as a change
    _fire()
    return _watch["path"]


def _fire():
    seen = _watch.get("seen")
    now = (_signature(region_file()), legacy.getenv(ENV_PIN))
    if now == seen:
        return
    _watch["seen"] = now
    for cb in list(_watch["callbacks"]):
        try:
            cb()
        except Exception:
            import traceback
            traceback.print_exc()


def _start_watch():
    """Start watching the file's folder; returns the function that stops it (theme's watchers:
    signals blocked and disconnected, paths removed, then deleteLater; GLib: handler disconnected
    before the monitor is cancelled)."""
    import sys
    from nfua_common import theme
    p = region_file()
    folder = os.path.dirname(p)
    _watch["seen"] = (_signature(p), legacy.getenv(ENV_PIN))
    _watch["path"] = p
    qtcore = sys.modules.get("PyQt6.QtCore")
    if qtcore is not None and qtcore.QCoreApplication.instance() is not None:
        os.makedirs(folder, exist_ok=True)
        return theme._QtModeWatch(qtcore, p, folder, fire=_fire).stop
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib  # noqa: F401
    except (ImportError, ValueError):
        _watch["path"] = None
        raise RuntimeError("fmt.on_change needs a running Qt application or GLib") from None
    os.makedirs(folder, exist_ok=True)
    return theme._glib_watch(p, folder, _fire)
