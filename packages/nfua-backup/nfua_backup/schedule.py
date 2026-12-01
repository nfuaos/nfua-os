"""The optional schedule: static user units (`/usr/lib/systemd/user/nfua-backup.{service,timer}`)
and a per-user drop-in override (`~/.config/systemd/user/nfua-backup.timer.d/schedule.conf`), off
by default. Persistent=true catches a time missed while the computer was off.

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
STATIC_UNIT_DIRS = ("/usr/lib/systemd/user", "/lib/systemd/user")


def unit_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "systemd", "user")


def unit_paths():
    d = unit_dir()
    return os.path.join(d, UNIT + ".service"), os.path.join(d, UNIT + ".timer")


def dropin_dir():
    return os.path.join(unit_dir(), UNIT + ".timer.d")


def dropin_path():
    return os.path.join(dropin_dir(), "schedule.conf")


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


def _unit_texts(exec_argv):
    cmd = " ".join('"%s"' % a if " " in a else a for a in exec_argv)
    service = (
        "[Unit]\n"
        "Description=%s: scheduled backup\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=%s\n"
        "Nice=10\n"
        "IOSchedulingClass=best-effort\n"
        "IOSchedulingPriority=7\n"
        "TimeoutStartSec=infinity\n"
        % (DISPLAY_NAME, cmd)
    )
    timer = (
        "[Unit]\n"
        "Description=%s: when to back up\n\n"
        "[Timer]\n"
        "OnCalendar=daily\n"
        "Persistent=true\n"
        "RandomizedDelaySec=60\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
        % DISPLAY_NAME
    )
    return service, timer


def static_texts():
    """Static /usr/lib/systemd/user unit texts shipped by the package (timer staged disabled)."""
    return _unit_texts(["/usr/bin/%s" % APP, "--scheduled"])


def user_texts():
    """User-level unit texts for non-packaged (user-installed) hosts."""
    return _unit_texts(command() + ["--scheduled"])


def dropin_text(s):
    """Per-user schedule override written to nfua-backup.timer.d/schedule.conf."""
    cal = on_calendar(s)
    if not cal:
        return None
    return "[Timer]\nOnCalendar=\nOnCalendar=%s\n" % cal


def _has_static_units(static_dirs=None):
    if static_dirs is not None:
        dirs = static_dirs
    elif "NFUA_BACKUP_STATIC_UNIT_DIRS" in os.environ:
        dirs = [d for d in os.environ["NFUA_BACKUP_STATIC_UNIT_DIRS"].split(os.pathsep) if d]
    elif os.environ.get("NFUA_BACKUP_SYSTEMCTL") or safety.in_harness():
        return True
    else:
        dirs = STATIC_UNIT_DIRS
    return any(
        os.path.isfile(os.path.join(d, UNIT + ".service")) and os.path.isfile(os.path.join(d, UNIT + ".timer"))
        for d in dirs
    )


def _rmdir_if_empty(d):
    try:
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
    except OSError:
        pass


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


def _remove_legacy_units():
    svc, tmr = unit_paths()
    removed = False
    for p in (svc, tmr):
        if os.path.lexists(p):
            safety.check_write(p)
            os.unlink(p)
            removed = True
    return removed


def migrate_legacy(s=None, static_dirs=None):
    """Migrate legacy ~/.config/systemd/user/nfua-backup.{service,timer} to the drop-in.

    Returns True if migration ran, False otherwise.
    """
    if safety.gate():
        return False
    svc, tmr = unit_paths()
    if not os.path.lexists(svc) and not os.path.lexists(tmr):
        return False
    if s is None:
        from . import settings
        s = settings.load()
    enabled = s.get("schedule", "off") != "off"
    if enabled and not _has_static_units(static_dirs):
        return False
    safety.require()
    conf = dropin_path()
    if enabled:
        text = dropin_text(s)
        if text is None:
            raise ValueError("invalid schedule: %r" % (s.get("schedule"),))
        os.makedirs(dropin_dir(), exist_ok=True)
        safety.check_write(conf)
        _write(conf, text)
        _ctl("disable", UNIT + ".timer")
        _remove_legacy_units()
        _ctl("daemon-reload")
        _ctl("enable", "--now", UNIT + ".timer")
    else:
        _ctl("disable", "--now", UNIT + ".timer")
        _remove_legacy_units()
        if os.path.lexists(conf):
            safety.check_write(conf)
            os.unlink(conf)
        _rmdir_if_empty(dropin_dir())
        _ctl("daemon-reload")
    return True


def sync(s, static_dirs=None):
    """Make the timer (and drop-in) match the settings. Returns None or an error text."""
    safety.require()
    svc, tmr = unit_paths()
    conf = dropin_path()
    has_legacy = os.path.lexists(svc) or os.path.lexists(tmr)
    if s.get("schedule", "off") == "off":
        if not os.path.lexists(conf) and not has_legacy:
            return None
        err = _ctl("disable", "--now", UNIT + ".timer")
        _remove_legacy_units()
        if os.path.lexists(conf):
            safety.check_write(conf)
            os.unlink(conf)
        _rmdir_if_empty(dropin_dir())
        return _ctl("daemon-reload") or (err if err and "not loaded" not in err and "does not exist" not in err else None)
    text = dropin_text(s)
    if text is None:
        raise ValueError("invalid schedule: %r" % (s.get("schedule"),))
    os.makedirs(dropin_dir(), exist_ok=True)
    safety.check_write(conf)
    _write(conf, text)
    if _has_static_units(static_dirs):
        if has_legacy:
            _ctl("disable", UNIT + ".timer")
            _remove_legacy_units()
    else:
        service, timer = user_texts()
        os.makedirs(unit_dir(), exist_ok=True)
        for p, body in ((svc, service), (tmr, timer)):
            safety.check_write(p)
            _write(p, body)
    return _ctl("daemon-reload") or _ctl("enable", "--now", UNIT + ".timer")


def _write(p, text):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)


def installed():
    return os.path.exists(dropin_path()) or os.path.exists(unit_paths()[1])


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
