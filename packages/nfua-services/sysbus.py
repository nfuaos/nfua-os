"""The two systemd managers over D-Bus (Gio, no Qt): the system manager on the system bus and
the user's own manager on the session bus. Reads and the user's changes both go through here.

Changes to system units are sent with ALLOW_INTERACTIVE_AUTHORIZATION, so systemd asks polkit
and polkit's agent asks the user (no sudo, no pkexec anywhere).

Stand-ins (tests): $NFUA_SERVICES_SYSTEM_ADDRESS / $NFUA_SERVICES_USER_ADDRESS name a private
peer-to-peer D-Bus address of the stand-in manager (tests/fake/fakesysd.py); nothing real is
then reached. Inside a test harness ($NFUA_COMMON_RESTART_TEST, $NFUA_NO_BUS) without them every
connection is refused: a test never talks to the real managers, not even to read."""

import base64
import os
import re
import threading
import time

import wire

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

DEST = "org.freedesktop.systemd1"
PATH = "/org/freedesktop/systemd1"
MANAGER = "org.freedesktop.systemd1.Manager"
UNIT = "org.freedesktop.systemd1.Unit"
SERVICE = "org.freedesktop.systemd1.Service"
PROPS = "org.freedesktop.DBus.Properties"
SCOPES = ("system", "user")
ENV = {"system": "NFUA_SERVICES_SYSTEM_ADDRESS", "user": "NFUA_SERVICES_USER_ADDRESS"}
READ_TIMEOUT = 15000
AUTH_TIMEOUT = 10 * 60 * 1000        # polkit's dialog waits for the user


class BusRefused(Exception):
    pass


def stand_in(scope):
    return os.environ.get(ENV[scope]) or None


def in_harness():
    return bool(os.environ.get("NFUA_COMMON_RESTART_TEST") or os.environ.get("NFUA_NO_BUS")
                or os.environ.get("NFUA_HIDDEN_DISPLAY"))


class Manager:
    """One systemd manager. Thread-safe (Gio connections are); connect lazily."""

    def __init__(self, scope):
        if scope not in SCOPES:
            raise ValueError(scope)
        self.scope = scope
        self.address = stand_in(scope)
        self._conn = None
        self._lock = threading.Lock()

    @property
    def fake(self):
        return self.address is not None

    def conn(self):
        with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn
            if self.address:
                c = Gio.DBusConnection.new_for_address_sync(
                    self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT, None, None)
            elif in_harness():
                raise BusRefused("test harness without a stand-in manager: the real %s manager is never used" % self.scope)
            else:
                c = Gio.bus_get_sync(Gio.BusType.SYSTEM if self.scope == "system" else Gio.BusType.SESSION, None)
            c.set_exit_on_close(False)
            self._conn = c
            return c

    def dest(self):
        return None if self.address else DEST

    def call(self, path, iface, method, args=None, sig=None, interactive=False, timeout=READ_TIMEOUT):
        params = GLib.Variant(sig, tuple(args)) if sig else None
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
        r = self.conn().call_sync(self.dest(), path, iface, method, params, None, flags,
                                  AUTH_TIMEOUT if interactive else timeout, None)
        return r.unpack() if r is not None else ()

    def manager(self, method, args=None, sig=None, interactive=False):
        return self.call(PATH, MANAGER, method, args, sig, interactive)

    # ------------------------------------------------------------------ reads
    def list_units(self):
        """[(name, description, load, active, sub, following, path, job id, job type, job path)]"""
        return self.manager("ListUnitsByPatterns", ([], ["*.service"]), "(asas)")[0]

    def list_unit_files(self):
        """[(path, state)]"""
        return self.manager("ListUnitFilesByPatterns", ([], ["*.service"]), "(asas)")[0]

    def get_all(self, path, iface):
        return self.call(path, PROPS, "GetAll", (iface,), "(s)")[0]

    def unit_path(self, name, load=False):
        try:
            return self.manager("GetUnit", (name,), "(s)")[0]
        except GLib.Error:
            if not load:
                return None
        return self.manager("LoadUnit", (name,), "(s)")[0]

    def subscribe(self):
        try:
            self.manager("Subscribe")
        except GLib.Error as e:
            if "AlreadySubscribed" not in str(e):
                raise

    # ------------------------------------------------------------------ changes (the user's clicks only)
    def change(self, method, args, sig):
        return self.manager(method, args, sig, interactive=(self.scope == "system"))

    def root_file(self, op, path, data=None):
        """Write (or remove) one allowed file as root through a transient oneshot (polkit asks)."""
        return _root_file(self, op, path, data)


# ------------------------------------------------------------------ root file writes (system scope)
# The one file this window writes as root: its recovery drop-in of a system service. A short
# oneshot started through StartTransientUnit (polkit: manage-units, the user's password), running
# this fixed script; the content goes as base64 in its arguments. No sudo, no pkexec.
ROOT_SCRIPT = r"""set -eu
op=$1; path=$2; dir=$(dirname -- "$path"); tmp=""
trap 'rm -f -- "$tmp"' EXIT
case "$op" in
write) mkdir -p -- "$dir"; tmp=$(mktemp -- "$dir/.nfua.XXXXXX"); printf '%s' "$3" | base64 -d > "$tmp"
       chmod 0644 -- "$tmp"; mv -f -- "$tmp" "$path";;
remove) rm -f -- "$path"
        case "$dir" in /etc/systemd/system/*.d) rmdir -- "$dir" 2>/dev/null || true;; esac;;
*) exit 2;;
esac"""
# this window's recovery drop-in, under the new name or the one it had before the rename
# (transition table: the old one is only ever removed)
ROOT_PATHS = re.compile(r"^/etc/systemd/system/[A-Za-z0-9:_.@-]+\.service\.d/(%s)$"
                        % "|".join(re.escape("90-%s.conf" % n) for n in [wire.APP] + wire.old_names()))


class RootWriteFailed(Exception):
    pass


def _root_file(mgr, op, path, data=None):
    if mgr.scope != "system":
        raise ValueError("root writes are for the system manager only")
    if op not in ("write", "remove") or not ROOT_PATHS.match(path) or ".." in path:
        raise ValueError("refused root path %r" % path)
    b64 = base64.b64encode((data or "").encode()).decode() if op == "write" else ""
    name = "%s-write-%d-%d.service" % (wire.APP, os.getpid(), int(time.time() * 1000) % 10 ** 9)
    argv = ["/bin/sh", "-c", ROOT_SCRIPT, "sh", op, path] + ([b64] if op == "write" else [])
    props = [("Description", GLib.Variant("s", "Services: %s %s" % (op, path))),
             ("Type", GLib.Variant("s", "oneshot")),
             ("NoNewPrivileges", GLib.Variant("b", True)),
             ("PrivateNetwork", GLib.Variant("b", True)),
             ("ExecStartEx", GLib.Variant("a(sasas)", [("/bin/sh", argv, ["no-env-expand"])]))]
    mgr.call(PATH, MANAGER, "StartTransientUnit", (name, "fail", props, []), "(ssa(sv)a(sa(sv)))", interactive=True)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            up = mgr.manager("GetUnit", (name,), "(s)")[0]
        except GLib.Error:
            return name                      # finished and collected: done
        st = mgr.call(up, PROPS, "Get", (UNIT, "ActiveState"), "(ss)")[0]
        if st == "inactive":
            return name
        if st == "failed":
            try:
                mgr.call(PATH, MANAGER, "ResetFailedUnit", (name,), "(s)", interactive=True)
            except GLib.Error:
                pass
            raise RootWriteFailed("the root helper could not %s %s (see journalctl -u %s)" % (op, path, name))
        time.sleep(0.05)
    raise RootWriteFailed("the root helper did not finish in 30 s (%s)" % name)


def error_text(e):
    """A GLib.Error from systemd in words for a message box."""
    if isinstance(e, GLib.Error):
        msg = e.message or str(e)
        if msg.startswith("GDBus.Error:"):
            name, _, rest = msg[len("GDBus.Error:"):].partition(": ")
            if name.endswith(".AccessDenied") or name.endswith(".InteractiveAuthorizationRequired"):
                return "Access is denied. (polkit: %s)" % (rest.strip() or "not authorized")
            if name.endswith(".NoSuchUnit"):
                return "The specified service does not exist as an installed service. (%s)" % rest.strip()
            return rest.strip() or name
        return msg
    return str(e)


def access_denied(e):
    s = getattr(e, "message", "") or str(e)
    return "AccessDenied" in s or "InteractiveAuthorizationRequired" in s or "not authorized" in s.lower()


def unit_object_path(name):
    """systemd's object path of a unit (its bus label escaping)."""
    out = []
    for i, ch in enumerate(name):
        if ch.isalnum() and ch.isascii() and not (i == 0 and ch.isdigit()):
            out.append(ch)
        else:
            out.append("_%02x" % ord(ch))
    return PATH + "/unit/" + "".join(out)
