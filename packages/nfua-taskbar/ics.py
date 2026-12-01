"""Reads iCalendar (.ics) text, e.g. Google Calendar's "Secret address in iCal format".
No GTK in here: parse(text) -> [Event], expand(events, first_day, last_day) -> {date: [occurrence]}.

Understood: timed and all-day events, time zones (TZID / UTC / floating), DURATION, repeating
events (RRULE with FREQ DAILY/WEEKLY/MONTHLY/YEARLY, INTERVAL, COUNT, UNTIL, BYDAY, BYMONTHDAY,
BYMONTH), EXDATE, changed single occurrences (RECURRENCE-ID) and cancelled events.
"""
import calendar
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
MAX_STEPS = 40000
PER_EVENT, PER_CALL = 0.03, 0.25        # seconds one repeating event / one expand() may take: this runs
                                        # on the taskbar's main loop, and calendars come from outside


class Event:
    __slots__ = ("uid", "title", "location", "start", "end", "allday", "tz", "rrule", "exdates",
                 "recurrence_id", "cancelled", "cal", "slow")

    def __init__(self):
        self.uid = self.title = self.location = self.cal = ""
        self.start = self.end = None      # naive wall-clock datetimes in the event's own zone
        self.allday = False
        self.tz = None                    # tzinfo of the wall clock; None = this PC's zone
        self.rrule = None
        self.exdates = set()
        self.recurrence_id = None
        self.cancelled = False
        self.slow = False                 # its repeat rule took too long once: left out from then on


def _text(value):
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value).strip()


def _split(line):
    """'NAME;PARAM=x:value' -> (NAME, {PARAM: x}, value). A ':' inside "quotes" is not the divider."""
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return "", {}, ""
    parts = re.findall(r'(?:[^;"]|"[^"]*")+', head)
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, value


def _zone(name):
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except Exception:                     # non-IANA zone names and the like: read as local time
        return None


def _when(value, params):
    """-> (naive datetime, allday, tzinfo or None)"""
    value = value.strip()
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z)?)?", value)
    if not m:
        raise ValueError("not a date: %r" % value)
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if m.group(4) is None:
        return datetime(y, mo, d), True, None
    dt = datetime(y, mo, d, int(m.group(4)), int(m.group(5)), int(m.group(6) or 0))
    return dt, False, (timezone.utc if m.group(7) else _zone(params.get("TZID")))


def _duration(value):
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not m:
        return timedelta(0)
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    td = timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)
    return -td if m.group(1) == "-" else td


def _to_wall(dt, tz_from, tz_to):
    """A naive wall time in one zone as the naive wall time of another (None = this PC's zone)."""
    if tz_from is tz_to:
        return dt
    aware = dt.replace(tzinfo=tz_from) if tz_from is not None else dt.astimezone()
    return (aware.astimezone(tz_to) if tz_to is not None else aware.astimezone()).replace(tzinfo=None)


def _rrule(value):
    r = {}
    for part in value.split(";"):
        k, _, v = part.partition("=")
        r[k.strip().upper()] = v.strip()
    if r.get("FREQ", "").upper() not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return None
    rule = {"freq": r["FREQ"].upper(), "interval": max(1, int(r.get("INTERVAL") or 1)),
            "count": int(r["COUNT"]) if r.get("COUNT", "").isdigit() else 0,
            "until": r.get("UNTIL") or "", "byday": [], "bymonthday": [], "bymonth": []}
    for item in filter(None, r.get("BYDAY", "").split(",")):
        m = re.fullmatch(r"([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)", item.strip().upper())
        if m:
            rule["byday"].append((int(m.group(1) or 0), WEEKDAYS[m.group(2)]))
    for key in ("bymonthday", "bymonth"):
        for item in filter(None, r.get(key.upper(), "").split(",")):
            try:
                rule[key].append(int(item))
            except ValueError:
                pass
    return rule


def parse(text, cal=""):
    """-> list of Event. Broken entries are skipped, never raised."""
    text = re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n"))
    events, ev, depth, raw = [], None, 0, {}
    for line in text.split("\n"):
        if not line:
            continue
        name, params, value = _split(line)
        if name == "BEGIN":
            if value.upper() == "VEVENT" and ev is None:
                ev, raw, depth = Event(), {}, 0
            elif ev is not None:
                depth += 1                # VALARM etc. inside the event: skipped
            continue
        if name == "END":
            if ev is not None and depth:
                depth -= 1
            elif ev is not None and value.upper() == "VEVENT":
                try:
                    _finish(ev, raw, cal)
                    events.append(ev)
                except Exception:
                    pass
                ev = None
            continue
        if name == "X-WR-CALNAME" and ev is None and not cal:
            cal = _text(value)
            continue
        if ev is None or depth:
            continue
        if name == "EXDATE":
            raw.setdefault("EXDATE", []).append((params, value))
        else:
            raw[name] = (params, value)
    return events


def _finish(ev, raw, cal):
    ev.cal = cal
    ev.uid = raw.get("UID", ({}, ""))[1].strip()
    ev.title = _text(raw.get("SUMMARY", ({}, ""))[1])[:300] or "(No title)"
    ev.location = _text(raw.get("LOCATION", ({}, ""))[1])[:300]
    ev.cancelled = raw.get("STATUS", ({}, ""))[1].strip().upper() == "CANCELLED"
    ev.start, ev.allday, ev.tz = _when(raw["DTSTART"][1], raw["DTSTART"][0])
    if "DTEND" in raw:
        end, _allday, tz = _when(raw["DTEND"][1], raw["DTEND"][0])
        ev.end = end if ev.allday else _to_wall(end, tz, ev.tz)
    elif "DURATION" in raw:
        ev.end = ev.start + _duration(raw["DURATION"][1])
    else:
        ev.end = ev.start + (timedelta(days=1) if ev.allday else timedelta(0))
    if ev.end < ev.start:
        ev.end = ev.start
    if ev.allday and ev.end == ev.start:
        ev.end = ev.start + timedelta(days=1)
    if "RRULE" in raw:
        ev.rrule = _rrule(raw["RRULE"][1])
        if ev.rrule and ev.rrule["until"]:
            try:
                until, allday, tz = _when(ev.rrule["until"], {})
                ev.rrule["until"] = (until + timedelta(days=1, seconds=-1) if allday
                                     else until if ev.allday else _to_wall(until, tz, ev.tz))
            except (ValueError, OverflowError):        # nonsense or year 9999: repeats without end
                ev.rrule["until"] = ""
    for params, value in raw.get("EXDATE", []):
        for one in value.split(","):
            try:
                dt, allday, tz = _when(one, params)
                ev.exdates.add(dt if (allday or ev.allday) else _to_wall(dt, tz, ev.tz))
            except (ValueError, OverflowError):
                pass
    if "RECURRENCE-ID" in raw:
        dt, allday, tz = _when(raw["RECURRENCE-ID"][1], raw["RECURRENCE-ID"][0])
        ev.recurrence_id = dt if allday else _to_wall(dt, tz, None)


# ---------------------------------------------------------------- repeating events
def _nth_weekday(year, month, nth, wd):
    days = [d for d in range(1, calendar.monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == wd]
    if nth == 0:
        return days
    try:
        return [days[nth - 1] if nth > 0 else days[nth]]
    except IndexError:
        return []


def _month_days(year, month, rule, start):
    last = calendar.monthrange(year, month)[1]
    if rule["byday"]:
        days = set()
        for nth, wd in rule["byday"]:
            days.update(_nth_weekday(year, month, nth, wd))
        if rule["bymonthday"]:
            days &= {d if d > 0 else last + 1 + d for d in rule["bymonthday"]}
        return sorted(days)
    if rule["bymonthday"]:
        return sorted({d if d > 0 else last + 1 + d for d in rule["bymonthday"] if 1 <= abs(d) <= last})
    return [start.day] if start.day <= last else []


def _starts(ev, not_before, not_after, deadline=float("inf")):
    """Start times (naive, event zone) of a repeating event, in order, up to not_after."""
    s, rule = ev.start, ev.rrule
    began = time.monotonic()
    if not rule:
        yield s
        return
    freq, step_by, count, until = rule["freq"], rule["interval"], rule["count"], rule["until"]
    t = s.time()
    first = 0
    if not count and not_before > s:      # no COUNT to keep: jump close to the wanted range
        gap = not_before - s
        if freq == "DAILY":
            first = gap.days // step_by
        elif freq == "WEEKLY":
            first = gap.days // (7 * step_by)
        elif freq == "MONTHLY":
            first = ((not_before.year - s.year) * 12 + not_before.month - s.month) // step_by
        else:
            first = (not_before.year - s.year) // step_by
        first = max(0, first - 1)
    week0 = s.date() - timedelta(days=s.weekday())
    made = 0
    for n in range(first, first + MAX_STEPS):
        if not n & 255 and time.monotonic() > deadline:        # a rule built to spin: give up on it
            if time.monotonic() - began > PER_EVENT:
                ev.slow = True
            return
        k = n * step_by
        if freq == "DAILY":
            d = s.date() + timedelta(days=k)
            cands = [d]
            if rule["byday"] and d.weekday() not in [wd for _n, wd in rule["byday"]]:
                cands = []
            if rule["bymonth"] and d.month not in rule["bymonth"]:
                cands = []
            period = d
        elif freq == "WEEKLY":
            period = week0 + timedelta(days=7 * k)
            wds = sorted({wd for _n, wd in rule["byday"]}) or [s.weekday()]
            cands = [period + timedelta(days=wd) for wd in wds]
        elif freq == "MONTHLY":
            m = s.month - 1 + k
            y, mo = s.year + m // 12, m % 12 + 1
            period = date(y, mo, 1)
            cands = [date(y, mo, d) for d in _month_days(y, mo, rule, s)]
        else:
            y = s.year + k
            if y > 9000:
                return
            period = date(y, 1, 1)
            cands = []
            for mo in sorted(rule["bymonth"]) or [s.month]:
                if rule["byday"] or rule["bymonthday"]:
                    cands += [date(y, mo, d) for d in _month_days(y, mo, rule, s)]
                elif s.day <= calendar.monthrange(y, mo)[1]:
                    cands.append(date(y, mo, s.day))
        if datetime.combine(period, datetime.min.time()) > not_after:
            return
        for d in cands:
            c = datetime.combine(d, t)
            if c < s:
                continue
            if (until and c > until) or c > not_after:
                return
            yield c
            made += 1
            if count and made >= count:
                return


def expand(events, first_day, last_day):
    """Everything that happens from first_day to last_day (dates, inclusive):
    {date: [{"title", "start", "end" (local naive datetimes), "allday", "location", "cal"}]},
    each day's list sorted: all-day first, then by start time."""
    lo = datetime.combine(first_day, datetime.min.time())
    hi = datetime.combine(last_day, datetime.max.time())
    replaced = {}
    for ev in events:
        if ev.recurrence_id is not None:
            replaced.setdefault(ev.uid, set()).add(ev.recurrence_id)
    out = {}
    deadline = time.monotonic() + PER_CALL
    for ev in events:
        try:
            _expand_one(ev, lo, hi, replaced, out, deadline)
        except Exception:
            pass
    for day in out.values():
        day.sort(key=lambda o: (not o["allday"], o["start"], o["title"].lower()))
    return out


def _expand_one(ev, lo, hi, replaced, out, deadline=float("inf")):
    if ev.cancelled or ev.slow:
        return
    length = ev.end - ev.start
    margin = length + timedelta(days=2)                 # zones can shift a start by up to a day
    skip = replaced.get(ev.uid, ()) if ev.recurrence_id is None else ()
    for s in _starts(ev, lo - margin, hi + margin, min(deadline, time.monotonic() + PER_EVENT)):
        if s in ev.exdates:
            continue
        if ev.allday:
            start, end = s, s + length
        else:
            start = _to_wall(s, ev.tz, None)
            end = _to_wall(s + length, ev.tz, None)
        if skip and start in skip:
            continue
        if end < lo or start > hi:
            continue
        day = max(start.date(), lo.date())
        while day <= hi.date():
            day_start = datetime.combine(day, datetime.min.time())
            if day > start.date() and end <= day_start:         # ends at midnight: not on this day
                break
            out.setdefault(day, []).append({"title": ev.title, "start": start, "end": end,
                                            "allday": ev.allday, "location": ev.location, "cal": ev.cal})
            day += timedelta(days=1)
