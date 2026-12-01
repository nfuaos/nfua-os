"""Laptop cooling and fan profile integration (M-201).

Three progressive tiers, all respecting $NFUA_POWER_SYSROOT (default `/`) for isolated
testing against temporary sysfs trees, and all read-only inside agent sessions:

1. Standard kernel ACPI `platform_profile`:
   Inspects `/sys/firmware/acpi/platform_profile` and
   `/sys/firmware/acpi/platform_profile_choices`, mapping power plans (`performance`,
   `balanced`, `power-saver`) to matching supported profiles (`performance`, `balanced`,
   `low-power` / `quiet`).

2. Verified `hwmon` `pwm*_enable` / fan-boost fallback:
   Scans `/sys/class/hwmon/hwmon*/pwm*_enable`. A fan-boost control is ONLY exposed or
   used after a verified write+readback probe confirms the firmware accepts the write
   without `EINVAL`/`EOPNOTSUPP`/`PermissionError` AND reading the attribute back confirms
   the value actually changed (silent firmware write-ignores are rejected).

3. Vendor ACPI hook blueprint (`lg-laptop` 4-level fan mode):
   Opt-in, helper-ready detection for `/sys/devices/platform/lg-laptop/fan_mode`
   without requiring or bundling unsigned out-of-tree DKMS modules. Maps the ACPI
   `\\XINI.WMAB` `0x040C` specification cleanly:
     0 = Normal
     1 = Low / Silent
     2 = High / Performance
     3 = No Noise
"""

import glob
import os

import libpath  # noqa: F401
from nfua_common import automation  # noqa: E402

SYSROOT_ENV = "NFUA_POWER_SYSROOT"

ACPI_PROFILE = "sys/firmware/acpi/platform_profile"
ACPI_CHOICES = "sys/firmware/acpi/platform_profile_choices"
LG_FAN_MODE = "sys/devices/platform/lg-laptop/fan_mode"

PLAN_TO_PROFILE = {
    "performance": ("performance",),
    "balanced": ("balanced",),
    "power-saver": ("low-power", "quiet"),
}
PROFILE_TEXT = {
    "performance": "Performance",
    "balanced": "Balanced",
    "low-power": "Low power",
    "quiet": "Quiet",
    "balanced-performance": "Balanced performance",
}

LG_FAN_MODES = {
    0: "Normal",
    1: "Low / Silent",
    2: "High / Performance",
    3: "No Noise",
}
LG_FAN_NAMES = {
    "normal": 0,
    "silent": 1,
    "low": 1,
    "performance": 2,
    "high": 2,
    "no-noise": 3,
    "nonoise": 3,
}
PLAN_TO_LG_FAN_MODE = {
    "balanced": 0,
    "power-saver": 1,
    "performance": 2,
}

_PROBE_CACHE = {}


def sysroot(root=None):
    """Return the sysfs root prefix ($NFUA_POWER_SYSROOT or '/')."""
    if root is not None:
        return root
    return os.environ.get(SYSROOT_ENV) or "/"


def clear_cache():
    """Clear cached Tier 2 hwmon probe results (used by tests)."""
    _PROBE_CACHE.clear()


def _join(root, rel):
    return os.path.join(sysroot(root), rel.lstrip("/"))


def _read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read().strip()


def _write_text(path, value):
    with open(path, "w", encoding="utf-8") as f:
        f.write(str(value) + "\n")


def _write_gate():
    if automation.in_environ():
        return "refused from an %s (sysfs writes are read-only)" % automation.label()
    return None


# ------------------------------------------------------------------ Tier 1: ACPI platform_profile
def platform_profile_info(root=None):
    """Read ACPI platform_profile and platform_profile_choices."""
    root = sysroot(root)
    profile_path = _join(root, ACPI_PROFILE)
    choices_path = _join(root, ACPI_CHOICES)
    choices = []
    current = None
    try:
        raw_choices = _read_text(choices_path)
        choices = [c for c in raw_choices.split() if c]
    except OSError:
        choices = []
    try:
        current = _read_text(profile_path) or None
    except OSError:
        current = None
    available = bool(choices or current is not None)
    writable = bool(available and os.path.exists(profile_path) and os.access(profile_path, os.W_OK))
    return {
        "available": available,
        "current": current,
        "choices": choices,
        "writable": writable,
        "path": profile_path,
    }


def profile_for_plan(plan, choices):
    """Return the supported ACPI platform_profile matching power plan PLAN, or None."""
    cands = PLAN_TO_PROFILE.get(plan, ())
    offered = set(choices or ())
    for c in cands:
        if c in offered:
            return c
    return None


def set_platform_profile(target, root=None, reader=None, writer=None):
    """Set ACPI platform_profile to TARGET and read back to confirm it took effect."""
    why = _write_gate()
    if why:
        return False, why
    root = sysroot(root)
    info = platform_profile_info(root)
    if not info["available"]:
        return False, "ACPI platform_profile is not available"
    if info["choices"] and target not in info["choices"]:
        return False, "platform_profile %r is not supported (choices: %s)" % (
            target, ", ".join(info["choices"]))
    path = info["path"]
    read_fn = reader or _read_text
    write_fn = writer or _write_text
    try:
        write_fn(path, target)
        got = (read_fn(path) or "").strip()
    except OSError as e:
        return False, "%s: %s" % (type(e).__name__, e.strerror or str(e))
    if got != target:
        return False, "firmware ignored platform_profile write (expected %r, read back %r)" % (target, got)
    return True, got


# ------------------------------------------------------------------ Tier 2: Verified hwmon pwm*_enable
def scan_hwmon_pwm(root=None):
    """Return candidate hwmon pwm*_enable sysfs paths and basic metadata."""
    root = sysroot(root)
    pattern = os.path.join(root, "sys/class/hwmon/hwmon*/pwm*_enable")
    out = []
    for path in sorted(glob.glob(pattern)):
        hwdir = os.path.dirname(path)
        name = os.path.basename(hwdir)
        try:
            name = _read_text(os.path.join(hwdir, "name")) or name
        except OSError:
            pass
        try:
            current = _read_text(path)
        except OSError:
            current = None
        out.append({
            "path": path,
            "hwmon": os.path.basename(hwdir),
            "name": name,
            "control": os.path.basename(path),
            "current": current,
            "writable": os.access(path, os.W_OK),
        })
    return out


def probe_hwmon_pwm(path, reader=None, writer=None, root=None, force=False):
    """Probe a single pwm*_enable node via write + readback + restore.

    Never trusts a silent or erroring write: if writing raises EINVAL/EOPNOTSUPP/PermissionError
    or reading back does not match the written value, returns verified=False.
    """
    root = sysroot(root)
    key = (os.path.realpath(root), path)
    if not force and reader is None and writer is None and key in _PROBE_CACHE:
        cached = dict(_PROBE_CACHE[key])
        try:
            cached["current"] = _read_text(path)
        except OSError:
            pass
        return cached

    hwdir = os.path.dirname(path)
    name = os.path.basename(hwdir)
    try:
        name = _read_text(os.path.join(hwdir, "name")) or name
    except OSError:
        pass
    base = {
        "path": path,
        "hwmon": os.path.basename(hwdir),
        "name": name,
        "control": os.path.basename(path),
        "verified": False,
        "boost_value": "0",
        "auto_value": "2",
        "current": None,
        "reason": "",
    }
    why = _write_gate()
    if why:
        try:
            base["current"] = (reader or _read_text)(path)
        except OSError:
            pass
        base["reason"] = why
        return base

    def _finish(res):
        if reader is None and writer is None:
            _PROBE_CACHE[key] = dict(res)
        return res

    read_fn = reader or _read_text
    write_fn = writer or _write_text
    if reader is None and writer is None and not os.access(path, os.W_OK):
        try:
            base["current"] = read_fn(path)
        except OSError:
            pass
        base["reason"] = "PermissionError: sysfs attribute is not writable"
        return _finish(base)

    try:
        orig = (read_fn(path) or "").strip()
    except OSError as e:
        base["reason"] = "%s: %s" % (type(e).__name__, e.strerror or str(e))
        return _finish(base)
    base["current"] = orig

    test_val = "0" if orig != "0" else "2"
    wrote = False
    try:
        write_fn(path, test_val)
        wrote = True
        got = (read_fn(path) or "").strip()
    except OSError as e:
        if wrote:
            try:
                write_fn(path, orig)
            except OSError:
                pass
        base["reason"] = "%s: %s" % (type(e).__name__, e.strerror or str(e))
        return _finish(base)

    if got != test_val:
        try:
            write_fn(path, orig)
        except OSError:
            pass
        base["reason"] = "write ignored (expected %r, read back %r)" % (test_val, got)
        return _finish(base)

    # Restore original control mode immediately after verification.
    try:
        write_fn(path, orig)
        restored = (read_fn(path) or "").strip()
    except OSError as e:
        base["reason"] = "restore failed (%s: %s)" % (type(e).__name__, e.strerror or str(e))
        return _finish(base)
    if restored != orig:
        base["reason"] = "restore verification failed (expected %r, read back %r)" % (orig, restored)
        return _finish(base)

    auto_val = "2" if orig == "0" else orig
    res = dict(base, verified=True, current=restored, auto_value=auto_val, reason="verified")
    return _finish(res)


def set_hwmon_fan_boost(enabled, path=None, root=None, reader=None, writer=None):
    """Enable ('0') or restore auto mode on verified hwmon pwm*_enable node(s)."""
    why = _write_gate()
    if why:
        return False, why
    root = sysroot(root)
    targets = [{"path": path}] if path else scan_hwmon_pwm(root)
    if not targets:
        return False, "no hwmon pwm*_enable fan control found"
    verified = []
    reasons = []
    for item in targets:
        p = probe_hwmon_pwm(item["path"], reader=reader, writer=writer, root=root)
        if p["verified"]:
            verified.append(p)
        elif p.get("reason"):
            reasons.append("%s: %s" % (p["control"], p["reason"]))
    if not verified:
        return False, "; ".join(reasons) or "no verified writable hwmon fan control"

    read_fn = reader or _read_text
    write_fn = writer or _write_text
    changed = []
    for p in verified:
        want = p["boost_value"] if enabled else p["auto_value"]
        try:
            write_fn(p["path"], want)
            got = (read_fn(p["path"]) or "").strip()
        except OSError as e:
            return False, "%s: %s" % (p["control"], e.strerror or str(e))
        if got != want:
            return False, "%s ignored write (expected %r, read back %r)" % (p["control"], want, got)
        key = (os.path.realpath(root), p["path"])
        if key in _PROBE_CACHE:
            _PROBE_CACHE[key]["current"] = got
        changed.append("%s=%s" % (p["control"], got))
    return True, ", ".join(changed)


# ------------------------------------------------------------------ Tier 3: lg-laptop fan_mode blueprint
def vendor_fan_info(root=None):
    """Detect optional lg-laptop 4-level fan_mode sysfs control (\\XINI.WMAB 0x040C)."""
    root = sysroot(root)
    path = _join(root, LG_FAN_MODE)
    if not os.path.exists(path):
        return {
            "driver": "lg-laptop",
            "available": False,
            "mode": None,
            "mode_name": None,
            "modes": dict(LG_FAN_MODES),
            "writable": False,
            "path": path,
        }
    mode = None
    try:
        raw = _read_text(path)
        val = int(raw)
        if val in LG_FAN_MODES:
            mode = val
    except (OSError, ValueError):
        mode = None
    return {
        "driver": "lg-laptop",
        "available": True,
        "mode": mode,
        "mode_name": LG_FAN_MODES.get(mode),
        "modes": dict(LG_FAN_MODES),
        "writable": os.access(path, os.W_OK),
        "path": path,
    }


def normalize_vendor_fan_mode(mode):
    """Normalize an integer (0..3) or string name to LG fan_mode integer, or raise ValueError."""
    if isinstance(mode, bool):
        raise ValueError("invalid vendor fan mode %r" % (mode,))
    if isinstance(mode, int) and mode in LG_FAN_MODES:
        return mode
    s = str(mode).strip().lower()
    if s.isdigit() and int(s) in LG_FAN_MODES:
        return int(s)
    if s in LG_FAN_NAMES:
        return LG_FAN_NAMES[s]
    raise ValueError("unknown vendor fan mode %r (0=Normal, 1=Low/Silent, 2=High/Performance, 3=No Noise)" % (mode,))


def set_vendor_fan_mode(mode, root=None, reader=None, writer=None):
    """Set lg-laptop fan_mode (0..3) and verify readback."""
    why = _write_gate()
    if why:
        return False, why
    try:
        val = normalize_vendor_fan_mode(mode)
    except ValueError as e:
        return False, str(e)
    root = sysroot(root)
    info = vendor_fan_info(root)
    if not info["available"]:
        return False, "lg-laptop fan_mode is not present"
    path = info["path"]
    read_fn = reader or _read_text
    write_fn = writer or _write_text
    try:
        write_fn(path, str(val))
        got = (read_fn(path) or "").strip()
    except OSError as e:
        return False, "%s: %s" % (type(e).__name__, e.strerror or str(e))
    if got != str(val):
        return False, "lg-laptop ignored fan_mode write (expected %r, read back %r)" % (str(val), got)
    return True, "%d (%s)" % (val, LG_FAN_MODES[val])


# ------------------------------------------------------------------ unified inspect & plan sync
def inspect(root=None, probe=False):
    """Return full cooling readout across Tier 1, Tier 2, and Tier 3."""
    root = sysroot(root)
    t1 = platform_profile_info(root)
    candidates = scan_hwmon_pwm(root)
    verified = []
    if probe and not automation.in_environ():
        for cand in candidates:
            res = probe_hwmon_pwm(cand["path"], root=root)
            cand["verified"] = res["verified"]
            cand["reason"] = res["reason"]
            if res["verified"]:
                verified.append(res)
    else:
        for cand in candidates:
            cached = _PROBE_CACHE.get((os.path.realpath(root), cand["path"]))
            if cached and cached.get("verified"):
                entry = dict(cached, current=cand["current"])
                cand["verified"] = True
                cand["reason"] = "verified"
                verified.append(entry)
            else:
                cand["verified"] = False
                cand["reason"] = "not probed" if cand["writable"] else "PermissionError: sysfs attribute is not writable"
    t3 = vendor_fan_info(root)

    parts = []
    if t1["available"]:
        parts.append("ACPI platform_profile: %s" % (t1["current"] or "unknown"))
    if verified:
        active = any(n.get("current") == n.get("boost_value", "0") for n in verified)
        parts.append("Fan boost: %s (%d verified)" % ("on" if active else "auto", len(verified)))
    if t3["available"]:
        parts.append("Vendor fan mode: %s" % (t3["mode_name"] or t3["mode"] or "unknown"))

    return {
        "profile": t1["current"],
        "choices": list(t1["choices"]),
        "platform_profile": t1,
        "fan_boost": {
            "available": bool(verified),
            "active": any(n.get("current") == n.get("boost_value", "0") for n in verified),
            "verified_nodes": verified,
            "candidates": candidates,
        },
        "vendor_fan": t3,
        "summary": " · ".join(parts) if parts else "no controllable sysfs cooling profile detected",
    }


def sync_for_plan(plan, root=None, probe=False, fan_boost="auto", vendor_mode="auto"):
    """Synchronize available native cooling tiers with the active power plan.

    Returns a dict describing what was applied or skipped. Safe/no-op in agent sessions.
    """
    root = sysroot(root)
    why = _write_gate()
    if why:
        return {"ok": False, "refused": why, "tier": None}

    result = {"plan": plan, "platform_profile": None, "fan_boost": None, "vendor_fan": None}
    t1 = platform_profile_info(root)
    t1_ok = False
    target_profile = profile_for_plan(plan, t1["choices"]) if t1["available"] else None
    if target_profile:
        if t1.get("current") == target_profile:
            result["platform_profile"] = {"ok": True, "target": target_profile, "detail": target_profile}
            t1_ok = True
        else:
            ok, detail = set_platform_profile(target_profile, root=root)
            result["platform_profile"] = {"ok": ok, "target": target_profile, "detail": detail}
            t1_ok = ok

    # Tier 2 fallback: apply explicit fan_boost ("on"), suppress when explicitly "off",
    # or use verified Tier 2 when performance has no Tier 1 platform_profile support.
    info = inspect(root, probe=probe)
    if info["fan_boost"]["available"]:
        if fan_boost == "off":
            want_boost = False
        elif fan_boost in ("on", True):
            want_boost = True
        else:
            want_boost = (plan == "performance" and not t1_ok)
        if want_boost or info["fan_boost"]["active"]:
            ok, detail = set_hwmon_fan_boost(want_boost, root=root)
            result["fan_boost"] = {"ok": ok, "active": want_boost if ok else info["fan_boost"]["active"],
                                   "detail": detail}

    # Tier 3: optional lg-laptop fan_mode when kernel driver exposes a writable node
    t3 = info["vendor_fan"]
    if t3["available"] and t3["writable"]:
        target_v = PLAN_TO_LG_FAN_MODE.get(plan) if vendor_mode == "auto" else vendor_mode
        if target_v is not None:
            ok, detail = set_vendor_fan_mode(target_v, root=root)
            result["vendor_fan"] = {"ok": ok, "detail": detail}

    return result
