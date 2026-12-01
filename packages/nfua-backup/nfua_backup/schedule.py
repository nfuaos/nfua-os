"""The optional schedule: a user timer of its own (`nfua-backup.timer` + `nfua-backup.service`
in ~/.config/systemd/user), off by default. The service runs `nfua-backup --scheduled` at low
priority; Persistent=true catches a time missed while the computer was off.

systemctl is $NFUA_BACKUP_SYSTEMCTL when set (tests: a stand-in that only logs); inside a test
harness without it nothing is started.
"""
import datetime
import os
import shutil
import subprocess


from . import APP, DISPLAY_NAME, safety
from .settings import DAYS

UNIT = APP
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def unit_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "systemd", "user")


def unit_paths():
    d = unit_dir()
    return os.path.join(d, UNIT + ".service"), os.path.join(d, UNIT + ".timer")


def on_calendar(s):
    when = s.get("schedule", "off")
    hh, mm = (s.get("schedule_time") or "19:00").split(":")
    if when == "hourly":
        return "*-*-* *:%s:00" % mm
    if when == "daily":
        return "*-*-* %s:%s:00" % (hh, mm)
    if when == "weekly":
        day = (s.get("schedule_day") or "mon").capitalize()
        return "%s *-*-* %s:%s:00" % (day, hh, mm)
    return None


def command():
    try:
        from nfua_common import apps
        c = apps.command(APP)
    except Exception:
        c = None
    return [c] if c else ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def texts(s):
    cmd = " ".join('"%s"' % a if " " in a else a for a in command() + ["--scheduled"])
    service = ("[Unit]\nDescription=%s: scheduled backup\n\n[Service]\nType=oneshot\nExecStart=%s\n"
               "Nice=10\nIOSchedulingClass=best-effort\nIOSchedulingPriority=7\nTimeoutStartSec=infinity\n"
               % (DISPLAY_NAME, cmd))
    timer = ("[Unit]\nDescription=%s: when to back up\n\n[Timer]\nOnCalendar=%s\nPersistent=true\n"
             "RandomizedDelaySec=60\n\n[Install]\nWantedBy=timers.target\n" % (DISPLAY_NAME, on_calendar(s)))
    return service, timer


def systemctl():
    v = os.environ.get("NFUA_BACKUP_SYSTEMCTL")
    if v:
        return [v]
    if safety.in_harness():
        return None
    b = shutil.which("systemctl")
    return [b] if b else None


def _ctl(*args):
    sc = systemctl()
    if not sc:
        return "systemctl is not available here"
    try:
        r = subprocess.run(sc + ["--user"] + list(args), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return None if r.returncode == 0 else (r.stderr.strip() or "systemctl failed (%d)" % r.returncode)


def sync(s):
    """Make the timer match the settings. Returns None or an error text."""
    safety.require()
    svc, tmr = unit_paths()
    if s.get("schedule", "off") == "off":
        if not os.path.exists(tmr) and not os.path.exists(svc):
            return None
        err = _ctl("disable", "--now", UNIT + ".timer")
        for p in (tmr, svc):
            if os.path.exists(p):
                safety.check_write(p)
                os.unlink(p)
        return _ctl("daemon-reload") or (err if err and "not loaded" not in err and "does not exist" not in err else None)
    service, timer = texts(s)
    os.makedirs(unit_dir(), exist_ok=True)
    for p, text in ((svc, service), (tmr, timer)):
        safety.check_write(p)
        _write(p, text)
    return _ctl("daemon-reload") or _ctl("enable", "--now", UNIT + ".timer")


def _write(p, text):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)


def installed():
    svc, tmr = unit_paths()
    return os.path.exists(tmr)


def next_run(s, now=None):
    """The next time (datetime) the timer fires by the settings, or None when off."""
    when = s.get("schedule", "off")
    if when == "off":
        return None
    now = now or datetime.datetime.now()
    hh, mm = [int(x) for x in (s.get("schedule_time") or "19:00").split(":")]
    if when == "hourly":
        t = now.replace(minute=mm, second=0, microsecond=0)
        return t if t > now else t + datetime.timedelta(hours=1)
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if when == "daily":
        return t if t > now else t + datetime.timedelta(days=1)
    want = DAYS.index(s.get("schedule_day") or "mon")
    ahead = (want - now.weekday()) % 7
    t = t + datetime.timedelta(days=ahead)
    return t if t > now else t + datetime.timedelta(days=7)


def describe(s):
    when = s.get("schedule", "off")
    if when == "off":
        return "Off: back up only when you choose Back up now"
    t = s.get("schedule_time") or "19:00"
    if when == "hourly":
        return "Every hour (at minute %s)" % t.split(":")[1]
    if when == "daily":
        return "Every day at %s" % t
    names = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
             "sat": "Saturday", "sun": "Sunday"}
    return "Every %s at %s" % (names[s.get("schedule_day") or "mon"], t)
