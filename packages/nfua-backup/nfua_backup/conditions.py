"""When a backup should wait: Game Mode on, power saving on, a battery that runs low.

Game Mode is asked through its own command (`nfua-gamemode --status`, read only); power saving
through power-profiles-daemon (`powerprofilesctl get`); the battery from /sys/class/power_supply.
Tests set $NFUA_BACKUP_GAMEMODE (on/off), $NFUA_BACKUP_POWER_PROFILE and $NFUA_BACKUP_SYSFS;
inside a test harness the real commands are never started.
"""
import json
import os
import shutil
import subprocess

from . import safety


def game_mode():
    v = os.environ.get("NFUA_BACKUP_GAMEMODE")
    if v is not None:
        return v.strip().lower() in ("1", "on", "true", "yes")
    if safety.in_harness():
        return False
    try:
        from nfua_common import apps
        argv = apps.run_args("nfua-gamemode", "--status")
    except Exception:
        argv = None
    if not argv:
        return False
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=5)
        return bool(json.loads(r.stdout or "{}").get("on"))
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return False


def power_profile():
    v = os.environ.get("NFUA_BACKUP_POWER_PROFILE")
    if v is not None:
        return v.strip() or None
    if safety.in_harness():
        return None
    b = shutil.which("powerprofilesctl")
    if not b:
        return None
    try:
        return subprocess.run([b, "get"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def battery():
    """(on battery, lowest charge %) or (False, None) without a battery."""
    root = os.environ.get("NFUA_BACKUP_SYSFS") or "/sys/class/power_supply"
    on_batt, low = False, None
    try:
        names = os.listdir(root)
    except OSError:
        return False, None

    def rd(n, f):
        try:
            with open(os.path.join(root, n, f)) as fh:
                return fh.read().strip()
        except OSError:
            return ""
    for n in names:
        if rd(n, "type") != "Battery" or rd(n, "scope") == "Device":
            continue
        if rd(n, "status") == "Discharging":
            on_batt = True
        try:
            c = int(rd(n, "capacity"))
            low = c if low is None else min(low, c)
        except ValueError:
            pass
    return on_batt, low


def reasons():
    """[why] a backup should wait now; empty = go."""
    out = []
    if game_mode():
        out.append("Game Mode is on")
    if power_profile() == "power-saver":
        out.append("power saving is on")
    on_batt, low = battery()
    if on_batt and low is not None and low <= 20:
        out.append("the battery is low (%d%%)" % low)
    return out
