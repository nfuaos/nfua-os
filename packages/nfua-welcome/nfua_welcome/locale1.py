"""The system default keyboard through systemd-localed (org.freedesktop.locale1) on the system bus.

Welcome calls SetX11Keyboard(layout, model, variant, options, convert=false, interactive=true) with
the message flag ALLOW_INTERACTIVE_AUTHORIZATION, so polkit asks the session's authentication agent
for the administrator password (a dialog). `localectl` run without a terminal does not do that:
measured against a stand-in localed, it sends interactive=true but not the message flag, and a
normal administrator got "Access denied" with no dialog (2026-11-28, real hardware).

Results: ("ok", ""), ("denied", text): the password was not accepted, the dialog was closed (systemd
answers both with AccessDenied) or this account may not change it; ("noagent", text): no
authentication agent could ask; ("error", text): anything else. Nothing is changed unless "ok".

Tests: inside a test harness the call goes only to a stand-in bus: $DBUS_SYSTEM_BUS_ADDRESS must be
set and must not be the real system bus (else Refused, nothing is called)."""
import os

from . import safety

NAME = "org.freedesktop.locale1"
PATH = "/org/freedesktop/locale1"
IFACE = "org.freedesktop.locale1"
TIMEOUT_MS = 300000            # the password dialog may stay open a while
DENIED = ("org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.PolicyKit1.Error.NotAuthorized",
          "org.freedesktop.PolicyKit1.Error.Cancelled")
NO_AGENT = ("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",)
REAL_BUS = ("/run/dbus/", "/var/run/dbus/")


def check_bus(env=None):
    """Raise safety.Refused when a test harness would reach the real system bus."""
    env = os.environ if env is None else env
    if not safety.in_harness(env):
        return
    addr = env.get("DBUS_SYSTEM_BUS_ADDRESS", "")
    if not addr or any(r in addr for r in REAL_BUS):
        raise safety.Refused("test harness without a stand-in system bus: org.freedesktop.locale1 is not called")


def message(kind, detail=""):
    """The words Welcome shows for a result."""
    if kind == "denied":
        return ("The system default was not changed: the administrator password was not given (the "
                "password dialog was closed or the password was not accepted), or this account may "
                "not change it.")
    if kind == "noagent":
        return ("The system default was not changed: no password dialog could be shown (no "
                "authentication agent runs in this session).")
    return "The system default was not changed: %s" % (detail or "the keyboard service did not answer")


def set_x11_keyboard(layout, model, variant, options):
    """(kind, text): kind "ok", "denied", "noagent" or "error" (see the module text). Gated."""
    safety.require()
    check_bus()
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    try:
        addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
        if addr:
            bus = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        else:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        bus.call_sync(NAME, PATH, IFACE, "SetX11Keyboard",
                      GLib.Variant("(ssssbb)", (layout, model, variant, options, False, True)), None,
                      Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, TIMEOUT_MS, None)
        return "ok", ""
    except GLib.Error as e:
        remote = Gio.DBusError.get_remote_error(e) or ""
        if remote:
            Gio.DBusError.strip_remote_error(e)          # e.message without the "GDBus.Error:name:" head
        text = e.message or str(e)
        if remote in DENIED:
            return "denied", message("denied")
        if remote in NO_AGENT:
            return "noagent", message("noagent")
        return "error", message("error", "%s%s" % (text, " (%s)" % remote if remote else ""))
