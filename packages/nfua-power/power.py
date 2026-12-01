"""Shared parts of nfua-power: the settings table, logind and power-profiles-daemon helpers, and
the state the CLI and the window report. Standard library + GLib's Gio (no Qt here).

The settings are the classic Power Options that have a meaning on this PC:
  button / sleep_button   what the power / sleep key does
  display_off             minutes until the display is turned off (0 = Never)
  display_method          how: "dpms" (the X server's signal off; the default) or "brightness"
                          (an optional local override: the `screen-off-keyonly` program, offered
                          only where it is installed; DDC brightness 0, keeps the display link up)
  sleep_after             minutes of no input until the PC sleeps (0 = Never)
  *_battery               the same while running on battery (laptops; the plain key = plugged in)
  lid / lid_battery       what closing the lid does (laptops)
  saver_threshold         battery saver (plan "power-saver") at or below this battery level
  wakeup_password         Require a password on wakeup: the lock screen locks before every sleep
                          (nfua-lockscreen reads this key from this app's settings file)
  theme                   the window's look: follow / dark / light
The power plan is not a setting of ours: it is power-profiles-daemon's profile (`--plan`)."""

import json
import os
import subprocess
import sys

import libpath
from libpath import HERE, library_dir  # noqa: F401
from nfua_common import apps, automation, cli, config, instance, legacy, paths          # noqa: E402
import cooling  # noqa: E402

APP = "nfua-power"              # command, launcher, socket, lock, unit, logind inhibitor's "who"
ID = "power"                    # ~/.config/nfua/power, ~/.cache/nfua/power
# The name before the rename (from the library's transition table when present). Read only: a
# handler started from the old code keeps its socket, lock, inhibitor name and folders until its
# next start; the folders are copied once (migrate) and the old ones left to the coordinator.
OLD = (legacy.old("name", APP) or [""])[0]
SOCK = instance.socket_path(APP)
OLD_SOCK = instance.socket_path(OLD) if OLD else ""
WHO = APP
WHO_NAMES = (APP, OLD) if OLD else (APP,)


def env(name, default=None):
    """$NFUA_POWER_<NAME>, else the legacy prefix fallback when present."""
    v = os.environ.get("NFUA_POWER_" + name)
    if v is None and OLD:
        v = os.environ.get(OLD.upper() + "_" + name)
    return default if v is None else v


def in_test():
    return legacy.getenv("NFUA_COMMON_HIDDEN") == "1"


INSTALLED_ROOT = "/usr/lib/nfua/"       # where the package puts the code
UNIT_FILE = "/usr/lib/systemd/user/nfua-power.service"


def packaged(here=None):
    """True for the package's copy (code under /usr/lib/nfua): the handler is the packaged user unit
    nfua-power.service (Restart=always), started by systemctl, not a transient systemd-run unit.
    Test runs (hidden harness only) may set NFUA_POWER_TEST_PACKAGED=1."""
    if in_test() and env("TEST_PACKAGED") == "1":
        return True
    return (os.path.normpath(here or HERE) + "/").startswith(INSTALLED_ROOT)


def live():
    """The live USB session (`boot=casper`, nfua_common.session.is_live): no idle sleep there."""
    try:
        from nfua_common import session
    except ImportError:                 # a library older than 0.2.42: no live image used it
        return False
    return session.is_live()


def old_dir(kind):
    """The folder of KIND ("config" / "cache") under the old name, or None when no legacy name."""
    return os.path.join(paths.base(kind), OLD) if OLD else None


def folder(kind):
    """The folder of KIND in use: the new one once it exists; before that the old one while it
    exists (an old handler still runs on it); else the new one."""
    new = paths.app_dir(kind, ID)
    old = old_dir(kind)
    return old if old and not os.path.isdir(new) and os.path.isdir(old) else new


def config_file():
    return os.path.join(folder("config"), "config.json")


def sock():
    """The running handler's socket: the new one, else an old handler's, else the new path."""
    if os.path.exists(SOCK):
        return SOCK
    return OLD_SOCK if OLD_SOCK and os.path.exists(OLD_SOCK) else SOCK


def old_handler():
    """pid of a handler started from the old code (it holds the old lock), or None. (A handler of
    the code between the rename and audit H-29 held the old lock too: that one is not an old
    handler.)"""
    if not OLD:
        return None
    try:
        pid = instance.lock_pid(OLD)
        if pid is None or (pid and pid == instance.lock_pid(APP)):
            return None
        return pid
    except Exception:
        return None


def retire_old_runtime():
    """Remove the old name's lock and socket files in the runtime folder when no process holds the
    old lock (what a handler started from the old code left behind; audit H-29). Only plain files /
    sockets of this user, never a link. Returns the removed paths."""
    if not OLD:
        return []
    import stat
    lock = instance.lock_path(OLD)
    try:
        if instance.lock_pid(path=lock) is not None:
            return []
    except OSError:
        return []
    gone = []
    for path in (lock, OLD_SOCK):
        if not path:
            continue
        try:
            st = os.lstat(path)
            if st.st_uid != os.getuid() or not (stat.S_ISREG(st.st_mode) or stat.S_ISSOCK(st.st_mode)):
                continue
            os.unlink(path)
            gone.append(path)
        except OSError:
            continue
    return gone


def migrate():
    """Copy the old config and cache folders to the new ones once (paths.migrate: copy, never move).
    Run by the handler at its start (after an old handler quit) and by install.py when no old
    handler runs. Returns {kind: why}."""
    global CFG
    if not OLD:
        return {}
    out = {}
    for kind in ("config", "cache"):
        old = old_dir(kind)
        if not old:
            continue
        try:
            out[kind] = paths.migrate(ID, old, kind=kind)["why"]
        except (OSError, paths.RealHome) as e:
            out[kind] = "failed: %s" % e
    CFG = config_file()
    return out


def program(new):
    """Another app's command, new name first (apps.command); the bare new name when none is found."""
    try:
        return apps.command(new) or new
    except Exception:
        return new


CFG = config_file()

WHY = "Power Options handles the power and sleep buttons"
KEYS_WHAT = "handle-power-key:handle-suspend-key:handle-hibernate-key:handle-lid-switch"
KEYS_NEEDED = ("handle-power-key", "handle-suspend-key", "handle-hibernate-key", "handle-lid-switch")
IDLE_WHY = "Presentation mode: the PC is set never to sleep"
XFPM = "xfce4-power-manager"
XFPM_COMM = "xfce4-power-man"          # /proc/<pid>/comm is cut at 15 characters

ACTIONS = ("nothing", "sleep", "hibernate", "shutdown", "display_off", "ask")
LID_ACTIONS = ("nothing", "sleep", "hibernate", "shutdown", "display_off")
ACTION_TEXT = {"nothing": "Do nothing", "sleep": "Sleep", "hibernate": "Hibernate",
               "shutdown": "Shut down", "display_off": "Turn off the display",
               "ask": "Ask what to do (Shut Down box)"}
# the classic list of times (minutes); 0 = Never
TIMES = (1, 2, 3, 5, 10, 15, 20, 25, 30, 45, 60, 120, 180, 240, 300, 0)
PLANS = ("balanced", "power-saver", "performance")
PLAN_TEXT = {"balanced": "Balanced", "power-saver": "Power saver", "performance": "High performance"}
PLAN_TIMEOUT_DEFAULTS = {
    "performance": {"display_off": 0, "sleep_after": 0, "display_off_battery": 30, "sleep_after_battery": 60},
    "balanced":    {"display_off": 10, "sleep_after": 30, "display_off_battery": 5, "sleep_after_battery": 15},
    "power-saver": {"display_off": 5, "sleep_after": 15, "display_off_battery": 3, "sleep_after_battery": 10},
}
TIMEOUT_KEYS = ("display_off", "sleep_after", "display_off_battery", "sleep_after_battery")
SAVER_LEVELS = (0, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100)       # 0 = Never
# keys that have a battery twin: plugged in = KEY, on battery = KEY_battery
PER_SOURCE = ("button", "sleep_button", "lid", "display_off", "sleep_after")


def key_for(key, on_battery):
    return key + "_battery" if on_battery and key in PER_SOURCE else key


def time_text(minutes):
    """1 -> "1 minute", 120 -> "2 hours", 90 -> "1 hour 30 minutes" (a custom value from the command line;
    it used to read "1 hour"), 0 -> "Never"."""
    if not minutes:
        return "Never"
    h, m = divmod(int(minutes), 60)
    parts = []
    if h:
        parts.append("1 hour" if h == 1 else "%d hours" % h)
    if m:
        parts.append("1 minute" if m == 1 else "%d minutes" % m)
    return " ".join(parts)


def time_items(current=None):
    """[(minutes, text)] for a time list: the classic TIMES (Never last), plus CURRENT in its place when it is
    a custom value (`--set display_off=7`): the list used to lack it, the combo fell back to its first entry
    (1 minute) and Save changes wrote that over the custom time."""
    values = list(TIMES)
    try:
        cur = int(current) if current is not None else None
    except (TypeError, ValueError):
        cur = None
    if cur is not None and cur > 0 and cur not in values:
        values.append(cur)
    values.sort(key=lambda v: (v == 0, v))
    return [(v, time_text(v)) for v in values]


# ------------------------------------------------------------------ logind (system bus)
_gio = None


def gio():
    global _gio
    if _gio is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        _gio = (Gio, GLib)
    return _gio


def safe_system_bus():
    """The bus logind is on. A hidden test session must have pointed DBUS_SYSTEM_BUS_ADDRESS at
    its private stand-in: without that, nothing here may reach the real system bus."""
    if in_test() and not os.environ.get("DBUS_SYSTEM_BUS_ADDRESS"):
        raise SystemExit("nfua-power: a test session without DBUS_SYSTEM_BUS_ADDRESS (refusing the real logind)")
    Gio, _GLib = gio()
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def logind_prop(name, bus=None):
    """A logind Manager property (Docked, HandleLidSwitchDocked, ...) or None."""
    try:
        Gio, GLib = gio()
        bus = bus or safe_system_bus()
        r = bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.DBus.Properties",
                          "Get", GLib.Variant("(ss)", ("org.freedesktop.login1.Manager", name)),
                          GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2000, None)
        return r.unpack()[0]
    except SystemExit:
        raise
    except Exception:
        return None


def logind_call(method, args=None, reply="", timeout=3000, bus=None):
    Gio, GLib = gio()
    bus = bus or safe_system_bus()
    r = bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                      method, args, GLib.VariantType(reply) if reply else None,
                      Gio.DBusCallFlags.NONE, timeout, None)
    return r.unpack() if r is not None else None


_can = {}


def can(what):
    """'yes' / 'no' / 'na' / 'challenge' for "suspend" / "hibernate" (asked once per process)."""
    if what not in _can:
        try:
            _can[what] = logind_call("Can" + what.capitalize(), None, "(s)")[0]
        except Exception:
            _can[what] = "unknown"
    return _can[what]


def possible(action):
    if action == "sleep":
        return can("suspend") == "yes"
    if action == "hibernate":
        return can("hibernate") == "yes"
    return action in ACTIONS


def inhibitors(bus=None):
    """logind's list: [{what, who, why, mode, uid, pid}]."""
    try:
        rows = logind_call("ListInhibitors", None, "(a(ssssuu))", bus=bus)[0]
    except Exception:
        return None
    return [dict(zip(("what", "who", "why", "mode", "uid", "pid"), r)) for r in rows]


def alive(pid):
    """Running (a zombie counts as gone)."""
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    try:
        with open("/proc/%d/stat" % int(pid)) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def keys_holder(rows, who):
    """Pid of a live process that holds the block inhibitor for ALL four keys as `who` (a name, or
    a tuple of names: WHO_NAMES = this handler under its new or its old name)."""
    whos = (who,) if isinstance(who, str) else tuple(who)
    for r in rows or ():
        what = set(r["what"].split(":"))
        if r["who"] in whos and r["mode"] == "block" and what.issuperset(KEYS_NEEDED) and alive(r["pid"]):
            return r["pid"]
    return None


def keys_holders(rows):
    """Every live process that blocks the power key (logind then leaves the key alone)."""
    return [r for r in rows or () if r["mode"] == "block" and "handle-power-key" in r["what"].split(":")
            and alive(r["pid"])]


# ------------------------------------------------------------------ local override programs
# Programs a single PC may have installed for its own way of doing a job; never shipped. When one
# is missing, the built-in way is used (DPMS; the handler's own countdown + logind PowerOff).
OVERRIDES = {"display_off": "screen-off-keyonly", "shutdown": "shutdown-countdown"}


def override(job):
    """Path of the local override program for `job`, or None. Tests hide them with
    NFUA_POWER_NO_OVERRIDES=1."""
    if env("NO_OVERRIDES") == "1":
        return None
    name = OVERRIDES[job]
    for d in os.environ.get("PATH", "").split(":"):
        p = os.path.join(d or ".", name)
        if os.access(p, os.X_OK) and not os.path.isdir(p):
            return p
    if not in_test():
        p = os.path.join(os.path.expanduser("~"), ".local", "bin", name)
        if os.access(p, os.X_OK) and not os.path.isdir(p):
            return p
    return None


# ------------------------------------------------------------------ UPower (lid, battery)
UP = "org.freedesktop.UPower"
UP_PATH = "/org/freedesktop/UPower"
UP_DISPLAY = "/org/freedesktop/UPower/devices/DisplayDevice"
BATTERY_TYPE = 2                      # UPower device Type 2 = Battery
WARNING = {1: "none", 2: "discharging", 3: "low", 4: "critical", 5: "action"}     # DisplayDevice WarningLevel
UP_STATES = {1: "charging", 2: "discharging", 3: "empty", 4: "fully charged", 5: "pending charge",
             6: "pending discharge"}


def _props(bus, path, iface):
    Gio, GLib = gio()
    r = bus.call_sync(UP, path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (iface,)),
                      GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, 2000, None)
    return r.unpack()[0]


def upower(bus=None):
    """What UPower says about the lid and the battery. A desktop (this PC) has neither: then the
    lid and battery rows of the window stay hidden and the handler ignores both.
    {reachable, lid_present, lid_closed, on_battery, battery: {present, percent, state, time_to_empty}}"""
    out = {"reachable": False, "lid_present": False, "lid_closed": False, "on_battery": False,
           "battery": {"present": False, "percent": None, "state": None, "time_to_empty": None,
                       "warning": "none"}}
    try:
        bus = bus or safe_system_bus()
        m = _props(bus, UP_PATH, UP)
    except SystemExit:
        raise
    except Exception:
        return out
    out.update(reachable=True, lid_present=bool(m.get("LidIsPresent")), lid_closed=bool(m.get("LidIsClosed")),
               on_battery=bool(m.get("OnBattery")))
    try:
        d = _props(bus, UP_DISPLAY, UP + ".Device")
    except Exception:
        d = {}
    if d.get("IsPresent") and d.get("Type") == BATTERY_TYPE:
        out["battery"] = {"present": True, "percent": round(float(d.get("Percentage", 0)), 1),
                          "state": UP_STATES.get(d.get("State"), "unknown"),
                          "time_to_empty": int(d.get("TimeToEmpty", 0)) or None,
                          "warning": WARNING.get(d.get("WarningLevel"), "none")}
    return out


def is_laptop(up=None):
    """Lid or battery present: the window shows the On battery / Plugged in columns and the lid row."""
    up = up if up is not None else upower()
    return bool(up["lid_present"] or up["battery"]["present"])


# ------------------------------------------------------------------ xfce4-power-manager
def xfpm_pids():
    """Our own xfce4-power-manager processes on THIS screen (the display of this environment)."""
    out = []
    me = os.getuid()
    disp = os.environ.get("DISPLAY", "")
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % d) as f:
                if f.read().strip() != XFPM_COMM:
                    continue
            if os.stat("/proc/" + d).st_uid != me:
                continue
            with open("/proc/%s/environ" % d, "rb") as f:
                env = dict(kv.split(b"=", 1) for kv in f.read().split(b"\0") if b"=" in kv)
        except OSError:
            continue
        if env.get(b"DISPLAY", b"").decode(errors="replace") == disp:
            out.append(int(d))
    return out


# ------------------------------------------------------------------ power plans
def ppd_tool():
    return env("PPCTL") or "powerprofilesctl"


def plans():
    """{"active": name, "offered": [names], "drivers": {name: driver}} from powerprofilesctl."""
    try:
        r = subprocess.run([ppd_tool(), "list"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        return {"active": None, "offered": [], "drivers": {}, "error": str(e)}
    if r.returncode != 0:
        return {"active": None, "offered": [], "drivers": {}, "error": (r.stderr or "").strip()[:200]}
    active, offered, drivers, cur = None, [], {}, None
    for line in r.stdout.splitlines():
        s = line.strip()
        if s.endswith(":") and s.count(":") == 1:
            name = s.lstrip("* ").rstrip(":").strip()
            cur = name
            offered.append(name)
            if s.startswith("*"):
                active = name
        elif cur and ":" in s:
            k, v = s.split(":", 1)
            if k.strip() in ("PlatformDriver", "CpuDriver", "Driver"):
                drivers.setdefault(cur, []).append(v.strip())
    return {"active": active, "offered": offered, "drivers": {k: ", ".join(v) for k, v in drivers.items()}}


def only_placeholder(info):
    ds = info.get("drivers") or {}
    return bool(ds) and all(v.split(",")[0].strip() == "placeholder" and "," not in v for v in ds.values())


def normalize_plan(name):
    return {"high-performance": "performance", "saver": "power-saver", "powersaver": "power-saver"}.get(name, name)


def active_plan():
    return plans().get("active") or "balanced"


def set_plan(name):
    """(ok, text). Only a profile power-profiles-daemon offers here."""
    name = normalize_plan(name)
    if name not in PLANS:
        return False, "unknown plan %r (balanced, power-saver, performance)" % name
    info = plans()
    if name not in info["offered"]:
        return False, "%s is not offered on this PC (power-profiles-daemon has: %s)" % (
            PLAN_TEXT[name], ", ".join(info["offered"]) or "nothing")
    try:
        r = subprocess.run([ppd_tool(), "set", name], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    if r.returncode != 0:
        return False, (r.stderr or r.stdout or "powerprofilesctl failed").strip()[:200]
    if not automation.in_environ():
        st = settings(plan=name)
        cooling.sync_for_plan(
            name,
            probe=not automation.in_environ(),
            fan_boost=st.get("fan_boost", "auto"),
            vendor_mode=st.get("vendor_fan_mode", "auto"),
        )
    s = sock()
    if os.path.exists(s):
        instance.ask(s, "PLAN_CHANGED", timeout=1.0)
    return True, name


# ------------------------------------------------------------------ settings
class ButtonAction(cli.Word):
    """A button action; Sleep / Hibernate only where logind says the PC can do it (a stored one
    that is no longer possible counts as the default)."""
    def parse(self, value):
        v = super().parse(value)
        if not possible(v):
            raise cli.Bad("%s is not possible on this PC (logind Can%s = %s)" % (
                v, "Suspend" if v == "sleep" else "Hibernate", can("suspend" if v == "sleep" else "hibernate")))
        return v


class LidAction(ButtonAction):
    """What closing the lid does (no "ask": nobody sees a box behind a closed lid)."""


class Minutes(cli.Int):
    """A number where "never" / "off" = 0."""
    def parse(self, value):
        if isinstance(value, str) and value.strip().lower() in ("never", "off"):
            return 0
        return super().parse(value)


class SleepMinutes(Minutes):
    def parse(self, value):
        v = super().parse(value)
        if v and not possible("sleep"):
            raise cli.Bad("this PC cannot sleep (logind CanSuspend = %s)" % can("suspend"))
        return v


def _parse_fan_boost(value):
    if value is True:
        return "on"
    if value is False:
        return "off"
    s = str(value).strip().lower()
    if s in ("auto",):
        return "auto"
    if s in cli.TRUE:
        return "on"
    if s in cli.FALSE:
        return "off"
    raise ValueError("must be auto, on, or off")


KEYS = {
    "button": ButtonAction("ask", ACTIONS, "When I press the power button (plugged in)"),
    "button_battery": ButtonAction("ask", ACTIONS, "When I press the power button (on battery)"),
    "sleep_button": ButtonAction("nothing", ACTIONS, "When I press the sleep button (plugged in)"),
    "sleep_button_battery": ButtonAction("nothing", ACTIONS, "When I press the sleep button (on battery)"),
    "lid": LidAction("sleep", LID_ACTIONS, "When I close the lid (plugged in; laptops)"),
    "lid_battery": LidAction("sleep", LID_ACTIONS, "When I close the lid (on battery; laptops)"),
    "display_off": Minutes(10, 0, 300, "Turn off the display after N minutes (0 = Never; plugged in)"),
    "display_off_battery": Minutes(5, 0, 300, "Turn off the display after N minutes on battery (0 = Never)"),
    "display_method": cli.Word("dpms", ("dpms", "brightness"),
                               "dpms = the X server turns the signal off (default); brightness = the local "
                               "screen-off-keyonly program, where installed (DDC brightness 0, display link kept)"),
    "sleep_after": SleepMinutes(30, 0, 300, "Put the computer to sleep after N minutes without input (0 = Never; plugged in)"),
    "sleep_after_battery": SleepMinutes(15, 0, 300, "Put the computer to sleep after N minutes on battery (0 = Never)"),
    "saver_threshold": Minutes(20, 0, 100, "Turn battery saver (plan Power saver) on automatically at N % battery "
                               "(0 = Never); off again when plugged in"),
    "wakeup_password": cli.Bool(True, "Require a password on wakeup: the lock screen locks before the PC sleeps "
                                      "(read by nfua-lockscreen at each sleep; off = wake straight to the desktop)"),
    "ac_battery_auto_profile": cli.Bool(False, "On battery-equipped PCs: drop refresh rate to 60 Hz and switch to "
                                              "Power saver / Balanced on AC unplug, and restore on AC plug-in"),
    "fan_boost": cli.Custom("auto", _parse_fan_boost,
                            "Verified hwmon fan boost: auto (fallback on High performance), on, or off",
                            takes="auto, on, off"),
    "vendor_fan_mode": cli.Word("auto", ("auto", "normal", "silent", "performance", "no-noise"),
                                "Vendor laptop fan mode (auto follows power plan when lg-laptop fan_mode is exposed)"),
    "theme": cli.Word("follow", ("follow", "dark", "light"), "the Power Options window's look"),
}


def timeouts_for_plan(plan=None, data=None, active=None):
    """Resolve display/sleep timeouts for PLAN, preserving explicit user overrides in config.json."""
    raw = (config.read(CFG) or {}) if data is None else (data or {})
    plan = normalize_plan(plan or active or active_plan())
    if plan not in PLANS:
        plan = "balanced"
    defaults = PLAN_TIMEOUT_DEFAULTS[plan]
    per_plan = raw.get("plan_timeouts") if isinstance(raw.get("plan_timeouts"), dict) else {}
    plan_map = per_plan.get(plan) if isinstance(per_plan.get(plan), dict) else {}
    out = {}
    for k in TIMEOUT_KEYS:
        if k in plan_map:
            out[k] = KEYS[k].effective(plan_map[k])
        elif k in raw:
            out[k] = KEYS[k].effective(raw[k])
        else:
            out[k] = defaults[k]
    return out


def all_plan_timeouts(data=None):
    """Return resolved {plan: {display_off, sleep_after, display_off_battery, sleep_after_battery}}."""
    raw = (config.read(CFG) or {}) if data is None else (data or {})
    return {p: timeouts_for_plan(p, data=raw) for p in PLANS}


def settings(plan=None, data=None, active=None):
    raw = (config.read(CFG) or {}) if data is None else (data or {})
    eff = cli.effective(KEYS, raw)
    eff.update(timeouts_for_plan(plan=plan, data=raw, active=active))
    return eff


def cooling_state(probe=None):
    """Cooling profile and verified fan-control readout (read-only unless probe=True or test sysroot)."""
    if probe is None:
        probe = bool(os.environ.get(cooling.SYSROOT_ENV)) and not automation.in_environ()
    return cooling.inspect(probe=probe)


def minute_seconds():
    """Seconds in a 'minute' (tests shorten it)."""
    try:
        return max(0.05, float(env("MINUTE", "60")))
    except ValueError:
        return 60.0


# ------------------------------------------------------------------ state for --status
def outside_state():
    """Fields --status adds, built in the asking process (handler running or not)."""
    rows = inhibitors()
    info = plans()
    ours = keys_holder(rows, WHO_NAMES)
    xf = xfpm_pids()
    holders = keys_holders(rows)
    if ours:
        handled = APP
    elif xf or keys_holder(rows, XFPM):
        handled = XFPM
    elif holders:
        handled = holders[0]["who"]
    else:
        handled = None
    return {"plan": info.get("active"), "plans_offered": info.get("offered"),
            "plan_drivers": info.get("drivers"),
            "inhibitor_held": bool(ours), "inhibitor_pid": ours,
            "power_key_handled_by": handled,
            "power_key_unhandled_means": None if handled else "logind HandlePowerKey (default: poweroff at once)",
            XFPM.replace("-", "_"): {"pids": xf, "holds_keys": bool(keys_holder(rows, XFPM))},
            "can_suspend": can("suspend"), "can_hibernate": can("hibernate"),
            "upower": upower(), 
            "logind_reachable": rows is not None}


def daemon_status(timeout=1.0):
    """The running handler's STATUS reply as a dict, or None."""
    s = sock()
    r = instance.ask(s, "STATUS", timeout=timeout) if os.path.exists(s) else None
    if not r:
        return None
    try:
        return json.loads(r)
    except ValueError:
        return None


def _clear_active_plan_overrides(raw, values, active):
    """When top-level timeout keys are written directly (--set), clear matching per-plan keys
    on the active plan so the global --set takes immediate effect."""
    per_plan = raw.get("plan_timeouts")
    if not isinstance(per_plan, dict):
        return None
    pmap = per_plan.get(active)
    if not isinstance(pmap, dict):
        return None
    changed = False
    new_per = {k: (dict(v) if isinstance(v, dict) else v) for k, v in per_plan.items()}
    for k in TIMEOUT_KEYS:
        if k in values and k in new_per[active]:
            new_per[active].pop(k, None)
            changed = True
    return new_per if changed else None


def send_settings(values):
    """Save settings: through the running handler (applies at once), else into the file.
    Returns (ok, text)."""
    try:
        cli.parse_many(KEYS, values)
    except (cli.Bad, ValueError) as e:
        return False, str(e)
    s = sock()
    r = instance.ask(s, "SETMANY " + json.dumps(values), timeout=3) if os.path.exists(s) else None
    if r is None:
        raw = config.read(CFG) or {}
        merge = dict(values)
        if any(k in TIMEOUT_KEYS for k in values):
            new_per = _clear_active_plan_overrides(raw, values, active_plan())
            if new_per is not None:
                merge["plan_timeouts"] = new_per
        config.merge_write(CFG, merge)
        return True, "saved (handler not running)"
    if r.startswith("OK"):
        return True, "applied"
    return False, r.removeprefix("ERR ").strip() or "the handler did not answer"


def send_plan_timeouts(plan, values):
    """Save per-plan timeout settings for PLAN through the running handler or config.json."""
    plan = normalize_plan(plan)
    if plan not in PLANS:
        return False, "unknown plan %r" % (plan,)
    bad = [k for k in values if k not in TIMEOUT_KEYS]
    if bad:
        return False, "invalid timeout key(s): %s" % ", ".join(bad)
    try:
        parsed = cli.parse_many({k: KEYS[k] for k in TIMEOUT_KEYS}, values)
    except (cli.Bad, ValueError) as e:
        return False, str(e)
    s = sock()
    r = instance.ask(s, "SET_PLAN_TIMEOUTS " + json.dumps({"plan": plan, "values": parsed}), timeout=3) if os.path.exists(s) else None
    if r is None:
        raw = config.read(CFG) or {}
        per_plan = dict(raw.get("plan_timeouts") or {}) if isinstance(raw.get("plan_timeouts"), dict) else {}
        pmap = dict(per_plan.get(plan) or {}) if isinstance(per_plan.get(plan), dict) else {}
        pmap.update(parsed)
        per_plan[plan] = pmap
        config.merge_write(CFG, {"plan_timeouts": per_plan})
        return True, "saved (handler not running)"
    if r.startswith("OK"):
        return True, "applied"
    return False, r.removeprefix("ERR ").strip() or "the handler did not answer"
