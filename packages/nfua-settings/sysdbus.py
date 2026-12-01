"""The system bus for the Time & language pages (timedate1, AccountsService, GeoClue). No Qt.

    bus()                      a Gio connection to the system bus; in a test run ($NFUA_SETTINGS_CALLS)
                               only the test's PRIVATE bus ($DBUS_SYSTEM_BUS_ADDRESS inside $W), else BusError
    props(name, path, iface)   {property: python value} (GetAll), BusError when it cannot be asked
    call(name, path, iface, method, sig, args, reply=None, timeout=5000)   sync call, BusError on failure
    call_async(name, path, iface, method, sig, args, done, timeout=120000)
                               with interactive authorization (polkit may ask for the password);
                               done(error text or None, result) on the main loop
    gate()                     None, or why no change may be sent (netedit.gate: an automation session, a test
                               that is not on its own bus)
"""
import os


class BusError(Exception):
    pass


def _gio():
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    return Gio, GLib


def bus():
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not w or w not in os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", ""):
            raise BusError("a test run asks only its own private system bus")
    Gio, _GLib = _gio()
    try:
        addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
        if addr:
            return Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except Exception as e:                                              # noqa: BLE001
        raise BusError("the system bus cannot be reached: %s" % e)


def short(e):
    """The readable end of a GLib error ('Not authorized', 'No such interface ...')."""
    msg = str(e)
    if "GDBus.Error:" in msg:
        msg = msg.split("GDBus.Error:", 1)[1]
        msg = msg.split(":", 1)[1] if ":" in msg else msg
    return msg.strip() or "no answer"


def error_name(e):
    msg = str(e)
    if "GDBus.Error:" in msg:
        return msg.split("GDBus.Error:", 1)[1].split(":", 1)[0].strip()
    return ""


def call(name, path, iface, method, sig=None, args=None, reply=None, timeout=5000, conn=None):
    Gio, GLib = _gio()
    conn = conn or bus()
    try:
        r = conn.call_sync(name, path, iface, method, GLib.Variant(sig, tuple(args)) if sig else None,
                           GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, timeout, None)
    except Exception as e:                                              # noqa: BLE001
        err = BusError(short(e))
        err.name = error_name(e)
        raise err
    return r.unpack() if r is not None else None


def props(name, path, iface, conn=None):
    r = call(name, path, "org.freedesktop.DBus.Properties", "GetAll", "(s)", (iface,), "(a{sv})", conn=conn)
    return dict(r[0])


def set_prop(name, path, iface, prop, sig, value, conn=None):
    Gio, GLib = _gio()
    call(name, path, "org.freedesktop.DBus.Properties", "Set", "(ssv)", (iface, prop, GLib.Variant(sig, value)),
         conn=conn)


def call_async(name, path, iface, method, sig, args, done, timeout=120000):
    """Interactive call (polkit may ask). done(error text or None, unpacked result) on the main loop."""
    Gio, GLib = _gio()
    try:
        conn = bus()
    except BusError as e:
        done(str(e), None)
        return

    def finished(c, res):
        try:
            r = c.call_finish(res)
        except Exception as e:                                          # noqa: BLE001
            text = short(e)
            if error_name(e).endswith(("NotAuthorized", "PermissionDenied", "AccessDenied")) or \
                    "not authorized" in text.lower() or "dismissed" in text.lower():
                text = "the password was not given (polkit)" if "dismiss" in text.lower() or \
                    error_name(e).endswith("NotAuthorized") else text
            done(text, None)
            return
        done(None, r.unpack() if r is not None else None)
    conn.call(name, path, iface, method, GLib.Variant(sig, tuple(args)) if sig else None, None,
              Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, timeout, None, finished)


def gate():
    import netedit
    why = netedit.gate()
    if why:
        return why.replace("the network settings", "the time and language settings").replace(
            "its own stand-in NetworkManager", "its own stand-in system services")
    return None
