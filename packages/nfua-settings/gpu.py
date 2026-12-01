"""Display > Graphics: the graphics card's power cap (no Qt).

    limits()        {"current", "default", "min", "max"} in watts, "bus", from `nvidia-smi --query-gpu` (read only,
                    no root); store.Missing when no NVIDIA driver is active (nvidia-smi is then
                    not started at all: display._run's driver-present rule, H-19) or the tool is missing
    boot_value()    (watts or None, state): the number in the one boot setter, gpu-power-limit.service
                    ("ours" = the form the helper edits, "missing", "foreign")
    helper_ready()  is the root helper io.github.nfuaos.Gpu1 installed (install.py --helper)?
    set_limit(w)    asks the helper (polkit password prompt there): now + the boot value; returns its result

The change itself is root's: only through the helper (service/gpu_helper.py), never sudo from here.
Test hooks: NFUA_SETTINGS_GPU_BUS (a private bus address), NFUA_SETTINGS_ROOT (prefix for the unit file);
under the harness ($NFUA_SETTINGS_CALLS) a call without a private bus is refused, and nvidia-smi is the
sandbox's stand-in (display.tool).
"""
import json
import os
import re

import display
import store
from model import SetError

UNIT = "/etc/systemd/system/gpu-power-limit.service"
EXEC_RE = re.compile(r"^ExecStart=\S*nvidia-smi(?:\s+-i\s+\S+)?\s+-pl\s+(\d+(?:\.\d+)?)\s*$", re.M)
BUS_NAME = "io.github.nfuaos.Gpu1"
OBJ = "/io/github/nfuaos/Gpu1"
IFACE = "io.github.nfuaos.Gpu1"
ERR = IFACE + ".Error."
WORDS = {"NotAuthorized": "Settings was not given permission to change the power limit.",
         "Dismissed": "The password prompt was closed. Nothing was changed.",
         "AutomationSession": "The power limit cannot be changed from an automation session.",
         "Invalid": "Not accepted: %s", "Failed": "The change did not finish: %s"}


def limits():
    """The power limits of THE card: the one the root helper changes (display.nv_pick: the desktop's card, else
    the lowest PCI bus id; never a bare index 0), so the page shows the card a change goes to."""
    row = display.nv_pick(display.nv_rows(["power.limit", "power.default_limit", "power.min_limit", "power.max_limit"],
                                           nounits=True))
    try:
        cur, dflt, lo, hi = (float(x) for x in row["values"])
    except (ValueError, TypeError):
        raise store.Missing("nvidia-smi gave no power limits")
    return {"current": cur, "default": dflt, "min": lo, "max": hi, "bus": row["bus"]}


def unit_path():
    return os.environ.get("NFUA_SETTINGS_ROOT", "") + UNIT


def boot_value():
    try:
        with open(unit_path(), encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "foreign"
    m = EXEC_RE.findall(text)
    return (float(m[0]), "ours") if len(m) == 1 else (None, "foreign")


def _conn():
    from gi.repository import Gio
    addr = os.environ.get("NFUA_SETTINGS_GPU_BUS")
    if addr:
        return Gio.DBusConnection.new_for_address_sync(
            addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        raise store.Missing("a test never talks to the real system bus")
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def helper_ready():
    try:
        from gi.repository import GLib
        c = _conn()
        for method, args in (("ListActivatableNames", None), ("NameHasOwner", GLib.Variant("(s)", (BUS_NAME,)))):
            r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method, args,
                            None, 0, 3000, None).unpack()[0]
            if (BUS_NAME in r) if isinstance(r, (list, tuple)) else r:
                return True
        return False
    except Exception:
        return False


def gate():
    """None, or why this process may not ask (full-control rule: an automation session only reads)."""
    if os.environ.get("NFUA_SETTINGS_GPU_BUS"):
        return None
    from nfua_common import automation
    if automation.in_environ():
        return "started from an automation session: the power limit is changed only from Settings opened on the desktop"
    try:
        import netedit
        if netedit._ancestors_env_automation():
            return "started from an automation session: the power limit is changed only from Settings opened on the desktop"
    except Exception:
        pass
    return None


def set_limit(watts):
    why = gate()
    if why:
        raise SetError(why)
    from gi.repository import Gio, GLib
    try:
        r = _conn().call_sync(BUS_NAME, OBJ, IFACE, "SetPowerLimit", GLib.Variant("(u)", (int(watts),)),
                              GLib.VariantType("(s)"), 0, 600 * 1000, None)
    except store.Missing as e:
        raise SetError(str(e))
    except GLib.Error as e:
        remote = Gio.DBusError.get_remote_error(e) or ""
        Gio.DBusError.strip_remote_error(e)             # strips in place (returns a bool)
        msg = e.message
        kind = remote[len(ERR):] if remote.startswith(ERR) else "Failed"
        w = WORDS.get(kind, "%s")
        raise SetError(w % msg if "%s" in w else w)
    res = json.loads(r.unpack()[0])
    store.log_change("GPU power limit", res.get("previous"), res.get("applied"), "io.github.nfuaos.Gpu1")
    return res
