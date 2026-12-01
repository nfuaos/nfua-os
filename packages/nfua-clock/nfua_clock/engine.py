"""The state of every timer, the stopwatch, the focus rounds and the alarms (standard library only).

Times are wall-clock seconds (`time.time()` of the injected clock), so a stored end time keeps
its meaning across a restart or a sign-out; a running item holds `ends_at`, a paused one `left`.
Nothing here waits or ticks: the holder asks `next_deadline()` and calls `due()` at that time.

State dict (also what is saved, `to_dict` / `from_dict`):
  timers    [{id, label, total, state: running|paused|idle|done, ends_at, left, done_at, missed, rung}]
  stopwatch {running, started_at, base, laps: [total seconds at each lap]}
  focus     {phase: idle|focus|short|long, round, state: running|paused|waiting|idle, ends_at, left,
             total, today: {date, count}}
  alarms    [{id, label, time: "HH:MM", days: [0..6] (empty = once), on, next}]
"""
import time as _time
import datetime as _dt

from . import durations

PHASE_NAMES = {"focus": "Focus", "short": "Short break", "long": "Long break"}
DEFAULT_FOCUS = {"focus_minutes": 25, "short_break_minutes": 5, "long_break_minutes": 15,
                 "rounds_before_long": 4, "focus_auto_start": False}
RING_KEEP = 15 * 60          # a finished timer keeps the holder alive this long unless dismissed


class Refused(Exception):
    """An action that cannot be done (unknown timer, nothing to pause...): the text says why."""


class SystemClock:
    def now(self):
        return _time.time()


class FakeClock:
    """For tests: time moves only when told."""

    def __init__(self, t=1_800_000_000.0):
        self.t = float(t)

    def now(self):
        return self.t

    def advance(self, secs):
        self.t += secs
        return self.t


class FileClock:
    """For tests across processes: the time is the number in a file (re-read each call)."""

    def __init__(self, path):
        self.path = path

    def now(self):
        try:
            with open(self.path) as f:
                return float(f.read().strip())
        except (OSError, ValueError):
            return _time.time()


def local_date(t):
    return _dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d")


def next_alarm(hhmm, days, after):
    """Wall time of the next HH:MM (local) strictly after `after`, on one of `days`
    (0 = Monday; empty = any day)."""
    h, m = (int(x) for x in hhmm.split(":"))
    base = _dt.datetime.fromtimestamp(after)
    for add in range(0, 9):
        d = (base + _dt.timedelta(days=add)).replace(hour=h, minute=m, second=0, microsecond=0)
        if d.timestamp() <= after:
            continue
        if days and d.weekday() not in days:
            continue
        return d.timestamp()
    raise ValueError("no day chosen")


def parse_hhmm(text):
    t = str(text).strip()
    try:
        h, m = t.split(":")
        h, m = int(h), int(m)
    except ValueError:
        raise ValueError("a time of day is HH:MM, e.g. 07:30") from None
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("a time of day is HH:MM between 00:00 and 23:59")
    return "%02d:%02d" % (h, m)


DAY_SETS = {"once": [], "daily": [0, 1, 2, 3, 4, 5, 6], "weekdays": [0, 1, 2, 3, 4], "weekends": [5, 6]}


def parse_days(text):
    if isinstance(text, list):
        days = sorted({int(d) for d in text})
    else:
        t = str(text or "once").strip().lower()
        if t in DAY_SETS:
            return list(DAY_SETS[t])
        names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        days = []
        for part in t.replace(" ", "").split(","):
            if part[:3] in names:
                days.append(names.index(part[:3]))
            elif part.isdigit():
                days.append(int(part))
            else:
                raise ValueError("days: once, daily, weekdays, weekends or mon,tue,...")
        days = sorted(set(days))
    if any(d < 0 or d > 6 for d in days):
        raise ValueError("days are 0 (Monday) to 6 (Sunday)")
    return days


class Engine:
    def __init__(self, clock=None, options=None, data=None):
        self.clock = clock or SystemClock()
        self.options = options or (lambda: dict(DEFAULT_FOCUS))
        self.timers = []
        self.stopwatch = {"running": False, "started_at": None, "base": 0.0, "laps": []}
        self.focus = {"phase": "idle", "round": 1, "state": "idle", "ends_at": None, "left": 0.0,
                      "total": 0.0, "today": {"date": "", "count": 0}}
        self.alarms = []
        self.next_id = 1
        if data:
            self.from_dict(data)

    # ---- saving ------------------------------------------------------------------------
    def to_dict(self):
        return {"version": 1, "next_id": self.next_id, "timers": [dict(t) for t in self.timers],
                "stopwatch": dict(self.stopwatch, laps=list(self.stopwatch["laps"])),
                "focus": dict(self.focus, today=dict(self.focus["today"])),
                "alarms": [dict(a, days=list(a["days"])) for a in self.alarms]}

    def from_dict(self, d):
        """Load a saved state; anything broken in it is dropped, never raised."""
        try:
            self.next_id = max(1, int(d.get("next_id", 1)))
        except (TypeError, ValueError):
            self.next_id = 1
        self.timers = []
        for t in d.get("timers") or []:
            try:
                tt = {"id": str(t["id"]), "label": str(t.get("label") or "Timer"),
                      "total": float(t["total"]), "state": t.get("state", "idle"),
                      "ends_at": float(t["ends_at"]) if t.get("ends_at") is not None else None,
                      "left": float(t.get("left") or 0.0),
                      "done_at": float(t["done_at"]) if t.get("done_at") is not None else None,
                      "missed": bool(t.get("missed")), "rung": bool(t.get("rung"))}
            except (KeyError, TypeError, ValueError):
                continue
            if tt["state"] not in ("running", "paused", "idle", "done"):
                continue
            if tt["state"] == "running" and tt["ends_at"] is None:
                continue
            self.timers.append(tt)
        sw = d.get("stopwatch") or {}
        try:
            self.stopwatch = {"running": bool(sw.get("running")) and sw.get("started_at") is not None,
                              "started_at": float(sw["started_at"]) if sw.get("started_at") is not None else None,
                              "base": float(sw.get("base") or 0.0),
                              "laps": [float(x) for x in sw.get("laps") or []]}
        except (TypeError, ValueError):
            pass
        f = d.get("focus") or {}
        try:
            fo = {"phase": f.get("phase", "idle"), "round": max(1, int(f.get("round", 1))),
                  "state": f.get("state", "idle"),
                  "ends_at": float(f["ends_at"]) if f.get("ends_at") is not None else None,
                  "left": float(f.get("left") or 0.0), "total": float(f.get("total") or 0.0),
                  "today": {"date": str((f.get("today") or {}).get("date", "")),
                            "count": int((f.get("today") or {}).get("count", 0))}}
            if fo["phase"] in ("idle",) + tuple(PHASE_NAMES) and \
                    fo["state"] in ("running", "paused", "waiting", "idle") and \
                    not (fo["state"] == "running" and fo["ends_at"] is None):
                self.focus = fo
        except (TypeError, ValueError):
            pass
        self.alarms = []
        for a in d.get("alarms") or []:
            try:
                self.alarms.append({"id": str(a["id"]), "label": str(a.get("label") or "Alarm"),
                                    "time": parse_hhmm(a["time"]), "days": parse_days(a.get("days") or []),
                                    "on": bool(a.get("on", True)),
                                    "next": float(a["next"]) if a.get("next") is not None else None})
            except (KeyError, TypeError, ValueError):
                continue

    def now(self):
        return self.clock.now()

    def _new_id(self, prefix):
        i = self.next_id
        self.next_id += 1
        return "%s%d" % (prefix, i)

    # ---- timers ------------------------------------------------------------------------
    def timer(self, ref):
        """A timer by id, else by label (case does not matter; the soonest running first)."""
        for t in self.timers:
            if t["id"] == ref:
                return t
        want = str(ref).strip().lower()
        hits = [t for t in self.timers if t["label"].lower() == want]
        if not hits:
            raise Refused("no timer called %r" % ref)
        return sorted(hits, key=self._order_key)[0]

    def _order_key(self, t):
        if t["state"] == "running":
            return (0, t["ends_at"])
        if t["state"] == "paused":
            return (1, t["left"])
        return (2, 0)

    def left(self, t, now=None):
        now = self.now() if now is None else now
        if t["state"] == "running":
            return max(0.0, t["ends_at"] - now)
        if t["state"] == "done":
            return 0.0
        return t["left"]

    def default_label(self, secs):
        base = "%s timer" % durations.human(secs)
        names = {t["label"] for t in self.timers}
        if base not in names:
            return base
        n = 2
        while "%s (%d)" % (base, n) in names:
            n += 1
        return "%s (%d)" % (base, n)

    def add_timer(self, secs, label=None, start=True):
        secs = durations.parse(secs)
        label = (label or "").strip()[:60] or self.default_label(secs)
        t = {"id": self._new_id("t"), "label": label, "total": float(secs),
             "state": "running" if start else "idle",
             "ends_at": self.now() + secs if start else None, "left": float(secs),
             "done_at": None, "missed": False, "rung": False}
        self.timers.append(t)
        return t

    def pause(self, ref):
        t = self.timer(ref)
        if t["state"] != "running":
            raise Refused("%s is not running" % t["label"])
        t["left"] = max(0.0, t["ends_at"] - self.now())
        t["ends_at"] = None
        t["state"] = "paused"
        return t

    def resume(self, ref):
        t = self.timer(ref)
        if t["state"] not in ("paused", "idle"):
            raise Refused("%s is not paused" % t["label"])
        t["ends_at"] = self.now() + max(1.0, t["left"])
        t["state"] = "running"
        return t

    def plus(self, ref, secs=60):
        t = self.timer(ref)
        if t["state"] == "running":
            t["ends_at"] += secs
            t["total"] += secs
        elif t["state"] in ("paused", "idle"):
            t["left"] += secs
            t["total"] += secs
        else:
            self._start_again(t, secs)
        return t

    def _start_again(self, t, secs):
        t.update(state="running", ends_at=self.now() + secs, left=float(secs), total=float(secs),
                 done_at=None, missed=False, rung=False)

    def reset(self, ref):
        t = self.timer(ref)
        t.update(state="idle", ends_at=None, left=t["total"], done_at=None, missed=False, rung=False)
        return t

    def restart(self, ref):
        t = self.timer(ref)
        self._start_again(t, t["total"])
        return t

    def snooze(self, ref, secs):
        t = self.timer(ref)
        self._start_again(t, secs)
        return t

    def dismiss(self, ref):
        """A finished timer is seen: it stays in the list (Restart) but no longer rings."""
        t = self.timer(ref)
        t["rung"] = True
        return t

    def remove(self, ref):
        t = self.timer(ref)
        self.timers.remove(t)
        return t

    def cancel(self, ref=None):
        """--cancel: by label / id; 'all'; 'focus'; none = the running timer that ends first."""
        if ref and str(ref).lower() == "all":
            gone = [t for t in self.timers if t["state"] in ("running", "paused")]
            for t in gone:
                self.timers.remove(t)
            stopped = self.focus["state"] != "idle"
            if stopped:
                self.focus_stop()
            if not gone and not stopped:
                raise Refused("nothing is running")
            return {"cancelled": [t["label"] for t in gone] + (["focus"] if stopped else [])}
        if ref and str(ref).lower() in ("focus", "pomodoro"):
            if self.focus["state"] == "idle":
                raise Refused("no focus round is running")
            self.focus_stop()
            return {"cancelled": ["focus"]}
        if ref:
            t = self.timer(ref)
            self.timers.remove(t)
            return {"cancelled": [t["label"]]}
        live = sorted((t for t in self.timers if t["state"] in ("running", "paused")), key=self._order_key)
        if not live:
            if self.focus["state"] != "idle":
                self.focus_stop()
                return {"cancelled": ["focus"]}
            raise Refused("no timer is running")
        self.timers.remove(live[0])
        return {"cancelled": [live[0]["label"]]}

    # ---- stopwatch ---------------------------------------------------------------------
    def sw_elapsed(self, now=None):
        sw = self.stopwatch
        now = self.now() if now is None else now
        return sw["base"] + (max(0.0, now - sw["started_at"]) if sw["running"] else 0.0)

    def sw(self, what):
        sw = self.stopwatch
        now = self.now()
        if what == "start":
            if not sw["running"]:
                sw.update(running=True, started_at=now)
        elif what == "stop":
            if sw["running"]:
                sw.update(base=self.sw_elapsed(now), running=False, started_at=None)
        elif what == "lap":
            if not sw["running"]:
                raise Refused("the stopwatch is not running")
            sw["laps"].append(self.sw_elapsed(now))
        elif what == "reset":
            sw.update(running=False, started_at=None, base=0.0, laps=[])
        elif what == "toggle":
            return self.sw("stop" if sw["running"] else "start")
        else:
            raise Refused("stopwatch: start, stop, lap or reset")
        return self.sw_status(now)

    def laps(self):
        """[(number, lap seconds, total seconds)] in order, plus the numbers of best and worst
        (None while fewer than two laps)."""
        out, prev = [], 0.0
        for i, tot in enumerate(self.stopwatch["laps"], 1):
            out.append((i, tot - prev, tot))
            prev = tot
        if len(out) < 2:
            return out, None, None
        best = min(out, key=lambda r: (r[1], r[0]))[0]
        worst = max(out, key=lambda r: (r[1], -r[0]))[0]
        return out, best, worst

    def laps_text(self):
        rows, best, worst = self.laps()
        lines = ["Lap\tLap time\tTotal"]
        for n, lap, tot in rows:
            mark = " (best)" if n == best else " (worst)" if n == worst else ""
            lines.append("%d\t%s\t%s%s" % (n, durations.stopwatch_text(lap), durations.stopwatch_text(tot), mark))
        return "\n".join(lines) + "\n"

    def sw_status(self, now=None):
        sw = self.stopwatch
        rows, best, worst = self.laps()
        return {"running": sw["running"], "elapsed": round(self.sw_elapsed(now), 3),
                "started_at": sw["started_at"], "base": sw["base"],
                "laps": [{"lap": n, "time": round(l, 3), "total": round(t, 3)} for n, l, t in rows],
                "best": best, "worst": worst}

    # ---- focus -------------------------------------------------------------------------
    def _fopt(self):
        o = dict(DEFAULT_FOCUS)
        o.update({k: v for k, v in (self.options() or {}).items() if k in DEFAULT_FOCUS})
        return o

    def phase_length(self, phase):
        o = self._fopt()
        return 60.0 * {"focus": o["focus_minutes"], "short": o["short_break_minutes"],
                       "long": o["long_break_minutes"]}[phase]

    def _today(self, now):
        d = local_date(now)
        if self.focus["today"]["date"] != d:
            self.focus["today"] = {"date": d, "count": 0}
        return self.focus["today"]

    def today_count(self, now=None):
        return self._today(self.now() if now is None else now)["count"]

    def _enter(self, phase, run, now):
        total = self.phase_length(phase)
        self.focus.update(phase=phase, total=total, left=total,
                          state="running" if run else "waiting",
                          ends_at=now + total if run else None)

    def focus_start(self):
        f, now = self.focus, self.now()
        if f["state"] == "running":
            raise Refused("a focus round is already running")
        if f["state"] == "paused":
            return self.focus_resume()
        if f["state"] == "waiting":
            f.update(state="running", ends_at=now + f["left"])
        else:
            f["round"] = 1
            self._enter("focus", True, now)
        return self.focus_status(now)

    def focus_pause(self):
        f, now = self.focus, self.now()
        if f["state"] != "running":
            raise Refused("no focus round is running")
        f.update(left=max(0.0, f["ends_at"] - now), ends_at=None, state="paused")
        return self.focus_status(now)

    def focus_resume(self):
        f, now = self.focus, self.now()
        if f["state"] != "paused":
            raise Refused("the focus round is not paused")
        f.update(ends_at=now + max(1.0, f["left"]), state="running")
        return self.focus_status(now)

    def focus_stop(self):
        today = self.focus["today"]
        self.focus = {"phase": "idle", "round": 1, "state": "idle", "ends_at": None, "left": 0.0,
                      "total": 0.0, "today": today}
        return self.focus_status()

    def focus_skip(self):
        """End this phase now (a skipped focus round is not counted) and go to the next."""
        f, now = self.focus, self.now()
        if f["state"] == "idle":
            raise Refused("no focus round is running")
        self._advance(now, count=False)
        return self.focus_status(now)

    def _advance(self, now, count=True, run=None):
        f = self.focus
        o = self._fopt()
        if f["phase"] == "focus":
            if count:
                self._today(now)["count"] += 1
            nxt = "long" if f["round"] % max(1, int(o["rounds_before_long"])) == 0 else "short"
        else:
            f["round"] += 1
            nxt = "focus"
        self._enter(nxt, bool(o["focus_auto_start"]) if run is None else run, now)
        return nxt

    def focus_status(self, now=None):
        f = self.focus
        now = self.now() if now is None else now
        o = self._fopt()
        left = max(0.0, f["ends_at"] - now) if f["state"] == "running" else f["left"]
        return {"phase": f["phase"], "phase_name": PHASE_NAMES.get(f["phase"], "Not started"),
                "state": f["state"], "round": f["round"], "rounds_before_long": o["rounds_before_long"],
                "ends_at": f["ends_at"], "left": round(left, 3), "total": f["total"],
                "today": self.today_count(now)}

    # ---- alarms ------------------------------------------------------------------------
    def add_alarm(self, hhmm, label=None, days=None, on=True):
        a = {"id": self._new_id("a"), "label": (label or "").strip()[:60] or "Alarm",
             "time": parse_hhmm(hhmm), "days": parse_days(days if days is not None else []),
             "on": bool(on), "next": None}
        if a["on"]:
            a["next"] = next_alarm(a["time"], a["days"], self.now())
        self.alarms.append(a)
        return a

    def alarm(self, ref):
        for a in self.alarms:
            if a["id"] == ref or a["label"].lower() == str(ref).strip().lower():
                return a
        raise Refused("no alarm called %r" % ref)

    def alarm_switch(self, ref, on):
        a = self.alarm(ref)
        a["on"] = bool(on)
        a["next"] = next_alarm(a["time"], a["days"], self.now()) if on else None
        return a

    def alarm_remove(self, ref):
        a = self.alarm(ref)
        self.alarms.remove(a)
        return a

    # ---- time passing ------------------------------------------------------------------
    def next_deadline(self):
        """The next wall time something ends, or None (nothing armed)."""
        c = [t["ends_at"] for t in self.timers if t["state"] == "running"]
        if self.focus["state"] == "running":
            c.append(self.focus["ends_at"])
        c += [a["next"] for a in self.alarms if a["on"] and a["next"] is not None]
        return min(c) if c else None

    def due(self, missed_before=None):
        """Everything that ended by now, as events (and the state moved on). missed_before: end
        times before this wall time count as missed (the holder was not running then)."""
        now = self.now()
        ev = []

        def missed(at):
            return missed_before is not None and at < missed_before

        for t in self.timers:
            if t["state"] == "running" and t["ends_at"] <= now:
                at = t["ends_at"]
                t.update(state="done", done_at=at, ends_at=None, left=0.0, missed=missed(at), rung=False)
                ev.append({"kind": "timer", "id": t["id"], "label": t["label"], "at": at,
                           "missed": t["missed"], "total": t["total"]})
        f = self.focus
        guard = 0
        while f["state"] == "running" and f["ends_at"] <= now and guard < 50:
            guard += 1
            at, phase = f["ends_at"], f["phase"]
            m = missed(at)
            # a round that ended while nobody was there is counted, but the next is not started
            nxt = self._advance(at, count=True, run=False if m else None)
            if f["state"] == "running":
                f["ends_at"] = at + f["total"]
            ev.append({"kind": "focus", "id": "focus", "label": PHASE_NAMES[phase], "phase": phase,
                       "next": nxt, "next_name": PHASE_NAMES[nxt], "at": at, "missed": m,
                       "waiting": f["state"] == "waiting", "round": f["round"]})
        for a in self.alarms:
            if a["on"] and a["next"] is not None and a["next"] <= now:
                at = a["next"]
                ev.append({"kind": "alarm", "id": a["id"], "label": a["label"], "at": at, "missed": missed(at)})
                if a["days"]:
                    a["next"] = next_alarm(a["time"], a["days"], max(now, at))
                else:
                    a.update(on=False, next=None)
        return ev

    def ringing(self, now=None):
        """Finished timers not yet dismissed and less than RING_KEEP old."""
        now = self.now() if now is None else now
        return [t for t in self.timers if t["state"] == "done" and not t["rung"]
                and (t["done_at"] or 0) > now - RING_KEEP]

    def next_wake(self, now=None):
        """When the holder must look again: the next end, or the moment the last finished timer
        stops ringing (then nothing may be left and the holder can quit). None: never."""
        c = [x for x in (self.next_deadline(),) if x is not None]
        c += [(t["done_at"] or 0) + RING_KEEP for t in self.ringing(now)]
        return min(c) if c else None

    def needs_holder(self):
        """True while the background holder must stay: something is armed or still ringing."""
        return self.next_deadline() is not None or bool(self.ringing())

    # ---- what others see ---------------------------------------------------------------
    def item(self, kind, x, now):
        if kind == "timer":
            return {"kind": "timer", "id": x["id"], "label": x["label"], "phase": None,
                    "ends_at": x["ends_at"], "total": x["total"], "left": round(self.left(x, now), 3),
                    "paused": x["state"] == "paused", "state": x["state"]}
        f = self.focus
        left = max(0.0, f["ends_at"] - now) if f["state"] == "running" else f["left"]
        return {"kind": "focus", "id": "focus", "label": PHASE_NAMES.get(f["phase"], "Focus"),
                "phase": f["phase"], "ends_at": f["ends_at"], "total": f["total"], "left": round(left, 3),
                "paused": f["state"] in ("paused", "waiting"), "state": f["state"], "round": f["round"]}

    def live_items(self, now=None):
        """Running and paused timers + an active focus phase, the soonest end first (running
        before paused)."""
        now = self.now() if now is None else now
        out = [self.item("timer", t, now) for t in sorted(
            (t for t in self.timers if t["state"] in ("running", "paused")), key=self._order_key)]
        if self.focus["state"] != "idle":
            out.append(self.item("focus", None, now))
        out.sort(key=lambda i: (i["paused"], i["ends_at"] if i["ends_at"] is not None else i["left"]))
        return out

    def snapshot(self, now=None):
        now = self.now() if now is None else now
        return {"now": now,
                "timers": [dict(self.item("timer", t, now), done_at=t["done_at"], missed=t["missed"],
                                ringing=t in self.ringing(now)) for t in self.timers],
                "stopwatch": self.sw_status(now), "focus": self.focus_status(now),
                "alarms": [dict(a) for a in self.alarms], "next_deadline": self.next_deadline()}
