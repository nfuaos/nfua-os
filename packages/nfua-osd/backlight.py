"""Screen brightness devices: laptop panels through /sys/class/backlight + logind, external
monitors through DDC/CI (ddcutil). Standard library + Gio only (no Qt), for the front end.

Devices (ids):
    backlight:<name>   an internal panel. Read from sysfs; written through logind's
                       org.freedesktop.login1.Session.SetBrightness("backlight", name, raw)
                       on the caller's session (no root), or straight to sysfs when logind
                       refuses and the file is writable (a udev rule may allow it).
    ddc:<bus>          an external monitor over DDC/CI (VCP 0x10), only when asked for
                       explicitly or listed with ddc=True: ddcutil is slow (~1 s) and a desktop's
                       own brightness keys may set the monitor themselves.

Picking the panel (as the kernel's own docs advise): firmware > platform > raw; a raw one only
when nothing else exists. Percent <-> raw: round(raw * 100 / max). An internal panel is never set
below MIN_PERCENT (5 %) of its max_brightness, whatever is asked (0 included): raw 1 of 96000 or of
4882 is a black panel on real laptops, and raw 0 may switch the panel off. External DDC/CI monitors
are not floored (a desktop monitor at 0 is a deliberate choice).

Test stand-ins: NFUA_OSD_SYSFS (root that holds class/backlight), NFUA_OSD_LOGIND_BUS (a D-Bus
address with a stand-in logind), NFUA_OSD_DDCUTIL (the ddcutil to run).
"""

import os
import subprocess

TYPES = {"firmware": 0, "platform": 1, "raw": 2}
LOGIND = "org.freedesktop.login1"
DDC_TIMEOUT = 8


def sysfs():
    return os.environ.get("NFUA_OSD_SYSFS") or "/sys"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def to_percent(raw, mx):
    return max(0, min(100, int(round(raw * 100.0 / mx)))) if mx else 0


MIN_PERCENT = 5                         # an internal panel's lowest level: still readable


def floor_raw(mx):
    """The lowest raw value an internal panel is set to: MIN_PERCENT of max, rounded up, at least 1."""
    return max(1, (int(mx) * MIN_PERCENT + 99) // 100) if mx else 0


def to_raw(pct, mx, kind=None):
    """Percent -> raw for an internal panel (any type): never below floor_raw(mx), never above mx."""
    raw = int(round(max(0, min(100, pct)) * mx / 100.0))
    return min(max(raw, floor_raw(mx)), mx)


def panels():
    """Internal panels, best first: [{id, name, type, raw, max, level, path}]."""
    base = os.path.join(sysfs(), "class", "backlight")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for name in names:
        d = os.path.join(base, name)
        mx = _int(_read(os.path.join(d, "max_brightness")))
        raw = _int(_read(os.path.join(d, "actual_brightness")))
        if raw is None:
            raw = _int(_read(os.path.join(d, "brightness")))
        if not mx or mx <= 0 or raw is None:
            continue
        kind = _read(os.path.join(d, "type")) or "raw"
        out.append({"id": "backlight:" + name, "name": name, "kind": "internal",
                    "type": kind if kind in TYPES else "raw", "raw": raw, "max": mx,
                    "level": to_percent(raw, mx), "min": MIN_PERCENT, "path": d})
    out.sort(key=lambda p: (TYPES[p["type"]], p["name"]))
    # A raw interface next to a firmware / platform one is the same panel driven twice:
    # list it, but only the first is the panel's default.
    return out


# --------------------------------------------------------------------------- logind
def _bus():
    from gi.repository import Gio
    addr = os.environ.get("NFUA_OSD_LOGIND_BUS")
    if addr:
        return Gio.DBusConnection.new_for_address_sync(
            addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def _session_path(bus):
    """The caller's own session (XDG_SESSION_ID), else logind's 'auto'."""
    from gi.repository import GLib
    sid = os.environ.get("XDG_SESSION_ID")
    if sid:
        try:
            r = bus.call_sync(LOGIND, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                              "GetSession", GLib.Variant("(s)", (sid,)), None, 0, 3000, None)
            return r.unpack()[0]
        except Exception:
            pass
    return "/org/freedesktop/login1/session/auto"


def logind_set(name, raw):
    """SetBrightness through logind. Returns None on success, else the error text."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import GLib
        bus = _bus()
        bus.call_sync(LOGIND, _session_path(bus), "org.freedesktop.login1.Session",
                      "SetBrightness", GLib.Variant("(ssu)", ("backlight", name, int(raw))),
                      None, 0, 3000, None)
        return None
    except Exception as e:
        return str(e) or e.__class__.__name__


def set_panel(panel, pct):
    """Set an internal panel to pct. Returns (ok, detail)."""
    raw = to_raw(pct, panel["max"], panel["type"])
    err = logind_set(panel["name"], raw)
    if err is None:
        return True, "logind"
    try:
        with open(os.path.join(panel["path"], "brightness"), "w") as f:
            f.write("%d\n" % raw)
        return True, "sysfs"
    except OSError:
        return False, "logind refused (%s) and %s is not writable" % (err, panel["name"])


# --------------------------------------------------------------------------- DDC/CI
def _ddcutil(*args):
    exe = os.environ.get("NFUA_OSD_DDCUTIL") or "ddcutil"
    try:
        r = subprocess.run([exe] + list(args), capture_output=True, text=True,
                           timeout=DDC_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def ddc_buses():
    """I2C bus numbers of DDC/CI monitors (brightness-toggle's remembered bus first)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or ""
    known = _int(_read(os.path.join(run, "brightness-toggle.bus"))) if run else None
    out = _ddcutil("detect", "--brief") or ""
    buses = []
    for line in out.splitlines():
        if "/dev/i2c-" in line:
            n = _int(line.split("/dev/i2c-", 1)[1].split()[0])
            if n is not None and n not in buses:
                buses.append(n)
    if known is not None and known in buses:
        buses.remove(known)
        buses.insert(0, known)
    return buses


def ddc_vcp(bus):
    """(current, max) raw values of VCP 10 (brightness) on a DDC/CI monitor, or None."""
    out = _ddcutil("--bus", str(bus), "--skip-ddc-checks", "--brief", "--terse", "getvcp", "10")
    for line in (out or "").splitlines():
        p = line.split()
        if len(p) >= 5 and p[0] == "VCP":
            cur, mx = _int(p[3]), _int(p[4])
            if cur is not None:
                return cur, (mx if mx and mx > 0 else None)
    return None


def ddc_percent(cur, mx):
    return to_percent(cur, mx) if mx and mx != 100 else max(0, min(100, cur))


def ddc_raw(pct, mx):
    """The raw VCP 10 value for a percentage: scaled to the monitor's own max (many report 100,
    some 50, 255 or 1000); an unknown max (None) writes the percentage itself, as before."""
    pct = max(0, min(100, pct))
    return int(round(pct * mx / 100.0)) if mx and mx != 100 else pct


def ddc_get(bus):
    v = ddc_vcp(bus)
    return None if v is None else ddc_percent(*v)


def ddc_set(bus, pct, mx=None):
    """Set a percentage. `mx` = the monitor's max from a read just before (find() keeps it);
    not given = read it now (one more getvcp)."""
    if mx is None:
        v = ddc_vcp(bus)
        mx = v[1] if v else None
    ok = _ddcutil("--bus", str(bus), "--skip-ddc-checks", "--noverify", "setvcp", "10",
                  str(ddc_raw(pct, mx))) is not None
    return ok, "ddc/ci" if ok else "ddcutil failed on bus %d" % bus


def monitors():
    out = []
    for bus in ddc_buses():
        v = ddc_vcp(bus)
        if v is not None:
            out.append({"id": "ddc:%d" % bus, "name": "i2c-%d" % bus, "kind": "external",
                        "type": "ddc", "level": ddc_percent(*v), "bus": bus, "raw": v[0], "max": v[1]})
    return out


# --------------------------------------------------------------------------- one view
def devices(ddc=False):
    return panels() + (monitors() if ddc else [])


def choose(devs, preferred="auto"):
    """The device the keys and plain `brightness N` act on: the preferred id when present,
    else the internal panel (first), else nothing (only external monitors: brightness-toggle's
    job, unchanged)."""
    for d in devs:
        if preferred != "auto" and d["id"] == preferred:
            return d
    for d in devs:
        if d["kind"] == "internal":
            return d
    return None


def find(dev_id):
    if dev_id.startswith("backlight:"):
        for p in panels():
            if p["id"] == dev_id:
                return p
        return None
    if dev_id.startswith("ddc:"):
        bus = _int(dev_id[4:])
        if bus is None:
            return None
        v = ddc_vcp(bus)
        return None if v is None else {"id": dev_id, "kind": "external", "type": "ddc",
                                       "level": ddc_percent(*v), "bus": bus, "raw": v[0], "max": v[1]}
    return None


def set_level(dev, pct):
    if dev["kind"] == "internal":
        return set_panel(dev, pct)
    return ddc_set(dev["bus"], pct, dev.get("max"))


def public(dev):
    """The JSON shape (no paths)."""
    return {k: v for k, v in dev.items() if k != "path"}
