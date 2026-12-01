"""Client of the root helper io.github.nfuaos.Install1 (system bus; a test gives its private bus in
$NFUA_INSTALL_BUS_ADDRESS). `run()` blocks until the job has ended and calls back with the helper's
Progress / Output signals on the calling thread (its own GLib main context, so it works from a worker
thread of the window and from the command line alike)."""

import json
import os
import secrets

from nfua_common import paths

NAME = "Install"
BUS_NAME = "io.github.nfuaos.Install1"
OBJ = "/io/github/nfuaos/Install1"
IFACE = "io.github.nfuaos.Install1"
ERR = IFACE + ".Error."

WORDS = {
    "NotAuthorized": "App Installer was not given permission. Nothing was changed.",
    "Dismissed": "The password prompt was closed. Nothing was changed.",
    "AutomationSession": "Packages cannot be changed from an automation session.",
    "Invalid": "The request was not accepted: %s",
    "Busy": "Another package job is running. Try again when it has finished.",
    "PlanChanged": "What apt would do has changed since you confirmed it. Nothing was changed; please look at "
                   "the new list.",
    "Failed": "The job did not finish: %s",
    "NotInstalled": "The system part of App Installer is not installed yet, so it cannot change packages. "
                    "Searching and checking what would change still work.",
    "Outdated": "The system part of App Installer is older than this program and cannot do this yet. "
                "Finish installing pending updates or restart this PC first. Nothing was changed.",
    "ConnectionClosed": "The connection to App Installer's system part was closed. Nothing was changed; please "
                        "try again.",
    "Timeout": "App Installer's system part did not answer in time. Please try again.",
}

HELPER_FILE = "/usr/local/libexec/nfua-install/nfua-install-helper"
PACKAGED_HELPER_FILE = "/usr/libexec/nfua/nfua-install/nfua-install-helper"      # the NFUA OS package's helper


def _live_helper_version(address=None):
    """Return the running helper's VERSION via GetInfo() when BUS_NAME already has an owner (never activates)."""
    try:
        from gi.repository import GLib
        c = _conn(address)
        r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                        GLib.Variant("(s)", (BUS_NAME,)), GLib.VariantType("(b)"), 0, 2000, None)
        if not r.unpack()[0]:
            return None
        info_r = c.call_sync(BUS_NAME, OBJ, IFACE, "GetInfo", None, GLib.VariantType("(s)"), 0, 3000, None)
        ver = json.loads(info_r.unpack()[0]).get("version")
        return str(ver) if ver else None
    except Exception:
        return None


def helper_version(root=None, address=None):
    """The running helper's VERSION via GetInfo() on D-Bus when active; otherwise read from its root-owned
    file (never starts the helper). Explicit `root` reads disk directly without touching D-Bus."""
    import re
    if root is None:
        live = _live_helper_version(address)
        if live:
            return live
    r = paths.test_env("NFUA_INSTALL_ROOT") if root is None else root
    for path in (PACKAGED_HELPER_FILE, HELPER_FILE):
        try:
            with open(r + path, encoding="utf-8") as f:
                for line in f:
                    m = re.match(r'^VERSION = "([0-9.]+)"', line)
                    if m:
                        return m.group(1)
        except OSError:
            continue
    return None


def at_least(version, want):
    try:
        return tuple(int(x) for x in (version or "0").split(".")) >= tuple(int(x) for x in want.split("."))
    except ValueError:
        return False


class ServiceError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message

    def words(self):
        w = WORDS.get(self.kind, "%s")
        return w % self.message if "%s" in w else w

    def plan(self):
        """For PlanChanged: (unaccepted, new plan)."""
        try:
            d = json.loads(self.message)
            return d.get("unaccepted", {}), d.get("plan")
        except ValueError:
            return {}, None


def new_token():
    return secrets.token_hex(16)


def _conn(address=None, private=False):
    from gi.repository import Gio, GLib
    address = address or paths.test_env("NFUA_INSTALL_BUS_ADDRESS")
    owns = False
    if address:
        c = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
        owns = True
    elif private:
        try:
            addr = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
            c = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
            owns = True
        except GLib.Error:
            c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    else:
        c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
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


def _clean_dbus_msg(msg):
    import re
    s = (msg or "").strip()
    for _ in range(3):
        if s.startswith("GDBus.Error:") and ": " in s:
            s = s.split(": ", 1)[1].strip()
        elif s.startswith("g-io-error-quark:") or s.startswith("g-dbus-error-quark:"):
            s = s.split(":", 1)[1].strip()
        elif "RemoteException" in s and ": " in s:
            s = s.split(": ", 1)[1].strip()
        else:
            break
    s = re.sub(r"\s*\(\d+\)\s*$", "", s).strip()
    return s


def translate_error(msg, remote=""):
    """Translate raw D-Bus / polkit / GLib errors into plain-English ServiceErrors."""
    raw = msg or ""
    clean = _clean_dbus_msg(raw)
    if remote.startswith(ERR):
        return ServiceError(remote[len(ERR):], clean or raw)
    if "ServiceUnknown" in remote or "was not provided by any .service" in raw:
        return ServiceError("NotInstalled", clean or raw)
    if "UnknownMethod" in remote:                        # an older helper without this method
        return ServiceError("Outdated", clean or raw)
    low = (remote + " " + raw + " " + clean).lower()
    if any(w in low for w in ("request dismissed", "dismissed", "cancelled by user", "canceled by user",
                              "policykit1.error.cancelled")):
        return ServiceError("Dismissed", clean or raw)
    if any(w in low for w in ("authorization failed", "not authorized", "accessdenied", "access denied",
                              "permission denied", "policykit1.error.notauthorized", "policykit1.error.failed",
                              "polkit")):
        return ServiceError("NotAuthorized", clean or raw)
    if any(w in low for w in ("g-io-error-quark", "connection is closed", "connection closed",
                              "broken pipe", "disconnected")):
        return ServiceError("ConnectionClosed", clean or raw)
    if any(w in low for w in ("noreply", "no reply", "timed out", "timeout was reached")):
        return ServiceError("Timeout", clean or raw)
    if "remoteexception" in raw.lower() and not clean:
        clean = "the system helper reported an unexpected error"
    return ServiceError("Failed", clean or raw or "unexpected error")


def translate_exception(e):
    """Turn any raised ServiceError, GLib.Error, or generic Exception into a plain-English ServiceError."""
    if isinstance(e, ServiceError):
        return e
    try:
        from gi.repository import GLib
        if isinstance(e, GLib.Error):
            return _error(e)
    except Exception:
        pass
    return translate_error(str(e))


def _error(e):
    from gi.repository import Gio
    remote = Gio.DBusError.get_remote_error(e) or ""
    msg = e.message or ""
    return translate_error(msg, remote)


class Client:
    def __init__(self, address=None):
        self.address = address
        self.conn = _conn(address)

    def info(self):
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(BUS_NAME, OBJ, IFACE, "GetInfo", None, GLib.VariantType("(s)"), 0, 10000, None)
        except GLib.Error as e:
            raise _error(e) from None
        return json.loads(r.unpack()[0])

    def cancel(self, token):
        from gi.repository import GLib
        try:
            r = self.conn.call_sync(BUS_NAME, OBJ, IFACE, "Cancel", GLib.Variant("(s)", (token,)),
                                    GLib.VariantType("(b)"), 0, 10000, None)
        except GLib.Error as e:
            raise _error(e) from None
        return r.unpack()[0]

    def run(self, request, on_progress=None, on_output=None, on_step=None, on_question=None):
        """Send one job and wait for its end. `request` gets a token when it has none. Returns the result
        dict; raises ServiceError. With `on_question(questions) -> {name: value}` (helper 1.2) the request
        asks for the packages' own questions (debconf), and the answers go back to the helper."""
        return self.job("Run", request, on_progress, on_output, on_step, on_question)

    def job(self, method, request, on_progress=None, on_output=None, on_step=None, on_question=None):
        """Any job method (Run; helper 1.1: Undo, Clean, SetAuto) with the request as JSON; blocks until it
        ends and calls back with its signals on this thread. `on_step(phase, package, percent, text)` comes
        from helper 1.1's Step signal (the package apt is working on)."""
        from gi.repository import GLib
        req = dict(request)
        req.setdefault("token", new_token())
        token = req["token"]
        if on_question is not None and method == "Run":
            req["debconf"] = True
        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        box = {}
        subs = []
        conn = None
        owns = False
        try:
            conn, owns = _conn(self.address, private=True)  # dedicated connection for this thread/context

            def sig(_c, _sender, _path, _iface, name, params, *_a):
                v = params.unpack()
                if v[0] != token:
                    return
                if name == "Progress" and on_progress:
                    on_progress(v[1], v[2], v[3])
                elif name == "Output" and on_output:
                    on_output(v[1])
                elif name == "Step" and on_step:
                    on_step(v[1], v[2], v[3], v[4])
                elif name == "Question" and on_question:
                    try:
                        answers = on_question(json.loads(v[2])) or {}
                    except Exception:
                        answers = {}                    # no answer: debconf keeps its own default
                    try:
                        conn.call_sync(BUS_NAME, OBJ, IFACE, "Answer", GLib.Variant("(sss)", (token, v[1],
                                       json.dumps(answers))), GLib.VariantType("(b)"), 0, 10000, None)
                    except GLib.Error:
                        pass
            for name in ("Progress", "Output", "Step", "Question"):
                subs.append(conn.signal_subscribe(BUS_NAME, IFACE, name, OBJ, None, 0, sig))

            def done(c, res):
                try:
                    box["r"] = c.call_finish(res).unpack()[0]
                except GLib.Error as e:
                    box["e"] = _error(e)
            conn.call(BUS_NAME, OBJ, IFACE, method, GLib.Variant("(s)", (json.dumps(req),)), GLib.VariantType("(s)"),
                      0, 24 * 3600 * 1000, None, done)
            while "r" not in box and "e" not in box:
                ctx.iteration(True)
            while ctx.pending():                        # signals that came in before the reply
                ctx.iteration(False)
        except GLib.Error as e:
            box.setdefault("e", _error(e))
        finally:
            if conn is not None:
                for s in subs:
                    try:
                        conn.signal_unsubscribe(s)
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
