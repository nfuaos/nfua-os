"""Settings' root helper for the battery charge limit (System > Battery, 2026-11-26).

A system D-Bus service (io.github.nfuaos.ChargeLimit1), bus-activated as root, standard library + gi only.
`install.py --helper` (run by the user) copies this one file to /usr/local/libexec/nfua-settings/, but only on a
computer that has a charge limit file (below); root never runs code from the user's home. It exits after 60 s idle.

The limit lives in one of two kernel files (read by anyone, written only by root):
    /sys/class/power_supply/<battery>/charge_control_end_threshold   the kernel's standard file (every battery that
                                      has one, type Battery, scope not Device); 20..100 % accepted here
    /sys/devices/platform/lg-laptop/battery_care_limit   one vendor laptop driver's own file (the fallback, used only
                                      when no standard file exists); that driver takes only 80 or 100
A standard battery that also has charge_control_start_threshold at or above the new limit gets its start lowered to
the limit - 5 first (some drivers refuse an end below the start); the result says so.

Methods (interface io.github.nfuaos.ChargeLimit1):
    GetInfo() -> s                 JSON {version, kind: "standard" | "vendor" | null, files, current, choices, stored}
                                   (no polkit)
    SetChargeLimit(u percent) -> s JSON {applied, previous, kind, files, persisted, detail}

SetChargeLimit checks the value for the file kind BEFORE the password is asked; polkit's action
io.github.nfuaos.chargelimit.set-limit is auth_admin (the password every time). Then the value is written and read
back, and kept in /var/lib/nfua-settings/charge-limit.json for the boot unit nfua-settings-charge-limit.service,
which runs `nfua-settings-chargelimit-helper --boot`: the kept value again (it waits up to 30 s for the battery
driver's file; nothing kept = nothing done). The package ships that unit NOT enabled (/usr/lib/systemd/system); the
first kept limit enables it (systemd's EnableUnitFiles on the system bus); an administrator's disable or mask after
that is left alone. The user install's own unit (/etc/systemd/system) is enabled by install.py --helper.

Gates before polkit: a caller with an automation session variable in its environment or a parent's is refused
(fail closed when a process cannot be read) or the parent chain is deeper than 128. Every request is logged in
/var/lib/nfua-settings/chargelimit-changes.log.
At most MAX_REQUESTS requests are worked at once (each may wait for the password); one more is answered
Busy at once, so a flood of calls never starts a flood of root threads.
"""

import glob
import json
import os
import sys
import threading
import time

VERSION = "1.2"
BUS_NAME = "io.github.nfuaos.ChargeLimit1"
OBJ = "/io/github/nfuaos/ChargeLimit1"
IFACE = "io.github.nfuaos.ChargeLimit1"
ERR = IFACE + ".Error."
ACTION = "io.github.nfuaos.chargelimit.set-limit"
PS = "/sys/class/power_supply"
STANDARD = "charge_control_end_threshold"
START = "charge_control_start_threshold"
VENDOR = "/sys/devices/platform/lg-laptop/battery_care_limit"
VENDOR_VALUES = (80, 100)
STANDARD_RANGE = (20, 100)
STATE_DIR = "/var/lib/nfua-settings"
STATE_FILE = "charge-limit.json"
UNIT = "/etc/systemd/system/nfua-settings-charge-limit.service"
# The package ships the same boot unit in /usr/lib/systemd/system, NOT enabled; the helper enables it at the first
# kept limit (coordinator decision 2026-11-28): protection stays off until the user sets a limit. The user install
# (install.py --helper) puts and enables its own copy (UNIT) itself, so there this step finds nothing to do.
PKG_UNIT = "/usr/lib/systemd/system/nfua-settings-charge-limit.service"
WANTS = "/etc/systemd/system/multi-user.target.wants/nfua-settings-charge-limit.service"
BOOT_WAIT = 30
IDLE_SECONDS = 60
MAX_REQUESTS = 4                # requests in work at once (each may wait minutes for the password)
MAX_LOG_BYTES = 256 * 1024
BUSY_WORDS = "Settings' system part is busy with %d other requests: try again in a moment"
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

XML = """
<node>
 <interface name="io.github.nfuaos.ChargeLimit1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="SetChargeLimit"><arg type="u" name="percent" direction="in"/><arg type="s" name="result" direction="out"/></method>
 </interface>
</node>
"""
AUTOMATION_WORDS = ("the charge limit is not changed for an automation session or its terminal (process %s has "
                    "automation session variables); open Settings from the Start menu")


class Invalid(Exception):
    pass


class Failed(Exception):
    pass


class Ctx:
    """Where the helper acts: `root` "/" for real; a test gives a fake root (its own sys/ and var/ folders)."""

    def __init__(self, root="/"):
        self.root = root

    def at(self, path):
        return path if self.root == "/" else os.path.join(self.root, path.lstrip("/"))

    def real(self, path):
        """A path found under the fake root, as the real system names it (for the result and the log)."""
        return path if self.root == "/" else "/" + os.path.relpath(path, self.root)


def _read(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def find(ctx):
    """("standard", [end-threshold files]) | ("vendor", [the vendor file]) | (None, [])."""
    files = []
    for d in sorted(glob.glob(ctx.at(PS) + "/*")):
        if _read(d + "/type") != "Battery" or (_read(d + "/scope") or "").lower() == "device":
            continue
        if os.path.isfile(os.path.join(d, STANDARD)):
            files.append(os.path.join(d, STANDARD))
    if files:
        return "standard", files
    if os.path.isfile(ctx.at(VENDOR)):
        return "vendor", [ctx.at(VENDOR)]
    return None, []


def choices(kind):
    return list(VENDOR_VALUES) if kind == "vendor" else [100, 90, 80, 70, 60, 50] if kind == "standard" else []


def check(kind, percent):
    """The value, or Invalid (before any password prompt)."""
    if isinstance(percent, bool) or not isinstance(percent, int):
        raise Invalid("the limit must be a whole number of per cent")
    if kind is None:
        raise Invalid("this computer has no battery charge limit")
    if kind == "vendor" and percent not in VENDOR_VALUES:
        raise Invalid("this laptop's driver takes only 80 or 100, not %d" % percent)
    lo, hi = STANDARD_RANGE
    if kind == "standard" and not lo <= percent <= hi:
        raise Invalid("%d %% is outside %d to %d %%" % (percent, lo, hi))
    return percent


def current(files):
    vals = [_int(_read(f)) for f in files]
    return vals[0] if vals and all(v == vals[0] for v in vals) else None


def _put(path, value):
    with open(path, "w", encoding="ascii") as f:
        f.write("%d\n" % value)


def apply(ctx, percent):
    """Write PERCENT to every file of the kind found; read back. Returns (kind, files, previous, notes)."""
    kind, files = find(ctx)
    check(kind, percent)
    prev = current(files)
    notes = []
    done = []                                             # (file, old value): put back when a later one fails
    try:
        _apply_each(ctx, kind, files, percent, notes, done)
    except Failed:
        for f, old in reversed(done):
            try:
                _put(f, old)
            except (OSError, TypeError):
                pass
        raise
    return kind, files, prev, notes


def _apply_each(ctx, kind, files, percent, notes, done):
    for f in files:
        if kind == "standard":
            start = os.path.join(os.path.dirname(f), START)
            s = _int(_read(start)) if os.path.isfile(start) else None
            if s is not None and s >= percent:
                low = max(0, percent - 5)
                try:
                    _put(start, low)
                    done.append((start, s))                   # put back too when this battery's end then fails
                    notes.append("start threshold of %s lowered from %d to %d %%" % (os.path.basename(os.path.dirname(f)),
                                                                                    s, low))
                except OSError as e:
                    raise Failed("could not lower the start threshold %s: %s" % (ctx.real(start), e.strerror or e))
        old = _int(_read(f))
        try:
            _put(f, percent)
        except OSError as e:
            raise Failed("the driver refused %d %% in %s: %s" % (percent, ctx.real(f), e.strerror or e))
        if old is not None:
            done.append((f, old))
        got = _int(_read(f))
        if got != percent:
            raise Failed("%s reads %s after writing %d" % (ctx.real(f), got, percent))


def stored(ctx):
    try:
        with open(os.path.join(ctx.at(STATE_DIR), STATE_FILE), encoding="utf-8") as f:
            v = json.load(f).get("limit")
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    except (OSError, ValueError, AttributeError):
        return None


def keep(ctx, percent, kind):
    d = ctx.at(STATE_DIR)
    os.makedirs(d, mode=0o755, exist_ok=True)
    p = os.path.join(d, STATE_FILE)
    tmp = "%s.nfua-%d" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"limit": percent, "kind": kind, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}, f)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, p)


def unit_path(ctx):
    """The boot unit this computer has: the package's (PKG_UNIT) or the user install's (UNIT)."""
    return PKG_UNIT if os.path.isfile(ctx.at(PKG_UNIT)) and not os.path.isfile(ctx.at(UNIT)) else UNIT


def systemd_enable(conn, name):
    """systemd's own EnableUnitFiles (what `systemctl enable NAME` does) on the system bus, then Reload."""
    from gi.repository import GLib
    mgr = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager")
    conn.call_sync(*mgr, "EnableUnitFiles", GLib.Variant("(asbb)", ([name], False, False)),
                   GLib.VariantType("(ba(sss))"), 0, 30000, None)
    conn.call_sync(*mgr, "Reload", None, None, 0, 60000, None)


def enable_boot_unit(ctx, conn=None, enable=systemd_enable):
    """Enable the package's boot unit (shipped not enabled) at the first kept limit. None = nothing to do (the user
    install's own unit, no packaged unit, already enabled, or masked by the administrator: never undone here),
    else a note for the result. A fake root (a test) gets only the wants link, never systemd."""
    name = os.path.basename(PKG_UNIT)
    if unit_path(ctx) != PKG_UNIT or os.path.lexists(ctx.at(WANTS)) or os.path.lexists(ctx.at("/etc/systemd/system/" + name)):
        return None
    if ctx.root == "/":
        enable(conn, name)
    else:
        os.makedirs(os.path.dirname(ctx.at(WANTS)), mode=0o755, exist_ok=True)
        os.symlink(PKG_UNIT, ctx.at(WANTS))
    return "boot unit %s enabled" % name


def boot_apply(ctx, wait=BOOT_WAIT, sleep=time.sleep):
    """The boot unit's step: the kept value again. (exit code, line for the journal)."""
    want = stored(ctx)
    if want is None:
        return 0, "no charge limit kept: nothing to do"
    end = time.monotonic() + wait
    while True:
        kind, _files = find(ctx)
        if kind or time.monotonic() >= end:
            break
        sleep(1)
    if kind is None:
        return 1, "no charge limit file appeared within %d s: %d %% not applied" % (wait, want)
    try:
        kind, files, prev, notes = apply(ctx, want)
    except (Invalid, Failed) as e:
        return 1, "charge limit %d %% not applied: %s" % (want, e)
    return 0, "charge limit %d %% applied (%s, was %s)%s" % (want, ", ".join(ctx.real(f) for f in files), prev,
                                                             "; " + "; ".join(notes) if notes else "")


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
        self.one = threading.Lock()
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
            p = os.path.join(d, "chargelimit-changes.log")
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

    def info(self):
        kind, files = find(self.ctx)
        return {"version": VERSION, "kind": kind, "files": [self.ctx.real(f) for f in files], "current": current(files),
                "choices": choices(kind), "stored": stored(self.ctx), "unit": unit_path(self.ctx)}

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        authed = False
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(self.info()),)))
            if method != "SetChargeLimit":
                return self._finish(invocation, error=("Invalid", "unknown method %s" % str(method)[:40]))
            pid, uid = self._caller(sender)
            who = automation_in_tree(pid, self.stop_pid)
            if who is not None:
                return self._finish(invocation, error=("AutomationSession", AUTOMATION_WORDS % who))
            raw = args[0] if args else None
            if isinstance(raw, str) and len(raw) > 24:
                raise Invalid("the limit must be a whole number of per cent: %r" % (raw[:40],))
            kind, _files = find(self.ctx)
            percent = check(kind, int(raw))                  # before the password prompt
            verdict, why = self.authority.check(sender, ACTION, True)
            if verdict != "yes":
                self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authed = True
            with self.one:
                first = stored(self.ctx) is None              # the first kept limit: enable the packaged boot unit
                kind, files, prev, notes = apply(self.ctx, percent)
                try:
                    keep(self.ctx, percent, kind)
                    persisted, detail = True, "kept for every start (%s)" % unit_path(self.ctx)
                except OSError as e:
                    persisted, detail = False, "set now, but not kept for the next start: %s" % (e.strerror or e)
                if persisted and first:
                    try:
                        note = enable_boot_unit(self.ctx, self.conn)
                        if note:
                            notes.append(note)
                    except Exception as e:                    # the limit is set and kept; only the boot step is missing
                        persisted, detail = False, "the boot unit could not be enabled: %s" % (
                            getattr(e, "message", None) or e)
            if notes:
                detail += "; " + "; ".join(notes)
            res = {"applied": percent, "previous": prev, "kind": kind, "files": [self.ctx.real(f) for f in files],
                   "persisted": persisted, "detail": detail}
            self.log(uid, pid, method, args, "set %d %% (was %s); %s" % (percent, prev, detail))
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res),)))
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
    if argv not in ([], ["--boot"]):
        print("usage: nfua-settings-chargelimit-helper [--boot]   (started by the system bus / the boot unit)",
              file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-settings-chargelimit-helper: runs as root, started by the system bus or the boot unit",
              file=sys.stderr)
        return 2
    os.umask(0o022)
    os.environ["PATH"] = SAFE_PATH
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON"))]:
        del os.environ[k]
    if argv == ["--boot"]:
        rc, line = boot_apply(Ctx("/"))
        print("nfua-settings-chargelimit-helper: %s" % line, file=sys.stderr if rc else sys.stdout)
        return rc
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
