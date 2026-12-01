"""Enable / Disable device, the window's side (no Qt): the decision for one device (the helper's
own code, run unprivileged on world-readable facts), the gate, and the client of the root helper
io.github.nfuaos.DevMgr1 on the system bus (only that name: the old bus name is retired, H-02).

Stand-ins (tests): $NFUA_DEVMGR_BUS_ADDRESS names a private bus with the stand-in helper,
$NFUA_DEVMGR_ROOT a fake machine. Inside a test harness without them the system bus is refused."""

import hashlib
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire                                  # noqa: E402
from nfua_common import automation           # noqa: E402
sys.path.insert(0, os.path.join(HERE, "service"))
import devservice as ds                      # noqa: E402  (pure parts only; nothing here runs as root)

READ_TIMEOUT = 30000
AUTH_TIMEOUT = 10 * 60 * 1000                # polkit's dialog waits for the user
DISABLE_WARNING = "The device stops working while it is disabled. Disable it now?"
PERSIST_NOTE = ("It stays disabled after a restart, until you enable it here again. (Booting with the kernel "
                "parameter %s skips every disabled device once.)" % ds.SAFE_WORD)
AGENT_GATE = ("Started from an %s: Device Manager only shows the hardware here. To enable or disable a "
              "device, open Device Manager from the Start menu or the Run box." % automation.label())
NOT_INSTALLED = ("Enable / Disable needs the Device Manager helper: run  python3 <Device Manager folder>/install.py "
                 "--helper  in a terminal (it asks for your password once).")
RESULT_WORDS = {"NotAuthorized": "The device was not changed: permission was not given.",
                "Dismissed": "The password prompt was closed: nothing was changed.",
                "AutomationSession": "Changes are refused in a window started from an automation session.",
                "NotInstalled": NOT_INSTALLED,
                "Refused": "Changes are refused here (test harness).",
                "Blocked": "Device Manager refused:", "Invalid": "Device Manager refused the request:",
                "Failed": "The kernel could not make the change:", "NoReply": "The helper did not answer:",
                "Bus": "The system bus refused the call:",
                "Busy": "The helper is busy with other requests; try again in a moment."}


class BusRefused(Exception):
    pass


class ServiceError(Exception):
    """kind: NotInstalled, NotAuthorized, Dismissed, AutomationSession, Blocked, Invalid, Failed, NoReply, Bus, Busy,
    Refused."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message

    def words(self):
        lead = RESULT_WORDS.get(self.kind, "")
        if self.kind in ("Blocked", "Invalid", "Failed", "NoReply", "Bus"):
            return "%s %s" % (lead, self.message)
        return lead or self.message


def stand_in():
    return os.environ.get("NFUA_DEVMGR_BUS_ADDRESS") or None


def in_harness():
    return any(os.environ.get(k) for k in ("NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY",
                                           "NFUA_HARNESS"))


def gate():
    """None when the window may ask for a change, else the reason (greyed buttons, tooltip).
    The stand-in helper (tests) always may; the real one never from an automation session, never with
    $NFUA_DEVMGR_READONLY, never inside a test harness. The helper checks the automation gate again."""
    if stand_in():
        return None
    if os.environ.get("NFUA_DEVMGR_READONLY"):
        return "read-only mode ($NFUA_DEVMGR_READONLY): nothing is changed"
    if in_harness():
        return "inside a test harness only the stand-in helper may be changed"
    if automation.in_environ():
        return AGENT_GATE
    return None


def paths():
    root = os.environ.get("NFUA_DEVMGR_ROOT") or "/"
    return ds.Paths(root)


def machine():
    return ds.Machine(paths())


def assess(devpath, state=None):
    return machine().assess(devpath, state)


def helper_copy():
    """Where the root helper is installed: the package's /usr/libexec/nfua copy on an installed system, this
    PC's /usr/local copy otherwise (nfua_common.paths.helper_path; the same name either way)."""
    try:
        from nfua_common import paths
    except ImportError:
        return ds.LOCAL_HELPER
    return paths.helper_path("devmgr", os.path.basename(ds.PACKAGED_HELPER))


def helper_outdated(installed=None, repo=os.path.join(HERE, "service", "devservice.py")):
    """True when the installed root helper differs from this folder's copy; None when not installed
    (a helper under the old name only is not installed: its bus name is retired)."""
    try:
        with open(installed or helper_copy(), "rb") as a, open(repo, "rb") as b:
            return hashlib.sha256(a.read()).digest() != hashlib.sha256(b.read()).digest()
    except OSError:
        return None


class Client:
    """The root helper over D-Bus. Thread-safe (Gio connections are); connects lazily."""

    def __init__(self, address=None):
        self.address = address or stand_in()
        self._conn = None
        self._lock = threading.Lock()

    @property
    def fake(self):
        return self.address is not None

    def conn(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn
            if self.address:
                self._conn = Gio.DBusConnection.new_for_address_sync(
                    self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                if in_harness():
                    raise BusRefused("inside a test harness the real system bus is not used")
                self._conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            return self._conn

    def target(self):
        """(bus name, object path, interface) of the helper: always the new names (the old bus name
        is retired, H-02: never called, never a fallback)."""
        return ds.BUS_NAME, ds.OBJ, ds.IFACE

    def installed(self):
        from gi.repository import GLib
        try:
            c = self.conn()

            def bus(method, args, out):
                return c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method,
                                   args, GLib.VariantType(out), 0, 5000, None).unpack()[0]
            if bus("NameHasOwner", GLib.Variant("(s)", (ds.BUS_NAME,)), "(b)"):
                return True
            return ds.BUS_NAME in bus("ListActivatableNames", None, "(as)")
        except (GLib.Error, BusRefused):
            return False

    def call(self, method, params=None, out="(s)", interactive=False):
        from gi.repository import Gio, GLib
        try:
            c = self.conn()
            name, obj, iface = self.target()
        except BusRefused as e:
            raise ServiceError("Refused", str(e))
        except GLib.Error as e:
            raise ServiceError("Bus", e.message)
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
        try:
            r = c.call_sync(name, obj, iface, method, params,
                            GLib.VariantType(out) if out else None, flags,
                            AUTH_TIMEOUT if interactive else READ_TIMEOUT, None)
        except GLib.Error as e:
            err = Gio.DBusError.get_remote_error(e) or ""
            msg = e.message
            if msg.startswith("GDBus.Error:") and " " in msg:
                msg = msg.split(" ", 1)[1]
            if err.startswith(ds.ERR):
                raise ServiceError(err[len(ds.ERR):], msg)
            if err in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
                raise ServiceError("NotInstalled", NOT_INSTALLED)
            if err == "org.freedesktop.DBus.Error.NoReply" or "Timeout" in err:
                raise ServiceError("NoReply", msg)
            raise ServiceError("Bus", msg)
        return r.unpack()[0] if (r is not None and out) else None

    def state(self):
        return json.loads(self.call("GetState"))

    def set_enabled(self, devpath, on, name="", revert_after=0, unmount_network=False):
        from gi.repository import GLib
        opts = {"name": GLib.Variant("s", name)}
        if unmount_network:
            opts["unmount_network"] = GLib.Variant("b", True)
        if revert_after:
            opts["revert_after"] = GLib.Variant("u", int(revert_after))
        return self.call("SetDeviceEnabled", GLib.Variant("(sba{sv})", (devpath, bool(on), opts)),
                         interactive=True)

    def keep(self, token):
        from gi.repository import GLib
        self.call("KeepChange", GLib.Variant("(s)", (token,)), out=None)

    def revert(self, token):
        from gi.repository import GLib
        self.call("RevertNow", GLib.Variant("(s)", (token,)), out=None)

    def apply_driver_switch(self, to_family, hybrid=None, devpath=None):
        from gi.repository import GLib
        opts = {}
        if hybrid is not None:
            opts["hybrid"] = GLib.Variant("b", bool(hybrid))
        if devpath is not None:
            opts["devpath"] = GLib.Variant("s", str(devpath))
        return self.call("ApplyDriverSwitch", GLib.Variant("(sa{sv})", (to_family, opts)),
                         interactive=True)

    def subscribe(self, fn):
        """fn(what) on every Changed signal. Returns a stop function."""
        from gi.repository import Gio, GLib
        try:
            c = self.conn()
            _name, obj, iface = self.target()
        except (BusRefused, GLib.Error):
            return lambda: None
        sid = c.signal_subscribe(None, iface, "Changed", obj, None, Gio.DBusSignalFlags.NONE,
                                 lambda *a: fn(a[5].unpack()[0]))

        def stop():
            try:
                c.signal_unsubscribe(sid)
            except Exception:
                pass
        return stop


def disabled_now():
    """{devpath: entry} from the helper's world-readable state file (no bus call)."""
    return machine().state()["disabled"]
