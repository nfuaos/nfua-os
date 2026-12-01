#!/usr/bin/python3 -IB
"""Restore points' root helper: makes, deletes and restores restore points, on the user's click only.

A system D-Bus service (io.github.nfuaos.Restore1), bus-activated as root, standard library + gi only.
install.py --helper (run by the user) copies this file and the stdlib-only modules it needs
(nfua_restore/names, config, excludes, packages, engine, boot, auto) to /usr/local/libexec/nfua-restore/;
root never runs code from the user's home. It exits after 60 s without a job.

Methods (interface io.github.nfuaos.Restore1):
    GetInfo() -> s              JSON: version, engine, methods, busy, job, pending (no polkit: nothing private)
    Create(s request) -> s      {token, description, type, pinned}: makes a point now; returns its meta when done
    Delete(s request) -> s      {token, ids}: deletes points (any point: the user has full control)
    Pin(s request) -> s         {token, id, pinned}: a pinned point is never pruned
    Restore(s request) -> s     {token, id}: schedules the restore for the next start (the boot step makes an
                                undo point first, applies the point, then restarts once more)
    CancelRestore(s token) -> b removes a scheduled restore that has not started
    Configure(s request) -> s   {token, settings}: /etc/nfua-restore/restore.json + the timer's schedule
    Cancel(s token) -> b        stops the caller's running Create (the half-made point is removed)
Signal:
    Progress(s token, s phase, d percent, s text)   phase: authorize, prepare, copy, measure, done

Command modes (root, no bus):
    nfua-restore-helper --boot                  nfua-restore-boot.service: a scheduled restore, early at start
    nfua-restore-helper --apt-hook              apt's DPkg::Pre-Install-Pkgs (stdin); never fails apt
    nfua-restore-helper --auto-point TYPE TEXT  another NFUA helper asks for a point before its change
    nfua-restore-helper --scheduled             nfua-restore-scheduled.timer
    nfua-restore-helper --list                  the points (a console when the desktop does not start)
    nfua-restore-helper --restore ID            schedule ID for the next start (console); then: sudo reboot
    nfua-restore-helper --console               the menu of the boot entry "NFUA OS: restore points" (tty1)

Before polkit: a caller with an automation-session marker in its environment or a parent's is refused (fail closed when a process
cannot be read or the parent chain is deeper than 128 levels); at most 16 requests are worked at once (one more
is answered Busy at once, no thread flood); the request is checked (names.check_*). Polkit: io.github.nfuaos.restore.create (Create),
.restore (Restore, CancelRestore; asked every time), .delete (Delete), .configure (Configure, Pin).
The one job slot (Create, Delete, Restore) is taken only AFTER polkit said yes: a caller who leaves the question
open holds nothing and locks nobody out. Every request is logged in /var/lib/nfua-restore/changes.log.
"""

import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)                                  # the installed copy: its own nfua_restore/
sys.path.insert(1, os.path.dirname(HERE))                 # the repo (tests)

from nfua_restore import auto, boot, config, console, engine, excludes, names, packages   # noqa: E402,F401

VERSION = "1.0"
BUS_NAME = "io.github.nfuaos.Restore1"
OBJ = "/io/github/nfuaos/Restore1"
IFACE = "io.github.nfuaos.Restore1"
ERR = IFACE + ".Error."
ACTION = {"Create": "io.github.nfuaos.restore.create", "Delete": "io.github.nfuaos.restore.delete",
          "Pin": "io.github.nfuaos.restore.configure", "Configure": "io.github.nfuaos.restore.configure",
          "Restore": "io.github.nfuaos.restore.restore", "CancelRestore": "io.github.nfuaos.restore.restore"}
JOB_METHODS = ("Create", "Delete", "Pin", "Restore", "Configure")
IDLE_SECONDS = 60
MAX_REQUESTS = 16               # requests in work at once (each may wait minutes for the password); one more = Busy
ANCESTOR_DEPTH = 128            # parent processes walked for the automation gate; a deeper chain is refused (fail closed)
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
CALLER_LOG_LEN = 40
REFUSAL_WINDOW = 60.0
REFUSAL_BURST = 10


def _short(val, limit=CALLER_LOG_LEN):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(val))[:limit]

XML = """
<node>
 <interface name="io.github.nfuaos.Restore1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="Create"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Delete"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Pin"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Restore"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Configure"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="CancelRestore"><arg type="s" name="token" direction="in"/><arg type="b" name="cancelled" direction="out"/></method>
  <method name="Cancel"><arg type="s" name="token" direction="in"/><arg type="b" name="stopping" direction="out"/></method>
  <signal name="Progress"><arg type="s" name="token"/><arg type="s" name="phase"/><arg type="d" name="percent"/>
   <arg type="s" name="text"/></signal>
 </interface>
</node>
"""

AUTOMATION_WORDS = ("restore points are not changed for an automation session (process %s); "
                    "open System Protection from the Start menu")
UNREADABLE_WORDS = ("restore points are not changed: the calling program's parent processes could not all be "
                    "checked (one could not be read, or the chain is deeper than %d levels)" % ANCESTOR_DEPTH)
BUSY_WORDS = "the restore point helper is answering %d requests already; try again in a moment"


def automation_words(who):
    """The refusal text for automation_in_tree's answer (-1 = the caller's process tree could not be checked)."""
    return UNREADABLE_WORDS if who == -1 else AUTOMATION_WORDS % who


def automation_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment has an
    automation-session marker variable, -1 when PID <= 0, prefixes cannot be loaded, a process cannot be read,
    PPid <= 0 before STOP_PID/1, or the chain is deeper than ANCESTOR_DEPTH (fail closed), else None."""
    bprefixes = names.agent_bprefixes()
    if not bprefixes:
        return -1
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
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
        if any(item.startswith(bprefixes) for item in env.split(b"\0")):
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


class Job:
    def __init__(self, token, uid, op):
        self.token, self.uid, self.op = token, uid, op
        self.cancelled = False
        self.phase, self.percent = "authorize", 0.0


class Service:
    def __init__(self, conn, authority, ctx=None, stop_pid=1, idle=IDLE_SECONDS, on_idle=None, systemctl=None):
        from gi.repository import Gio
        self.conn, self.authority = conn, authority
        self.ctx = ctx or engine.Ctx()
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.systemctl = systemctl or (lambda args: self.ctx.run(["systemctl"] + args, capture_output=True,
                                                                 text=True).returncode)
        self.busy = 0
        self.last = time.monotonic()
        self.job = None
        self.waiting = []                     # jobs whose caller polkit is still asked about (H-13)
        self._refusals = {}                   # uid -> recent pre-auth refusal timestamps (rate-limit stderr)
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    # ---------------------------------------------------------------- plumbing
    def _summarize_args(self, args):
        if not args:
            return ""
        if isinstance(args, dict):
            out = {}
            for k, v in args.items():
                ks = _short(k)
                if isinstance(v, str):
                    out[ks] = _short(v)
                elif isinstance(v, list):
                    items = [_short(x) for x in v[:5]]
                    if len(v) > 5:
                        items.append("...(%d total)" % len(v))
                    out[ks] = items
                else:
                    out[ks] = v
            return json.dumps(out, default=str)[:200]
        return _short(args)

    def _warn_refusal(self, uid, pid, method, detail):
        now = time.monotonic()
        with self.lock:
            if len(self._refusals) > 1024:
                self._refusals.clear()
            times = [t for t in self._refusals.get(uid, ()) if now - t < REFUSAL_WINDOW]
            if len(times) >= REFUSAL_BURST:
                self._refusals[uid] = times
                return False
            times.append(now)
            self._refusals[uid] = times
        print("nfua-restore-helper: uid=%s pid=%s %s -> %s" % (uid, pid, _short(method), _short(detail, 200)),
              file=sys.stderr, flush=True)
        return True

    def log(self, uid, pid, method, args, result):
        engine.Index(self.ctx).log("uid=%s pid=%s %s %s -> %s" % (
            uid, pid, _short(method), self._summarize_args(args), _short(result, 200)))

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

    def emit(self, token, phase, percent, text):
        from gi.repository import GLib
        if self.job is not None and self.job.token == token:
            self.job.phase, self.job.percent = phase, float(percent)
        try:
            self.conn.emit_signal(None, OBJ, IFACE, "Progress", GLib.Variant("(ssds)", (token, phase, float(percent),
                                                                                       (text or "")[:300])))
        except Exception:
            pass

    def info(self):
        cls, why = engine.detect(self.ctx)
        job = self.job
        return {"version": VERSION, "engine": cls.kind, "engine_why": why, "methods": list(JOB_METHODS) +
                ["CancelRestore", "Cancel"], "busy": job is not None,
                "job": {"op": job.op, "phase": job.phase, "percent": job.percent} if job else None,
                "pending": boot.pending(self.ctx)}

    # ---------------------------------------------------------------- methods
    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        authed = False
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(self.info()),)))
            if method not in JOB_METHODS + ("CancelRestore", "Cancel"):
                self._warn_refusal(uid, pid, method, "unknown method")
                return self._finish(invocation, error=("Invalid", "unknown method %s" % _short(method)))
            pid, uid = self._caller(sender)
            who = automation_in_tree(pid, self.stop_pid)
            if who is not None:
                self._warn_refusal(uid, pid, method, "refused (automation session, pid %s)" % who)
                return self._finish(invocation, error=("AutomationSession", automation_words(who)))
            if method == "Cancel":
                tok = args[0] if args and isinstance(args[0], str) else ""
                return self._finish(invocation, GLib.Variant("(b)", (self.cancel(tok, uid, pid),)))
            if method == "CancelRestore":
                if not args or not isinstance(args[0], str) or not names.TOKEN_RE.fullmatch(args[0]):
                    raise engine.Failure("Invalid", "token missing or not valid")
                self.authorize(sender, method, uid, pid)
                authed = True
                with engine.Lock(self.ctx, wait=30):
                    done = boot.cancel(self.ctx, engine.engine_for(self.ctx))
                self.log(uid, pid, method, "", "cancelled" if done else "nothing pending")
                return self._finish(invocation, GLib.Variant("(b)", (done,)))
            check = {"Create": names.check_create, "Delete": names.check_delete, "Pin": names.check_pin,
                     "Restore": names.check_restore, "Configure": names.check_configure}[method]
            try:
                if not args or not isinstance(args[0], str):
                    raise ValueError("request must be a JSON string")
                req = check(json.loads(args[0]))
            except ValueError as e:                       # json errors and names.Invalid alike
                raise engine.Failure("Invalid", str(e))
            res = getattr(self, method.lower())(sender, req, uid, pid)
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res),)))
        except engine.Failure as e:
            if authed or getattr(e, "authed", False):
                self.log(uid, pid, method, "", "%s: %s" % (e.kind, _short(e.message, 200)))
            else:
                self._warn_refusal(uid, pid, method, "%s: %s" % (e.kind, _short(e.message, 200)))
            return self._finish(invocation, error=(e.kind, e.message))
        except Exception as e:                            # never leave a caller hanging
            msg = _short(e)
            if authed:
                self.log(uid, pid, method, "", "error: %s: %r" % (type(e).__name__, msg))
            else:
                self._warn_refusal(uid, pid, method, "error: %s: %r" % (type(e).__name__, msg))
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, msg)))

    def authorize(self, sender, method, uid, pid, token=None):
        if token:
            self.emit(token, "authorize", 0, "Waiting for permission")
        verdict, why = self.authority.check(sender, ACTION[method], True)
        if verdict != "yes":
            raise engine.Failure("Dismissed" if verdict == "dismissed" else "NotAuthorized", why or "not authorized")

    def _claim(self, sender, method, uid, pid, token):
        """Authorize first, then claim the one job slot (H-13): a caller who leaves the polkit question open
        holds nothing, so nobody else is locked out while it waits (the question may wait up to 10 minutes).
        A job that is already running answers Busy before polkit is asked (no password for nothing); the slot
        itself is taken only after a yes. Cancel works while the question is open: the job then never starts."""
        with self.lock:
            if self.job is not None:
                raise engine.Failure("Busy", "another restore point job is running; wait until it has finished")
            job = Job(token, uid, method)
            self.waiting.append(job)
        try:
            self.authorize(sender, method, uid, pid, token)
        except BaseException:
            with self.lock:
                self.waiting.remove(job)
            raise
        with self.lock:                                   # one step: a Cancel cannot slip between
            self.waiting.remove(job)
            if job.cancelled:
                raise engine.Failure("Cancelled", "cancelled before it started; nothing was made")
            if self.job is not None:
                raise engine.Failure("Busy", "another restore point job started while permission was asked; "
                                             "try again when it has finished")
            self.job = job
        return job

    def _end(self):
        with self.lock:
            self.job = None

    def cancel(self, token, uid, pid):
        with self.lock:
            for job in ([self.job] if self.job else []) + self.waiting:
                if job.token == token and (job.uid == uid or uid == 0) and job.op == "Create":
                    job.cancelled = True
                    break
            else:
                return False
        self.log(uid, pid, "Cancel", token, "stopping")
        return True

    def create(self, sender, req, uid, pid):
        job = self._claim(sender, "Create", uid, pid, req["token"])
        try:
            cfg = config.load(self.ctx.root)
            if not cfg["enabled"]:
                raise engine.Failure("ProtectionOff", "system protection is off: turn it on in Configure first")
            eng = engine.engine_for(self.ctx, cfg)
            with engine.Lock(self.ctx):
                self.emit(job.token, "prepare", 0, "Getting ready")
                meta = eng.create(req["description"], req["type"], pinned=req["pinned"],
                                  progress=lambda ph, pc, tx: self.emit(job.token, ph, pc, tx),
                                  should_stop=lambda: job.cancelled, log=lambda s: None)
            self.log(uid, pid, "Create", req, "created %s" % meta["id"])
            self.emit(job.token, "done", 100, meta["id"])
            return meta
        except engine.Failure as e:
            e.authed = True
            raise
        finally:
            self._end()

    def delete(self, sender, req, uid, pid):
        self._claim(sender, "Delete", uid, pid, req["token"])
        try:
            eng = engine.engine_for(self.ctx)
            pend = boot.pending(self.ctx)
            gone, missing = [], []
            with engine.Lock(self.ctx):
                for i in req["ids"]:
                    if eng.index.get(i) is None and not eng.exists(i):
                        missing.append(i)
                        continue
                    if pend and pend.get("id") == i:
                        boot.cancel(self.ctx, eng)                # its scheduled restore goes with it
                    eng.delete(i)
                    gone.append(i)
                if gone:
                    eng.measure()
            self.log(uid, pid, "Delete", req, "deleted %s" % gone)
            return {"deleted": gone, "missing": missing}
        except engine.Failure as e:
            e.authed = True
            raise
        finally:
            self._end()

    def pin(self, sender, req, uid, pid):
        self.authorize(sender, "Pin", uid, pid)
        try:
            with engine.Lock(self.ctx, wait=30):
                m = engine.engine_for(self.ctx).set_pinned(req["id"], req["pinned"])
            self.log(uid, pid, "Pin", req, "ok")
            return m
        except engine.Failure as e:
            e.authed = True
            raise

    def restore(self, sender, req, uid, pid):
        self._claim(sender, "Restore", uid, pid, req["token"])
        try:
            eng = engine.engine_for(self.ctx)
            with engine.Lock(self.ctx):
                eng.check_space_for_restore()
                p = boot.schedule(self.ctx, eng, req["id"], uid)
            self.log(uid, pid, "Restore", req, "scheduled for the next start")
            return {"pending": p, "restart_needed": True}
        except engine.Failure as e:
            e.authed = True
            raise
        finally:
            self._end()

    def configure(self, sender, req, uid, pid):
        self.authorize(sender, "Configure", uid, pid)
        try:
            with engine.Lock(self.ctx, wait=30):
                before = config.load(self.ctx.root)
                now = config.save(self.ctx.root, req["settings"])
                timer = None
                if "schedule" in req["settings"] or "enabled" in req["settings"]:
                    timer = self.apply_schedule(now)
            self.log(uid, pid, "Configure", req, "ok (was %s)" % {k: before.get(k) for k in req["settings"]})
            return {"settings": now, "timer": timer}
        except engine.Failure as e:
            e.authed = True
            raise

    def apply_schedule(self, cfg):
        """The timer's drop-in follows the schedule; enabled only when protection is on and a schedule is set."""
        on = cfg["enabled"] and cfg["schedule"] in auto.PERIOD
        if on:
            p = self.ctx.p(names.TIMER_DROPIN)
            os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
            with open(p + ".tmp", "w") as f:
                f.write("# written by the NFUA restore helper (Configure); removed with its install.py --undo\n"
                        "[Timer]\nOnCalendar=\nOnCalendar=%s\n" % cfg["schedule"])
            os.replace(p + ".tmp", p)
        self.systemctl(["daemon-reload"])
        rc = self.systemctl(["enable" if on else "disable", "--now", names.TIMER])
        return {"enabled": on, "rc": rc}

    def idle_check(self):
        if self.busy == 0 and self.job is None and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


# ---------------------------------------------------------------------------- command modes (root, no bus)
def say(text):
    print(text, flush=True)


def plymouth(ctx, text):
    """Show a line on the boot splash when there is one (nothing when plymouth is not running)."""
    import shutil
    if shutil.which("plymouth", path=ctx.env.get("PATH", SAFE_PATH)):
        try:
            ctx.run(["plymouth", "display-message", "--text=" + text], capture_output=True, timeout=5)
        except Exception:
            pass


def boot_mode(ctx):
    eng = engine.engine_for(ctx)
    last = {}

    def progress(phase, pc, text):
        if phase == "undo-made":
            say("nfua-restore: undo point %s made" % text)
            return
        if pc >= last.get(phase, -10) + 5 or (pc == 100 and last.get(phase) != 100):
            last[phase] = pc
            word = {"copy": "Saving the current system (undo point)", "restore": "Restoring system files"}.get(
                phase, phase)
            say("nfua-restore: %s: %d %%" % (word, pc))
            plymouth(ctx, "NFUA OS: %s, %d %%. Do not turn off the computer." % (word.lower(), pc))
    try:
        lock = engine.Lock(ctx)
    except engine.Failure as e:
        say("nfua-restore: %s" % e.message)
        return 1
    try:
        res = boot.run(ctx, eng, progress=progress, log=say)
    finally:
        lock.release()
    if res is None:
        return 0
    if res.get("reboot"):
        os.sync()
        say("nfua-restore: restarting to start the restored system")
        ctx.run(["systemctl", "--no-block", "reboot"])
    return 0


def console_list(ctx):
    idx = engine.Index(ctx)
    pts = idx.all()
    if not pts:
        print("No restore points.")
    for m in reversed(pts):
        print("%-20s %-16s %-9s %s%s" % (m["id"], m.get("created", "").replace("T", " ")[:16], m.get("type", ""),
                                          m.get("description", ""), "  [pinned]" if m.get("pinned") else ""))
    p = boot.pending(ctx)
    if p:
        print("\nScheduled for the next start: restore to %s" % p.get("id"))
    r = boot.last_result(ctx)
    if r:
        print("Last restore: %s: %s" % (r.get("id"), r.get("message")))
    return 0


def console_restore(ctx, pid):
    try:
        names.check_id(pid)
        eng = engine.engine_for(ctx)
        with engine.Lock(ctx):
            boot.schedule(ctx, eng, pid, os.getuid())
    except (engine.Failure, names.Invalid) as e:
        print("nfua-restore-helper: %s" % getattr(e, "message", e), file=sys.stderr)
        return 1
    print("The restore to %s runs at the next start (an undo point is made first). Restart now: sudo reboot" % pid)
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    modes = ("--boot", "--apt-hook", "--scheduled", "--list", "--console")
    ok = (argv == [] or (len(argv) == 1 and argv[0] in modes) or (len(argv) == 3 and argv[0] == "--auto-point")
          or (len(argv) == 2 and argv[0] == "--restore"))
    if not ok:
        print("usage: nfua-restore-helper   (started by the system bus)\n"
              "       nfua-restore-helper --boot | --apt-hook | --scheduled | --list | --console\n"
              "       nfua-restore-helper --auto-point TYPE DESCRIPTION | --restore ID", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-restore-helper: runs as root", file=sys.stderr)
        return 0 if argv[:1] == ["--apt-hook"] else 2
    os.umask(0o022)
    keep = {k: v for k, v in os.environ.items() if k.startswith("NFUA_RESTORE_") and argv[:1] == ["--apt-hook"]}
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON"))]:
        del os.environ[k]
    os.environ["PATH"] = SAFE_PATH
    ctx = engine.Ctx(env=dict(os.environ, **keep))
    if argv[:1] == ["--apt-hook"]:
        try:
            auto.apt_hook(ctx, sys.stdin.read(), log=lambda s: print(s, file=sys.stderr, flush=True))
        except Exception as e:                            # apt must never fail because of a restore point
            print("NFUA OS: no restore point made (%s)" % e, file=sys.stderr)
        return 0
    if argv[:1] == ["--auto-point"]:
        t = argv[1] if argv[1] in names.AUTOMATIC and argv[1] not in ("Undo", "Scheduled") else "Install"
        try:
            meta, why = auto.make(ctx, t, names.clean_description(argv[2]), log=say)
        except names.Invalid as e:
            meta, why = None, str(e)
        say("restore point %s" % meta["id"] if meta else "no restore point made: %s" % why)
        return 0
    if argv == ["--scheduled"]:
        meta, why = auto.scheduled(ctx, log=say)
        say("scheduled restore point %s" % meta["id"] if meta else "no scheduled point: %s" % why)
        return 0
    if argv == ["--boot"]:
        return boot_mode(ctx)
    if argv == ["--list"]:
        return console_list(ctx)
    if argv == ["--console"]:
        console.run(ctx)
        return 0
    if argv[:1] == ["--restore"]:
        return console_restore(ctx, argv[1])
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    conn.set_exit_on_close(False)
    svc = Service(conn, PolkitAuthority(conn), ctx, on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
