"""System units (kind system-unit) switched through systemd's own D-Bus interface on the system bus
(org.freedesktop.systemd1.Manager: EnableUnitFiles / DisableUnitFiles / Reload / StartUnit /
StopUnit). systemd asks polkit, and polkit asks the user for the administrator password through
the session's password prompt. Before (wave B2) this was `sudo -n systemctl`, which on a normal
install (sudo with a password) failed silently.

- `interactive=True` (the window, `run.py --set` / `--profile`): the call may show the password
  prompt (D-Bus ALLOW_INTERACTIVE_AUTHORIZATION) and waits for the user. `interactive=False` (the
  login check): never a prompt at sign-in; a unit that needs the password is reported instead.
- polkit says no, the prompt is closed, or no prompt can be shown: `Refused` with a plain reason
  (the caller reports "failed: <reason>", never a silent failure).
- An automation session never reaches polkit: with an agent-session marker in this process or one of its
  parents every change is refused (read-only), except on the tests' stand-in bus.
- Tests: `NFUA_STARTUP_SYSTEM_BUS` = the address of a private stand-in bus; honoured only inside
  the tests' sandbox (`NFUA_STARTUP_SANDBOX` set), never as a way around the real system bus."""
import os

import wire  # noqa: F401  (finds the shared library)
from nfua_common import automation

NAME = "org.freedesktop.systemd1"
PATH = "/org/freedesktop/systemd1"
IFACE = "org.freedesktop.systemd1.Manager"
BUS_ENV = "NFUA_STARTUP_SYSTEM_BUS"
WAIT_PROMPT_MS = 10 * 60 * 1000      # the user types the password: wait up to 10 minutes
WAIT_MS = 25 * 1000

DENIED = ("org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.PolicyKit1.Error.NotAuthorized",
          "org.freedesktop.PolicyKit1.Error.Cancelled", "org.freedesktop.DBus.Error.AuthFailed")
NEEDS_PROMPT = "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"


class Refused(RuntimeError):
    """polkit said no / the prompt was closed / no prompt allowed / an automation session."""


class Unavailable(RuntimeError):
    """No system bus or no systemd on it."""


def standin_address():
    """The tests' stand-in bus address, or "" (only inside the tests' sandbox)."""
    addr = os.environ.get(BUS_ENV, "")
    return addr if addr and os.environ.get("NFUA_STARTUP_SANDBOX") else ""


def agent_in_tree(pid=None, proc="/proc"):
    """True when this process or one of its parents carries an agent-session marker variable, or
    when the chain cannot be verified (fail closed; other-uid parents are skipped when non-root)."""
    if pid is None and automation.in_environ():
        return True
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return True
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 128:
            return True
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                if automation.env_keys(f.read()):
                    return True
        except OSError:
            if uid == 0:
                return True
            try:
                if os.stat(base).st_uid == uid:
                    return True
            except OSError:
                return True
        try:
            with open(os.path.join(base, "status")) as f:
                ppid = next(int(line.split()[1]) for line in f if line.startswith("PPid:"))
        except (OSError, ValueError, IndexError, StopIteration):
            return True
        if ppid <= 0:
            return True
        pid = ppid
    return False


def gate():
    """None when a change may be sent, else the reason."""
    if standin_address():
        return None
    if agent_in_tree():
        return ("started from an %s: system units are only read here; the user switches them "
                "in their own session (the administrator password is asked then)" % automation.label())
    return None


def _bus():
    from gi.repository import Gio, GLib
    addr = standin_address()
    if not addr and os.environ.get("NFUA_STARTUP_SANDBOX"):
        raise Unavailable("test sandbox without a stand-in system bus: the real one is never used")
    try:
        if addr:
            return Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error as e:
        raise Unavailable("the system bus cannot be reached (%s)" % e.message)


def _call(method, params, reply, interactive):
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    why = gate()
    if why:
        raise Refused(why)
    bus = _bus()
    flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
    try:
        return bus.call_sync(NAME, PATH, IFACE, method, params, GLib.VariantType(reply) if reply else None,
                             flags, WAIT_PROMPT_MS if interactive else WAIT_MS, None)
    except GLib.Error as e:
        remote = Gio.dbus_error_get_remote_error(e) or ""
        text = Gio.dbus_error_strip_remote_error(e) if remote else e.message
        if remote in DENIED:
            raise Refused("not changed: the administrator password was not given (the prompt was closed "
                          "or polkit said no)")
        if remote == NEEDS_PROMPT:
            raise Refused("not changed: this needs the administrator password; switch it in the NFUA Startup "
                          "window, which asks for it")
        if remote in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
            raise Unavailable("systemd is not on the system bus")
        raise RuntimeError("systemd: %s" % (text or remote or "unknown error"))


def enable(unit, now=False, interactive=True):
    """`systemctl enable [--now] UNIT` through systemd's D-Bus interface."""
    from gi.repository import GLib
    _call("EnableUnitFiles", GLib.Variant("(asbb)", ([unit], False, False)), "(ba(sss))", interactive)
    _call("Reload", None, None, interactive)
    if now:
        _call("StartUnit", GLib.Variant("(ss)", (unit, "replace")), "(o)", interactive)


def disable(unit, now=False, interactive=True):
    """`systemctl disable [--now] UNIT` through systemd's D-Bus interface (the unit file stays)."""
    from gi.repository import GLib
    _call("DisableUnitFiles", GLib.Variant("(asb)", ([unit], False)), "(a(sss))", interactive)
    _call("Reload", None, None, interactive)
    if now:
        _call("StopUnit", GLib.Variant("(ss)", (unit, "replace")), "(o)", interactive)


def start(unit, interactive=True):
    from gi.repository import GLib
    _call("StartUnit", GLib.Variant("(ss)", (unit, "replace")), "(o)", interactive)


def stop(unit, interactive=True):
    from gi.repository import GLib
    _call("StopUnit", GLib.Variant("(ss)", (unit, "replace")), "(o)", interactive)
