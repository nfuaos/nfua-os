"""App Installer's root helper: installs, removes and updates packages with apt, on the user's click only.

A system D-Bus service (io.github.nfuaos.Install1), bus-activated as root, standard library + gi only.
install.py --helper (run by the user) copies this file and the stdlib-only modules it needs
(nfua_install/names.py, aptplan.py, aptread.py, autocfg.py, debfile.py, locales.py, rollback.py) to
/usr/local/libexec/nfua-install/; root never runs code from the user's home. It exits after 60 s without a
job. The bus service starts nothing by itself. Automatic updates exist only when the user switched them on
(SetAuto): then systemd's nfua-update.timer runs `nfua-install-helper --auto-run` (no bus, no polkit: the
user's switch was the permission), which skips while Game Mode is on, a game runs, on battery or on a
metered connection, and records every run (/var/lib/nfua-install/auto/runs.jsonl).

Methods (interface io.github.nfuaos.Install1):
    GetInfo() -> s              JSON: version, operations, methods, busy (no polkit: nothing private)
    Run(s request) -> s         one job (JSON request, see nfua_install/names.py); returns the JSON result
                                {ok, rc, op, cancelled, phase, tail, set} when apt-get has ended. Every change
                                is an update set first: the old versions' .debs go to the rollback store.
    Undo(s request) -> s        1.1: {token, set, accept}: installs the set's old .debs back (downgrades and
                                removals must be accepted, else PlanChanged), removes what it newly installed
    Clean(s request) -> s       1.1: {token, kernels, cache, sets}: purges old kernels (never the running one
                                or the newest fallback), deletes superseded cached .debs and update sets; each
                                list must be part of the helper's own plan
    SetAuto(s request) -> s     1.1: {token, settings}: automatic updates (autocfg); writes the settings and
                                the timer's schedule, enables or disables nfua-update.timer
    Answer(s token, s qid, s answers) -> b    1.2: the user's answers to a package's own questions (below)
    Language(s request) -> s    1.1: {token, op add|remove, locale, packages, accept}: add = the support
                                packages (apt) + `locale-gen LOCALE`; remove = the packages, the line in
                                /etc/locale.gen commented out, `localedef --delete-from-archive`; a locale in
                                use (/etc/default/locale, AccountsService) is never removed
    Cancel(s token) -> b        stops the caller's job while it is still downloading; once packages are
                                being unpacked it answers false (stopping then could break packages)
Signals:
    Progress(s token, s phase, d percent, s text)    phase: authorize, check, download, install, done
    Output(s token, s line)                          apt-get's own lines
    Question(s token, s qid, s questions)            1.2: a package asks (debconf), e.g. a licence to accept

Package questions (1.2): a Run request with "debconf": true runs apt with debconf's passthrough frontend on a
root-only socket the helper serves; every question a package asks (its licence text, a choice) goes to the
caller as a Question signal and waits for Answer (the caller that started the job only). Nothing is answered
for the user: no answer within 30 minutes, or the caller gone, leaves debconf's own default (a licence is then
declined). A declined licence that makes the install fail removes again the new packages of that job that were
left half-installed, so nothing broken stays. Without "debconf": true (the timer, older callers) apt runs
noninteractive as before.

Before polkit (no password prompt for these): a caller with an agent-session marker in its environment
or a parent's is refused (fail closed when a process cannot be read); the request is checked (names.check_request: known
operation, package names only, an absolute plain .deb path with the sha256 the user saw, no release
upgrade, no dist-upgrade, holds never changed, session-critical packages never removed).
After polkit: the job is simulated again as root with the same command line; when apt would now remove or
downgrade anything the user did not accept, nothing runs and the error PlanChanged carries the new plan.
Polkit: io.github.nfuaos.install.refresh for Check for updates, io.github.nfuaos.install.change for every
change, Undo and Clean, io.github.nfuaos.install.auto for SetAuto (asked on every call). Every request is logged in /var/lib/nfua-install/changes.log.
Polkit is asked BEFORE the job slot and job.lock are taken (_claim): an open or refused question holds nothing.
At most MAX_REQUESTS requests are worked at once; one more is answered Busy at once. The timer counts only the
active seat's user (autocfg.active_seat_uid / read_user_state: no link, FIFO, device or other owner is read).
"""

import errno
import fcntl
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)                                  # the installed copy: its own nfua_install/
sys.path.insert(1, os.path.dirname(HERE))                 # the repo (tests)

from nfua_install import aptplan, aptread, autocfg, debfile, locales, names, rollback   # noqa: E402

VERSION = "1.3"
NAME = "Install"
BUS_NAME = "io.github.nfuaos.Install1"
OBJ = "/io/github/nfuaos/Install1"
IFACE = "io.github.nfuaos.Install1"
ERR = IFACE + ".Error."
ACTION_REFRESH = "io.github.nfuaos.install.refresh"
ACTION_CHANGE = "io.github.nfuaos.install.change"
ACTION_AUTO = "io.github.nfuaos.install.auto"
SET_OPS = ("install", "remove", "purge", "update", "update-all", "full-upgrade", "deb", "change")      # autoremove frees space: no set
JOB_METHODS = ("Run", "Undo", "Clean", "SetAuto", "Language", "InstallResolve")
ASK_SECONDS = 1800                                    # an unanswered package question: its default after 30 min
LICENCE = re.compile(r"eula|licen[cs]e|accept", re.I)
STATE_DIR = "/var/lib/nfua-install"
IDLE_SECONDS = 60
MAX_REQUESTS = 16               # requests in work at once (each may wait minutes for the password)
BUSY_WORDS = "App Installer's system part is busy with %d other requests: try again in a moment"
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
TAIL = 60
STATUS_LINE = re.compile(r"^(dlstatus|pmstatus|pmerror|pmconffile|media-change):(.*?):(\d+(?:\.\d+)?):(.*)$")

XML = """
<node>
 <interface name="io.github.nfuaos.Install1">
  <method name="GetInfo"><arg type="s" name="info" direction="out"/></method>
  <method name="Run"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Cancel"><arg type="s" name="token" direction="in"/><arg type="b" name="stopped" direction="out"/></method>
  <method name="Undo"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Clean"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="SetAuto"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Language"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="InstallResolve"><arg type="s" name="request" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <method name="Answer"><arg type="s" name="token" direction="in"/><arg type="s" name="qid" direction="in"/>
   <arg type="s" name="answers" direction="in"/><arg type="b" name="taken" direction="out"/></method>
  <signal name="Question"><arg type="s" name="token"/><arg type="s" name="qid"/><arg type="s" name="questions"/></signal>
  <signal name="Progress"><arg type="s" name="token"/><arg type="s" name="phase"/><arg type="d" name="percent"/>
   <arg type="s" name="text"/></signal>
  <signal name="Output"><arg type="s" name="token"/><arg type="s" name="line"/></signal>
  <signal name="Step"><arg type="s" name="token"/><arg type="s" name="phase"/><arg type="s" name="package"/>
   <arg type="d" name="percent"/><arg type="s" name="text"/></signal>
 </interface>
</node>
"""

AGENT_WORDS = ("packages are not changed for an automation session (process %s); "
               "open App Installer from the Start menu")
UNREADABLE_WORDS = ("packages are not changed: the calling program's parent processes could not all be checked "
                    "(one could not be read, or the chain is deeper than 128 levels)")


def agent_words(who):
    return UNREADABLE_WORDS if who == -1 else AGENT_WORDS % who


def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment has an
    agent-session variable (`names.AGENT_ENV_BPREFIXES`), -1 when PID <= 0, prefixes cannot be loaded, a
    process cannot be read, PPid <= 0 before STOP_PID/1, or the chain is deeper than 128 (fail closed), else None."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 or not names.AGENT_ENV_BPREFIXES:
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
        if any(item.startswith(names.AGENT_ENV_BPREFIXES) for item in env.split(b"\0")):
            return pid
        try:
            ppid = int(st[st.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    if pid > 1 and pid != stop_pid:
        return -1                                # deeper than 128 levels: not walked to the end (fail closed)
    return None


def write_file(full, text, mode=0o644, dir_fd=None):
    """Replace `full` atomically through a temporary file of its own (unique name, created O_EXCL in the same
    folder): two writers never share one .tmp, a failed write leaves the old file and no temporary behind."""
    if dir_fd is not None:
        base = os.path.basename(full)
        tmp = ".%s.%s.tmp" % (base, os.urandom(8).hex())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dir_fd)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fchmod(f.fileno(), mode)
            os.replace(tmp, base, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=dir_fd)
            except OSError:
                pass
            raise
        return
    folder = os.path.dirname(full)
    os.makedirs(folder, mode=0o755, exist_ok=True)
    tmp = os.path.join(folder, ".%s.%s.tmp" % (os.path.basename(full), os.urandom(8).hex()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fchmod(f.fileno(), mode)
        os.replace(tmp, full)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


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
            low = (e.message or "").lower()
            if "dismiss" in low or "cancel" in low:
                return "dismissed", "the request was dismissed"
            return "no", "not authorized"
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


class Failure(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind, self.message = kind, message


class Job:
    def __init__(self, token, sender, op, uid):
        self.token, self.sender, self.op, self.uid = token, sender, op, uid
        self.phase = "authorize"
        self.proc = None
        self.cancelled = False
        self.touched = False                              # dpkg started: packages may have changed
        self.lock = threading.Lock()
        self.debconf = None                               # DebconfServer while apt may ask questions
        self.restore = None                               # (type or None, description, skip) for nfua-restore
        self.active = time.monotonic()                    # the last line from apt (heartbeat)


class DebconfServer:
    """debconf's passthrough frontend talks to this socket (one line per command, one reply each). Questions
    are collected until GO, sent to the caller as one Question signal, and the answers given back on GET.
    Nothing here answers for the user: without an answer debconf keeps its own default."""

    def __init__(self, svc, job, folder, wait=ASK_SECONDS):
        import socket
        self.svc, self.job, self.wait = svc, job, wait
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        self.path = os.path.join(folder, "q-%s.sock" % job.token[:16])
        try:
            os.unlink(self.path)
        except OSError:
            pass
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(4)
        self.sock.settimeout(0.5)
        self.stopped = False
        self.cancelled = False
        self.asked = []                                   # [{"name", "type", "licence", "answer"}]
        self.n = 0
        self.pending = {}                                 # qid -> [event, answers]
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def _loop(self):
        import socket
        while not self.stopped:
            try:
                conn, _a = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                self._serve(conn)
            except Exception as e:                        # never leave debconf hanging: it reads EOF and goes on
                self.svc.log(self.job.uid, "-", "debconf", "", "error: %r" % e)
            finally:
                conn.close()

    def _serve(self, conn):
        conn.settimeout(None)
        f = conn.makefile("rwb")
        qs, inputs = {}, []
        for raw in f:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            cmd, _s, rest = line.partition(" ")
            reply = "0"
            if cmd == "DATA":
                tag, _s, rest = rest.partition(" ")
                field, _s, value = rest.partition(" ")
                qs.setdefault(tag, {"subst": {}})[field] = value.replace("\\n", "\n")
            elif cmd == "SET":
                tag, _s, value = rest.partition(" ")
                qs.setdefault(tag, {"subst": {}})["value"] = value
            elif cmd == "SUBST":
                tag, _s, rest = rest.partition(" ")
                var, _s, value = rest.partition(" ")
                qs.setdefault(tag, {"subst": {}})["subst"][var] = value
            elif cmd == "INPUT":
                _prio, _s, tag = rest.partition(" ")
                inputs.append(tag)
            elif cmd == "GO":
                batch, inputs = [t for t in inputs if t in qs], []
                if batch:
                    answers = self.ask([self._public(t, qs[t]) for t in batch])
                    for t in batch:
                        if t in answers:
                            qs[t]["value"] = answers[t]
                        self.asked.append({"name": t, "type": qs[t].get("type", ""), "licence": self._licence(t, qs[t]),
                                           "answer": qs[t].get("value", ""), "answered": t in answers})
            elif cmd == "GET":
                reply = "0 " + qs.get(rest, {}).get("value", "")
            f.write((reply + "\n").encode("utf-8"))
            f.flush()

    @staticmethod
    def _subst(text, subst):
        for k, v in subst.items():
            text = text.replace("${%s}" % k, v)
        return text

    def _licence(self, tag, q):
        return q.get("type") == "boolean" and bool(LICENCE.search(tag + " " + q.get("description", "")))

    def _public(self, tag, q):
        return {"name": tag, "type": q.get("type", "note"),
                "description": self._subst(q.get("description", ""), q["subst"]),
                "extended": self._subst(q.get("extended_description", ""), q["subst"]),
                "choices": [c.strip() for c in q.get("choices", "").split(",") if c.strip()],
                "default": q.get("value", ""), "licence": self._licence(tag, q)}

    def ask(self, questions):
        """Questions to the caller; their answers, or {} (debconf's defaults stay) on timeout / caller gone."""
        self.n += 1
        qid = "%d" % self.n
        ev = threading.Event()
        self.pending[qid] = [ev, {}]
        self.svc.progress(self.job, "install", 0, "A package asks a question: waiting for your answer")
        self.svc.emit("Question", (self.job.token, qid, json.dumps(questions)), "(sss)")
        end = time.monotonic() + self.wait
        while not ev.wait(1):
            if self.stopped or self.job.cancelled or time.monotonic() > end or not self._caller_here():
                break
        got = self.pending.pop(qid, [None, {}])[1]
        return {} if self.cancelled else got

    def _caller_here(self):
        if self.svc.conn is None:
            return False
        try:
            from gi.repository import GLib
            r = self.svc.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                        "NameHasOwner", GLib.Variant("(s)", (self.job.sender,)),
                                        GLib.VariantType("(b)"), 0, 3000, None)
            return bool(r.unpack()[0])
        except Exception:
            return False

    def waiting(self):
        return bool(self.pending)

    def cancel(self):
        self.cancelled = True
        self.release()

    def take(self, qid, answers):
        p = self.pending.get(qid)
        if p is None or self.cancelled:
            return False
        p[1] = answers
        p[0].set()
        return True

    def release(self):
        for p in list(self.pending.values()):
            p[0].set()

    def declined(self):
        return [a["name"] for a in self.asked if a["licence"] and a["answer"] != "true"]

    def stop(self):
        self.stopped = True
        self.release()
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            os.unlink(self.path)
        except OSError:
            pass


_CORE_ARCHIVE = re.compile(
    r"https?://([a-z0-9.-]+\.)?(archive|security|ports)\.ubuntu\.com/|https?://archive\.example\.invalid/", re.I)

_INTEGRITY_OR_TLS_ERR = re.compile(
    r"Hash Sum mismatch|"
    r"File has unexpected size|Size mismatch|"
    r"Certificate verification failed|certificate is NOT trusted|certificate has expired|"
    r"server certificate verification|"
    r"\b(?:TLS|SSL)\b.*(?:error|fail|handshake|alert)|Could not handshake|"
    r"GPG error:|Clearsigned file isn't valid|"
    r"The following signatures (?:were invalid|couldn't be verified)|"
    r"\b(?:BADSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY|ERRSIG)\b|"
    r"uses weak (?:\w+ )?digest|is not signed|does not have a Release file",
    re.I,
)


def _file_sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 16), b""):
                h.update(b)
        return h.hexdigest()
    except OSError:
        return None


def _partial_refresh_ok(res, root):
    """True when apt-get update failed ONLY with a transient fetch error on optional/vendor repositories
    while core package lists exist. Security, GPG/signature, TLS/certificate, and hash/size failures
    always fail closed (False)."""
    if not res or res.get("cancelled") or res.get("rc") in (None, 0):
        return False
    if aptread.lists_empty(root):
        return False
    lines = list(res.get("_diag") or [])
    seen = set(lines)
    for l in (res.get("tail") or []):
        if l not in seen:
            lines.append(l)
            seen.add(l)
    if any(_INTEGRITY_OR_TLS_ERR.search(l) for l in lines):
        return False
    fetch_errs = [l for l in lines if l.startswith(("Err:", "E: Failed to fetch", "W: Failed to fetch"))]
    if not fetch_errs:
        return False
    if any(_CORE_ARCHIVE.search(l) for l in fetch_errs):
        return False
    for l in lines:
        if l.startswith("E: ") and not l.startswith(("E: Failed to fetch", "E: Some index files failed to download")):
            return False
    return True


class Service:
    def __init__(self, conn, authority, root="", stop_pid=1, idle=IDLE_SECONDS, on_idle=None, env=None,
                 heartbeat=30):
        from gi.repository import Gio
        self.conn, self.authority, self.root = conn, authority, root
        self.stop_pid, self.idle, self.on_idle = stop_pid, idle, on_idle
        self.env = dict(os.environ if env is None else env)
        self.heartbeat = heartbeat                        # seconds without a line before "Still working"
        self.state_dir = root + STATE_DIR
        self._watched_files = {}
        mods = (aptplan, aptread, autocfg, debfile, locales, names, rollback)
        watch = [os.path.realpath(__file__),
                 (root or "") + "/usr/libexec/nfua/nfua-install/nfua-install-helper"]
        watch += [os.path.realpath(m.__file__) for m in mods if getattr(m, "__file__", None)]
        for p in watch:
            if p:
                self._watched_files[p] = _file_sha256(p)
        self._exit_after_reply = False
        self.busy = 0
        self.last = time.monotonic()
        self.job = None
        self.waiting = []                                 # jobs whose polkit question is open (they hold nothing)
        self.jobs_lock = threading.Lock()
        self.auto_lock = threading.Lock()                 # SetAuto: one writer of the settings and the schedule
        self.slots = threading.BoundedSemaphore(MAX_REQUESTS)
        self.lock_file = None
        self.reg = None
        if conn is not None:                              # None: the timer's --auto-run (no bus)
            info = Gio.DBusNodeInfo.new_for_xml(XML)
            self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def _self_updated(self):
        for p, old_hash in self._watched_files.items():
            cur_hash = _file_sha256(p)
            if old_hash is None:
                if cur_hash is not None:
                    return True
            elif cur_hash is not None and cur_hash != old_hash:
                return True
        return False

    # ---------------------------------------------------------------- plumbing
    def log(self, uid, pid, method, args, result):
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, method,
                                                    json.dumps(args, default=str)[:600], result)
        try:
            os.makedirs(self.state_dir, mode=0o755, exist_ok=True)
            with open(os.path.join(self.state_dir, "changes.log"), "a", encoding="utf-8") as f:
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
        if not self.slots.acquire(blocking=False):        # at most MAX_REQUESTS worker threads, never a flood
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_REQUESTS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation),
                             daemon=True).start()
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
            if self._exit_after_reply and self.busy == 0 and self.job is None and self.on_idle:
                self._exit_after_reply = False
                GLib.idle_add(self.on_idle)
            return False
        GLib.idle_add(done)

    def emit(self, signal_name, args, sig):
        if self.conn is None:
            return
        from gi.repository import GLib
        try:
            self.conn.emit_signal(None, OBJ, IFACE, signal_name, GLib.Variant(sig, args))
        except Exception:
            pass

    def progress(self, job, phase, percent, text):
        job.phase = phase
        self.emit("Progress", (job.token, phase, float(percent), text[:300]), "(ssds)")

    # ---------------------------------------------------------------- methods
    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        try:
            if method == "GetInfo":
                return self._finish(invocation, GLib.Variant("(s)", (json.dumps(
                    {"version": VERSION, "operations": sorted(names.OPS), "methods": list(JOB_METHODS),
                     "busy": self.job is not None}),)))
            if method not in JOB_METHODS + ("Cancel", "Answer"):
                return self._finish(invocation, error=("Invalid", "unknown method %s" % method))
            pid, uid = self._caller(sender)
            who = agent_in_tree(pid, self.stop_pid)
            if who is not None:
                self.log(uid, pid, method, args, "refused (automation session, pid %s)" % who)
                return self._finish(invocation, error=("AutomationSession", agent_words(who)))
            if method == "Cancel":
                return self._finish(invocation, GLib.Variant("(b)", (self.cancel(sender, args[0], uid, pid),)))
            if method == "Answer":
                return self._finish(invocation, GLib.Variant("(b)", (self.answer(args, uid, pid),)))
            check, do = {"Run": (names.check_request, self.run), "Undo": (names.check_undo, self.undo),
                         "Clean": (names.check_clean, self.clean), "SetAuto": (names.check_auto, self.set_auto),
                         "Language": (names.check_language, self.language),
                         "InstallResolve": (names.check_resolve, self.install_resolve)}[method]
            try:
                req = check(json.loads(args[0]))
            except ValueError as e:                       # json errors and names.Invalid alike
                raise Failure("Invalid", str(e))
            res = do(sender, req, uid, pid)
            return self._finish(invocation, GLib.Variant("(s)", (json.dumps(res),)))
        except Failure as e:
            self.log(uid, pid, method, args if method != "Run" else "", "%s: %s" % (e.kind, e.message[:300]))
            return self._finish(invocation, error=(e.kind, e.message))
        except names.Invalid as e:
            self.log(uid, pid, method, "", "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Exception as e:                            # never leave a caller hanging
            self.log(uid, pid, method, "", "error: %r" % e)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def answer(self, args, uid, pid):
        token, qid, text = args
        job = self.job
        if job is None or job.token != token or job.uid != uid or job.debconf is None:
            return False
        try:
            answers = json.loads(text)
        except ValueError:
            return False
        if not isinstance(answers, dict) or len(answers) > 50:
            return False
        clean = {}
        for k, v in answers.items():
            if not isinstance(k, str) or not isinstance(v, str) or "\n" in v or "\r" in v or len(v) > 4096:
                return False
            clean[k] = v
        self.log(uid, pid, "Answer", {"token": token, "qid": qid, "questions": sorted(clean)}, "taken")
        return job.debconf.take(qid, clean)

    def cancel(self, sender, token, uid, pid):
        with self.jobs_lock:
            for w in self.waiting:                        # still at the password prompt: it never starts
                if w.token == token and (w.uid == uid or uid == 0):
                    w.cancelled = True
                    break
            else:
                w = None
        if w is not None:
            self.log(uid, pid, "Cancel", token, "stopping (before it started)")
            return True
        job = self.job
        if job is None or job.token != token or (job.uid != uid and uid != 0):
            return False                                  # only the user who started it (any connection)
        with job.lock:
            if job.phase in ("install",) and job.debconf is not None and job.debconf.waiting():
                job.debconf.cancel()                      # Cancel on a package's question = no answer: its default
                self.log(uid, pid, "Cancel", token, "question left unanswered (the package's default)")
                return True
            if job.phase in ("install",):
                self.log(uid, pid, "Cancel", token, "refused: packages are being installed")
                return False
            job.cancelled = True
            if job.debconf is not None:
                job.debconf.release()
            if job.proc is not None and job.proc.poll() is None:
                try:
                    os.killpg(job.proc.pid, signal.SIGINT)
                except OSError:
                    pass
        self.log(uid, pid, "Cancel", token, "stopping")
        return True

    # ---------------------------------------------------------------- one job at a time (also vs the timer)
    def _begin(self, job):
        with self.jobs_lock:
            if self.job is not None:
                raise Failure("Busy", "another package job is running; wait until it has finished")
            try:
                os.makedirs(self.state_dir, mode=0o755, exist_ok=True)
                f = open(os.path.join(self.state_dir, "job.lock"), "a")
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                try:
                    f.close()
                except Exception:
                    pass
                raise Failure("Busy", "another package job is running (automatic updates?); wait until it has "
                                      "finished")
            self.lock_file = f
            self.job = job

    def _claim(self, job, sender, action, uid, pid, req):
        """Authorize first, then take the one job slot and job.lock (H-2): a caller who leaves the polkit
        question open, or is refused, holds nothing, so nobody else (nor the timer) is locked out while it
        waits. A job already running answers Busy before polkit is asked (no password for nothing); the slot
        is taken only after a yes, and Busy then when another job started meanwhile. Cancel works while the
        question is open (the job then ends as cancelled before anything ran)."""
        with self.jobs_lock:
            if self.job is not None:
                raise Failure("Busy", "another package job is running; wait until it has finished")
            self.waiting.append(job)
        try:
            self._authorize(job, sender, action, uid, pid, req)
        finally:
            with self.jobs_lock:
                self.waiting.remove(job)
        self._begin(job)

    def _end(self):
        with self.jobs_lock:
            if self.lock_file is not None:
                try:
                    self.lock_file.close()                # releases the lock
                except OSError:
                    pass
                self.lock_file = None
            self.job = None

    def _authorize(self, job, sender, action, uid, pid, req):
        self.progress(job, "authorize", 0, "Waiting for permission")
        verdict, why = self.authority.check(sender, action, True)
        if verdict != "yes":
            self.log(uid, pid, job.op, req, verdict)
            raise Failure("Dismissed" if verdict == "dismissed" else "NotAuthorized", why or "not authorized")

    def _keep(self):
        return autocfg.load(self.root)["keep_sets"]

    def _prepare_set(self, job, plan, req, uid, source):
        """The update set of a job about to run (old .debs kept); None when nothing would change."""
        if not (plan["upgrade"] or plan["downgrade"] or plan["install"] or plan["remove"]):
            return None
        self.progress(job, "check", 0, "Keeping the old versions for Undo")
        try:
            return rollback.prepare(plan, aptread.installed(), req["op"], req.get("packages", []), uid, source,
                                    root=self.root, env=aptplan.env(self.env),
                                    progress=lambda pct, text: self.progress(job, "check", pct, text))
        except OSError as e:
            self.log(uid, "-", job.op, "", "update set not kept: %s" % e)
            return None

    def _close_set(self, st, res, job, hooks_pending=False):
        if st is None:
            return
        if not res.get("ok") and not job.touched:
            rollback.delete(st["id"], self.root)          # nothing ran: no set
            return
        st["hooks_pending"] = hooks_pending
        rollback.finish(st, res.get("rc"), self.root)
        res["set"] = st["id"]
        try:
            rollback.prune(self._keep(), self.root, protect=(st["id"],))
        except OSError:
            pass

    def run(self, sender, req, uid, pid):
        job = Job(req["token"], sender, req["op"], uid)
        self._claim(job, sender, ACTION_REFRESH if req["op"] == "refresh" else ACTION_CHANGE, uid, pid, req)
        staged = None
        st = None
        try:
            if job.cancelled:
                return self._result(job, None, [], "cancelled before anything ran")
            if req["op"] == "deb":
                try:
                    staged = debfile.stage(req["deb"], req["sha256"], os.path.join(self.state_dir, "staging"), uid)
                except (debfile.Refused, names.Invalid) as e:
                    raise Failure("Invalid", str(e))
            did_update_once = False
            if req.get("components"):
                self._components(job, req["components"], uid, pid)
                did_update_once = True
            deb_pkg = ((debfile.inspect(staged).get("fields") or {}).get("Package")
                       if staged and req["op"] == "deb" else None)
            if names.needs_i386(req, deb_pkg):
                i386_res = self._ensure_i386(job, req, uid, pid)
                if i386_res:
                    if i386_res.get("cancelled"):
                        return i386_res
                    if i386_res.get("refreshed"):
                        did_update_once = True
            if req["op"] != "refresh":
                if req["op"] not in ("remove", "purge", "autoremove", "deb") and not did_update_once and \
                        aptread.lists_empty(self.root):
                    ref_res = self._refresh_catalog(job, uid, pid)
                    if ref_res is not None:
                        return ref_res
                    did_update_once = True
                self.progress(job, "check", 0, "Checking what will change")
                plan = aptplan.simulate(req, deb_path=staged, base_env=self.env)
                if not plan["ok"] and req["op"] not in ("remove", "purge", "autoremove") and \
                        not did_update_once and aptplan.has_missing_candidate(plan):
                    ref_res = self._refresh_catalog(job, uid, pid)
                    if ref_res is not None:
                        return ref_res
                    did_update_once = True
                    self.progress(job, "check", 0, "Checking what will change")
                    plan = aptplan.simulate(req, deb_path=staged, base_env=self.env)
                if not plan["ok"]:
                    raise Failure("Failed", "; ".join(plan["errors"]) or "apt-get could not plan this")
                rm = aptplan.names(plan["remove"])
                hit = names.critical(rm)
                if hit:
                    raise Failure("Invalid", "removing %s would end the running session at once" % ", ".join(hit))
                if plan["held_changed"]:
                    raise Failure("Invalid", "held packages would change: %s" % ", ".join(plan["held_changed"]))
                bad = aptplan.unaccepted(plan, req)
                if bad["remove"] or bad["downgrade"] or bad.get("autoremove_list_differs"):
                    self.log(uid, pid, "Run", req, "plan changed: %s" % json.dumps(bad))
                    raise Failure("PlanChanged", json.dumps({"unaccepted": bad, "plan": plan}))
                if req["op"] in SET_OPS:
                    st = self._prepare_set(job, plan, req, uid, "manual")
                    if st is not None and req.get("note"):
                        st["reason"] = req["note"]
                        rollback.write(st, self.root)
            if req["op"] != "refresh":
                r = req.get("restore") or {}
                rtype, rdesc = names.restore_label(req["op"], plan, req["packages"], req.get("note", "").rsplit(" (from ", 1)[0])
                job.restore = (r.get("type") or rtype, rdesc, bool(r.get("skip")))
            self.log(uid, pid, "Run", req, "started%s" % (" (set %s)" % st["id"] if st else ""))
            if req.get("debconf") and req["op"] != "refresh":
                job.debconf = DebconfServer(self, job, self.root + "/run/nfua-install")   # root only, short
            try:
                res = self._execute(job, req, staged, uid, pid)
            finally:
                if job.debconf is not None:
                    job.debconf.stop()
            if req["op"] == "refresh" and not res["ok"] and _partial_refresh_ok(res, self.root):
                msg = "Warning: an optional repository could not be refreshed; continuing with available package lists."
                self.log(uid, pid, "Run", {"op": "refresh"}, "warning: optional repository failed (rc=%s)" % res["rc"])
                self.emit("Output", (job.token, msg), "(ss)")
                res["ok"] = True
                res["partial"] = True
                res["warning"] = msg
            res.pop("_diag", None)
            self._close_set(st, res, job)
            st = None
            if req["op"] != "refresh" and self._self_updated():
                self._exit_after_reply = True
            if job.debconf is not None:
                res["questions"] = job.debconf.asked
                declined = job.debconf.declined()
                if declined:
                    res["declined"] = declined
                    res["ok"] = False                     # a refused licence is never a finished install
                    if True:
                        res["cleaned"] = self._remove_broken(job, plan, uid, pid, declined=True)
                        inst = aptread.installed()
                        res["broken"] = sorted(n for n in aptplan.names(plan["upgrade"] + plan["downgrade"])
                                               if (inst.get(n) or {}).get("status", "installed") != "installed")
                        res["note"] = ("The licence was not accepted (%s), so the package could not be set up. "
                                       "%s%s" % (", ".join(declined), ("What this install had added was removed again (%s). " %
                                                 ", ".join(res["cleaned"])) if res["cleaned"] else "",
                                                ("Not set up now: %s (it was already installed; install it again and "
                                                 "accept, or remove it)." % ", ".join(res["broken"])) if res["broken"]
                                                else "Nothing was changed."))
            if req.get("expect") and res["ok"]:
                self._expect(res, req["expect"], uid, pid)
            return res
        finally:
            if st is not None:
                rollback.delete(st["id"], self.root)      # an error before apt ran
            if staged:
                debfile.unstage(os.path.join(self.state_dir, "staging"), staged)
            self._end()

    # ---------------------------------------------------------------- Undo
    def undo(self, sender, req, uid, pid):
        job = Job(req["token"], sender, "undo", uid)
        ok, why = rollback.undo_check(rollback.read(req["set"], self.root), aptread.installed())
        if not ok:                                        # before the password: nothing to ask for
            raise Failure("Invalid", "this update cannot be undone: %s" % why)
        self._claim(job, sender, ACTION_CHANGE, uid, pid, req)
        try:
            if job.cancelled:
                return self._result(job, None, [], "cancelled before anything ran")
            st = rollback.read(req["set"], self.root)     # again under the job slot: it may have changed
            inst = aptread.installed()
            ok, why = rollback.undo_check(st, inst)
            if not ok:
                raise Failure("Invalid", "this update cannot be undone: %s" % why)
            debs, drop = rollback.undo_parts(st, inst, self.root)
            by_file = {c.get("deb"): c for c in st["changes"] if c.get("deb")}
            for d in debs:                                # the store is root's, still: check every file
                c = by_file.get(os.path.basename(d))
                if not c or rollback.sha256(d) != c.get("sha256"):
                    raise Failure("Failed", "the kept copy %s does not match its checksum" % os.path.basename(d))
            hit = names.critical(drop)
            if hit:
                raise Failure("Invalid", "removing %s would end the running session at once" % ", ".join(hit))
            areq = {"op": "undo", "packages": [], "accept": req["accept"], "_debs": debs, "_drop": drop}
            self.progress(job, "check", 0, "Checking what will change")
            plan = aptplan.simulate(areq, base_env=self.env)
            if not plan["ok"]:
                raise Failure("Failed", "; ".join(plan["errors"]) or "apt-get could not plan this")
            hit = names.critical(aptplan.names(plan["remove"]))
            if hit:
                raise Failure("Invalid", "removing %s would end the running session at once" % ", ".join(hit))
            if plan["held_changed"]:
                raise Failure("Invalid", "held packages would change: %s" % ", ".join(plan["held_changed"]))
            bad = aptplan.unaccepted(plan, areq)
            if bad["remove"] or bad["downgrade"]:
                self.log(uid, pid, "Undo", req, "plan changed: %s" % json.dumps(bad))
                raise Failure("PlanChanged", json.dumps({"unaccepted": bad, "plan": plan}))
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.get("time") or 0))
            job.restore = (None, "Undo of the update of %s (%s)" % (when, names.restore_label(
                st.get("op", "install"), {}, [c["name"] for c in st["changes"]])[1]), False)
            self.log(uid, pid, "Undo", req, "started")
            res = self._execute(job, areq, None, uid, pid)
            res["set"] = st["id"]
            if res["ok"]:
                st["state"], st["undone"] = "undone", time.time()
                rollback.write(st, self.root)
            if self._self_updated():
                self._exit_after_reply = True
            return res
        finally:
            self._end()

    # ---------------------------------------------------------------- Clean
    def clean_plan(self):
        inst = aptread.installed()
        k = rollback.kernels(inst, rollback.running_kernel(self.root))
        allowed = {n for pk in k["packages"].values() for n in pk}
        return inst, k, allowed, {c["file"]: c for c in rollback.cache_plan(inst, self.root)}

    def _clean_check(self, req):
        inst, k, allowed, cache = self.clean_plan()
        extra = sorted(set(req["kernels"]) - allowed)
        if extra:
            raise Failure("Invalid", "not an old kernel package here (the running kernel and the newest "
                                     "fallback stay): %s" % ", ".join(extra[:10]))
        unknown = [f for f in req["cache"] if f not in cache]
        sets_ = [i for i in req["sets"] if rollback.read(i, self.root) is not None]
        return inst, k, allowed, cache, unknown, sets_

    def clean(self, sender, req, uid, pid):
        job = Job(req["token"], sender, "clean", uid)
        self._clean_check(req)                            # before the password: nothing to ask for
        self._claim(job, sender, ACTION_CHANGE, uid, pid, {"kernels": req["kernels"], "cache": len(req["cache"]),
                                                           "sets": req["sets"]})
        try:
            if job.cancelled:
                return self._result(job, None, [], "cancelled before anything ran")
            inst, k, allowed, cache, unknown, sets_ = self._clean_check(req)   # again under the job slot
            kreq = None
            if req["kernels"]:
                # Validate the kernel purge BEFORE anything is deleted (H-17): a refused plan must leave the update
                # sets and apt's cache exactly as they were, so "nothing was removed" stays true.
                kreq = {"op": "purge", "packages": list(req["kernels"]),
                        "accept": {"remove": list(req["kernels"]), "downgrade": []}}
                self.progress(job, "check", 0, "Checking what will change")
                plan = aptplan.simulate(kreq, base_env=self.env)
                if not plan["ok"]:
                    raise Failure("Failed", "%s; nothing was removed" % (
                        "; ".join(plan["errors"]) or "apt-get could not plan this"))
                other = sorted(set(aptplan.names(plan["remove"])) - set(req["kernels"]))
                if other or plan["install"] or plan["upgrade"] or plan["downgrade"]:
                    raise Failure("Failed", "removing the old kernels would change other packages too (%s); "
                                            "nothing was removed" % ", ".join(other[:10] or ["installs"]))
            freed = {"kernel": 0, "cache": 0, "set": 0}
            for i in sets_:
                freed["set"] += rollback.size(i, self.root)
                rollback.delete(i, self.root)
            folder = self.root + rollback.CACHE
            for f in req["cache"]:
                if f in cache:
                    try:
                        os.unlink(os.path.join(folder, f))
                        freed["cache"] += cache[f]["bytes"]
                    except OSError:
                        pass
            res = {"ok": True, "rc": 0, "op": "clean", "cancelled": False, "phase": "done", "tail": [], "note": ""}
            if kreq is not None:
                job.restore = (None, "Remove old kernels: %s" % ", ".join(sorted(k["remove"])) [:180], False)
                res = self._execute(job, kreq, None, uid, pid)
                res["op"] = "clean"
                if res["ok"]:
                    freed["kernel"] = sum((inst.get(n) or {}).get("size", 0) for n in req["kernels"])
            res["freed"] = freed
            res["bytes"] = sum(freed.values())
            res["skipped_cache"] = unknown
            self.log(uid, pid, "Clean", {"kernels": req["kernels"], "cache": len(req["cache"]), "sets": sets_},
                     "freed %d bytes rc=%s" % (res["bytes"], res["rc"]))
            return res
        finally:
            self._end()

    # ---------------------------------------------------------------- Language
    def language(self, sender, req, uid, pid):
        job = Job(req["token"], sender, "language-" + req["op"], uid)
        try:
            name = locales.normalize(req["locale"], self.root)
        except ValueError as e:
            raise Failure("Invalid", str(e))
        if req["op"] == "remove":
            use = locales.in_use(self.root)
            if name in use:
                raise Failure("Invalid", "%s is in use (%s); it is never removed" % (name, "; ".join(use[name][:3])))
            packs = locales.in_supported_d(name, self.root)
            if packs and not req["packages"]:
                raise Failure("Invalid", "%s comes with the language pack's own list (%s): it would come back; "
                                         "remove the language with its packages" % (name, ", ".join(packs)))
        self._claim(job, sender, ACTION_CHANGE, uid, pid, req)
        try:
            if job.cancelled:
                return self._result(job, None, [], "cancelled before anything ran")
            res = {"ok": True, "rc": 0, "op": job.op, "cancelled": False, "phase": "done", "tail": [], "note": "",
                   "locale": name}
            if req["packages"]:
                areq = {"op": "install" if req["op"] == "add" else "remove", "packages": req["packages"],
                        "accept": req["accept"]}
                self.progress(job, "check", 0, "Checking what will change")
                plan = aptplan.simulate(areq, base_env=self.env)
                if not plan["ok"]:
                    raise Failure("Failed", "; ".join(plan["errors"]) or "apt-get could not plan this")
                hit = names.critical(aptplan.names(plan["remove"]))
                if hit:
                    raise Failure("Invalid", "removing %s would end the running session at once" % ", ".join(hit))
                bad = aptplan.unaccepted(plan, areq)
                if bad["remove"] or bad["downgrade"] or plan["held_changed"]:
                    raise Failure("PlanChanged", json.dumps({"unaccepted": bad, "plan": plan}))
                job.restore = (None, "Language: %s %s" % ("add" if req["op"] == "add" else "remove", name), False)
                res = dict(self._execute(job, areq, None, uid, pid), op=job.op, locale=name)
                if not res["ok"]:
                    return res
            if req["op"] == "add":
                rc, out = self._tool(job, ["locale-gen", name])
            else:
                rc, out = self._unlocale(job, name)
            res["tail"] = (res.get("tail") or [])[-20:] + out[-20:]
            res["rc"] = rc if res["rc"] in (0, None) else res["rc"]
            res["ok"] = rc == 0 and res["ok"]
            self.log(uid, pid, "Language", {"op": req["op"], "locale": name, "packages": req["packages"]},
                     "rc=%s" % res["rc"])
            return res
        finally:
            self._end()

    def _tool(self, job, argv):
        self.progress(job, "install", 50, " ".join(argv))
        try:
            r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env=self.env, timeout=1800, cwd="/")
        except (OSError, subprocess.TimeoutExpired) as e:
            return 1, [str(e)]
        lines = (r.stdout or "").splitlines()
        for l in lines[-50:]:
            self.emit("Output", (job.token, l[:2000]), "(ss)")
        self.progress(job, "done", 100, "Finished" if r.returncode == 0 else "Ended with code %d" % r.returncode)
        return r.returncode, lines

    def _unlocale(self, job, name):
        path = self.root + locales.LOCALE_GEN
        try:
            with open(path, encoding="utf-8") as f:
                text, changed = locales.comment_out(f.read(), name)
            if changed:
                with open(path + ".tmp", "w", encoding="utf-8") as f:
                    f.write(text)
                os.chmod(path + ".tmp", 0o644)
                os.replace(path + ".tmp", path)
        except OSError as e:
            return 1, ["%s: %s" % (locales.LOCALE_GEN, e)]
        arch = locales.archive_name(name)
        folder = os.path.join(self.root + locales.ARCHIVE_DIR, arch)
        if os.path.isdir(folder) and os.path.dirname(folder) == self.root + locales.ARCHIVE_DIR:
            import shutil
            shutil.rmtree(folder)                         # a --no-archive system: one folder per locale
            return 0, ["removed %s" % folder]
        return self._tool(job, ["localedef", "--delete-from-archive", arch])

    # ---------------------------------------------------------------- InstallResolve (helper 1.3)
    def _stage_resolve_run(self, path, sha, caller_uid):
        path = names.check_resolve_path(path)
        fd = debfile.open_as_caller(path, caller_uid)
        dest_dir = os.path.join(self.state_dir, "staging")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise debfile.Refused("not a regular file")
            if st.st_size > names.MAX_RESOLVE_RUN_BYTES:
                raise debfile.Refused("the installer file is too large")
            os.makedirs(dest_dir, mode=0o700, exist_ok=True)
            os.chmod(dest_dir, 0o700)
            dest = os.path.join(dest_dir, "%s.run" % sha)
            tmp = dest + ".part"
            h = hashlib.sha256()
            n = 0
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o700)
            try:
                try:
                    while True:
                        b = os.read(fd, 1 << 20)
                        if not b:
                            break
                        n += len(b)
                        if n > names.MAX_RESOLVE_RUN_BYTES:
                            raise debfile.Refused("the installer file is too large")
                        h.update(b)
                        debfile.write_all(out, b)
                finally:
                    os.close(out)
                if h.hexdigest() != sha:
                    raise debfile.Refused("the installer changed after it was extracted (its checksum differs)")
                os.chmod(tmp, 0o700)
                os.replace(tmp, dest)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            return dest
        finally:
            os.close(fd)

    def _open_dir_nofollow(self, parts):
        """Walk directory components from self.root (or '/') with O_DIRECTORY|O_NOFOLLOW.
        Returns open dir_fd, None if missing, or raises Failure('Invalid', ...) if any component is a symlink."""
        base = self.root if self.root else "/"
        dflags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            cur = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except FileNotFoundError:
            return None
        try:
            for part in parts:
                try:
                    nxt = os.open(part, dflags, dir_fd=cur)
                except FileNotFoundError:
                    os.close(cur)
                    return None
                except OSError as e:
                    os.close(cur)
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise Failure("Invalid", "refusing to traverse symlink at /%s" % "/".join(parts))
                    raise
                os.close(cur)
                cur = nxt
            return cur
        except BaseException:
            try:
                os.close(cur)
            except OSError:
                pass
            raise

    def _disable_resolve_libs(self):
        prefixes = ("libglib-2.0.so", "libgio-2.0.so", "libgmodule-2.0.so", "libgobject-2.0.so")
        moved = []
        libs_fd = self._open_dir_nofollow(("opt", "resolve", "libs"))
        if libs_fd is None:
            return moved
        dis_fd = None
        try:
            entries = sorted(os.listdir(libs_fd))
            hits = []
            for name in entries:
                if not any(name.startswith(p) for p in prefixes):
                    continue
                try:
                    st = os.lstat(name, dir_fd=libs_fd)
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
                    hits.append(name)
            if hits:
                try:
                    os.mkdir("_disabled", 0o755, dir_fd=libs_fd)
                except FileExistsError:
                    pass
                try:
                    dis_fd = os.open("_disabled", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                     dir_fd=libs_fd)
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise Failure("Invalid", "refusing to use symlink at /opt/resolve/libs/_disabled")
                    raise
                for name in hits:
                    os.rename(name, name, src_dir_fd=libs_fd, dst_dir_fd=dis_fd)
                    moved.append(name)
            return moved
        finally:
            if dis_fd is not None:
                os.close(dis_fd)
            os.close(libs_fd)

    def _fix_resolve_desktop(self):
        apps_fd = self._open_dir_nofollow(("usr", "share", "applications"))
        if apps_fd is None:
            return False, None
        apps_dir = self.root + "/usr/share/applications"
        hidpi_vars = ("QT_AUTO_SCREEN_SCALE_FACTOR", "QT_DEVICE_PIXEL_RATIO", "QT_SCALE_FACTOR",
                      "QT_ENABLE_HIGHDPI_SCALING")

        def read_desktop_nofollow(fname, strict_symlink):
            try:
                fd = os.open(fname, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=apps_fd)
            except FileNotFoundError:
                return None
            except OSError as e:
                if e.errno == errno.ELOOP:
                    if strict_symlink:
                        raise Failure("Invalid", "refusing to modify symlink desktop entry %s" % fname)
                    return None
                return None
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_size > 256 * 1024:
                    return None
                with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as f:
                    fd = None
                    return f.read()
            finally:
                if fd is not None:
                    os.close(fd)

        def exec_refs_resolve(text):
            in_entry = False
            for raw in text.splitlines():
                s = raw.strip()
                if s.startswith("[") and s.endswith("]"):
                    in_entry = (s == "[Desktop Entry]")
                elif in_entry and "=" in raw and not s.startswith("#"):
                    k, v = raw.split("=", 1)
                    if k.strip() == "Exec" and "/opt/resolve/bin/resolve" in v:
                        return True
            return False

        try:
            fname = "com.blackmagicdesign.resolve.desktop"
            content = read_desktop_nofollow(fname, strict_symlink=True)
            if content is None:
                fname = None
                for cand in sorted(os.listdir(apps_fd)):
                    low = cand.lower()
                    if low.endswith(".desktop") and "resolve" in low:
                        txt = read_desktop_nofollow(cand, strict_symlink=False)
                        if txt is not None and exec_refs_resolve(txt):
                            fname, content = cand, txt
                            break
            if fname is None or content is None:
                return False, None
            out = []
            in_entry = False
            seen_entry = False
            has_wm = False
            changed = False
            for line in content.splitlines():
                s = line.strip()
                if s.startswith("[") and s.endswith("]"):
                    if in_entry and not has_wm:
                        out.append("StartupWMClass=resolve")
                        has_wm = True
                        changed = True
                    in_entry = (s == "[Desktop Entry]")
                    if in_entry:
                        seen_entry = True
                    out.append(line)
                    continue
                if in_entry and "=" in line and not s.startswith("#"):
                    k, v = line.split("=", 1)
                    ks, vs = k.strip(), v.strip()
                    if ks == "StartupWMClass":
                        has_wm = True
                        if vs != "resolve":
                            out.append("StartupWMClass=resolve")
                            changed = True
                        else:
                            out.append(line)
                        continue
                    if ks == "Exec" and not any(hv in vs for hv in hidpi_vars) and vs.startswith("/opt/resolve/bin/resolve"):
                        out.append("Exec=env QT_AUTO_SCREEN_SCALE_FACTOR=1 " + vs)
                        changed = True
                        continue
                out.append(line)
            if in_entry and not has_wm:
                out.append("StartupWMClass=resolve")
                changed = True
            full_path = os.path.join(apps_dir, fname)
            if seen_entry and changed:
                write_file(fname, "\n".join(out) + "\n", mode=0o644, dir_fd=apps_fd)
            return changed, full_path
        finally:
            os.close(apps_fd)

    def install_resolve(self, sender, req, uid, pid):
        job = Job(req["token"], sender, "install-resolve", uid)
        self._claim(job, sender, ACTION_CHANGE, uid, pid, req)
        staged = None
        try:
            if job.cancelled:
                return self._result(job, None, [], "cancelled before anything ran")
            self.progress(job, "check", 5, "Verifying DaVinci Resolve installer...")
            try:
                staged = self._stage_resolve_run(req["installer"], req["sha256"], uid)
            except (names.Invalid, debfile.Refused) as e:
                raise Failure("Invalid", str(e))
            env = dict(self.env)
            env["SKIP_PACKAGE_CHECK"] = "1"
            if self.root:
                env["NFUA_INSTALL_ROOT"] = self.root
            tail = []
            with job.lock:
                if job.cancelled:
                    return self._result(job, None, [], "cancelled before anything ran")
                job.phase = "install"
                job.touched = True
                try:
                    proc = subprocess.Popen(
                        [staged, "-i", "-y"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        errors="replace",
                        env=env,
                        cwd="/",
                        start_new_session=True,
                    )
                except OSError as e:
                    raise Failure("Failed", "DaVinci Resolve installer could not be started: %s" % e)
                job.proc = proc
            self.progress(job, "install", 20, "Running Blackmagic Design installer...")
            self.emit("Output", (job.token, "Running %s (SKIP_PACKAGE_CHECK=1 -i -y)..." %
                                 os.path.basename(req["installer"])), "(ss)")
            try:
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    if line:
                        tail = (tail + [line])[-TAIL:]
                        self.emit("Output", (job.token, line[:2000]), "(ss)")
                rc = proc.wait()
            finally:
                try:
                    if proc.stdout:
                        proc.stdout.close()
                except OSError:
                    pass
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                        proc.wait(timeout=10)
                    except Exception:
                        pass
            if rc != 0:
                self.progress(job, "done", 100, "Installer ended with code %d" % rc)
                self.log(uid, pid, "InstallResolve", {"installer": os.path.basename(req["installer"])}, "rc=%d" % rc)
                return self._result(job, rc, tail)
            self.progress(job, "install", 85, "Applying Ubuntu 26.04 library compatibility fix...")
            moved = self._disable_resolve_libs()
            if moved:
                self.emit("Output", (job.token, "Moved conflicting libraries to /opt/resolve/libs/_disabled/: %s" %
                                     ", ".join(moved)), "(ss)")
            else:
                self.emit("Output", (job.token, "No conflicting bundled GLib/GIO libraries needed disabling."), "(ss)")
            self.progress(job, "install", 95, "Checking DaVinci Resolve desktop entry...")
            desk_changed, desk_path = self._fix_resolve_desktop()
            if desk_changed:
                self.emit("Output", (job.token, "Updated desktop entry (StartupWMClass=resolve & HiDPI check): %s" %
                                     desk_path), "(ss)")
            self.progress(job, "done", 100, "DaVinci Resolve installed")
            self.log(uid, pid, "InstallResolve", {"installer": os.path.basename(req["installer"]),
                                                  "disabled_libs": len(moved)}, "rc=0")
            res = self._result(job, 0, tail)
            res["disabled_libs"] = moved
            res["desktop_updated"] = desk_changed
            res["desktop_path"] = desk_path
            return res
        finally:
            debfile.unstage(os.path.join(self.state_dir, "staging"), staged)
            self._end()

    # ---------------------------------------------------------------- SetAuto
    def set_auto(self, sender, req, uid, pid):
        job = Job(req["token"], sender, "auto", uid)
        try:
            cfg = autocfg.check(req["settings"], autocfg.load(self.root))
        except autocfg.Invalid as e:
            raise Failure("Invalid", str(e))
        if not autocfg.timer_installed(self.root):
            raise Failure("Failed", "the timer nfua-update.timer is not installed; install App Installer's system "
                                    "part again")
        self._authorize(job, sender, ACTION_AUTO, uid, pid, req)
        with self.auto_lock:                              # one SetAuto at a time: no torn files, no lost change
            try:                                          # on top of what is saved NOW (another call may have won)
                cfg = autocfg.check(req["settings"], autocfg.load(self.root))
            except autocfg.Invalid as e:
                raise Failure("Invalid", str(e))
            for path, text in ((autocfg.CONF, json.dumps(cfg, indent=1) + "\n"),
                               (autocfg.DROPIN, autocfg.dropin_text(cfg))):
                write_file(self.root + path, text)
            rcs = [self._systemctl(["daemon-reload"]),
                   self._systemctl(["enable" if cfg["enabled"] else "disable", "--now", autocfg.TIMER])]
        self.log(uid, pid, "SetAuto", cfg, "rc=%s" % rcs)
        ok = all(r == 0 for r in rcs)
        return {"ok": ok, "rc": max(rcs), "op": "auto", "settings": cfg, "enabled": cfg["enabled"],
                "cancelled": False, "phase": "done", "tail": [], "note": "" if ok else "systemctl failed"}

    def _systemctl(self, args):
        try:
            return subprocess.run(["systemctl"] + args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, env=self.env, timeout=120).returncode
        except (OSError, subprocess.TimeoutExpired):
            return 1

    def _remove_broken(self, job, plan, uid, pid, declined=False):
        """After a declined licence: the NEW packages of this job are removed again, so nothing half-installed
        or useless stays (a package may refuse to set up, or install a stub without what it was for). Only this
        job's new packages; with them their new dependencies when that removes nothing else."""
        inst = aptread.installed()
        new = [n for n in aptplan.names(plan["install"]) if n in inst and not names.critical([n])]
        broken = [n for n in new if inst[n]["status"] != "installed"] or (new if declined else [])
        if not broken:
            return []
        # its new dependencies go too, when removing them takes nothing else with them (back to before the job)
        sim = aptplan.simulate({"op": "remove", "packages": new, "accept": {"remove": [], "downgrade": []}},
                               base_env=self.env)
        if not (sim["ok"] and set(aptplan.names(sim["remove"])) <= set(new)):
            new = broken
        req = {"op": "remove", "packages": new, "accept": {"remove": new, "downgrade": []}}
        job.debconf, job.cancelled, job.touched = None, False, False
        res = self._execute(job, req, None, uid, pid)
        self.log(uid, pid, "Run", {"op": "remove", "packages": new}, "declined licence clean-up rc=%s" % res["rc"])
        return new if res["ok"] else []

    def _components(self, job, comps, uid, pid):
        """Turn on parts of the distribution's archive (the user's click, one step of an install), keep a copy of
        every source file changed, then read the package lists again."""
        changed = []                                      # [(path, old text)]: put back when anything fails
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            for path, text in aptread._source_files(self.root):
                new = text
                for c in comps:
                    new, ch = aptread.add_component(new, c, path.endswith(".sources"))
                if new != text:
                    keep = os.path.join(self.state_dir, "sources-backup")
                    os.makedirs(keep, mode=0o755, exist_ok=True)
                    with open(os.path.join(keep, "%s.%s" % (os.path.basename(path), stamp)), "w",
                              encoding="utf-8") as f:
                        f.write(text)
                    changed.append((path, text))
                    write_file(path, new)
            shown = [p[len(self.root):] if self.root else p for p, _t in changed]
            self.log(uid, pid, "Run", {"components": comps}, "sources changed: %s" % (", ".join(shown) or "none"))
            if not changed and not set(comps) <= aptread.components(self.root):
                raise Failure("Failed", "the distribution's archive was not found in the package sources, so %s "
                                        "could not be turned on" % ", ".join(comps))
            res = self._execute(job, {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}},
                                None, uid, pid)
            if not res["ok"]:
                raise Failure("Failed", "the package lists could not be read again after turning on %s (apt-get "
                              "exit %s); the package sources were put back as they were" % (", ".join(comps),
                                                                                             res["rc"]))
        except BaseException:
            back = self._sources_back(changed)
            self.log(uid, pid, "Run", {"components": comps}, "sources put back: %s" % (", ".join(back) or "none"))
            raise
        job.cancelled, job.touched = False, False

    def _ensure_i386(self, job, req, uid, pid):
        """Enable i386 foreign architecture and refresh apt lists when installing steam-installer or wine*."""
        try:
            r = subprocess.run(["dpkg", "--print-foreign-architectures"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env,
                               timeout=30, cwd="/")
        except (OSError, subprocess.SubprocessError) as e:
            raise Failure("Failed", "could not check package architectures: %s" % e)
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip()
            raise Failure("Failed", "could not check package architectures (dpkg exit %s%s)" %
                          (r.returncode, ": " + err if err else ""))
        arches = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
        if "i386" in arches:
            return None
        self.progress(job, "check", 0, "Enabling 32-bit (i386) package support")
        try:
            add = subprocess.run(["dpkg", "--add-architecture", "i386"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.env,
                                 timeout=60, cwd="/")
        except (OSError, subprocess.SubprocessError) as e:
            raise Failure("Failed", "could not enable 32-bit (i386) support: %s" % e)
        for line in (add.stdout or "").splitlines()[-20:]:
            self.emit("Output", (job.token, line[:2000]), "(ss)")
        self.log(uid, pid, "Run", {"op": "add-architecture", "arch": "i386"}, "rc=%s" % add.returncode)
        if add.returncode != 0:
            raise Failure("Failed", "could not enable 32-bit (i386) support (dpkg exit %s)" % add.returncode)
        res = self._execute(job, {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}},
                            None, uid, pid)
        if res.get("cancelled") or job.cancelled:
            res.pop("_diag", None)
            return res
        if not res["ok"]:
            if _partial_refresh_ok(res, self.root):
                msg = "Warning: an optional repository could not be refreshed; continuing with available package lists."
                self.log(uid, pid, "Run", {"op": "refresh", "for": "i386"},
                         "warning: optional repository failed (rc=%s)" % res["rc"])
                self.emit("Output", (job.token, msg), "(ss)")
            else:
                raise Failure("Failed", "the package lists could not be updated after enabling i386 (apt-get exit %s)"
                              % res["rc"])
        job.cancelled, job.touched = False, False
        return {"refreshed": True}

    def _refresh_catalog(self, job, uid, pid):
        """Run apt-get update once when package lists are empty/stale or a candidate is missing."""
        self.progress(job, "check", 0, "Refreshing package catalog...")
        res = self._execute(job, {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}},
                            None, uid, pid)
        if res.get("cancelled") or job.cancelled:
            res.pop("_diag", None)
            return res
        if not res["ok"]:
            if _partial_refresh_ok(res, self.root):
                msg = "Warning: an optional repository could not be refreshed; continuing with available package lists."
                self.log(uid, pid, "Run", {"op": "refresh"},
                         "warning: optional repository failed (rc=%s); continuing" % res["rc"])
                self.emit("Output", (job.token, msg), "(ss)")
                self.progress(job, "check", 100, "Continuing with available package lists")
            else:
                raise Failure("Failed", "the package catalog could not be refreshed (apt-get exit %s)" % res["rc"])
        job.cancelled, job.touched = False, False
        return None

    def _sources_back(self, changed):
        """The package sources files as they were before _components changed them (newest change last)."""
        back = []
        for path, text in reversed(changed):
            try:
                write_file(path, text)
                back.append(path[len(self.root):] if self.root else path)
            except OSError as e:
                self.log("-", "-", "Run", {"source": path}, "could not be put back: %s" % e)
        return back

    def _expect(self, res, ex, uid, pid):
        """The files the job had to leave behind (e.g. fonts a package downloads while it is set up)."""
        import fnmatch
        folder = self.root + ex["folder"]
        try:
            found = [n for n in os.listdir(folder) if fnmatch.fnmatch(n, ex["glob"])]
        except OSError:
            found = []
        res["expect"] = {"folder": ex["folder"], "found": len(found), "min": ex["min"]}
        if len(found) < ex["min"]:
            res["ok"] = False
            res["expect_failed"] = True
            res["note"] = ("The package was set up, but its files did not arrive (%d of at least %d in %s): its "
                           "download failed." % (len(found), ex["min"], ex["folder"]))
            self.log(uid, pid, "Run", ex, "expected files missing: %d of %d" % (len(found), ex["min"]))

    def _result(self, job, rc, tail, note=""):
        return {"ok": rc == 0 and not job.cancelled, "rc": rc, "op": job.op, "cancelled": job.cancelled,
                "phase": job.phase, "tail": tail[-TAIL:], "note": note}

    def _execute(self, job, req, staged, uid, pid):
        rfd, wfd = os.pipe()
        argv = aptplan.command(req, simulate=False, deb_path=staged, status_fd=wfd)
        phase = "download"
        self.progress(job, phase, 0, "Downloading" if req["op"] != "refresh" else "Checking for updates")
        with job.lock:
            if job.cancelled:
                os.close(rfd)
                os.close(wfd)
                return self._result(job, None, [], "cancelled before anything ran")
            try:
                env = aptplan.env(self.env)
                for k in ("NFUA_RESTORE_TYPE", "NFUA_RESTORE_DESCRIPTION", "NFUA_RESTORE_SKIP"):
                    env.pop(k, None)
                if job.restore is not None and req["op"] != "refresh":   # nfua-restore's apt hook labels its point
                    rtype, rdesc, rskip = job.restore
                    env["NFUA_RESTORE_DESCRIPTION"] = rdesc
                    if rtype:
                        env["NFUA_RESTORE_TYPE"] = rtype
                    if rskip:
                        env["NFUA_RESTORE_SKIP"] = "1"
                if job.debconf is not None:               # the package's questions come to the user
                    env.update({"DEBIAN_FRONTEND": "passthrough", "DEBCONF_PIPE": job.debconf.path})
                job.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, pass_fds=(wfd,), env=env,
                                            start_new_session=True, cwd="/")
            except OSError as e:
                os.close(rfd)
                os.close(wfd)
                raise Failure("Failed", "apt-get could not be started: %s" % e)
        os.close(wfd)
        status = threading.Thread(target=self._status_reader, args=(job, rfd), daemon=True)
        status.start()
        job.active = time.monotonic()
        started = job.active
        beat = threading.Thread(target=self._heartbeat, args=(job, started), daemon=True)
        beat.start()
        tail = []
        diag = []
        for raw in iter(job.proc.stdout.readline, b""):
            job.active = time.monotonic()
            line = raw.decode("utf-8", "replace").rstrip("\n")
            tail.append(line)
            del tail[:-400]
            if req["op"] == "refresh" and (line.startswith(("Err:", "E:", "W:", " ")) or
                                           _INTEGRITY_OR_TLS_ERR.search(line)):
                diag.append(line)
                del diag[:-400]
            self.emit("Output", (job.token, line[:2000]), "(ss)")
        rc = job.proc.wait()
        status.join(10)
        self.progress(job, "done", 100, "Finished" if rc == 0 else "Ended with code %d" % rc)
        res = self._result(job, rc, tail)
        if req["op"] == "refresh":
            res["_diag"] = diag
        self.log(uid, pid, "Run", {"op": req["op"], "packages": req["packages"]},
                 "rc=%s%s" % (rc, " cancelled" if job.cancelled else ""))
        return res

    def _heartbeat(self, job, started):
        """Never a silent wait: "Still working" when apt has said nothing for a while (a package downloading
        data while it is set up, a slow mirror)."""
        proc = job.proc
        while proc is not None and proc.poll() is None:
            time.sleep(min(1.0, self.heartbeat / 3.0))
            quiet = time.monotonic() - getattr(job, "active", started)
            if quiet >= self.heartbeat and proc.poll() is None:
                mins = int((time.monotonic() - started) // 60)
                ph = job.phase if job.phase in ("download", "install") else "install"
                self.emit("Progress", (job.token, ph, 0.0, "Still working: a package is downloading or setting up "
                                       "(%s so far)" % ("%d min" % mins if mins else "under a minute")), "(ssds)")
                job.active = time.monotonic()

    def _status_reader(self, job, fd):
        with os.fdopen(fd, "rb") as f:
            for raw in f:
                job.active = time.monotonic()
                m = STATUS_LINE.match(raw.decode("utf-8", "replace").rstrip("\n"))
                if not m:
                    continue
                kind, what, pct, text = m.groups()     # what may hold a colon (name:arch)
                try:
                    pct = float(pct)
                except ValueError:
                    pct = 0.0
                if kind == "dlstatus":
                    self.progress(job, "download", pct, text)
                    self.emit("Step", (job.token, "download", "", pct, text[:300]), "(sssds)")
                elif kind == "pmstatus":
                    with job.lock:
                        job.phase = "install"
                        job.touched = True
                    self.progress(job, "install", pct, text)
                    pkg = what.split(":", 1)[0] if names.valid_package(what.split(":", 1)[0]) else ""
                    self.emit("Step", (job.token, "install", pkg, pct, text[:300]), "(sssds)")
                elif kind == "pmerror":
                    self.emit("Output", (job.token, "error: %s" % text), "(ss)")

    def idle_check(self):
        if self.busy == 0 and self.job is None and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


# ---------------------------------------------------------------------------- automatic updates (the timer)
def nm_metered():
    """NetworkManager says the connection is metered (yes or guessed yes); False without NetworkManager."""
    try:
        from gi.repository import Gio, GLib
        c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        r = c.call_sync("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
                        "org.freedesktop.DBus.Properties", "Get",
                        GLib.Variant("(ss)", ("org.freedesktop.NetworkManager", "Metered")),
                        GLib.VariantType("(v)"), 0, 5000, None)
        return r.unpack()[0] in (1, 3)
    except Exception:
        return False


def notify_users(title, body, root=""):
    """A desktop notification for every signed-in user with a session bus (runuser + notify-send)."""
    import pwd
    try:
        uids = [int(u) for u in os.listdir(root + "/run/user") if u.isdigit() and int(u) >= 1000]
    except OSError:
        return
    for u in uids:
        busp = "%s/run/user/%d/bus" % (root, u)
        if not os.path.exists(busp):
            continue
        try:
            name = pwd.getpwuid(u).pw_name
            subprocess.run(["runuser", "-u", name, "--", "notify-send", "-a", "App Installer", "-i", "nfua-install",
                            title, body], env={"PATH": SAFE_PATH, "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + busp},
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (KeyError, OSError, subprocess.TimeoutExpired):
            pass


class AutoRun:
    """One run of the timer: skip checks, Check for updates, then notify or install (an update set, revertable
    like a manual one). Never removes or downgrades anything (those wait for the user), never touches holds."""

    def __init__(self, root="", env=None, metered=nm_metered, notify=None, seat=None):
        self.root = root
        self.seat = seat if seat is not None else autocfg.active_seat_uid   # the active seat's user, or None
        self.svc = Service(None, None, root=root, env=env)
        self.metered = metered
        self.notify = notify if notify is not None else (lambda title, body: notify_users(title, body, root))
        self.dir = root + autocfg.STATE_DIR

    def record(self, rec):
        rec.setdefault("time", time.time())
        os.makedirs(self.dir, mode=0o755, exist_ok=True)
        path = os.path.join(self.dir, "runs.jsonl")
        rows = []
        try:
            with open(path, encoding="utf-8") as f:
                rows = [l for l in f if l.strip()][-199:]
        except OSError:
            pass
        rows.append(json.dumps(rec) + "\n")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.writelines(rows)
        os.chmod(path + ".tmp", 0o644)
        os.replace(path + ".tmp", path)
        with open(os.path.join(self.dir, "last.json.tmp"), "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.chmod(os.path.join(self.dir, "last.json.tmp"), 0o644)
        os.replace(os.path.join(self.dir, "last.json.tmp"), os.path.join(self.dir, "last.json"))
        self.svc.log(0, "timer", "AutoRun", "", "%s %s" % (rec.get("result"), rec.get("reason", "")))
        return rec

    def skip_reason(self):
        uid = self.seat()                                 # only the active seat's user holds back a run
        if autocfg.gamemode_on(self.root, uid):
            return "Game Mode is on"
        g = autocfg.game_running(self.root, uid)
        if g:
            return "a game is running (%s)" % g
        if autocfg.on_battery(self.root):
            return "the PC runs on battery"
        if self.metered():
            return "the connection is metered"
        return None

    def run(self):
        cfg = autocfg.load(self.root)
        base = {"what": cfg["what"], "mode": cfg["mode"]}
        if not cfg["enabled"]:
            return self.record(dict(base, result="skipped", reason="automatic updates are off"))
        why = self.skip_reason()
        if why:
            return self.record(dict(base, result="skipped", reason=why))
        job = Job("0" * 32, "timer", "refresh", 0)
        try:
            self.svc._begin(job)
        except Failure:
            return self.record(dict(base, result="skipped", reason="another package job was running"))
        try:
            return self._run(cfg, base, job)
        except Exception as e:                            # recorded, never silent
            return self.record(dict(base, result="failed", reason="%s: %s" % (type(e).__name__, e)))
        finally:
            self.svc._end()

    def _run(self, cfg, base, job):
        svc = self.svc
        empty = {"remove": [], "downgrade": []}
        res = svc._execute(job, {"op": "refresh", "packages": [], "accept": empty}, None, 0, "timer")
        if not res["ok"]:
            if _partial_refresh_ok(res, self.root):
                svc.log(0, "timer", "AutoRun", "", "warning: optional repository failed (rc=%s)" % res["rc"])
            else:
                return self.record(dict(base, result="failed", reason="checking for updates failed (apt-get exit %s)"
                                        % res["rc"], tail=res["tail"][-10:]))
        req = {"op": "update-all", "packages": [], "accept": empty}
        plan = aptplan.simulate(req, base_env=svc.env)
        if cfg["what"] == "security":
            sec = [e["name"].split(":", 1)[0] for e in plan["upgrade"] if e.get("security")]
            if not sec:
                return self.record(dict(base, result="up to date", count=0, waiting=len(plan["upgrade"])))
            req = {"op": "update", "packages": sec, "accept": empty}
            plan = aptplan.simulate(req, base_env=svc.env)
        if not plan["ok"]:
            return self.record(dict(base, result="failed", reason="; ".join(plan["errors"])[:500]))
        rows = plan["upgrade"] + plan["install"]
        count = len(rows)
        sec_n = sum(1 for e in plan["upgrade"] if e.get("security"))
        if not count:
            return self.record(dict(base, result="up to date", count=0))
        names_ = [e["name"].split(":", 1)[0] for e in rows]
        if cfg["mode"] == "notify":
            self.notify("%d update%s ready" % (count, "" if count == 1 else "s"),
                        "%s%sOpen Settings > Update to install them." % (
                            "%d security update%s. " % (sec_n, "" if sec_n == 1 else "s") if sec_n else "",
                            "" if count > 3 else ", ".join(names_) + ". "))
            return self.record(dict(base, result="waiting", count=count, security=sec_n, packages=names_[:200]))
        bad = aptplan.unaccepted(plan, req)
        if bad["remove"] or bad["downgrade"] or plan["held_changed"] or names.critical(aptplan.names(plan["remove"])):
            self.notify("Updates need you", "%d update%s would remove or downgrade packages; nothing was installed. "
                        "Open Settings > Update." % (count, "" if count == 1 else "s"))
            return self.record(dict(base, result="needs you", count=count, unaccepted=bad))
        job.op = req["op"]
        job.restore = ("Update", "Automatic update: %s" % names.restore_label(req["op"], plan, req["packages"])[1]
                       .split(": ", 1)[1], False)
        st = svc._prepare_set(job, plan, req, 0, "automatic")
        res = svc._execute(job, req, None, 0, "timer")
        svc._close_set(st, res, job, hooks_pending=True)
        if res["ok"]:
            self.notify("%d update%s installed" % (count, "" if count == 1 else "s"),
                        "You can undo them in Settings > Update. Some apps may need a restart.")
            return self.record(dict(base, result="installed", count=count, security=sec_n, set=res.get("set"),
                                    packages=names_[:200]))
        self.notify("Automatic update failed", "apt-get ended with code %s. Open Settings > Update." % res["rc"])
        return self.record(dict(base, result="failed", count=count, set=res.get("set"), reason="apt-get exit %s"
                                % res["rc"], tail=res["tail"][-10:]))

    def run_notify(self, now=None):
        """Optional daily update-available notification (Fable I-1): never installs packages, respects
        automation/test markers and skip checks, and notifies at most once per interval_hours."""
        now = time.time() if now is None else float(now)
        base = {"what": "security", "mode": "notify"}
        if not self.root and any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_TEST", "PYTEST_CURRENT_TEST")):
            return dict(base, result="skipped", reason="test session")
        if not self.root and any(os.environ.get(k) for k in names.AGENT_ENV_PREFIXES):
            return dict(base, result="skipped", reason="automation session")
        ncfg = autocfg.load_notify(self.root)
        if not ncfg.get("enabled"):
            return self.record(dict(base, result="skipped", reason="update notifications are off"))
        why = self.skip_reason()
        if why:
            return self.record(dict(base, result="skipped", reason=why))
        state_path = os.path.join(self.dir, "notify-last.json")
        interval = max(1, int(ncfg.get("interval_hours", 24))) * 3600
        try:
            with open(state_path, encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, ValueError):
            prev = {}
        job = Job("0" * 32, "timer", "refresh", 0)
        try:
            self.svc._begin(job)
        except Failure:
            return self.record(dict(base, result="skipped", reason="another package job was running"))
        try:
            empty = {"remove": [], "downgrade": []}
            res = self.svc._execute(job, {"op": "refresh", "packages": [], "accept": empty}, None, 0, "timer")
            if not res["ok"] and not _partial_refresh_ok(res, self.root):
                return self.record(dict(base, result="failed", reason="checking for updates failed (apt-get exit %s)"
                                        % res["rc"], tail=res["tail"][-10:]))
            plan = aptplan.simulate({"op": "update-all", "packages": [], "accept": empty}, base_env=self.svc.env)
            if not plan["ok"]:
                return self.record(dict(base, result="failed", reason="; ".join(plan["errors"])[:500]))
            rows = plan["upgrade"] + plan["install"]
            count = len(rows)
            sec_n = sum(1 for e in plan["upgrade"] if e.get("security"))
            if not count:
                return self.record(dict(base, result="up to date", count=0))
            last_t = float(prev.get("time") or 0)
            if (now - last_t) < interval and prev.get("count") == count and prev.get("security") == sec_n:
                return self.record(dict(base, result="cooldown", count=count, security=sec_n))
            title = "Security updates are available" if sec_n else "Updates are available"
            body = ("%d security update%s (%d total) waiting. Open App Installer > Updates to install." %
                    (sec_n, "" if sec_n == 1 else "s", count) if sec_n else
                    "%d update%s waiting. Open App Installer > Updates to install." %
                    (count, "" if count == 1 else "s"))
            self.notify(title, body)
            write_file(state_path, json.dumps({"time": now, "count": count, "security": sec_n}))
            return self.record(dict(base, result="waiting", count=count, security=sec_n))
        finally:
            self.svc._end()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([], ["--auto-run"], ["--notify-check"]):
        print("usage: nfua-install-helper   (started by the system bus)\n"
              "       nfua-install-helper --auto-run      (started by nfua-update.timer)\n"
              "       nfua-install-helper --notify-check  (optional daily update notice)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-install-helper: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    os.environ["PATH"] = SAFE_PATH
    for k in [k for k in os.environ if k.startswith(("NFUA_", "LD_", "PYTHON", "APT_CONFIG"))]:
        del os.environ[k]
    if argv == ["--auto-run"]:
        AutoRun().run()
        return 0
    if argv == ["--notify-check"]:
        AutoRun().run_notify()
        return 0
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    conn.set_exit_on_close(False)
    svc = Service(conn, PolkitAuthority(conn), on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
