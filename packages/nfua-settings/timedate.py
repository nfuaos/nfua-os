"""Time & language > Date & time: the back end (no Qt).

Clock format and first day of the week (shell-wide, read by every app through the library):
    formats()                     {"clock": "system"|"12"|"24", "week_start": "system"|"monday"…"sunday"}
    set_formats(clock=, week_start=)
                                  the library's nfua_common.fmt setting once it exists (set_clock /
                                  set_week_start); until then this adapter writes the same two keys into
                                  the shell-wide region file (unknown keys kept, atomic)
    sample(...)                   the time / first day a choice gives (for the page's live sample)

The system clock through systemd-timedated (org.freedesktop.timedate1, polkit decides who may change it):
    clock_state()                 {"timezone", "ntp", "can_ntp", "synced", "local_rtc"}
    zones()                       [(zone, "(UTC+02:00) Europe/Kyiv")] sorted by offset, then name
    set_ntp(on, done) / set_timezone(zone, done)     async, only from the user's click
    set_local_rtc(on, done)       the hardware clock in local time (dual-boot fix) or UTC: SetLocalRTC, async

Automatic time zone (GeoClue, OFF unless the user turns it on):
    auto_timezone() / set_auto_timezone(on)
                                  ~/.config/nfua/settings/datetime.json {"auto_timezone": bool} + the
                                  sign-in entry ~/.config/autostart/nfua-settings-autotimezone.desktop
                                  (`nfua-settings --auto-timezone`), written when on, removed when off
    locate(timeout)               (latitude, longitude, accuracy m) from GeoClue (city level)
    nearest_zone(lat, lon)        the zone1970.tab zone whose main city is nearest
    detect_and_set(interactive)   both + SetTimezone when it differs; returns a line for the log / page

Tests: $NFUA_SETTINGS_ZONEINFO (a folder with zone1970.tab) and the private system bus of the test.
"""
import json
import math
import os
import time

import store
import sysdbus
import wire  # noqa: F401  (finds the library)
from nfua_common import fmt

TD = ("org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.timedate1")
GC_NAME = "org.freedesktop.GeoClue2"
GC_MANAGER = "/org/freedesktop/GeoClue2/Manager"
GEOCLUE_ID = "nfua-settings"                  # the DesktopId Settings gives GeoClue (system/geoclue-nfua-settings.conf)
GC_ACCURACY_CITY = 4
SYSTEM = "system"
CLOCKS = (("system", "Follow the regional format"), ("24", "24-hour"), ("12", "12-hour (AM / PM)"))
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
AUTOSTART = "nfua-settings-autotimezone.desktop"
def _old_autostart():
    try:
        from nfua_common import apps
        old = apps.names("nfua-settings", kind="folder")[1:]
        return (old[0] + "-autotimezone.desktop") if old else None
    except Exception:
        return None


OLD_AUTOSTART = _old_autostart()      # legacy name before the rename: replaced at the next change
PRIVACY = ("When this is on, Settings asks the location service (GeoClue) where this PC is: once now and at "
           "each sign-in. GeoClue works it out from nearby Wi-Fi networks or your internet address with an online "
           "service (beaconDB), to about a city. Only the time zone is kept; the position is not stored or sent "
           "anywhere else. Off by default.")


class TimeError(Exception):
    pass


# ------------------------------------------------------------------ clock format + first day of the week
def _lib():
    """The library's own setter, when it has one (nfua_common.fmt clock / week start)."""
    return getattr(fmt, "set_clock", None) and getattr(fmt, "set_week_start", None) and fmt


def _read_file():
    try:
        with open(fmt.region_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def formats():
    """{"clock", "week_start"} as written; anything unknown = "system"."""
    if _lib():
        s = fmt.region().get("settings", {})
    else:
        s = _read_file()
    c, w = s.get("clock"), s.get("week_start")
    return {"clock": c if c in ("12", "24") else SYSTEM, "week_start": w if w in DAYS else SYSTEM}


def set_formats(clock=None, week_start=None):
    if clock is not None and clock not in (SYSTEM, "12", "24"):
        raise TimeError("clock must be system, 12 or 24, not %r" % (clock,))
    if week_start is not None and week_start not in (SYSTEM,) + DAYS:
        raise TimeError("first day of the week must be system or a day name, not %r" % (week_start,))
    old = formats()
    lib = _lib()
    try:
        if lib:
            if clock is not None:
                lib.set_clock(clock)
            if week_start is not None:
                lib.set_week_start(week_start)
        else:
            from nfua_common import config
            changes = {k: v for k, v in (("clock", clock), ("week_start", week_start)) if v is not None}
            if changes:
                p = fmt.region_file()
                os.makedirs(os.path.dirname(p), exist_ok=True)
                config.merge_write(p, changes, indent=2, replace_broken=True)
    except (OSError, ValueError) as e:
        raise TimeError(str(e))
    store.log_change("clock format", old, formats(), store.tilde(fmt.region_file()))


def sample(clock=None, week_start=None, when=None):
    """{"time", "time_long", "first_day", "twelve"} for a choice (None = as written), with the dates format."""
    cur = formats()
    clock = cur["clock"] if clock is None else clock
    week_start = cur["week_start"] if week_start is None else week_start
    r = fmt.Region(fmt.region()["settings"].get("numbers", "system"), fmt.region()["settings"].get("dates", "system"))
    twelve = r.twelve_hour if clock == SYSTEM else clock == "12"
    if twelve and not r.twelve_hour:
        r.am_pm = ["AM", "PM"]
    r.twelve_hour = twelve
    r.patterns["time"] = "%-I:%M %p" if twelve else "%H:%M"
    r.patterns["time_long"] = "%-I:%M:%S %p" if twelve else "%H:%M:%S"
    first = r.first_weekday if week_start == SYSTEM else DAYS.index(week_start)
    return {"time": r.time(when), "time_long": r.time(when, long=True), "first_day": DAY_NAMES[first],
            "twelve": twelve, "region_first_day": DAY_NAMES[r.first_weekday],
            "region_twelve": fmt.Region(*(fmt.region()["settings"].get(k, "system") for k in ("numbers", "dates"))).twelve_hour}


# ------------------------------------------------------------------ the system clock (timedate1)
def clock_state():
    try:
        p = sysdbus.props(*TD)
    except sysdbus.BusError as e:
        raise store.Missing("systemd-timedated does not answer (%s)" % e)
    return {"timezone": p.get("Timezone", ""), "ntp": bool(p.get("NTP")), "can_ntp": bool(p.get("CanNTP")),
            "synced": bool(p.get("NTPSynchronized")), "local_rtc": bool(p.get("LocalRTC"))}


def zoneinfo_dir():
    return os.environ.get("NFUA_SETTINGS_ZONEINFO") or "/usr/share/zoneinfo"


def _offset(zone, when=None):
    try:
        from zoneinfo import ZoneInfo
        import datetime
        d = datetime.datetime.fromtimestamp(when or time.time(), ZoneInfo(zone)).utcoffset()
        return int(d.total_seconds()) if d is not None else 0
    except Exception:                                                   # noqa: BLE001
        return 0


def zone_label(zone, when=None):
    off = _offset(zone, when)
    sign = "+" if off >= 0 else "-"
    off = abs(off)
    return "(UTC%s%02d:%02d) %s" % (sign, off // 3600, off % 3600 // 60, zone.replace("_", " "))


def zones(when=None):
    """[(zone, label)] from timedate1's ListTimezones, else zone1970.tab; sorted by UTC offset, then name."""
    names = []
    try:
        names = list(sysdbus.call(*TD, "ListTimezones", reply="(as)")[0])
    except sysdbus.BusError:
        names = [z for _cc, _ll, z in _tab()]
    names = sorted(set(n for n in names if n and "/" in n or n == "UTC"))
    out = [(z, zone_label(z, when)) for z in names]
    out.sort(key=lambda zl: (_offset(zl[0], when), zl[0]))
    return out


def set_ntp(on, done):
    why = sysdbus.gate()
    if why:
        done(why)
        return
    sysdbus.call_async(*TD, "SetNTP", "(bb)", (bool(on), True), lambda err, _r: done(err))
    store.log_change("ntp", None, bool(on), "timedate1 SetNTP")


def set_timezone(zone, done):
    why = sysdbus.gate()
    if why:
        done(why)
        return
    if not os.path.isfile(os.path.join(zoneinfo_dir(), zone)) and not os.environ.get("NFUA_SETTINGS_CALLS"):
        done("%s is not a known time zone" % zone)
        return
    sysdbus.call_async(*TD, "SetTimezone", "(sb)", (zone, True), lambda err, _r: done(err))
    store.log_change("timezone", None, zone, "timedate1 SetTimezone")


def set_local_rtc(on, done):
    """Keep the hardware clock in local time (True: what another system on the same computer may expect, the
    dual-boot fix) or in UTC (False, the usual way on Linux): timedate1 SetLocalRTC(local, fix_system=False,
    interactive=True), so polkit asks for the password where it must; the system clock keeps its time and the
    hardware clock is written from it (as `timedatectl set-local-rtc`). Only from the user's click; an automation
    session or a test off its own bus is refused (sysdbus.gate). done(error text or None)."""
    why = sysdbus.gate()
    if why:
        done(why)
        return
    def answered(err, _r):
        if not err:
            store.log_change("hardware clock in local time", not on, bool(on), "timedate1 SetLocalRTC")
        done(err)
    sysdbus.call_async(*TD, "SetLocalRTC", "(bbb)", (bool(on), False, True), answered)


# ------------------------------------------------------------------ automatic time zone (GeoClue)
def _settings_file():
    return store.own_config("datetime.json")


def _autostart_file():
    return store.config_home("autostart", AUTOSTART)


def auto_timezone():
    try:
        with open(_settings_file(), encoding="utf-8") as f:
            return bool(json.load(f).get("auto_timezone"))
    except (OSError, ValueError, AttributeError):
        return False


def autostart_text():
    return ("[Desktop Entry]\nType=Application\nName=Set time zone automatically\n"
            "Comment=Settings > Time & language > Date & time: asks GeoClue once and sets the time zone\n"
            "Exec=nfua-settings --auto-timezone\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n"
            "OnlyShowIn=XFCE;\n")


def set_auto_timezone(on):
    """The switch: the setting file and the sign-in entry (user files only; nothing is located here)."""
    old = auto_timezone()
    try:
        d = {}
        try:
            with open(_settings_file(), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            pass
        d = d if isinstance(d, dict) else {}
        d["auto_timezone"] = bool(on)
        _write(_settings_file(), json.dumps(d, indent=1) + "\n")
        if on:
            _write(_autostart_file(), autostart_text())
        old_paths = [store.config_home("autostart", OLD_AUTOSTART)] if OLD_AUTOSTART else []
        for f in ([_autostart_file()] if not on else []) + old_paths:
            try:
                os.unlink(f)
            except FileNotFoundError:
                pass
    except OSError as e:
        raise TimeError(str(e))
    store.log_change("auto timezone", old, bool(on), store.tilde(_settings_file()))


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _coord(s):
    """ISO 6709 '+4527' / '+045027' / '-0742530' -> degrees."""
    sign = -1 if s[0] == "-" else 1
    s = s[1:]
    if len(s) in (4, 5):
        deg, mins, sec = s[:-2], s[-2:], "0"
    else:
        deg, mins, sec = s[:-4], s[-4:-2], s[-2:]
    return sign * (int(deg) + int(mins) / 60 + int(sec) / 3600)


def _tab():
    """[(countries, (lat, lon), zone)] of zone1970.tab."""
    out = []
    try:
        with open(os.path.join(zoneinfo_dir(), "zone1970.tab"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("#") or not line.strip():
                    continue
                p = line.rstrip("\n").split("\t")
                if len(p) < 3:
                    continue
                c = p[1]
                cut = max(c.rfind("+"), c.rfind("-"))
                try:
                    out.append((p[0], (_coord(c[:cut]), _coord(c[cut:])), p[2]))
                except (ValueError, IndexError):
                    continue
    except OSError:
        pass
    return out


def nearest_zone(lat, lon):
    best, zone = None, None
    for _cc, (la, lo), z in _tab():
        p1, p2 = math.radians(lat), math.radians(la)
        dl = math.radians(lo - lon)
        d = math.acos(max(-1.0, min(1.0, math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl))))
        if best is None or d < best:
            best, zone = d, z
    return zone


def geoclue_available():
    """True when org.freedesktop.GeoClue2 is running or D-Bus-activatable on the system bus."""
    try:
        conn = sysdbus.bus()
        owned = sysdbus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "NameHasOwner", "(s)", (GC_NAME,), "(b)", conn=conn)[0]
        if owned:
            return True
        names = sysdbus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "ListActivatableNames", reply="(as)", conn=conn)[0]
        return GC_NAME in names
    except sysdbus.BusError:
        return False


def locate(timeout=20):
    """(lat, lon, accuracy) from GeoClue at city level; TimeError with a plain reason."""
    if not geoclue_available():
        raise TimeError("the location service (GeoClue2) is not installed on this system")
    try:
        conn = sysdbus.bus()
        client = sysdbus.call(GC_NAME, GC_MANAGER, GC_NAME + ".Manager", "GetClient", reply="(o)", conn=conn)[0]
        iface = GC_NAME + ".Client"
        sysdbus.set_prop(GC_NAME, client, iface, "DesktopId", "s", GEOCLUE_ID, conn=conn)
        sysdbus.set_prop(GC_NAME, client, iface, "RequestedAccuracyLevel", "u", GC_ACCURACY_CITY, conn=conn)
        sysdbus.call(GC_NAME, client, iface, "Start", conn=conn, timeout=timeout * 1000)
    except sysdbus.BusError as e:
        name = getattr(e, "name", "")
        if name.endswith(("AccessDenied", "NotAuthorized")) or "not allowed" in str(e).lower() or \
                "agent" in str(e).lower():
            raise TimeError("GeoClue did not allow Settings to ask (%s). It needs the one-time system file "
                            "/etc/geoclue/conf.d/90-nfua-settings.conf (an administrator step)." % e)
        raise TimeError("the location service (GeoClue) does not answer (%s)" % e)
    try:
        end = time.time() + timeout
        while time.time() < end:
            loc = sysdbus.props(GC_NAME, client, iface, conn=conn).get("Location", "/")
            if loc and loc != "/":
                p = sysdbus.props(GC_NAME, loc, GC_NAME + ".Location", conn=conn)
                return float(p["Latitude"]), float(p["Longitude"]), float(p.get("Accuracy", 0))
            time.sleep(0.2)
        raise TimeError("the location service found no position within %d seconds" % timeout)
    except (sysdbus.BusError, KeyError, ValueError) as e:
        raise TimeError("the location service gave no position (%s)" % e)
    finally:
        try:
            sysdbus.call(GC_NAME, client, iface, "Stop", conn=conn)
        except sysdbus.BusError:
            pass


def detect(timeout=20):
    """{"zone", "lat", "lon", "accuracy"}: where GeoClue puts this PC and the nearest zone."""
    lat, lon, acc = locate(timeout)
    zone = nearest_zone(lat, lon)
    if not zone:
        raise TimeError("no time zone list (%s/zone1970.tab)" % zoneinfo_dir())
    return {"zone": zone, "lat": lat, "lon": lon, "accuracy": acc}


def detect_and_set(timeout=20):
    """The sign-in run (`nfua-settings --auto-timezone`): only while the switch is on. Returns a line."""
    if not auto_timezone():
        return "Set time zone automatically is off: nothing asked."
    why = sysdbus.gate()
    if why:
        return "Not checked: %s" % why
    try:
        found = detect(timeout)
        now = clock_state()["timezone"]
    except (TimeError, store.Missing) as e:
        return "Time zone not checked: %s" % e
    if found["zone"] == now:
        return "Time zone %s is right for this place; nothing changed." % now
    try:
        sysdbus.call(*TD, "SetTimezone", "(sb)", (found["zone"], False), timeout=20000)
    except sysdbus.BusError as e:
        return "Time zone %s found, not set: %s" % (found["zone"], e)
    store.log_change("timezone (automatic)", now, found["zone"], "timedate1 SetTimezone")
    return "Time zone set to %s (was %s)." % (found["zone"], now)
