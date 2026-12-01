"""Automatic updates: the settings, their checks, the timer's schedule and the reasons a run is skipped.

Standard library only: the root helper loads a root-owned copy. OFF by default (and off on the development PC
until the user switches it on). The only timer App Installer has is `nfua-update.timer` (a system unit shipped
disabled by `install.py --helper`); only the helper's SetAuto method (polkit io.github.nfuaos.install.auto,
password every time) writes these settings and enables or disables the timer. Never unattended-upgrades,
never PackageKit.

Settings (/etc/nfua-install/auto.json, root-owned, world-readable):
    enabled   false | true
    schedule  "daily" | "weekly"
    day       0-6 (0 = Monday; weekly only)
    time      "HH:MM" (local time)
    what      "security" | "all"
    mode      "notify" (check and tell) | "install" (install, revertable like a manual update)
    keep_sets 1-20: update sets kept for Undo (the oldest go first)
"""

import json
import os
import re
import stat

CONF = "/etc/nfua-install/auto.json"
NOTIFY_CONF = "/etc/nfua-install/notify.json"
NOTIFY_DEFAULTS = {"enabled": False, "interval_hours": 24}
TIMER = "nfua-update.timer"
SERVICE = "nfua-update.service"
UNIT_DIR = "/etc/systemd/system"
PACKAGED_UNIT_DIR = "/usr/lib/systemd/system"     # the NFUA OS package ships the timer here (not enabled)
DROPIN = UNIT_DIR + "/nfua-update.timer.d/10-schedule.conf"
STATE_DIR = "/var/lib/nfua-install/auto"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DEFAULTS = {"enabled": False, "schedule": "daily", "day": 0, "time": "03:30", "what": "security", "mode": "notify",
            "keep_sets": 3}
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def timer_installed(root=""):
    """Is nfua-update.timer there: this PC's copy in /etc/systemd/system (install.py --helper) or the package's in
    /usr/lib/systemd/system? (The schedule drop-in in /etc/systemd/system works for both.)"""
    return any(os.path.isfile(root + d + "/" + TIMER) for d in (UNIT_DIR, PACKAGED_UNIT_DIR))


class Invalid(ValueError):
    pass


def check(settings, base=None):
    """The full settings dict (`base` or the defaults, with `settings` on top), every key and value checked."""
    if not isinstance(settings, dict):
        raise Invalid("the settings must be an object")
    extra = set(settings) - set(DEFAULTS)
    if extra:
        raise Invalid("unknown settings: %s" % ", ".join(sorted(extra)))
    out = dict(DEFAULTS)
    for k, v in (base or {}).items():
        if k in DEFAULTS:
            out[k] = v
    out.update(settings)
    if not isinstance(out["enabled"], bool):
        raise Invalid("enabled is true or false")
    if out["schedule"] not in ("daily", "weekly"):
        raise Invalid("schedule is daily or weekly")
    if not isinstance(out["day"], int) or isinstance(out["day"], bool) or not 0 <= out["day"] <= 6:
        raise Invalid("day is 0-6 (0 = Monday)")
    if not isinstance(out["time"], str) or not _TIME.match(out["time"]):
        raise Invalid("time is HH:MM")
    if out["what"] not in ("security", "all"):
        raise Invalid("what is security or all")
    if out["mode"] not in ("notify", "install"):
        raise Invalid("mode is notify or install")
    if not isinstance(out["keep_sets"], int) or isinstance(out["keep_sets"], bool) or not 1 <= out["keep_sets"] <= 20:
        raise Invalid("keep_sets is 1-20")
    return out


def parse_value(key, text):
    """KEY=VALUE from the command line -> the typed value."""
    if key == "enabled":
        if text.lower() in ("true", "on", "yes", "1"):
            return True
        if text.lower() in ("false", "off", "no", "0"):
            return False
        raise Invalid("enabled is on or off")
    if key in ("day", "keep_sets"):
        if key == "day" and text[:3].capitalize() in DAYS:
            return DAYS.index(text[:3].capitalize())
        try:
            return int(text)
        except ValueError:
            raise Invalid("%s is a number" % key)
    return text


def load(root=""):
    try:
        with open(root + CONF, encoding="utf-8") as f:
            return check({}, json.load(f))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def load_notify(root=""):
    """Optional daily update-available notification settings (Fable I-1; off by default)."""
    out = dict(NOTIFY_DEFAULTS)
    try:
        with open(root + NOTIFY_CONF, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            if isinstance(d.get("enabled"), bool):
                out["enabled"] = d["enabled"]
            ih = d.get("interval_hours")
            if isinstance(ih, int) and not isinstance(ih, bool) and 1 <= ih <= 168:
                out["interval_hours"] = ih
    except (OSError, ValueError):
        pass
    return out


def on_calendar(cfg):
    hh, mm = cfg["time"].split(":")
    when = "*-*-* %s:%s:00" % (hh, mm)
    return ("%s %s" % (DAYS[cfg["day"]], when)) if cfg["schedule"] == "weekly" else when


def dropin_text(cfg):
    return ("# Written by App Installer's helper (Settings > Update); the schedule of automatic updates.\n"
            "[Timer]\nOnCalendar=\nOnCalendar=%s\n" % on_calendar(cfg))


def next_run(cfg, now=None):
    """Seconds since the epoch of the next scheduled time (local), without the timer's random delay."""
    import time
    now = time.time() if now is None else now
    lt = time.localtime(now)
    hh, mm = (int(x) for x in cfg["time"].split(":"))
    for add in range(0, 8):
        t = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + add, hh, mm, 0, 0, 0, -1))
        if t <= now:
            continue
        if cfg["schedule"] == "weekly" and time.localtime(t).tm_wday != cfg["day"]:
            continue
        return t
    return None


# --------------------------------------------------------------------------- reasons to skip a run
STATE_MAX = 4096                     # Game Mode's state.json is a few hundred bytes


def active_seat_uid(run=None):
    """The uid of the active session on seat0 (logind, through loginctl), or None (no seat, no logind, no
    answer within 5 s). Only this user can hold back an automatic run: another local user (a second log-in,
    ssh) cannot."""
    import subprocess
    run = run or subprocess.run

    def ask(args):
        try:
            r = run(["loginctl"] + args + ["--value"], capture_output=True, text=True, timeout=5,
                    stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return ""
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    session = ask(["show-seat", "seat0", "--property=ActiveSession"])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session):
        return None
    uid = ask(["show-session", session, "--property=User"])
    return int(uid) if re.fullmatch(r"\d{1,10}", uid) else None


def read_user_state(uid, rel=("nfua", "gamemode", "state.json"), limit=STATE_MAX, root=""):
    """The parsed JSON at /run/user/<uid>/<rel>, read as root without trusting the user's folder: every step
    is opened with O_NOFOLLOW (no symlink anywhere below /run/user/<uid>), the file with O_NONBLOCK | O_NOCTTY
    (a FIFO or a terminal cannot hang the timer), and it must be a regular file owned by `uid` of at most
    `limit` bytes (no /dev/zero, no huge file); /run/user/<uid> itself must belong to `uid`. None when
    anything is off."""
    if not isinstance(uid, int) or isinstance(uid, bool) or uid < 0:
        return None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    fds = []
    try:
        fd = os.open(root + "/run/user/%d" % uid, flags | os.O_DIRECTORY)
        fds.append(fd)
        if os.fstat(fd).st_uid != uid:
            return None
        for name in rel[:-1]:
            fd = os.open(name, flags | os.O_DIRECTORY, dir_fd=fd)
            fds.append(fd)
        fd = os.open(rel[-1], flags | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=fd)
        fds.append(fd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_size > limit:
            return None
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            return None
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        for f in fds:
            os.close(f)


def gamemode_on(root="", uid=None):
    """NFUA Game Mode is on for the user of the active seat ($XDG_RUNTIME_DIR/nfua/gamemode/state.json, read
    with read_user_state). `uid` is that user (active_seat_uid()); None (no seat) = no suppression."""
    if uid is None:
        return False
    st = read_user_state(uid, root=root)
    return isinstance(st, dict) and st.get("on") is True


def game_running(root="", uid=None):
    """The name of a running game of the active seat's user `uid`: a process owned by `uid` with SteamGameId
    (not 0) or WINEPREFIX in its environment, or comm cs2 (the same marks Game Mode uses); None when there is
    none or there is no seat (`uid` None): another user's processes never hold back a run."""
    if uid is None:
        return None
    base = root + "/proc"
    try:
        pids = [p for p in os.listdir(base) if p.isdigit()]
    except OSError:
        return None
    for p in pids:
        try:
            if os.stat(os.path.join(base, p)).st_uid != uid:
                continue
            with open(os.path.join(base, p, "comm"), "rb") as f:
                comm = f.read(64).strip().decode("utf-8", "replace")
            if comm == "cs2":
                return comm
            with open(os.path.join(base, p, "environ"), "rb") as f:
                env = f.read(1 << 22).split(b"\0")
        except OSError:
            continue
        for item in env:
            if item.startswith(b"SteamGameId=") and item[12:] not in (b"", b"0"):
                return comm
            if item.startswith(b"WINEPREFIX="):
                return comm
    return None


def on_battery(root=""):
    """True when no mains supply is online and a battery is discharging (a desktop has none: False)."""
    base = root + "/sys/class/power_supply"
    try:
        names = os.listdir(base)
    except OSError:
        return False
    mains, discharging = False, False
    for n in names:
        def read(f):
            try:
                with open(os.path.join(base, n, f), encoding="utf-8") as fh:
                    return fh.read().strip()
            except OSError:
                return ""
        kind = read("type")
        if kind in ("Mains", "USB", "USB_C", "USB_PD") and read("online") == "1":
            mains = True
        elif kind == "Battery" and read("status") == "Discharging":
            discharging = True
    return discharging and not mains
