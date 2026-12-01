"""The app's side of the root service (io.github.nfuaos.Sharing1 on the system bus).

Changes are asynchronous (polkit may wait for the user's password for minutes): the callback
gets None when done, else a short message for the user. Tests point NFUA_SHARING_BUS_ADDRESS
at a private bus; inside a test sandbox with no such address the real
system bus is never used. The service's name is io.github.nfuaos.Sharing1, the only one called: the
old name's fallback (one release after the rename) is retired, and so is the firewall's."""

import json
import os
import pwd

from sharenames import env

BUS_NAME = "io.github.nfuaos.Sharing1"
OBJ = "/io/github/nfuaos/Sharing1"
IFACE = "io.github.nfuaos.Sharing1"
TARGETS = ((BUS_NAME, OBJ, IFACE),)
TIMEOUT_MS = 600000

FRIENDLY = {
    "Dismissed": "The request was cancelled.",
    "NotAuthorized": "You weren't allowed to make this change.",
    "AutomationSession": "Changes can't be made from an automation session. Open this window from the desktop.",
}


def _sandboxed():
    return os.path.realpath(os.path.expanduser("~")) != os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def known(conn, name):
    """Is NAME activatable on CONN's bus, or owned right now?"""
    if conn is None:
        return False
    from gi.repository import GLib
    try:
        r = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                           "ListActivatableNames", None, GLib.VariantType("(as)"), 0, 3000, None)
        if name in r.unpack()[0]:
            return True
        r = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                           "NameHasOwner", GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 3000, None)
        return bool(r.unpack()[0])
    except Exception:
        return False


class Client:
    """Nothing about the service is kept between calls (H-28): every call goes to the one name, so a
    service that left (idle exit, the root step's bus reload) is started again by the bus, and a
    closed connection (the bus went away) is made again on the next call."""

    def __init__(self):
        self.conn = None
        self.error = None
        self._connect()

    def _connect(self):
        self.conn = None
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            addr = env("BUS_ADDRESS")
            if addr:
                self.conn = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            elif _sandboxed() or env("NO_SYSTEM_BUS") == "1":
                self.error = "not on the system bus (test sandbox)"
            else:
                self.conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except Exception as e:                       # no bus, no gi
            self.conn = None
            self.error = str(e)

    def _live(self):
        """The connection, made again when it was closed or never made (in a sandbox: still None)."""
        if self.conn is not None:
            try:
                if not self.conn.is_closed():
                    return self.conn
            except Exception:
                pass
        self._connect()
        return self.conn

    def _known(self, name):
        return known(self.conn, name)

    @property
    def target(self):
        """(bus name, object, interface): the one name (no old-name fallback, nothing cached)."""
        return TARGETS[0]

    def available(self):
        """Is the service known to the bus (installed)?"""
        if self._live() is None:
            return False
        return any(self._known(t[0]) for t in TARGETS)

    def state(self, timeout_ms=8000):
        """dict from GetState, or None (not installed / no answer)."""
        if self._live() is None:
            return None
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(*self.target, "GetState", None, GLib.VariantType("(s)"), 0,
                                    timeout_ms, None)
            return json.loads(r.unpack()[0])
        except Exception as e:
            self.error = _message(e)
            return None

    def sessions(self, timeout_ms=15000):
        """dict from GetSessions (`smbstatus --json`: sessions, tcons, open_files), or None."""
        if self._live() is None:
            return None
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(*self.target, "GetSessions", None, GLib.VariantType("(s)"), 0,
                                    timeout_ms, None)
            return json.loads(r.unpack()[0])
        except Exception as e:
            self.error = _message(e)
            return None

    def call(self, method, args, done):
        """Run a change; done(None) on success, done("message") on failure. Never blocks."""
        if self._live() is None:
            done("The sharing service isn't reachable (%s)." % (self.error or "no system bus"))
            return
        from gi.repository import Gio, GLib
        sig = {"SetFileSharing": "(b)", "SetDiscovery": "(b)", "SetPasswordProtected": "(b)",
               "SetPassword": "(s)"}[method]

        def finished(conn, res):
            try:
                conn.call_finish(res)
            except Exception as e:
                done(_message(e))
                return
            done(None)
        self.conn.call(*self.target, method, GLib.Variant(sig, tuple(args)), None,
                       Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, TIMEOUT_MS, None, finished)

    def subscribe(self, cb):
        conn = self._live()
        if conn is None:
            return lambda: None
        from gi.repository import Gio
        name, obj, iface = self.target
        sid = conn.signal_subscribe(name, iface, "Changed", obj, None, Gio.DBusSignalFlags.NONE,
                                    lambda *a: cb(a[5].unpack()[0]))
        return lambda: conn.signal_unsubscribe(sid)


def _message(e):
    text = getattr(e, "message", None) or str(e)
    for key, friendly in FRIENDLY.items():
        if "Error." + key in text:
            return friendly
    if "ServiceUnknown" in text or "was not provided by any .service files" in text:
        return "The sharing service isn't installed. Run the sharing app's install.py once."
    for key in ("Error.Failed: ", "Error.Invalid: "):
        if key in text:
            rest = text.split(key, 1)[1].strip()
            return rest + ("" if rest.endswith(".") else ".")
    return text


# --------------------------------------------------------------------------- the firewall's hook
FW_NAME = "io.github.nfuaos.Firewall1"
FW_OBJ = "/io/github/nfuaos/Firewall1"
FW_IFACE = "io.github.nfuaos.Firewall1"
FW_TARGETS = ((FW_NAME, FW_OBJ, FW_IFACE),)
NOT_INSTALLED = "not-installed"
FW_FRIENDLY = {
    "Dismissed": "The firewall change was cancelled.",
    "NotAuthorized": "You weren't allowed to change the firewall.",
    "AutomationSession": "The firewall can't be changed from an automation session.",
}


class Firewall:
    """The firewall app's SetFileSharing / GetFileSharing (the predefined File and Printer Sharing and
    Network Discovery groups, Private networks only). Not installed = nothing to open."""

    def __init__(self, conn):
        # the sharing service's connection (tests: a private bus); without one, the system bus itself,
        # since the firewall can be there although the sharing app's own service isn't (never in a sandbox)
        if conn is None and not _sandboxed() and env("NO_SYSTEM_BUS") != "1" and \
                not env("BUS_ADDRESS"):
            try:
                import gi
                gi.require_version("Gio", "2.0")
                from gi.repository import Gio
                conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            except Exception:
                conn = None
        self.conn = conn
        self.error = None

    @property
    def target(self):
        """The firewall service's one name (its old one is retired too; nothing cached)."""
        return FW_TARGETS[0]

    def state(self, timeout_ms=5000):
        """'allowed', 'blocked', 'not-installed' (nobody provides Firewall1) or 'unknown' (no bus, no
        answer, or an error: self.error says which)."""
        if self.conn is None:
            self.error = "no system bus here"
            return "unknown"
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(*self.target, "GetFileSharing", None, GLib.VariantType("(b)"), 0,
                                    timeout_ms, None)
            return "allowed" if r.unpack()[0] else "blocked"
        except Exception as e:
            text = getattr(e, "message", None) or str(e)
            if "ServiceUnknown" in text or "was not provided by any .service files" in text or \
                    "NameHasNoOwner" in text:
                return NOT_INSTALLED
            self.error = text
            return "unknown"

    def allowed(self, timeout_ms=5000):
        """True / False, or None when not installed or unknown."""
        return {"allowed": True, "blocked": False}.get(self.state(timeout_ms))

    def set(self, on, done):
        """done(None) allowed / unticked, done(NOT_INSTALLED), or done("message")."""
        if self.conn is None:
            done("The firewall couldn't be reached (no system bus here).")
            return
        from gi.repository import Gio, GLib

        def finished(conn, res):
            try:
                conn.call_finish(res)
            except Exception as e:
                text = getattr(e, "message", None) or str(e)
                if "ServiceUnknown" in text or "was not provided by any .service files" in text:
                    done(NOT_INSTALLED)
                    return
                for key, friendly in FW_FRIENDLY.items():
                    if "Error." + key in text:
                        done(friendly)
                        return
                for key in ("Error.Failed: ", "Error.Invalid: "):
                    if key in text:
                        done("The firewall said: " + text.split(key, 1)[1].strip())
                        return
                done(text)
                return
            done(None)
        self.conn.call(*self.target, "SetFileSharing", GLib.Variant("(b)", (bool(on),)), None,
                       Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, TIMEOUT_MS, None, finished)


def firewall(c):
    """The firewall hook on the same connection as a Client (made again first if it was closed)."""
    return Firewall(c._live())
