#!/usr/bin/python3
"""Makes File Explorer the system's file manager on D-Bus (2026-11-12).

Apps don't run a file manager by name: browsers' "Show in folder", Telegram, the
XFCE desktop, the panel and many others call one of two D-Bus services:

  org.freedesktop.FileManager1   ShowFolders / ShowItems / ShowItemProperties
  org.xfce.FileManager           DisplayFolder / DisplayFolderAndSelect /
                                 DisplayFileProperties, plus the desktop's file
                                 operations (CopyInto, MoveInto, RenameFile, ...)
                                 and org.xfce.Trash (DisplayTrash, TrashChanged, ...)

Thunar owned both, so all of that opened Thunar.  This small GLib service owns
them instead: folder, select, properties and Recycle Bin requests go to the
Explorer (its run.py socket), everything else is passed unchanged to Thunar,
which keeps running under its own name org.xfce.Thunar (tested: when these names
are taken it just logs "Name lost" and keeps serving).  Its TrashChanged signal
is passed on, so the desktop's Trash icon still updates.  Addresses that aren't
local files (smb://, sftp://, ...) also go to Thunar, which reads them via gvfs.

Started by D-Bus activation (~/.local/share/dbus-1/services/, which takes
precedence over Thunar's and Dolphin's files) and at login (autostart), so it
holds the names before Thunar starts.  Log: ~/.cache/nfua/explorer/fmproxy.log.

It ends with its login session (2026-11-16: the user bus outlives a log-off, and a proxy
that only waited on it kept the old session "closing"): when logind says the session it
runs in is closing or gone, and when another fmproxy (the next session's) takes a name it
owned.  A proxy started by D-Bus activation runs in no session and ends only by the
second rule.  Waiting behind Thunar at login is not a loss: only a name it had owned counts."""

import os
import socket
import subprocess
import sys
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
THUNAR = "org.xfce.Thunar"
LOGIN = "org.freedesktop.login1"
LOGIN_PATH = "/org/freedesktop/login1"
XFCE_PATH = "/org/xfce/FileManager"
FM1_PATH = "/org/freedesktop/FileManager1"
LOG = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                   "nfua", "explorer", "fmproxy.log")

FM1_XML = """<node><interface name="org.freedesktop.FileManager1">
 <method name="ShowFolders"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
 <method name="ShowItems"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
 <method name="ShowItemProperties"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""

# Thunar 4.20's interfaces, as introspected (only the argument types matter here)
S, AS, B = "s", "as", "b"
XFCE_METHODS = {
    "DisplayApplicationChooserDialog": [S, B, B, S, S],
    "DisplayFolder": [S, S, S],
    "DisplayFolderAndSelect": [S, S, S, S],
    "DisplayFileProperties": [S, S, S],
    "Launch": [S, S, S],
    "Execute": [S, S, AS, S, S],
    "DisplayPreferencesDialog": [S, S],
    "CopyTo": [S, AS, AS, S, S],
    "CopyInto": [S, AS, S, S, S],
    "MoveInto": [S, AS, S, S, S],
    "LinkInto": [S, AS, S, S, S],
    "UnlinkFiles": [S, AS, S, S],
    "LaunchFiles": [S, AS, S, S],
    "RenameFile": [S, S, S],
    "CreateFile": [S, S, S, S],
    "CreateFileFromTemplate": [S, S, S, S],
}
TRASH_METHODS = {"DisplayTrash": ([S, S], ""), "EmptyTrash": ([S, S], ""),
                 "MoveToTrash": ([AS, S, S], ""), "QueryTrash": ([], "b")}


def _xml():
    def iface(name, methods):
        out = [f'<interface name="{name}">']
        for m, spec in methods.items():
            ins, outs = (spec if isinstance(spec, tuple) else (spec, ""))
            out.append(f'<method name="{m}">' + "".join(f'<arg type="{t}" direction="in"/>' for t in ins)
                       + (f'<arg type="{outs}" direction="out"/>' if outs else "") + "</method>")
        if name == "org.xfce.Trash":
            out.append('<signal name="TrashChanged"/>')
        return "".join(out) + "</interface>"
    return "<node>" + iface("org.xfce.FileManager", XFCE_METHODS) + iface("org.xfce.Trash", TRASH_METHODS) + "</node>"


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# ---- Explorer side

def _env(name):
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        import exwire
        return exwire.env(name)
    except Exception:
        return os.environ.get("NFUA_EXPLORER_" + name)


def _server_paths():
    """The Explorer's socket (exwire.py): `$NFUA_EXPLORER_SERVER` (or legacy alias), else
    nfua-explorer-<uid> (the pre-phase-4 name is not tried since audit H-29)."""
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    name = _env("SERVER")
    if name:
        return [name if name.startswith("/") else os.path.join(base, name + ".sock")]
    return [os.path.join(base, "nfua-explorer-%d.sock" % os.getuid())]


def _send(message):
    for path in _server_paths():
        r = _send_to(path, message)
        if r is not None:
            return r
    return False


def _send_to(path, message):
    """True / False = the Explorer took it or not; None = nobody listens there."""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        try:
            s.connect(path)
        except OSError:
            s.close()
            return None
        s.settimeout(2.5)
        s.sendall(message.encode("utf-8", "surrogateescape"))
        ok = s.recv(16).startswith(b"OK")
        s.close()
        return ok
    except OSError:
        return False


def explorer(message):
    """Hand one request to the resident Explorer, starting it first when it isn't running.
    Uses exact-once delivery (`exwire.deliver`) so a busy Explorer never receives duplicate
    OPEN lines and is never killed/restarted mid-job."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import exwire
    r = exwire.deliver(message)
    if r is not None:
        if r == "":
            log(f"the Explorer did not answer within {exwire.HUNG_AFTER} s: {message.strip()!r}")
            return False
        return not r.startswith("ERR")
    if exwire.instance.lock_pid(path=exwire.lock_path()) is not None:
        log("the Explorer holds the lock but is not listening yet; waiting")
        end = time.monotonic() + 8
        while time.monotonic() < end:
            time.sleep(0.1)
            r = exwire.deliver(message, wait=1.0)
            if r is not None:
                return bool(r) and not r.startswith("ERR")
        return False
    from nfua_common import automation
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    try:
        subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--background"], env=env,
                         start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log(f"could not start the Explorer: {e}")
        return False
    end = time.monotonic() + 8
    while time.monotonic() < end:
        time.sleep(0.1)
        r = exwire.deliver(message, wait=1.0)
        if r is not None:
            return bool(r) and not r.startswith("ERR")
    log(f"the Explorer didn't answer: {message.strip()!r}")
    return False


def local_path(uri):
    """Local path for a file:// URI or plain path; None for anything else (smb://, ...)."""
    if not isinstance(uri, str) or not uri:
        return None
    if uri.startswith("/"):
        return uri
    if uri.startswith("file:"):
        return Gio.File.new_for_uri(uri).get_path()
    return None


def is_trash(uri):
    return isinstance(uri, str) and uri.startswith("trash:")


def clean(path):
    return path.replace("\n", " ").replace("\t", " ")


def thunar_has_windows():
    """True when a real Thunar window is open (or when it can't be checked).  Uses the
    window manager's client list; without a window manager (bare X) every Thunar
    window bigger than its 2x2 helper windows counts."""
    def run(*cmd):
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    try:
        out = run("xprop", "-root", "_NET_CLIENT_LIST")
        if "#" in out:
            for wid in (w.strip(" ,") for w in out.split("#", 1)[1].split()):
                cls = run("xprop", "-id", wid, "WM_CLASS")
                if '"Thunar"' in cls or '"thunar"' in cls:
                    return True
            return False
        for line in run("xwininfo", "-root", "-tree").splitlines():
            if '("Thunar"' in line or '("thunar"' in line:
                size = line.split(")", 1)[-1].split()[0].split("+")[0]   # e.g. 1200x800
                w, h = (int(x) for x in size.split("x"))
                if w > 50 and h > 50:
                    return True
        return False
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return True


# ---- the service

class Proxy:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.fm1 = Gio.DBusNodeInfo.new_for_xml(FM1_XML).interfaces[0]
        node = Gio.DBusNodeInfo.new_for_xml(_xml())
        self.xfce, self.trash = node.interfaces
        self.bus.register_object(FM1_PATH, self.fm1, self.on_call)
        self.bus.register_object(XFCE_PATH, self.xfce, self.on_call)
        self.bus.register_object(XFCE_PATH, self.trash, self.on_call)
        # Thunar's TrashChanged is re-sent from here, where the desktop listens
        self.bus.signal_subscribe(THUNAR, "org.xfce.Trash", "TrashChanged", XFCE_PATH, None,
                                  Gio.DBusSignalFlags.NONE, self.on_trash_changed)
        flags = Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE
        self.owned = set()
        for name in ("org.freedesktop.FileManager1", "org.xfce.FileManager"):
            Gio.bus_own_name_on_connection(self.bus, name, flags, self.on_acquired, self.on_lost)
        self.tries = 0
        GLib.timeout_add_seconds(2, self.take_from_thunar)
        self.session_path = None
        self.watch_session()

    def quit(self, why):
        log("ends: " + why)
        self.loop.quit()

    def on_acquired(self, _conn, name):
        self.owned.add(name)
        log(f"owns {name}")

    def on_lost(self, _conn, name):
        had = name in self.owned
        self.owned.discard(name)
        if had:
            pid = self.owner_pid(name)
            if pid and pid != os.getpid() and _is_fmproxy(pid):
                self.quit(f"{name} was taken by another fmproxy (pid {pid}), the newer session's")
                return
        log(f"waiting for {name} (someone else has it)")

    def owner_pid(self, name):
        """pid of the process that owns `name` on the session bus now, or None."""
        try:
            owner = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                       "GetNameOwner", GLib.Variant("(s)", (name,)), GLib.VariantType.new("(s)"),
                                       Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
            return self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                      "GetConnectionUnixProcessID", GLib.Variant("(s)", (owner,)),
                                      GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        except GLib.Error:
            return None

    # ---- the login session this proxy runs in (logind)

    def watch_session(self):
        """Follow logind's State of our own session (signals only, no polling).  No session
        (D-Bus activation, tests) is fine: then only a newer fmproxy ends this one."""
        try:
            if _env("FMPROXY_LOGIN_BUS") == "session":
                bus = self.bus                      # tests: a stand-in logind on the private bus
            else:
                bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            path = bus.call_sync(LOGIN, LOGIN_PATH, LOGIN + ".Manager", "GetSessionByPID",
                                 GLib.Variant("(u)", (os.getpid(),)), GLib.VariantType.new("(o)"),
                                 Gio.DBusCallFlags.NO_AUTO_START, 3000, None).unpack()[0]
        except GLib.Error as e:
            log(f"not in a login session ({e.message}); ends when another fmproxy takes over")
            return
        self.login_bus, self.session_path = bus, path
        bus.signal_subscribe(LOGIN, "org.freedesktop.DBus.Properties", "PropertiesChanged", path, None,
                             Gio.DBusSignalFlags.NONE, self.on_session_props)
        bus.signal_subscribe(LOGIN, LOGIN + ".Manager", "SessionRemoved", LOGIN_PATH, None,
                             Gio.DBusSignalFlags.NONE, self.on_session_removed)
        state = self.session_state()
        log(f"runs in login session {path} ({state})")
        if state in ("closing", None):
            GLib.idle_add(lambda: self.quit(f"its login session is {state or 'gone'}") and False)

    def session_state(self):
        try:
            v = self.login_bus.call_sync(LOGIN, self.session_path, "org.freedesktop.DBus.Properties", "Get",
                                         GLib.Variant("(ss)", (LOGIN + ".Session", "State")),
                                         GLib.VariantType.new("(v)"), Gio.DBusCallFlags.NO_AUTO_START, 3000, None)
            return v.unpack()[0]
        except GLib.Error:
            return None

    def on_session_props(self, _conn, _sender, _path, _iface, _signal, params):
        iface, changed, invalidated = params.unpack()
        if iface != LOGIN + ".Session" or ("State" not in changed and "State" not in invalidated):
            return
        state = changed["State"] if "State" in changed else self.session_state()
        if state in ("closing", None):
            self.quit(f"its login session is {state or 'gone'} (log-off)")

    def on_session_removed(self, _conn, _sender, _path, _iface, _signal, params):
        if params.unpack()[1] == self.session_path:
            self.quit("its login session was removed")

    def take_from_thunar(self):
        """XFCE's session starts `Thunar --daemon` before the login apps, so it holds the
        names first and won't hand them over.  We are already queued behind it: ask the
        idle daemon to quit once; the session restarts it, and the new copy lines up behind
        us and keeps only org.xfce.Thunar.  Never while a Thunar window is open (quitting
        would close it): then this retries every 5 s for up to 2 minutes."""
        if len(self.owned) == 2:
            return False
        self.tries += 1
        if self.tries > 24:
            log("Thunar still holds the names (a Thunar window stayed open); not touching it")
            return False
        if thunar_has_windows():
            return True
        log("asking the idle Thunar daemon to quit, so the names come here")
        self.bus.call(THUNAR, XFCE_PATH, "org.xfce.Thunar", "Terminate", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 5000, None, None)
        return True

    def on_trash_changed(self, *_):
        self.bus.emit_signal(None, XFCE_PATH, "org.xfce.Trash", "TrashChanged", None)

    def on_call(self, conn, sender, path, iface, method, params, inv):
        args = params.unpack()
        try:
            if iface == "org.freedesktop.FileManager1":
                self.fm1_call(method, args)
                inv.return_value(None)
                return
            if self.local(iface, method, args):
                inv.return_value(None)
                return
        except Exception as e:                    # never leave the caller hanging
            log(f"{method} failed: {e!r}")
        self.forward(iface, method, params, inv)

    def fm1_call(self, method, args):
        uris = [u for u in args[0] if isinstance(u, str)]
        if method == "ShowItemProperties":
            paths = [p for p in map(local_path, uris) if p]
            if paths:
                explorer("PROPS\t" + "\x1f".join(clean(p) for p in paths) + "\n")
            return
        if method == "ShowItems":
            seen = set()                          # one window per folder, like Dolphin
            for u in uris:
                p = local_path(u)
                if p and os.path.dirname(p) not in seen:
                    seen.add(os.path.dirname(p))
                    explorer("OPEN\tselect:" + clean(p) + "\n")
            return
        for u in uris:                            # ShowFolders
            if is_trash(u):
                explorer("OPEN\ttrash:\n")
            else:
                p = local_path(u)
                if p:
                    explorer("OPEN\t" + clean(p) + "\n")

    def local(self, iface, method, args):
        """Handle the request in the Explorer; False passes it to Thunar."""
        if iface == "org.xfce.Trash" and method == "DisplayTrash":
            return explorer("OPEN\ttrash:\n")
        if iface != "org.xfce.FileManager":
            return False
        if method == "DisplayFolder":
            if is_trash(args[0]):
                return explorer("OPEN\ttrash:\n")
            p = local_path(args[0])
            return bool(p) and os.path.isdir(p) and explorer("OPEN\t" + clean(p) + "\n")
        if method == "DisplayFolderAndSelect":
            p = local_path(args[0])
            if p and os.path.isdir(p):
                target = os.path.join(p, args[1]) if args[1] else p
                return explorer(("OPEN\tselect:" if args[1] else "OPEN\t") + clean(target) + "\n")
            return False
        if method == "DisplayFileProperties":
            p = local_path(args[0])
            return bool(p) and os.path.lexists(p) and explorer("PROPS\t" + clean(p) + "\n")
        return False

    def forward(self, iface, method, params, inv):
        out = TRASH_METHODS.get(method, ([], ""))[1] if iface == "org.xfce.Trash" else ""
        rtype = GLib.VariantType.new(f"({out})") if out else None

        def done(conn, res):
            try:
                inv.return_value(conn.call_finish(res))
            except GLib.Error as e:
                log(f"Thunar {method}: {e.message}")
                inv.return_gerror(e)
        self.bus.call(THUNAR, XFCE_PATH, iface, method, params, rtype,
                      Gio.DBusCallFlags.NONE, 120000, None, done)


def _is_fmproxy(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return any(os.path.basename(a) == b"fmproxy.py" for a in f.read().split(b"\0"))
    except OSError:
        return False


def main():
    Proxy().loop.run()


if __name__ == "__main__":
    main()
