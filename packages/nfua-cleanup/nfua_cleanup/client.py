"""Client of the root helper io.github.nfuaos.Cleanup1 (system bus; a test gives its private bus in
$NFUA_CLEANUP_BUS_ADDRESS). The helper takes a category id and the user's choices, never a path."""

import json
import os
import re

from nfua_common import dbus as ndbus

NAME = "Cleanup"
BUS_NAME = ndbus.bus_name(NAME)
OBJ = ndbus.object_path(NAME)
IFACE = ndbus.interface(NAME)
ERR = IFACE + ".Error."

WORDS = {
    "NotAuthorized": "Disk Cleanup was not given permission to clean up system files.",
    "Dismissed": "The password prompt was closed. No system files were deleted.",
    "AutomationSession": "System files cannot be cleaned from an automation session.",
    "Busy": "The clean-up helper is answering many requests at once. Try again in a moment.",
    "Invalid": "The request was not accepted: %s",
    "Failed": "The clean-up did not finish: %s",
}


class ServiceError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message

    def words(self):
        w = WORDS.get(self.kind, "%s")
        return w % self.message if "%s" in w else w


def _conn(address=None):
    from gi.repository import Gio
    address = address or os.environ.get("NFUA_CLEANUP_BUS_ADDRESS")
    if address:
        return Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def installed(address=None):
    """True when the helper is running or can be started by the bus."""
    try:
        from gi.repository import GLib
        c = _conn(address)
        r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "ListActivatableNames", None, GLib.VariantType("(as)"), 0, 3000, None)
        if BUS_NAME in r.unpack()[0]:
            return True
        r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                        GLib.Variant("(s)", (BUS_NAME,)), GLib.VariantType("(b)"), 0, 3000, None)
        return bool(r.unpack()[0])
    except Exception:
        return False


def remote_text(message):
    """The helper's own words: GDBus puts "GDBus.Error:<error name>: " before them. (Gio.DBusError.
    strip_remote_error returns a bool in PyGObject and leaves the Python message as it was.)"""
    m = re.match(r"GDBus\.Error:[^\s:]+: ?", message or "")
    return (message or "")[m.end():] if m else (message or "")


class Client:
    def __init__(self, address=None):
        self.conn = _conn(address)

    def _call(self, method, args=None, out="(s)", timeout=3600 * 1000):
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(BUS_NAME, OBJ, IFACE, method, args, GLib.VariantType(out), 0, timeout, None)
        except GLib.Error as e:
            from gi.repository import Gio
            remote = Gio.DBusError.get_remote_error(e) or ""
            msg = remote_text(e.message)
            if remote.startswith(ERR):
                raise ServiceError(remote[len(ERR):], msg) from None
            raise ServiceError("Failed", msg) from None
        return r.unpack()

    def version(self):
        return json.loads(self._call("GetInfo")[0])

    def authorize(self):
        """Ask for the password now (Clean up system files); True when given. polkit keeps it a while."""
        return self._call("Authorize", None, "(b)")[0]

    def clean(self, category, options=None):
        from gi.repository import GLib
        r = self._call("Clean", GLib.Variant("(ss)", (category, json.dumps(options or {}))))
        return json.loads(r[0])
