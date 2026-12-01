"""System > Battery: the battery charge limit (no Qt).

    present()       does this computer have a charge limit file? The root helper's own rule
                    (service/chargelimit_helper.find): the kernel's standard
                    /sys/class/power_supply/<battery>/charge_control_end_threshold, else one vendor laptop driver's
                    battery_care_limit (80 or 100 only). Read only, no D-Bus: cheap enough for every page build.
    info()          {"kind": "standard" | "vendor", "files", "current" (% or None when the batteries differ), "choices"}
    current()       the limit now (store.Missing without a file)
    helper_ready()  is the root helper io.github.nfuaos.ChargeLimit1 installed (install.py --helper)?
    set_limit(pct)  asks the helper (polkit password prompt there, every time): now + kept for every start;
                    returns the line the page shows

Writing is root's: only through the helper, never sudo from here. Test hooks: NFUA_SETTINGS_ROOT (the fake sysfs),
NFUA_SETTINGS_CHARGE_BUS (a private bus address); under the harness ($NFUA_SETTINGS_CALLS) a call without a private
bus is refused.
"""
import json
import os
import sys

import store
from model import SetError

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "service"))
import chargelimit_helper as ch  # noqa: E402  (standard library only: the same rule as the helper)
sys.path.pop(0)

BUS_NAME, OBJ, IFACE, ERR = ch.BUS_NAME, ch.OBJ, ch.IFACE, ch.ERR
WORDS = {"NotAuthorized": "Settings was not given permission to change the charge limit. Nothing was changed.",
         "Dismissed": "The password prompt was closed. Nothing was changed.",
         "AutomationSession": "The charge limit cannot be changed from an automation session.",
         "Invalid": "Not accepted: %s", "Failed": "The change did not finish: %s"}
NOT_READY = ("Changing the limit needs Settings' system part: run `install.py --helper` in Settings' folder once "
             "(it asks for your password).")


def _ctx():
    return ch.Ctx(os.environ.get("NFUA_SETTINGS_ROOT") or "/")


def present():
    try:
        return ch.find(_ctx())[0] is not None
    except OSError:
        return False


def info():
    kind, files = ch.find(_ctx())
    if kind is None:
        raise store.Missing("no battery charge limit on this computer")
    return {"kind": kind, "files": files, "current": ch.current(files), "choices": ch.choices(kind)}


def current():
    v = info()["current"]
    if v is None:
        raise store.Missing("the batteries have different limits")
    return v


def label(pct):
    if pct == 100:
        return "100 % (no limit)"
    if pct == 80:
        return "80 % (recommended)"
    return "%d %%" % pct


def options():
    try:
        return [(v, label(v)) for v in info()["choices"]]
    except store.Missing:
        return []


def _conn():
    from gi.repository import Gio
    addr = os.environ.get("NFUA_SETTINGS_CHARGE_BUS")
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
    if os.environ.get("NFUA_SETTINGS_CHARGE_BUS"):
        return None
    words = "started from an automation session: the charge limit is changed only from Settings opened on the desktop"
    from nfua_common import automation
    if automation.in_environ():
        return words
    try:
        import netedit
        if netedit._ancestors_env_automation():
            return words
    except Exception:
        pass
    return None


_busy = False


def _call_waiting(conn, method, args):
    """The call, while the main loop keeps running (the window still draws while polkit's password prompt is open);
    returns the reply or raises GLib.Error. Qt's event dispatcher here is GLib's, so one loop serves both."""
    from gi.repository import Gio, GLib
    box = {}
    conn.call(BUS_NAME, OBJ, IFACE, method, args, GLib.VariantType("(s)"),
              Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 600 * 1000, None, lambda c, res: box.update(res=res))
    ctx = GLib.MainContext.default()
    while "res" not in box:
        ctx.iteration(True)
    return conn.call_finish(box["res"])


def set_limit(pct):
    why = gate()
    if why:
        raise SetError(why)
    try:
        kind = info()["kind"]
        ch.check(kind, int(pct))
    except store.Missing as e:
        raise SetError(str(e))
    except ch.Invalid as e:
        raise SetError(WORDS["Invalid"] % e)
    if not helper_ready():
        raise SetError(NOT_READY)
    from gi.repository import Gio, GLib
    global _busy
    if _busy:
        raise SetError("A change of the charge limit is already waiting for the password.")
    _busy = True
    try:
        r = _call_waiting(_conn(), "SetChargeLimit", GLib.Variant("(u)", (int(pct),)))
    except store.Missing as e:
        raise SetError(str(e))
    except GLib.Error as e:
        remote = Gio.DBusError.get_remote_error(e) or ""
        Gio.DBusError.strip_remote_error(e)
        kind = remote[len(ERR):] if remote.startswith(ERR) else "Failed"
        w = WORDS.get(kind, "%s")
        raise SetError(w % e.message if "%s" in w else w)
    finally:
        _busy = False
    res = json.loads(r.unpack()[0])
    store.log_change("battery charge limit", res.get("previous"), res.get("applied"), BUS_NAME)
    line = "The battery now stops charging at %d %%." % res["applied"] if res["applied"] < 100 else \
        "No limit: the battery charges to 100 %."
    line += " Kept for every start." if res.get("persisted") else " Only until the next restart: %s" % res.get("detail")
    return line
