"""System > Battery: the reader (no Qt) and the battery saver switch.

    /sys/class/power_supply/<BAT*>/   type Battery (scope not Device: a mouse's battery is left out):
                                      capacity, status, energy_now / energy_full / power_now (µWh, µW) or
                                      charge_* / current_now (µAh, µA) with voltage_now
    /sys/class/power_supply/<AC*>/online   on mains power or not
    powerprofilesctl get / set power-saver | balanced   Battery saver (power-profiles-daemon); off = the
                                      profile that was in force before saver went on (balanced when unknown)

present(): any battery of the computer. Read through NFUA_SETTINGS_ROOT in tests; powerprofilesctl is a
stand-in there (mouse._tool fence).

Untrustworthy controllers (H-37, the same rule as the taskbar's battery part, nfua-taskbar battery.py
unreliable()): a battery whose cycle_count reads 0 AND whose full capacity equals its design capacity exactly
(energy_full == energy_full_design, or charge_full == charge_full_design; both numbers present and not 0)
has a controller that makes its numbers up. Then no time to full is computed (its charging current jumps
around: a made-up "9 h 6 min to full"), and the health is "Unknown"; the charge level and the time left on
battery are still shown. A missing cycle_count file is not taken as 0.
"""
import glob
import os

import store
from model import SetError

PS = "/sys/class/power_supply"


def _base():
    return os.environ.get("NFUA_SETTINGS_ROOT", "") + PS


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def batteries():
    out = []
    for d in sorted(glob.glob(_base() + "/*")):
        if _read(d + "/type") != "Battery" or (_read(d + "/scope") or "").lower() == "device":
            continue
        out.append(d)
    return out


def present():
    return bool(batteries())


def on_mains():
    for d in glob.glob(_base() + "/*"):
        if _read(d + "/type") == "Mains" and _read(d + "/online") == "1":
            return True
    return False


def _num(d, name):
    v = _read(d + "/" + name)
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def unreliable(d):
    """True when the battery folder D looks made up by its controller (see the module text)."""
    if _num(d, "cycle_count") != 0:
        return False
    for unit in ("energy", "charge"):
        full, design = _num(d, unit + "_full"), _num(d, unit + "_full_design")
        if full and design and full == design:
            return True
    return False


def health_percent(bats=None):
    """Full capacity as a % of the design capacity of all batteries together, or None (Unknown): a battery
    without design numbers, or one whose controller makes its numbers up (unreliable())."""
    bats = batteries() if bats is None else bats
    full = design = 0
    for d in bats:
        if unreliable(d):
            return None
        for unit in ("energy", "charge"):
            f, g = _num(d, unit + "_full"), _num(d, unit + "_full_design")
            if f and g:
                full, design = full + f, design + g
                break
        else:
            return None
    return int(round(100.0 * full / design)) if design > 0 else None


def health():
    """"Health: 94 %" or "Health: Unknown" (the Battery page's line)."""
    if not batteries():
        raise store.Missing("no battery")
    h = health_percent()
    return "Health: %s" % ("Unknown" if h is None else "%d %%" % h)


def state():
    """{"level": %, "status", "mains", "watts", "minutes": time left (discharging) or to full, None,
    "reliable": False when a battery's controller makes its numbers up (no time to full then),
    "health": % of the design capacity or None (Unknown)}."""
    bats = batteries()
    if not bats:
        raise store.Missing("no battery")
    now = full = rate = 0
    status = []
    for d in bats:
        e_now, e_full, p = _num(d, "energy_now"), _num(d, "energy_full"), _num(d, "power_now")
        if e_now is None:                                       # charge_* in µAh, current in µA: × voltage
            v = (_num(d, "voltage_now") or 0) / 1e6
            c_now, c_full, cur = _num(d, "charge_now"), _num(d, "charge_full"), _num(d, "current_now")
            e_now = c_now * v if c_now is not None else None
            e_full = c_full * v if c_full is not None else None
            p = cur * v if cur is not None else None
        if e_now is not None and e_full:
            now += e_now
            full += e_full
        rate += abs(p or 0)
        status.append(_read(d + "/status") or "Unknown")
    level = round(100.0 * now / full) if full else (_num(bats[0], "capacity") or 0)
    mains = on_mains()
    reliable = not any(unreliable(d) for d in bats)
    minutes = None
    if rate > 0:
        if "Discharging" in status:
            minutes = round(60.0 * now / rate)
        elif "Charging" in status and full and reliable:          # a made-up controller: no time to full (H-37)
            minutes = round(60.0 * max(0, full - now) / rate)
    return {"level": max(0, min(100, level)), "status": status[0] if len(set(status)) == 1 else ", ".join(status),
            "mains": mains, "watts": round(rate / 1e6, 1) if rate else None, "minutes": minutes,
            "reliable": reliable, "health": health_percent(bats)}


def summary():
    s = state()
    line = "%d %%   %s" % (s["level"], {"Discharging": "on battery", "Charging": "charging", "Full": "fully charged",
                                         "Not charging": "plugged in, not charging"}.get(s["status"], s["status"].lower()))
    if s["minutes"] is not None:
        h, m = divmod(s["minutes"], 60)
        line += "   (%s%d min %s)" % ("%d h " % h if h else "", m, "left" if s["status"] == "Discharging" else "to full")
    return line


def usage():
    s = state()
    out = ["Power draw now: %s" % ("%.1f W" % s["watts"] if s["watts"] is not None else "not reported")]
    out.append("Battery use per app is not measured on this system; Task Manager shows what uses the processor.")
    return out


# ------------------------------------------------------------------ battery saver (power-profiles-daemon)
def _ppd():
    import mouse
    try:
        return mouse._tool("powerprofilesctl")
    except mouse.MouseError as e:
        raise store.Missing(str(e))


def saver():
    rc, out, err = store.run_split([_ppd(), "get"], timeout=5)
    if rc != 0:
        raise store.Missing("powerprofilesctl get failed (%s)" % (err or out).strip())
    return out.strip() == "power-saver"


def gate():
    """None, or why this process may not switch Battery saver (full-control rule: an automation session only reads; a test
    run's powerprofilesctl is its sandbox stand-in, mouse._tool)."""
    import netedit
    return netedit.session_gate("Battery saver is switched", sandbox=netedit.sandboxed())


def set_saver(on):
    why = gate()
    if why:
        raise SetError(why)
    try:
        exe = _ppd()
    except store.Missing as e:
        raise SetError(str(e))
    rc, out, err = store.run_split([exe, "get"], timeout=5)
    cur = out.strip() if rc == 0 else ""
    keep = store.own_config("saver-before")
    if on:
        if cur and cur != "power-saver":
            try:
                store.atomic_write(keep, cur + "\n")
            except OSError:
                pass
        target = "power-saver"
    else:
        target = (_read(keep) or "balanced") if cur == "power-saver" else cur or "balanced"
    rc, out, err = store.run_split([exe, "set", target], timeout=10)
    if rc != 0:
        raise SetError((err or out).strip() or "powerprofilesctl refused")
    store.log_change("battery saver (power profile)", cur, target, "powerprofilesctl set")
