"""udisks2 over D-Bus (Gio), no Qt. Every change Disk Management makes goes through here.

    Client()                 the real udisks on the system bus, or the stand-in on the private bus
                             named by $NFUA_DISKMGMT_UDISKS_BUS (tests)
    gate()                   None when a REAL change may be sent, else the reason

Never sudo, never pkexec, never a raw disk tool: udisks does the work and polkit asks the user
(options carry auth.no_user_interaction = false). An automation session (any agent marker in this
process or one of its parents), $NFUA_DISKMGMT_READONLY and the test harness never reach the real
udisks for a change; inside the harness the real system bus is not even opened for reading.
"""

import os
import threading

import wire  # noqa: F401
from gi.repository import Gio, GLib
from nfua_common import automation, paths

BUS_NAME = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
MANAGER = ROOT + "/Manager"
I = "org.freedesktop.UDisks2."
STANDIN_IFACE = "io.github.nfuaos.diskmgmt.StandIn"
SYSTEM_SOCKETS = ("/run/dbus/system_bus_socket", "/var/run/dbus/system_bus_socket")
CALL_TIMEOUT_MS = 6 * 3600 * 1000           # a slow full format may take hours: never cut it off

AGENT_GATE = ("Started from an %s (agent-session marker variables): Disk "
              "Management only shows the disks there and plans changes (dry run). To change a disk, open "
              "Disk Management from the Start menu, the Power menu or the Run box (diskmgmt.msc)."
              % automation.label())

ERRORS = {
    "NotAuthorized": "Not allowed: the administrator password was not given.",
    "NotAuthorizedCanObtain": "Not allowed: the administrator password was not given.",
    "NotAuthorizedDismissed": "Cancelled: the administrator password prompt was closed.",
    "DeviceBusy": "The volume is in use: close the programs that use files on it and try again.",
    "Cancelled": "Cancelled.",
}


def standin_address():
    return paths.test_env("NFUA_DISKMGMT_UDISKS_BUS", "")


def in_harness():
    if not paths.allow_test_switches():
        return False
    from nfua_common import legacy        # the harness's old names count too (an older harness)
    return bool(legacy.getenv("NFUA_COMMON_RESTART_TEST") or legacy.getenv("NFUA_NO_BUS")
                or legacy.getenv("NFUA_HIDDEN_DISPLAY") or paths.test_env("NFUA_DISKMGMT_FAKE", ""))


def agent_ancestry(pid=None, proc_env=None):
    """True when this process (its environment) or any parent has an agent marker variable."""
    env = os.environ if proc_env is None else proc_env
    if automation.in_environ(env):
        return True
    return automation.in_tree(pid if pid is not None else os.getppid()) is not None


def gate(client=None):
    """None when a change may be sent through `client` (default: the one the environment names),
    else the reason. The stand-in (tests) always may; the real udisks only from a desktop start."""
    if client is not None and client.standin:
        return None
    if client is None and standin_address():
        return None
    if os.environ.get("NFUA_DISKMGMT_READONLY"):
        return "Read-only mode ($NFUA_DISKMGMT_READONLY): nothing is changed."
    if in_harness():
        return "Inside a test harness only the stand-in udisks may be changed."
    if agent_ancestry():
        return AGENT_GATE
    return None


class UdisksError(Exception):
    def __init__(self, text, name=""):
        super().__init__(text)
        self.name = name


def friendly(e):
    """A GLib.Error from udisks → (short name, text for a message box)."""
    msg = getattr(e, "message", None) or str(e)
    name = ""
    if Gio.DBusError.is_remote_error(e):
        full = Gio.DBusError.get_remote_error(e) or ""
        name = full.rsplit(".", 1)[-1]
        Gio.DBusError.strip_remote_error(e)
        msg = e.message
    return name, ERRORS.get(name, msg)


def _ay(s):
    return GLib.Variant("ay", (s.encode() if isinstance(s, str) else s) + b"\0")


def _from_ay(v):
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).rstrip(b"\0").decode(errors="replace")
    if isinstance(v, (list, tuple)):
        return bytes(v).rstrip(b"\0").decode(errors="replace")
    return str(v or "")


def opts(**kw):
    """a{sv} options; auth.no_user_interaction is always false (polkit may ask)."""
    out = {"auth.no_user_interaction": GLib.Variant("b", False)}
    for k, v in kw.items():
        key = k.replace("__", ".").replace("_", "-")
        if isinstance(v, GLib.Variant):
            out[key] = v
        elif isinstance(v, bool):
            out[key] = GLib.Variant("b", v)
        elif isinstance(v, int):
            out[key] = GLib.Variant("t", v)
        else:
            out[key] = GLib.Variant("s", str(v))
    return out


class Client:
    """One connection to udisks (real or stand-in). Thread-safe; connects lazily."""

    def __init__(self, address=None):
        self.address = address if address is not None else standin_address()
        self.standin = bool(self.address)
        self._conn = None
        self._lock = threading.Lock()

    def conn(self):
        with self._lock:
            if self._conn is not None:
                return self._conn
            if self.standin:
                path = self.address.split("unix:path=", 1)[-1].split(",", 1)[0]
                if (not self.address.startswith("unix:path=") or path in SYSTEM_SOCKETS or
                        self.address == os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")):
                    raise UdisksError("refusing stand-in bus %r: it looks like the real system bus" % self.address)
                c = Gio.DBusConnection.new_for_address_sync(
                    self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                xml = c.call_sync(BUS_NAME, MANAGER, "org.freedesktop.DBus.Introspectable", "Introspect",
                                  None, GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
                if STANDIN_IFACE not in xml:
                    raise UdisksError("the bus %r has no stand-in udisks" % self.address)
            else:
                if in_harness():
                    raise UdisksError("inside a test harness the real udisks is never contacted")
                c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._conn = c
            return c

    def call(self, path, iface, method, args=None, reply="()", timeout=CALL_TIMEOUT_MS):
        """One method call; raises UdisksError with a readable text."""
        try:
            r = self.conn().call_sync(BUS_NAME, path, iface, method, args,
                                      GLib.VariantType(reply) if reply else None,
                                      Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, timeout, None)
        except GLib.Error as e:
            name, text = friendly(e)
            raise UdisksError(text, name) from None
        return r.unpack() if r is not None else ()

    def open_fd(self, device, method, objs=None):
        """Block.OpenForRestore (write) / OpenForBackup (read) on `device`: the file descriptor
        udisks opens after polkit agreed. The only way the image writer reaches a device."""
        if method not in ("OpenForRestore", "OpenForBackup"):
            raise UdisksError("not an open method: %s" % method)
        path = self.block_path(device, objs)
        try:
            r, fds = self.conn().call_with_unix_fd_list_sync(
                BUS_NAME, path, I + "Block", method, GLib.Variant("(a{sv})", (opts(),)),
                GLib.VariantType("(h)"), Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                CALL_TIMEOUT_MS, None, None)
        except GLib.Error as e:
            name, text = friendly(e)
            raise UdisksError(text, name) from None
        idx = r.unpack()[0]
        if fds is None:
            raise UdisksError("udisks returned no file descriptor")
        return fds.get(idx)

    # --- reading (all read-only)
    def objects(self):
        return self.call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                         reply="(a{oa{sa{sv}}})", timeout=20000)[0]

    def block_path(self, device, objs=None):
        """The udisks object of /dev/xxx (checked against the object's Device property)."""
        objs = objs if objs is not None else self.objects()
        for path, ifaces in objs.items():
            b = ifaces.get(I + "Block")
            if b and _from_ay(b.get("Device")) == device:
                return path
        raise UdisksError("udisks does not know %s (was it removed?)" % device)

    def drive_path(self, device, objs=None):
        objs = objs if objs is not None else self.objects()
        b = objs.get(self.block_path(device, objs), {}).get(I + "Block", {})
        d = b.get("Drive") or "/"
        if d == "/":
            raise UdisksError("udisks knows no drive behind %s" % device)
        return d

    def can(self, what, fstype):
        """Manager.CanFormat / CanResize / CanRepair / CanCheck: (available, flags, missing tool)."""
        try:
            r = self.call(MANAGER, I + "Manager", "Can" + what, GLib.Variant("(s)", (fstype,)),
                          reply="((bts))" if what == "Resize" else "((bs))", timeout=10000)[0]
        except UdisksError as e:
            return (False, 0, str(e))
        return (r[0], r[1], r[2]) if len(r) == 3 else (r[0], 0, r[1])


def describe(args):
    """Human text for a call's arguments (the dry run shows exactly these)."""
    def one(v):
        if isinstance(v, dict):
            return "{%s}" % ", ".join("%s: %s" % (k, one(x.unpack() if isinstance(x, GLib.Variant) else x))
                                      for k, x in v.items() if k != "auth.no_user_interaction")
        if isinstance(v, (bytes, bytearray)):
            return repr(_from_ay(v))
        if isinstance(v, tuple):
            return "(%s)" % ", ".join(one(x) for x in v)
        if isinstance(v, str):
            return repr(v)
        return str(v)
    return ", ".join(one(a) for a in args)
