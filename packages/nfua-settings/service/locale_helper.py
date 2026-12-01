"""Settings' root helper for Region > "Add a format…" (2026-11-20, plan agreed with the coordinator).

A system D-Bus service (io.github.nfuaos.Locale1), bus-activated as root, standard library + gi only.
`install.py --helper` (run by the user) copies this one file to /usr/local/libexec/nfua-settings/; root never runs
code from the user's home. It exits after 60 s idle.

Methods (interface io.github.nfuaos.Locale1):
    GetInfo() -> s            JSON {version, generator} (no polkit)
    AddLocale(s name) -> s    JSON {added, already, detail}

AddLocale takes ONE name like "de_AT", "sr_RS@latin" or "uk_UA". It must match NAME_RX and be listed with UTF-8 in
the C library's own list of makeable locales (/usr/share/i18n/SUPPORTED); both checks come before the password is
asked. Then exactly one fixed command: `locale-gen <name>.UTF-8` (never a shell, never another argument), under a
lock that waits at most LOCK_WAIT seconds for another AddLocale. It is not a command runner: nothing of the caller
reaches argv but the checked name. A caller with an automation session variable in its environment or a parent's
is refused (fail closed when a process cannot be read) or the parent chain is deeper than 128. Every request is
logged in /var/lib/nfua-settings/locale-changes.log.
At most MAX_REQUESTS requests are worked at once (each may wait for the password); one more is answered
Busy at once, so a flood of calls never starts a flood of root threads.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time

VERSION = "1.1"
BUS_NAME = "io.github.nfuaos.Locale1"
OBJ = "/io/github/nfuaos/Locale1"
IFACE = "io.github.nfuaos.Locale1"
ERR = IFACE + ".Error."
ACTION = "io.github.nfuaos.locale.add"
SUPPORTED = "/usr/share/i18n/SUPPORTED"
STATE_DIR = "/var/lib/nfua-settings"
LOCK_FILE = "/run/nfua-settings-locale.lock"
LOCK_WAIT = 60
GEN_TIMEOUT = 300
IDLE_SECONDS = 60
MAX_REQUESTS = 4                # requests in work at once (each may wait minutes for the password)
MAX_LOG_BYTES = 256 * 1024
BUSY_WORDS = "Settings' system part is busy with %d other requests: try again in a moment"
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
NAME_RX = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?(@[a-z]{2,10})?")
AUTOMATION_WORDS = ("formats are not added for an automation session or its terminal (process %s has "
                    "automation session variables); open Settings from the Start menu")

XML = """
<node>
 <interface name="io.github.nfuaos.Locale1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="AddLocale"><arg type="s" name="name" direction="in"/><arg type="s" name="result" direction="out"/></method>
 </interface>
</node>
"""


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


class Ctx:
    """Where the helper acts: `root` "/" for real; a test gives a fake root whose standin/ folder holds a stand-in
    locale-gen and whose usr/share/i18n/SUPPORTED is the test's list."""

    def __init__(self, root="/"):
        self.root = root

    def at(self, path):
        return path if self.root == "/" else os.path.join(self.root, path.lstrip("/"))

    def generator(self):
        return "/usr/sbin/locale-gen" if self.root == "/" else os.path.join(self.root, "standin", "locale-gen")


def supported(ctx):
    """The UTF-8 locale names the C library can make: {"uk_UA": "uk_UA.UTF-8", "sr_RS@latin": "sr_RS.UTF-8@latin"}."""
    out = {}
    try:
        with open(ctx.at(SUPPORTED), encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) != 2 or parts[1] != "UTF-8":
                    continue
                full = parts[0]
                m = re.fullmatch(r"([a-z]{2,3}(?:_[A-Z]{2})?)\.UTF-8(@[a-z]{2,10})?", full)
                if m:
                    out[m.group(1) + (m.group(2) or "")] = full
    except OSError:
        pass
    return out


def check_name(name, ctx):
    """The checked full name ("uk_UA.UTF-8") or Invalid; before any password prompt."""
    if not isinstance(name, str) or len(name) > 24 or not NAME_RX.fullmatch(name):
        raise Invalid("not a locale name: %r" % (str(name)[:40],))
    full = supported(ctx).get(name)
    if not full:
        raise Invalid("%s is not in the C library's list of locales that can be made" % str(name)[:40])
    return full


def installed(ctx, full):
    try:
        p = subprocess.run(["/usr/bin/locale", "-a"], capture_output=True, text=True, timeout=10,
                           env={"PATH": SAFE_PATH, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return False
    base = full.split(".")[0].split("@")[0]
    mod = full.split("@")[1] if "@" in full else ""
    for ln in p.stdout.split():
        if ln.split(".")[0].split("@")[0] == base and ln.lower().split("@")[0].endswith(("utf-8", "utf8")) and \
                (ln.split("@")[1] if "@" in ln else "") == mod:
            return True
    return False


def generate(ctx, full):
    """The one command, fixed argv, under the lock. (ok, detail)"""
    lock_path = ctx.at(LOCK_FILE)
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "w") as lock:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > end:
                    raise Failed("another format is being added; try again in a minute")
                time.sleep(0.5)
        try:
            p = subprocess.run([ctx.generator(), full], capture_output=True, text=True, timeout=GEN_TIMEOUT,
                               env={"PATH": SAFE_PATH, "LC_ALL": "C"}, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Failed("locale-gen did not finish in %d s" % GEN_TIMEOUT)
        except OSError as e:
            raise Failed("locale-gen could not run: %s" % e)
        if p.returncode != 0:
            raise Failed("locale-gen: %s" % (((p.stderr or p.stdout).strip().splitlines() or
                                              ["exit %s" % p.returncode])[-1])[:200])
        return True, (p.stdout.strip().splitlines() or ["done"])[-1][:200]


def _automation_prefixes():
    """Env prefixes identifying an automation session, loaded from nfua_common automation.txt."""
    here = os.path.dirname(os.path.realpath(__file__))
    candidates = [
        os.path.join(here, "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
    ]
    if os.geteuid() != 0:
        env_common = os.environ.get("NFUA_COMMON")
        if env_common:
            candidates.append(os.path.join(env_common, "nfua_common", "data", "automation.txt"))
        parent = os.path.dirname(os.path.dirname(here))
        for name in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(parent, name, "nfua_common", "data", "automation.txt"))
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as f:
                prefixes = []
                for raw in f:
                    line = raw.split("#", 1)[0].strip()
                    parts = line.split(None, 1)
                    if len(parts) == 2 and parts[0] == "prefix" and parts[1]:
                        prefixes.append(parts[1].encode("ascii"))
                if prefixes:
                    return tuple(prefixes)
        except (OSError, ValueError):
            pass
    return ()


def automation_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment has an
    automation session variable, -1 when a process cannot be read, no prefix list was loaded, or the chain is
    deeper than 128 (fail closed), else None."""
    prefixes = _automation_prefixes()
    if not prefixes:
        return -1
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return -1
    if pid <= 0:
        return -1
    seen = 0
    while pid > 1 and pid != stop_pid and seen < 128:
        seen += 1
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                st = f.read()
        except OSError:
            return -1
        if any(item.startswith(prefixes) for item in env.split(b"\0")):
            return pid
        try:
            ppid = int(st[st.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    if pid > 1 and pid != stop_pid:
        return -1                                     # deeper than 128 parents: not checked to the end, fail closed
    return None


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


def _short(val, limit=40):
    return val if isinstance(val, (int, float, bool)) else str(val)[:limit]


class Service:
    def __init__(self, conn, ctx, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn, self.ctx, self.authority = conn, ctx, authority
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        self._log_lock = threading.Lock()
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def log(self, uid, pid, method, args, result):
        safe_args = [_short(a) for a in args] if isinstance(args, (tuple, list)) else _short(args)
        safe_res = str(result).replace("\r", " ").replace("\n", " ")[:200]
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, _short(method),
            json.dumps(safe_args, default=str)[:120], safe_res)
        try:
            d = self.ctx.at(STATE_DIR)
            os.makedirs(d, mode=0o755, exist_ok=True)
            p = os.path.join(d, "locale-changes.log")
            with self._log_lock:
                try:
                    if os.path.getsize(p) >= MAX_LOG_BYTES:
                        os.replace(p, p + ".1")
                except OSError:
                    pass
                with open(p, "a", encoding="utf-8") as f:
                    f.write(line)
        except OSError:
            pass

    def _caller(self, sender):
        from gi.repository import GLib
        out = []
        for m in ("GetConnectionUnixProcessID", "GetConnectionUnixUser"):
            r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", m,
                                    GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"), 0, 5000, None)
            out.append(r.unpack()[0])
        return out

    def _call(self, conn, sender, path, iface, method, params, invocation):
        if not self.slots.acquire(blocking=False):           # at most MAX_REQUESTS worker threads, never a flood
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_REQUESTS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True).start()
        except Exception as e:                               # no thread: the slot back, the caller answered
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Failed", "could not start the request: %s" % e)

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        authed = False
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(
                    {"version": VERSION, "generator": self.ctx.generator()}),)))
            if method != "AddLocale":
                return self._finish(invocation, error=("Invalid", "unknown method %s" % str(method)[:40]))
            pid, uid = self._caller(sender)
            who = automation_in_tree(pid, self.stop_pid)
            if who is not None:
                return self._finish(invocation, error=("AutomationSession", AUTOMATION_WORDS % who))
            full = check_name(args[0] if args else "", self.ctx)   # before the password prompt
            if installed(self.ctx, full) and self.ctx.root == "/":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(
                    {"added": full, "already": True, "detail": "already installed"}),)))
            verdict, why = self.authority.check(sender, ACTION, True)
            if verdict != "yes":
                self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authed = True
            _ok, detail = generate(self.ctx, full)
            self.log(uid, pid, method, args, "added %s (%s)" % (full, detail))
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(
                {"added": full, "already": False, "detail": detail}),)))
        except Invalid as e:
            if authed:
                self.log(uid, pid, method, args, "invalid: %s" % str(e)[:120])
            return self._finish(invocation, error=("Invalid", str(e)))
        except Exception as e:                                # never leave a caller hanging
            if authed:
                self.log(uid, pid, method, args, "error: %r" % (str(e)[:120],))
            return self._finish(invocation, error=("Failed", str(e)[:200] if isinstance(e, Failed)
                                                   else "%s: %s" % (type(e).__name__, str(e)[:120])))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print("usage: nfua-settings-locale-helper   (started by the system bus)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-settings-locale-helper: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    os.environ["PATH"] = SAFE_PATH
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON"))]:
        del os.environ[k]
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, Ctx("/"), PolkitAuthority(conn), on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
