"""Disk Cleanup's root helper: cleans the system categories ("Clean up system files").

A system D-Bus service (io.github.nfuaos.Cleanup1), bus-activated as root, standard library + gi only.
install.py --helper (run by the user) copies this file and the three stdlib-only modules it needs
(nfua_cleanup/guard.py, base.py, system.py) to /usr/local/libexec/nfua-cleanup/; root never runs code
from the user's home. It exits after 60 s idle.

Methods (interface io.github.nfuaos.Cleanup1):
    GetInfo() -> s                    JSON: version, categories (no polkit: nothing private)
    Authorize() -> b                  asks polkit for io.github.nfuaos.cleanup.clean with the password
                                      prompt (polkit keeps the answer a few minutes: auth_admin_keep)
    Clean(s category, s options) -> s JSON result {freed, files, problems, skipped, detail}

The helper takes ONLY a category id of the system list and that category's choices (JSON object with
the keys the category knows: journal {vacuum_size|vacuum_time from the offered list}, snaps
{revisions: ["name=rev"]}, kernels {versions: ["6.8.0-45"]}; every other category {}). Never a path,
never a package name: the category builds its list again from the machine and checks the choice
against it. Every file goes through the category's Fence.

Gates before polkit: a caller with an automation-session variable in its environment or a parent's is
refused (fail closed when agent prefixes cannot be loaded, a process cannot be read, or the parent chain is
deeper than 128 levels). At most 16 requests are worked at once; one more is answered Busy at once (no thread
flood). Authenticated actions are logged in /var/lib/nfua-cleanup/changes.log (capped and rotated); pre-auth
refusals are not written to the state log file.
"""

import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)                                  # the installed copy: its own nfua_cleanup/
sys.path.insert(1, os.path.dirname(HERE))                 # the repo (tests)

from nfua_cleanup import base, system                     # noqa: E402

VERSION = "1.0"
NAME = "Cleanup"
BUS_NAME = "io.github.nfuaos.Cleanup1"
OBJ = "/io/github/nfuaos/Cleanup1"
IFACE = "io.github.nfuaos.Cleanup1"
ERR = IFACE + ".Error."
ACTION = "io.github.nfuaos.cleanup.clean"
STATE_DIR = "/var/lib/nfua-cleanup"
IDLE_SECONDS = 60
MAX_REQUESTS = 16               # requests in work at once (each may wait minutes for the password); one more = Busy
ANCESTOR_DEPTH = 128            # parent processes walked for the automation gate; a deeper chain is refused (fail closed)
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
OPTION_KEYS = {"journal": {"vacuum_size", "vacuum_time"}, "snaps": {"revisions"}, "kernels": {"versions"}}
MAX_CATEGORY_LEN = 64
MAX_OPTIONS_LEN = 32768
LOG_MAX_BYTES = 256 * 1024
STDERR_REFUSAL_INTERVAL = 5.0

XML = """
<node>
 <interface name="io.github.nfuaos.Cleanup1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="Authorize"><arg type="b" name="ok" direction="out"/></method>
  <method name="Clean"><arg type="s" name="category" direction="in"/><arg type="s" name="options" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
 </interface>
</node>
"""

AUTOMATION_WORDS = ("system files are not cleaned for an automation session (process %s has "
                    "agent-session variables); open Disk Cleanup from the Start menu")
UNREADABLE_WORDS = ("system files are not cleaned: the calling program's parent processes could not all be checked "
                    "(one could not be read, or the chain is deeper than %d levels)" % ANCESTOR_DEPTH)
BUSY_WORDS = "the Disk Cleanup helper is answering %d requests already; try again in a moment"


def _agent_prefixes():
    """Load automation-session env prefixes from automation.txt (fail closed if absent or empty)."""
    candidates = [
        os.path.join(HERE, "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/share/nfua/automation.txt",
    ]
    if os.geteuid() != 0:
        env_lib = os.environ.get("NFUA_COMMON")
        if env_lib:
            candidates.insert(0, os.path.join(env_lib, "nfua_common", "data", "automation.txt"))
        apps_dir = os.path.dirname(os.path.dirname(HERE))
        for sub in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(apps_dir, sub, "nfua_common", "data", "automation.txt"))
    for path in candidates:
        if not os.path.isfile(path):
            continue
        prefixes = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    body = line.split("#", 1)[0].strip()
                    word, _sep, rest = body.partition(" ")
                    if word == "prefix" and rest.strip():
                        prefixes.append(rest.strip().encode())
        except (OSError, UnicodeDecodeError):
            continue
        if prefixes:
            return tuple(prefixes)
    return ()


def automation_words(who):
    """The refusal text for automation_in_tree's answer (-1 = the caller's process tree could not be checked)."""
    return UNREADABLE_WORDS if who == -1 else AUTOMATION_WORDS % who


class Invalid(Exception):
    pass


def _short(val, limit=40):
    """Truncate a caller-supplied value before formatting into logs or errors."""
    return str(val)[:limit]


def check_request(category, options_text):
    """(category object, options dict) or Invalid. Only known ids, only that category's keys."""
    if not isinstance(category, str) or len(category) > MAX_CATEGORY_LEN or category not in system.BY_ID:
        raise Invalid("unknown category %r" % (_short(category),))
    if options_text is not None and not isinstance(options_text, str):
        raise Invalid("options are not JSON")
    if options_text and len(options_text) > MAX_OPTIONS_LEN:
        raise Invalid("options are too large")
    try:
        opts = json.loads(options_text or "{}")
    except ValueError:
        raise Invalid("options are not JSON")
    if not isinstance(opts, dict):
        raise Invalid("options must be an object")
    allowed = OPTION_KEYS.get(category, set())
    extra = set(opts) - allowed
    if extra:
        bad = ", ".join("%r" % (_short(k),) for k in sorted(extra)[:10])
        if len(extra) > 10:
            bad += ", ..."
        raise Invalid("%s takes no option %s" % (category, bad))
    for k in ("revisions", "versions"):
        if k in opts and (not isinstance(opts[k], list) or not all(isinstance(x, str) and len(x) < 100
                                                                  for x in opts[k]) or len(opts[k]) > 100):
            raise Invalid("%s must be a short list of names" % k)
    if category == "journal":
        try:
            system.Journal.option_args(opts or None)
        except ValueError as e:
            raise Invalid(_short(e, 200))
    return system.BY_ID[category], opts


def automation_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment has an
    agent-session variable, -1 when prefixes cannot be loaded, a process cannot be read, or the chain is
    deeper than ANCESTOR_DEPTH (fail closed), else None."""
    prefixes = _agent_prefixes()
    if not prefixes:
        return -1
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return -1
    if pid <= 0:
        return -1
    seen = 0
    while pid > 1 and pid != stop_pid and seen < ANCESTOR_DEPTH:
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
        return -1                                     # deeper than ANCESTOR_DEPTH levels: not walked to the end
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


class Service:
    def __init__(self, conn, ctx, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None, state_dir=None):
        from gi.repository import Gio
        self.conn, self.ctx, self.authority = conn, ctx, authority
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.state_dir = state_dir or ctx.at(STATE_DIR)
        self.busy = 0
        self.last = time.monotonic()
        self.one = threading.Lock()                       # one clean at a time
        self._log_lock = threading.Lock()
        self._last_refusal_log = 0.0
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def log(self, uid, pid, method, args, result):
        safe_method = _short(method).replace("\n", " ").replace("\r", " ")
        safe_args = json.dumps(args, default=str)[:400].replace("\n", " ").replace("\r", " ")
        safe_res = _short(result, 400).replace("\n", " ").replace("\r", " ")
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, safe_method, safe_args, safe_res)
        path = os.path.join(self.state_dir, "changes.log")
        try:
            with self._log_lock:
                os.makedirs(self.state_dir, mode=0o755, exist_ok=True)
                try:
                    if os.path.getsize(path) >= LOG_MAX_BYTES:
                        os.replace(path, path + ".1")
                except OSError:
                    pass
                with open(path, "a", encoding="utf-8") as f:
                    f.write(line)
        except OSError:
            pass

    def _log_refusal(self, uid, pid, method, reason):
        now = time.monotonic()
        with self._log_lock:
            if now - self._last_refusal_log < STDERR_REFUSAL_INTERVAL:
                return
            self._last_refusal_log = now
        safe_reason = _short(reason, 200).replace("\n", " ").replace("\r", " ")
        try:
            print("nfua-cleanup-helper: uid=%s pid=%s %s -> %s" % (uid, pid, _short(method), safe_reason),
                  file=sys.stderr, flush=True)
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
        if not self.slots.acquire(blocking=False):        # at most MAX_REQUESTS worker threads, never a flood
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_REQUESTS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True).start()
        except Exception as e:                            # no thread: the slot back, the caller answered
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Failed", "could not start the request: %s" % _short(e, 200))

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
                    {"version": VERSION, "categories": [c.id for c in system.CATEGORIES]}),)))
            if method not in ("Authorize", "Clean"):
                return self._finish(invocation, error=("Invalid", "unknown method %r" % (_short(method),)))
            pid, uid = self._caller(sender)
            who = automation_in_tree(pid, self.stop_pid)
            if who is not None:
                self._log_refusal(uid, pid, method, "refused (automation session, pid %s)" % who)
                return self._finish(invocation, error=("AutomationSession", automation_words(who)))
            if method == "Clean":
                cat, opts = check_request(*args)              # before the password prompt: no prompt for nonsense
            verdict, why = self.authority.check(sender, ACTION, True)
            authed = (verdict == "yes")
            if method == "Authorize":
                if authed:
                    self.log(uid, pid, method, args, verdict)
                else:
                    self._log_refusal(uid, pid, method, "auth %s" % _short(verdict))
                if verdict == "dismissed":
                    return self._finish(invocation, error=("Dismissed", why))
                return self._finish(invocation, GLib.Variant("(b)", (authed,)))
            if not authed:
                self._log_refusal(uid, pid, method, "auth %s" % _short(verdict))
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            with self.one:
                res = cat.clean(self.ctx, opts or None)
            self.log(uid, pid, method, args, "freed %d, %d files, %d problems" % (res.freed, res.files,
                                                                                 len(res.problems)))
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res.json()),)))
        except Invalid as e:
            self._log_refusal(uid, pid, method, "invalid: %s" % _short(e, 200))
            return self._finish(invocation, error=("Invalid", str(e)))
        except Exception as e:                                # never leave a caller hanging
            msg = "%s: %r" % (type(e).__name__, _short(e, 200))
            if authed:
                self.log(uid, pid, method, args, "error: %s" % msg)
            else:
                self._log_refusal(uid, pid, method, "error: %s" % msg)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, _short(e, 200))))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print("usage: nfua-cleanup-helper   (started by the system bus)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-cleanup-helper: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    os.environ["PATH"] = SAFE_PATH
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON"))]:
        del os.environ[k]
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, base.Ctx(home=None, uid=0, root="/", env=dict(os.environ)), PolkitAuthority(conn),
                  on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
