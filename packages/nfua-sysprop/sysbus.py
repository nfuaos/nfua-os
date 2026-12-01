"""The window's D-Bus side: its own root helper (io.github.nfuaos.SysProp1, called by name only: no
old-name fallback, no cached target), hostnamed (the computer description) and systemd's two
managers (the backup units). Gio only, no Qt. A closed connection is made again on the next call.

Tests point everything at private buses: NFUA_SYSPROP_BUS_ADDRESS stands for the system bus
(helper, hostnamed, systemd), NFUA_SYSPROP_USER_BUS_ADDRESS for the user's systemd. Inside a
test harness without them the real buses are refused outright."""

import json
import os
import sys
import threading

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib             # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire                                     # noqa: E402  (finds nfua_common)
from nfua_common import automation, paths              # noqa: E402
INSTALL_HINT = "The System Properties helper is not installed: run %s" % os.path.join(HERE, "install.py")
sys.path.insert(0, os.path.join(HERE, "service"))
import spservice as sp                          # noqa: E402

AUTH_TIMEOUT = 15 * 60 * 1000          # the polkit prompt waits for the user
READ_TIMEOUT = 30 * 1000
BOOT_TIMEOUT = 20 * 60 * 1000          # prompt + update-grub (os-prober can be slow)
SERVICE_COPY = "/usr/local/libexec/nfua-sysprop/nfua-sysprop-service"
PACKAGED_COPY = "/usr/libexec/nfua/nfua-sysprop-service"                        # the NFUA OS package's helper
_OLD_APP = (wire.old_names() or ("",))[0]
OLD_SERVICE_COPY = "/usr/local/libexec/%s/%s-service" % (_OLD_APP, _OLD_APP) if _OLD_APP else ""
STATE_DIRS = ("/var/lib/nfua-sysprop",) + (("/var/lib/" + _OLD_APP,) if _OLD_APP else ())
AUTOMATION_GATE = ("Started from an automation session (agent marker variables): this window only "
                   "shows the settings. To change something, open System Properties from the Start menu, "
                   "the Control Panel or the Run box (sysdm.cpl).")


class ServiceError(Exception):
    """kind: NotInstalled, NotAuthorized, Dismissed, AutomationSession, Invalid, Changed, Failed, NoReply, Bus, Refused."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


class BusRefused(Exception):
    pass


def stand_in(user=False):
    return paths.test_env("NFUA_SYSPROP_USER_BUS_ADDRESS" if user else "NFUA_SYSPROP_BUS_ADDRESS") or None


def real_path(path):
    """A system file the window reads itself (/etc/environment, /etc/hostname, ...): under the test
    root while the stand-in bus is in use, else the path itself."""
    root = paths.test_env("NFUA_SYSPROP_ROOT") if stand_in() else None
    return os.path.join(root, path.lstrip("/")) if root else path


def in_harness():
    return bool(os.environ.get("NFUA_HARNESS") or os.environ.get("NFUA_COMMON_RESTART_TEST")
                or os.environ.get("NFUA_NO_BUS") or os.environ.get("NFUA_HIDDEN_DISPLAY"))


def gate():
    """None when the window may change something, else the reason. With the stand-in buses
    (tests) it always may. For real: never from an automation session, never
    with $NFUA_SYSPROP_READONLY, never inside a test harness. The helper checks the agent part
    again; user files are guarded by this alone."""
    if stand_in():
        return None
    if os.environ.get("NFUA_SYSPROP_READONLY"):
        return "Read-only mode ($NFUA_SYSPROP_READONLY): nothing is changed."
    if in_harness():
        return "Inside a test harness only the stand-in services may be changed."
    if automation.in_environ():
        return AUTOMATION_GATE
    return None


def state_file(name):
    """A file of the helper's state folder (read by the window): the new folder, else the old one."""
    for d in STATE_DIRS:
        p = real_path(os.path.join(d, name))
        if os.path.exists(p):
            return p
    return real_path(os.path.join(STATE_DIRS[0], name))


def service_outdated(installed=None, repo=os.path.join(HERE, "service", "spservice.py")):
    """True when the installed root helper differs from this folder's copy (install.py refreshes
    it; root never loads code from the user's copy). None when it is not installed. The package's copy
    (/usr/libexec/nfua) is looked at first, then this PC's /usr/local one."""
    import hashlib
    if installed is None:
        installed = next((p for p in (PACKAGED_COPY, SERVICE_COPY) if os.path.exists(p)), OLD_SERVICE_COPY)
    try:
        with open(installed, "rb") as a, open(repo, "rb") as b:
            return hashlib.sha256(a.read()).digest() != hashlib.sha256(b.read()).digest()
    except OSError:
        return None


class Bus:
    """One connection, made lazily; thread-safe (Gio connections are)."""

    def __init__(self, user=False, address=None):
        self.user = user
        self.address = address or stand_in(user)
        self._conn = None
        self._lock = threading.Lock()

    def conn(self):
        with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn
            if self.address:
                self._conn = Gio.DBusConnection.new_for_address_sync(
                    self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                if in_harness():
                    raise BusRefused("inside a test harness the real buses are not used")
                self._conn = Gio.bus_get_sync(Gio.BusType.SESSION if self.user else Gio.BusType.SYSTEM, None)
            return self._conn

    def call(self, name, path, iface, method, params=None, out=None, timeout=READ_TIMEOUT, interactive=False,
             errors=None):
        try:
            c = self.conn()
        except BusRefused as e:
            raise ServiceError("Refused", str(e))
        except GLib.Error as e:
            raise ServiceError("Bus", e.message)
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
        try:
            r = c.call_sync(name, path, iface, method, params, GLib.VariantType(out) if out else None, flags,
                            timeout, None)
        except GLib.Error as e:
            remote = Gio.DBusError.get_remote_error(e) or ""
            Gio.DBusError.strip_remote_error(e)
            msg = e.message
            if errors and remote.startswith(errors):
                raise ServiceError(remote[len(errors):], msg)
            if remote in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
                raise ServiceError("NotInstalled", msg)
            if remote in ("org.freedesktop.DBus.Error.AccessDenied",
                          "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"):
                raise ServiceError("NotAuthorized", msg)
            if remote == "org.freedesktop.DBus.Error.NoReply" or "Timeout" in remote:
                raise ServiceError("NoReply", msg)
            raise ServiceError("Bus", msg)
        return r.unpack() if (r is not None and out) else None

    def get(self, name, path, iface, prop):
        r = self.call(name, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, prop)), "(v)")
        return r[0]

    def get_all(self, name, path, iface):
        return self.call(name, path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (iface,)),
                         "(a{sv})")[0]

    def has(self, name):
        try:
            c = self.conn()
            r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                            GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 5000, None)
            if r.unpack()[0]:
                return True
            r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "ListActivatableNames", None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, 5000, None)
            return name in r.unpack()[0]
        except (GLib.Error, BusRefused):
            return False


def _v(value):
    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, int):
        return GLib.Variant("i", value)
    return GLib.Variant("s", str(value))


class Helper:
    """io.github.nfuaos.SysProp1, the root helper (its old name, a fallback for one release after the
    root rename, is retired: never called)."""

    NEW = (sp.BUS_NAME, sp.OBJ, sp.IFACE, sp.ERR)

    def __init__(self, bus=None):
        self.bus = bus or Bus()
        self._known = False

    def target(self, again=False):
        """The one name, never cached: every call goes to it by name, so a helper that left (idle exit,
        the root step's bus reload) is started again by the bus on the next call."""
        return self.NEW

    def installed(self, again=False):
        """Is the helper known to the bus (owned or activatable)? A yes is kept until a call finds the
        name gone (ServiceUnknown / NameHasNoOwner) or AGAIN is set; a no is never kept, so a window
        opened before the helper was installed (or during a bus reload) sees it on the next ask (H-28)."""
        if not self._known or again:
            self._known = bool(self.bus.has(sp.BUS_NAME))
        return self._known

    def call(self, method, params=None, out="(s)", timeout=READ_TIMEOUT, interactive=False):
        name, obj, iface, err = self.target()
        try:
            r = self.bus.call(name, obj, iface, method, params, out, timeout, interactive, errors=err)
        except ServiceError as e:
            if e.kind == "NotInstalled":
                self._known = False                 # asked again on the next installed()
                raise ServiceError("NotInstalled", "the System Properties helper is not installed (install.py)")
            raise
        return r[0] if r else None

    # reads
    def boot_state(self):
        return json.loads(self.call("GetBootEntries"))

    def preview_boot(self, req):
        return self.call("PreviewBootSettings", GLib.Variant("(a{sv})", ({k: _v(v) for k, v in req.items()},)))

    def list_backups(self):
        return json.loads(self.call("ListBackups"))

    def mitigations(self):
        return json.loads(self.call("GetMitigations"))

    def set_mitigations(self, enabled, base):
        return json.loads(self.call("SetMitigations", GLib.Variant("(bs)", (bool(enabled), str(base))),
                                    timeout=BOOT_TIMEOUT, interactive=True))

    def probe_others(self):
        """os-prober through the helper: a read, but it mounts the other partitions, so polkit asks
        (kept 5 min) and an automation session is refused like a change."""
        return json.loads(self.call("ProbeOtherSystems", timeout=BOOT_TIMEOUT, interactive=True))

    # changes (each one: polkit asks the user)
    def set_boot(self, req):
        return json.loads(self.call("SetBootSettings", GLib.Variant("(a{sv})", ({k: _v(v) for k, v in req.items()},)),
                                    timeout=BOOT_TIMEOUT, interactive=True))

    def set_system_env(self, set_vars, remove, confirmed, base):
        return self.call("SetSystemEnvironment", GLib.Variant("(a{ss}asass)", (dict(set_vars), list(remove),
                                                                              list(confirmed), base)),
                         timeout=AUTH_TIMEOUT, interactive=True)

    def set_computer_name(self, name, base):
        return json.loads(self.call("SetComputerName", GLib.Variant("(ss)", (name, base)), timeout=AUTH_TIMEOUT,
                                    interactive=True))

    def tidy_hosts(self):
        return self.call("TidyHosts", out="(b)", timeout=AUTH_TIMEOUT, interactive=True)

    def restore_backup(self, kind, name):
        return self.call("RestoreBackup", GLib.Variant("(ss)", (kind, name)), timeout=BOOT_TIMEOUT, interactive=True)

    def subscribe(self, cb):
        c = self.bus.conn()
        name, obj, iface, _err = self.target()
        sid = c.signal_subscribe(name, iface, "Changed", obj, None, Gio.DBusSignalFlags.NONE,
                                 lambda *a: cb(a[5].unpack()[0]))
        return lambda: c.signal_unsubscribe(sid)


class Hostnamed:
    NAME = "org.freedesktop.hostname1"
    PATH = "/org/freedesktop/hostname1"

    def __init__(self, bus=None):
        self.bus = bus or Bus()

    def pretty(self):
        return self.bus.get(self.NAME, self.PATH, self.NAME, "PrettyHostname")

    def set_pretty(self, value):
        self.bus.call(self.NAME, self.PATH, self.NAME, "SetPrettyHostname", GLib.Variant("(sb)", (value, True)),
                      timeout=AUTH_TIMEOUT, interactive=True)


class Timedated:
    """org.freedesktop.timedate1: the hardware clock's mode (LocalRTC). timedated asks polkit
    (org.freedesktop.timedate1.set-local-rtc) itself."""
    NAME = "org.freedesktop.timedate1"
    PATH = "/org/freedesktop/timedate1"

    def __init__(self, bus=None):
        self.bus = bus or Bus()

    def state(self):
        p = self.bus.get_all(self.NAME, self.PATH, self.NAME)
        return {k: p.get(k) for k in ("LocalRTC", "NTP", "CanNTP", "NTPSynchronized", "Timezone")}

    def set_local_rtc(self, local):
        """local True = the hardware clock keeps local time; fix_system False = the system clock stays,
        the hardware clock is written from it."""
        self.bus.call(self.NAME, self.PATH, self.NAME, "SetLocalRTC", GLib.Variant("(bbb)", (bool(local), False, True)),
                      timeout=AUTH_TIMEOUT, interactive=True)


class Systemd:
    NAME = "org.freedesktop.systemd1"
    PATH = "/org/freedesktop/systemd1"
    MANAGER = "org.freedesktop.systemd1.Manager"

    def __init__(self, user=False, bus=None):
        self.user = user
        self.bus = bus or Bus(user=user)

    def unit_path(self, unit):
        return self.bus.call(self.NAME, self.PATH, self.MANAGER, "LoadUnit", GLib.Variant("(s)", (unit,)), "(o)")[0]

    def props(self, unit, ifaces=("Unit",)):
        p = self.unit_path(unit)
        out = {}
        for i in ifaces:
            out.update(self.bus.get_all(self.NAME, p, "org.freedesktop.systemd1." + i))
        return out

    def start(self, unit):
        return self.bus.call(self.NAME, self.PATH, self.MANAGER, "StartUnit", GLib.Variant("(ss)", (unit, "replace")),
                             "(o)", timeout=AUTH_TIMEOUT, interactive=True)[0]

    def stop(self, unit):
        return self.bus.call(self.NAME, self.PATH, self.MANAGER, "StopUnit", GLib.Variant("(ss)", (unit, "replace")),
                             "(o)", timeout=AUTH_TIMEOUT, interactive=True)[0]

    def reload(self):
        self.bus.call(self.NAME, self.PATH, self.MANAGER, "Reload", None, None, timeout=READ_TIMEOUT, interactive=True)

    def enable(self, unit):
        res = self.bus.call(self.NAME, self.PATH, self.MANAGER, "EnableUnitFiles",
                            GLib.Variant("(asbb)", ([unit], False, True)), "(ba(sss))",
                            timeout=AUTH_TIMEOUT, interactive=True)
        self.reload()
        return res

    def disable(self, unit):
        res = self.bus.call(self.NAME, self.PATH, self.MANAGER, "DisableUnitFiles",
                            GLib.Variant("(asb)", ([unit], False)), "(a(sss))",
                            timeout=AUTH_TIMEOUT, interactive=True)
        self.reload()
        return res
