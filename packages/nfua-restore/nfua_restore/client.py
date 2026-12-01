"""Client of the root helper io.github.nfuaos.Restore1 (system bus; a test gives its private bus in
$NFUA_RESTORE_BUS_ADDRESS). Jobs block until the helper answers and pass its Progress signals on."""

import json
import os
import secrets

from nfua_common import dbus as ndbus

NAME = "Restore"
BUS_NAME = ndbus.bus_name(NAME)
OBJ = ndbus.object_path(NAME)
IFACE = ndbus.interface(NAME)
ERR = IFACE + ".Error."

WORDS = {
    "NotAuthorized": "Permission was not given. Nothing was changed.",
    "Dismissed": "The password prompt was closed. Nothing was changed.",
    "AutomationSession": "Restore points cannot be changed from an automation session.",
    "NotInstalled": "The system part of Restore points is not installed yet (install.py --helper).",
    "ProtectionOff": "System protection is off. Turn it on with Configure first.",
    "NoSpace": "%s",
    "Busy": "Another restore point job is running. Try again when it has finished.",
    "Cancelled": "Cancelled. No restore point was kept.",
    "NotFound": "%s",
    "Damaged": "%s",
    "Invalid": "The request was not accepted: %s",
    "Failed": "It did not finish: %s",
}


class ServiceError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message

    def words(self):
        w = WORDS.get(self.kind, "%s")
        return w % self.message if "%s" in w else w


def new_token():
    return secrets.token_hex(16)


def _conn(address=None, private=False):
    from gi.repository import Gio, GLib
    address = address or os.environ.get("NFUA_RESTORE_BUS_ADDRESS")
    owns = False
    try:
        if address:
            c = Gio.DBusConnection.new_for_address_sync(
                address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            owns = True
        elif private:
            try:
                addr = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
                c = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                owns = True
            except GLib.Error:
                c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        else:
            c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error as e:
        raise ServiceError("NotInstalled", "the system bus cannot be reached: %s" % e.message) from None
    c.set_exit_on_close(False)
    return (c, owns) if private else c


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


def _error(e):
    from gi.repository import Gio
    remote = Gio.DBusError.get_remote_error(e) or ""
    msg = e.message or ""
    if msg.startswith("GDBus.Error:") and ": " in msg:
        msg = msg.split(": ", 1)[1]
    if remote.startswith(ERR):
        return ServiceError(remote[len(ERR):], msg)
    if "ServiceUnknown" in remote or "was not provided by any .service" in msg:
        return ServiceError("NotInstalled", msg)
    return ServiceError("Failed", msg)


class Client:
    def __init__(self, address=None):
        self.address = address
        self.conn = _conn(address)

    def _small(self, method, args, out):
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(BUS_NAME, OBJ, IFACE, method, args, GLib.VariantType(out), 0, 600000, None)
        except GLib.Error as e:
            raise _error(e) from None
        return r.unpack()[0]

    def info(self):
        return json.loads(self._small("GetInfo", None, "(s)"))

    def cancel(self, token):
        from gi.repository import GLib
        return self._small("Cancel", GLib.Variant("(s)", (token,)), "(b)")

    def cancel_restore(self):
        from gi.repository import GLib
        return self._small("CancelRestore", GLib.Variant("(s)", (new_token(),)), "(b)")

    def pin(self, pid, pinned):
        from gi.repository import GLib
        return json.loads(self._small("Pin", GLib.Variant("(s)", (json.dumps(
            {"token": new_token(), "id": pid, "pinned": bool(pinned)}),)), "(s)"))

    def configure(self, settings):
        from gi.repository import GLib
        return json.loads(self._small("Configure", GLib.Variant("(s)", (json.dumps(
            {"token": new_token(), "settings": settings}),)), "(s)"))

    def create(self, description, ptype="Manual", on_progress=None, token=None):
        return self.job("Create", {"description": description, "type": ptype, "token": token or new_token()},
                        on_progress)

    def delete(self, ids, on_progress=None):
        return self.job("Delete", {"ids": list(ids)}, on_progress)

    def restore(self, pid, on_progress=None):
        return self.job("Restore", {"id": pid}, on_progress)

    def job(self, method, request, on_progress=None):
        """A job method with the request as JSON; blocks until it ends and calls on_progress(phase, percent,
        text) with its signals on this thread."""
        from gi.repository import GLib
        req = dict(request)
        req.setdefault("token", new_token())
        token = req["token"]
        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        box = {}
        conn = None
        owns = False
        sub = None
        try:
            conn, owns = _conn(self.address, private=True)  # dedicated connection for this thread/context

            def sig(_c, _sender, _path, _iface, _name, params, *_a):
                v = params.unpack()
                if v[0] == token and on_progress:
                    on_progress(v[1], v[2], v[3])
            sub = conn.signal_subscribe(BUS_NAME, IFACE, "Progress", OBJ, None, 0, sig)

            def done(c, res):
                try:
                    box["r"] = c.call_finish(res).unpack()[0]
                except GLib.Error as e:
                    box["e"] = _error(e)
            conn.call(BUS_NAME, OBJ, IFACE, method, GLib.Variant("(s)", (json.dumps(req),)), GLib.VariantType("(s)"),
                      0, 24 * 3600 * 1000, None, done)
            while "r" not in box and "e" not in box:
                ctx.iteration(True)
            while ctx.pending():
                ctx.iteration(False)
        finally:
            if conn is not None:
                if sub is not None:
                    try:
                        conn.signal_unsubscribe(sub)
                    except Exception:
                        pass
                if owns:
                    try:
                        conn.close_sync(None)
                    except Exception:
                        pass
            ctx.pop_thread_default()
        if "e" in box:
            raise box["e"]
        return json.loads(box["r"])
