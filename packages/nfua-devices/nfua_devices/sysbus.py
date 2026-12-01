"""The system bus (BlueZ, udisks2, systemd) through Gio, without Qt.

Stand-in (tests): $NFUA_DEVICES_SYSTEM_BUS = the address of a private bus where the stand-in
services run (tests/fake/fakesys.py); nothing real is reached then. Inside a test harness without
it every connection is refused: a test never talks to the real services, not even to read.

Changes are sent with ALLOW_INTERACTIVE_AUTHORIZATION, so the owner asks polkit and polkit's
agent asks the user for the password (no sudo, no pkexec)."""

import os
import re
import threading

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from nfua_devices import gate   # noqa: E402

ENV = "NFUA_DEVICES_SYSTEM_BUS"
PROPS = "org.freedesktop.DBus.Properties"
OBJMGR = "org.freedesktop.DBus.ObjectManager"
READ_TIMEOUT = 5000
AUTH_TIMEOUT = 10 * 60 * 1000          # polkit's dialog waits for the user


class BusRefused(Exception):
    pass


class BusError(Exception):
    """A D-Bus error, with the remote error name (`.name`) and a plain message."""

    def __init__(self, name, message):
        super().__init__(message)
        self.name = name


_conn = None
_lock = threading.Lock()


def address():
    return os.environ.get(ENV) or None


def fake():
    return address() is not None


def connection():
    global _conn
    with _lock:
        if _conn is not None and not _conn.is_closed():
            return _conn
        addr = address()
        if addr:
            flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                     Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
            try:
                _conn = Gio.DBusConnection.new_for_address_sync(addr, flags, None, None)
            except GLib.Error as e:
                raise BusRefused("the stand-in bus cannot be reached: %s" % e.message)
        else:
            if gate.in_harness():
                raise BusRefused("inside a test harness the real system bus is never used")
            try:
                _conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            except GLib.Error as e:
                raise BusRefused("the system bus cannot be reached: %s" % e.message)
        return _conn


def reset():
    """Forget the connection (tests switch the stand-in address)."""
    global _conn
    with _lock:
        _conn = None


def _error(e):
    name = Gio.DBusError.get_remote_error(e) if Gio.DBusError.is_remote_error(e) else ""
    msg = re.sub(r"^GDBus\.Error:[\w.-]+:\s*", "", e.message or "")
    return BusError(name or "", msg)


def call(dest, path, iface, method, args=None, sig=None, reply=None, auth=False, timeout=None):
    """One method call; the reply unpacked to Python values (a tuple). `args` is a tuple of
    Python values packed with `sig` ("(ss)")."""
    conn = connection()
    params = GLib.Variant(sig, tuple(args)) if sig else None
    flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if auth else Gio.DBusCallFlags.NONE
    try:
        v = conn.call_sync(dest, path, iface, method, params,
                           GLib.VariantType(reply) if reply else None, flags,
                           timeout or (AUTH_TIMEOUT if auth else READ_TIMEOUT), None)
    except GLib.Error as e:
        raise _error(e)
    return v.unpack() if v is not None else ()


def has_owner(name):
    try:
        r = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                 "NameHasOwner", (name,), "(s)", "(b)")
        if r[0]:
            return True
        r = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                 "ListActivatableNames", None, None, "(as)")
        return name in r[0]
    except BusError:
        return False


def managed_objects(dest, path):
    """ObjectManager.GetManagedObjects: {path: {interface: {property: value}}}."""
    return call(dest, path, OBJMGR, "GetManagedObjects", None, None, "(a{oa{sa{sv}}})")[0]


def set_property(dest, path, iface, name, value, sig, auth=True):
    call(dest, path, PROPS, "Set", (iface, name, GLib.Variant(sig, value)), "(ssv)", auth=auth)


def get_property(dest, path, iface, name):
    return call(dest, path, PROPS, "Get", (iface, name), "(ss)", "(v)")[0]
