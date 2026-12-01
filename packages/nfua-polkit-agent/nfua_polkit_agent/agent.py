"""System/private D-Bus PolicyKit1 AuthenticationAgent exporter and queue manager."""
from collections import deque
import os
from gi.repository import Gio, GLib
from PyQt6.QtCore import QObject, pyqtSignal

from nfua_common import paths

from . import BUS_AUTHORITY, IFACE_AGENT, IFACE_AUTHORITY, OBJECT_PATH, PATH_AUTHORITY, is_test_mode

AGENT_XML = """
<node>
  <interface name="org.freedesktop.PolicyKit1.AuthenticationAgent">
    <method name="BeginAuthentication">
      <arg type="s" name="action_id" direction="in"/>
      <arg type="s" name="message" direction="in"/>
      <arg type="s" name="icon_name" direction="in"/>
      <arg type="a{ss}" name="details" direction="in"/>
      <arg type="s" name="cookie" direction="in"/>
      <arg type="a(sa{sv})" name="identities" direction="in"/>
    </method>
    <method name="CancelAuthentication">
      <arg type="s" name="cookie" direction="in"/>
    </method>
  </interface>
</node>
""".strip()

ERR_CANCELLED = "org.freedesktop.PolicyKit1.Error.Cancelled"
ERR_FAILED = "org.freedesktop.PolicyKit1.Error.Failed"


def _proc_start_time(pid=None):
    """Kernel process start-time in clock ticks from /proc/<pid>/stat (field 22)."""
    pid = os.getpid() if pid is None else int(pid)
    try:
        with open("/proc/%d/stat" % pid, "rb") as f:
            raw = f.read()
        after = raw[raw.rindex(b")") + 2:].split()
        return int(after[19])
    except (OSError, ValueError, IndexError):
        return 0


def _resolve_session_id(conn):
    """Best-effort logind session id for this process, or None."""
    if is_test_mode() and paths.test_env("NFUA_POLKIT_FORCE_PROCESS_SUBJECT") == "1":
        return None
    env_sid = os.environ.get("XDG_SESSION_ID", "").strip()
    if env_sid:
        return env_sid
    try:
        res = conn.call_sync(
            "org.freedesktop.login1",
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
            "GetSessionByPID",
            GLib.Variant("(u)", (os.getpid(),)),
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            800,
            None,
        )
        sess_path = res.unpack()[0]
        prop = conn.call_sync(
            "org.freedesktop.login1",
            sess_path,
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", ("org.freedesktop.login1.Session", "Id")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            800,
            None,
        )
        sid = str(prop.unpack()[0] or "").strip()
        if sid:
            return sid
    except GLib.Error:
        pass
    return None


def build_subject(conn):
    """Return a (sa{sv}) Polkit subject tuple for RegisterAuthenticationAgent."""
    sid = _resolve_session_id(conn)
    if sid:
        return ("unix-session", {"session-id": GLib.Variant("s", sid)})
    return (
        "unix-process",
        {
            "pid": GLib.Variant("u", os.getpid()),
            "start-time": GLib.Variant("t", _proc_start_time()),
            "uid": GLib.Variant("i", os.getuid()),
        },
    )


def _agent_locale():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(var) or "").strip()
        if val:
            return val
    return "en_US.UTF-8"


class AuthRequest:
    """One active or queued BeginAuthentication request."""

    def __init__(self, action_id, message, icon_name, details, cookie, identities, invocation):
        self.action_id = action_id
        self.message = message
        self.icon_name = icon_name
        self.details = dict(details or {})
        self.cookie = cookie
        self.identities = list(identities or [])
        self.invocation = invocation
        self.done = False

    def complete(self):
        if self.done:
            return
        self.done = True
        if self.invocation is not None:
            self.invocation.return_value(None)
            self.invocation = None

    def cancel(self, reason="Authentication dialog was dismissed by the user"):
        if self.done:
            return
        self.done = True
        if self.invocation is not None:
            self.invocation.return_dbus_error(ERR_CANCELLED, reason)
            self.invocation = None

    def fail(self, reason="Authentication failed"):
        if self.done:
            return
        self.done = True
        if self.invocation is not None:
            self.invocation.return_dbus_error(ERR_FAILED, reason)
            self.invocation = None


class PolkitAgentService(QObject):
    """Exports org.freedesktop.PolicyKit1.AuthenticationAgent and serializes prompts."""

    request_ready = pyqtSignal(object)         # AuthRequest
    request_cancelled = pyqtSignal(str)        # cookie
    registration_changed = pyqtSignal(bool, str)

    def __init__(self, bus_address=None, parent=None):
        super().__init__(parent)
        env_bus = paths.test_env("NFUA_POLKIT_BUS_ADDRESS") if is_test_mode() else None
        self.bus_address = (bus_address or env_bus or "").strip() or None
        self.conn = None
        self._reg_id = 0
        self._watch_id = 0
        self._authority_owner = None
        self.registered = False
        self.last_error = ""
        self._subject = None
        self._active = None
        self._queue = deque()

    def start(self):
        """Connect to the system/override bus, export the agent object, and register with Polkit."""
        try:
            if self.bus_address:
                flags = (
                    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
                )
                self.conn = Gio.DBusConnection.new_for_address_sync(self.bus_address, flags, None, None)
            else:
                self.conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            self.last_error = str(e)
            self.registered = False
            self.registration_changed.emit(False, self.last_error)
            return False

        node = Gio.DBusNodeInfo.new_for_xml(AGENT_XML)
        iface = node.lookup_interface(IFACE_AGENT)
        self._reg_id = self.conn.register_object(
            OBJECT_PATH,
            iface,
            self._on_method_call,
            None,
            None,
        )
        self._watch_id = self.conn.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            BUS_AUTHORITY,
            Gio.DBusSignalFlags.NONE,
            self._on_authority_owner_changed,
        )
        return self.register()

    def _call_register(self, subject):
        self.conn.call(
            BUS_AUTHORITY,
            PATH_AUTHORITY,
            IFACE_AUTHORITY,
            "RegisterAuthenticationAgent",
            GLib.Variant("((sa{sv})ss)", (subject, _agent_locale(), OBJECT_PATH)),
            None,
            Gio.DBusCallFlags.NO_AUTO_START,
            3000,
            None,
            self._on_register_done,
            subject[0],
        )

    def _on_register_done(self, conn, res, subject_kind):
        if self.conn is not conn:
            return
        try:
            conn.call_finish(res)
            self.registered = True
            self.last_error = ""
            self.registration_changed.emit(True, "")
        except GLib.Error as e:
            if subject_kind == "unix-session":
                self._subject = (
                    "unix-process",
                    {
                        "pid": GLib.Variant("u", os.getpid()),
                        "start-time": GLib.Variant("t", _proc_start_time()),
                        "uid": GLib.Variant("i", os.getuid()),
                    },
                )
                self._call_register(self._subject)
                return
            self.registered = False
            self.last_error = str(e)
            self.registration_changed.emit(False, self.last_error)

    def _query_authority_owner(self):
        if self.conn is None:
            return None
        try:
            res = self.conn.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "GetNameOwner",
                GLib.Variant("(s)", (BUS_AUTHORITY,)),
                GLib.VariantType("(s)"),
                Gio.DBusCallFlags.NO_AUTO_START,
                800,
                None,
            )
            return str(res.unpack()[0] or "").strip() or None
        except GLib.Error:
            return None

    def register(self):
        """Asynchronously register with org.freedesktop.PolicyKit1.Authority."""
        if self.conn is None:
            return False
        self._authority_owner = self._query_authority_owner()
        self._subject = build_subject(self.conn)
        self._call_register(self._subject)
        return True

    def _on_authority_owner_changed(self, _conn, _sender, _path, _iface, _signal, params):
        _name, _old_owner, new_owner = params.unpack()
        self._authority_owner = (new_owner or "").strip() or None
        if self._authority_owner:
            self.register()
        else:
            self.registered = False
            self.registration_changed.emit(False, "PolicyKit daemon disconnected")

    def _on_method_call(self, _conn, sender, _path, _iface, method, params, invocation):
        if not self._authority_owner or sender != self._authority_owner:
            invocation.return_dbus_error(
                ERR_FAILED,
                "Unauthorized D-Bus sender for PolicyKit AuthenticationAgent",
            )
            return
        if method == "BeginAuthentication":
            action_id, message, icon_name, details, cookie, identities = params.unpack()
            req = AuthRequest(action_id, message, icon_name, details, cookie, identities, invocation)
            if self._active is None:
                self._active = req
                self.request_ready.emit(req)
            else:
                self._queue.append(req)
            return
        if method == "CancelAuthentication":
            (cookie,) = params.unpack()
            invocation.return_value(None)
            self._handle_cancel(cookie)
            return
        invocation.return_dbus_error(
            "org.freedesktop.DBus.Error.UnknownMethod",
            "Unknown method %s" % method,
        )

    def _handle_cancel(self, cookie):
        if self._active is not None and self._active.cookie == cookie:
            req = self._active
            self._active = None
            req.cancel("Authentication canceled by PolicyKit daemon")
            self.request_cancelled.emit(cookie)
            self._pump_queue()
            return
        kept = deque()
        removed = None
        while self._queue:
            item = self._queue.popleft()
            if removed is None and item.cookie == cookie:
                removed = item
            else:
                kept.append(item)
        self._queue = kept
        if removed is not None:
            removed.cancel("Authentication canceled by PolicyKit daemon")

    def finish_request(self, req, ok, reason=""):
        """Called by UI when REQ succeeds or is dismissed by the user."""
        if ok:
            req.complete()
        else:
            req.cancel(reason or "Authentication dialog was dismissed by the user")
        if self._active is req:
            self._active = None
            self._pump_queue()

    def _pump_queue(self):
        if self._active is None and self._queue:
            nxt = self._queue.popleft()
            self._active = nxt
            self.request_ready.emit(nxt)

    @property
    def active_request(self):
        return self._active

    @property
    def pending_count(self):
        return len(self._queue)

    def stop(self):
        """Cancel pending requests, unregister from Polkit, and close the exported object."""
        if self._active is not None:
            self._active.cancel("Authentication agent shutting down")
            self._active = None
        while self._queue:
            self._queue.popleft().cancel("Authentication agent shutting down")

        if self.conn is not None:
            if self.registered and self._subject is not None:
                try:
                    self.conn.call(
                        BUS_AUTHORITY,
                        PATH_AUTHORITY,
                        IFACE_AUTHORITY,
                        "UnregisterAuthenticationAgent",
                        GLib.Variant("((sa{sv})s)", (self._subject, OBJECT_PATH)),
                        None,
                        Gio.DBusCallFlags.NO_AUTO_START,
                        1500,
                        None,
                        None,
                    )
                    self.conn.flush_sync(None)
                except GLib.Error:
                    pass
            if self._watch_id:
                try:
                    self.conn.signal_unsubscribe(self._watch_id)
                except Exception:
                    pass
                self._watch_id = 0
            if self._reg_id:
                try:
                    self.conn.unregister_object(self._reg_id)
                except Exception:
                    pass
                self._reg_id = 0
            self.registered = False
            self.conn = None
