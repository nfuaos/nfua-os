"""The scheduled jobs of this machine, read without root (standard library only).

Sources, each in its own folder of the Task Scheduler Library:
  User timers    systemd timers of the user's manager (`systemctl --user`)
  System timers  systemd timers of the system manager (changes: red warning + polkit)
  Cron           the user's crontab, /etc/crontab and /etc/cron.d (/etc: red warning + polkit)
  At log on      XDG autostart entries (~/.config/autostart, /etc/xdg/autostart; read-only:
                 tuning them is Autoruns Tuner's job)
  NFUA shell     user timers whose command belongs to this shell (an app folder of the shell
                 or its command in ~/.local/bin)
  (root)         the tasks this app created (nfua-task-* with the marker; editable)

Everything is read through the commands `systemctl`, `journalctl` and `crontab`; the folder
in $NFUA_TASKSCHED_BIN replaces them (tests: stand-ins with known tasks; nothing falls back to
the real tools when it is set). Changes (`Changes`, user rule "full control with warnings",
2026-11-16) cover every timer and cron line: user ones directly, system ones through systemctl
(systemd asks polkit) and one small root helper started with systemd-run (polkit again) that
writes or removes one allow-listed file. Each change backs up what it replaces, is refused under
$NFUA_TASKSCHED_READONLY, inside a test harness without the stand-ins and from an agent session
(an agent-session marker variable in this process or a parent), and is written to changes.log with an undo."""

import glob
import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import time

import sched
import wire
import units
from nfua_common import automation

APP = wire.APP
FOLDERS = ("", "NFUA shell", "User timers", "System timers", "Cron", "At log on")
FOLDER_TITLES = {"": "Task Scheduler Library"}

MSG_START = "7d4958e842da4a758f6c1cdc7b36dcc5"      # Starting ...
MSG_DONE = "39f53479d3a045ac8e11786248231fbf"       # Finished ... (JOB_RESULT=done)
MSG_FAILED = "be02cf6855d2428ba40df7e9d022f03d"     # Failed to start ... (JOB_RESULT=failed)
MSG_EXIT = "98e322203f7a4ed290d09fe03c09fe15"       # Main process exited, code=, status=
MSG_RESULT = "d9b373ed55a64feb8242e02dbe79a49c"     # Failed with result '...'
MSG_SUCCESS = "7ad2d189f7e94e70a38c781354912448"    # Deactivated successfully
RESULT_IDS = (MSG_START, MSG_DONE, MSG_FAILED, MSG_EXIT, MSG_RESULT, MSG_SUCCESS)

HRESULT_OK = "The operation completed successfully. (0x0)"
HRESULT_RUNNING = "The task is currently running. (0x41301)"
HRESULT_NEVER = "The task has not yet run. (0x41303)"

TIMER_PROPS = ("Id", "Description", "UnitFileState", "ActiveState", "LoadState", "FragmentPath",
               "DropInPaths", "Unit", "NextElapseUSecRealtime", "LastTriggerUSec")
SERVICE_PROPS = ("Id", "Description", "ActiveState", "SubState", "Result", "ExecMainStatus",
                 "ExecMainCode", "ExecMainStartTimestamp", "ExecMainExitTimestamp",
                 "FragmentPath", "DropInPaths", "LoadState")


class ChangeRefused(Exception):
    pass


def user_name():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


def home():
    return pwd.getpwuid(os.getuid()).pw_dir if not os.environ.get("HOME") else os.environ["HOME"]


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share")


def unit_dir():
    return os.environ.get("NFUA_TASKSCHED_UNIT_DIR") or os.path.join(config_home(), "systemd", "user")


def app_data():
    """~/.local/share/nfua/tasksched: changes.log, backups/, deleted/."""
    return os.path.join(data_home(), "nfua", wire.FILES)


def log_path():
    return os.path.join(app_data(), "changes.log")


# ------------------------------------------------------------------ tools
class Tools:
    """The commands. $NFUA_TASKSCHED_BIN = a folder of stand-ins that replaces them all."""

    def __init__(self):
        self.bin = os.environ.get("NFUA_TASKSCHED_BIN") or ""

    def path(self, name):
        if self.bin:
            p = os.path.join(self.bin, name)
            if not os.access(p, os.X_OK):
                raise FileNotFoundError("stand-in %s missing in %s" % (name, self.bin))
            return p
        return shutil.which(name) or "/usr/bin/" + name

    def run(self, argv, timeout=15):
        try:
            p = subprocess.run([self.path(argv[0])] + list(argv[1:]), capture_output=True,
                               text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                               env=dict(os.environ, SYSTEMD_PAGER="", SYSTEMD_COLORS="0",
                                        LC_ALL="C.UTF-8"))
            return p.returncode, p.stdout, p.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, "", str(e)

    def systemctl(self, scope, *args, timeout=15):
        return self.run(["systemctl"] + (["--user"] if scope == "user" else []) + list(args),
                        timeout=timeout)

    def journal(self, scope, *args, timeout=15):
        return self.run(["journalctl"] + (["--user"] if scope == "user" else []) +
                        ["--no-pager", "-o", "json"] + list(args), timeout=timeout)

    def guard(self):
        """Raise ChangeRefused when a change must not happen in this process."""
        if os.environ.get("NFUA_TASKSCHED_READONLY"):
            raise ChangeRefused("read-only run ($NFUA_TASKSCHED_READONLY): nothing is changed")
        if os.environ.get("NFUA_COMMON_RESTART_TEST") is not None and not self.bin:
            raise ChangeRefused("test run without the stand-in tools: nothing is changed")
        if not self.bin:
            who = agent_in_chain()
            if who:
                raise ChangeRefused("started from an %s (process %s): Task Scheduler "
                                    "only shows tasks there; start it from the desktop to change one"
                                    % (automation.label(), who))


def agent_in_chain(pid=None, proc="/proc"):
    """The first process (this one or a parent) with an agent-session marker variable, as
    "pid (name)", else None. Fails closed on invalid pid/ppid, loops, deep chains, unreadable
    stat, or unreadable own-uid environ (other-uid parents are skipped when non-root)."""
    if pid is None and automation.in_environ():
        return "%d (this process)" % os.getpid()
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "%s (unverified)" % pid
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 128:
            return "%d (unverified)" % pid
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                data = f.read()
            if automation.env_keys(data):
                try:
                    with open(os.path.join(base, "comm")) as c:
                        cname = c.read().strip()
                except OSError:
                    cname = "?"
                return "%d (%s)" % (pid, cname)
        except OSError:
            if uid == 0:
                return "%d (unreadable)" % pid
            try:
                if os.stat(base).st_uid == uid:
                    return "%d (unreadable)" % pid
            except OSError:
                return "%d (unreadable)" % pid
        try:
            with open(os.path.join(base, "stat")) as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return "%d (unverified)" % pid
        if ppid <= 0:
            return "%d (unverified)" % pid
        pid = ppid
    return None


# ------------------------------------------------------------------ /etc (tests: $NFUA_TASKSCHED_ETC)
def etc_root():
    return os.environ.get("NFUA_TASKSCHED_ETC") or "/etc"


def local_path(path):
    """The file to read for a real /etc path (the stand-in folder in tests)."""
    if path.startswith("/etc/") and etc_root() != "/etc":
        return os.path.join(etc_root(), path[len("/etc/"):])
    return path


def etc_path(local):
    """The real /etc path of a file read from etc_root() (tests), else the path itself."""
    root = etc_root().rstrip("/")
    if root != "/etc" and local.startswith(root + "/"):
        return "/etc/" + local[len(root) + 1:]
    return local


# ------------------------------------------------------------------ parsing helpers
def parse_show(text):
    """`systemctl show` output of several units -> [dict]."""
    out, cur = [], {}
    for line in text.splitlines():
        if not line.strip():
            if cur:
                out.append(cur)
                cur = {}
            continue
        k, _, v = line.partition("=")
        cur[k] = v
    if cur:
        out.append(cur)
    return out


def unix_ts(v):
    """'@1794775616' (--timestamp=unix) -> float; '' / 'n/a' / 0 -> None."""
    v = (v or "").strip()
    if v.startswith("@"):
        try:
            t = float(v[1:])
            return t if t > 0 else None
        except ValueError:
            return None
    return None


def usec(v):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v / 1e6 if v > 0 else None


def result_text(code, result=None):
    """The Last Run Result column from an exit status and systemd's result word."""
    if code is None and not result:
        return ""
    if result in (None, "", "success", "done") and (code in (None, 0)):
        return HRESULT_OK
    if result in ("timeout",):
        return "The task was terminated: it ran longer than allowed. (0x41306)"
    if result in ("signal", "core-dump", "watchdog"):
        return "The task was ended by a signal%s. (0x41306)" % (" %s" % code if code else "")
    if result == "start-limit-hit":
        return "The task was started too often. (0x800710E0)"
    if result in ("resources", "exec-condition", "condition"):
        return "The task's conditions were not met (%s). (0x8004131F)" % result
    if code:
        return "Exit code %d. (0x%x)" % (code, code)
    return "Failed (%s). (0x1)" % (result or "error")


# ------------------------------------------------------------------ the task
class Task:
    def __init__(self, **kw):
        self.id = ""
        self.name = ""
        self.folder = ""
        self.kind = ""            # timer | cron | logon
        self.scope = "user"       # user | system
        self.status = "Ready"     # Ready | Running | Disabled
        self.enabled = True
        self.running = False
        self.triggers = []        # [(text, raw)]
        self.next_run = None
        self.last_run = None
        self.last_code = None
        self.last_result = ""     # text of the Last Run Result column
        self.author = ""
        self.created = None
        self.description = ""
        self.actions = []         # [{"program", "arguments", "start_in"}]
        self.settings = {}        # what systemd really has (persistent, random_delay, timeout, ac_power)
        self.owned = False
        self.spec = None          # own tasks: the task JSON
        self.unit = ""            # timer unit (or cron line / desktop file)
        self.service = ""
        self.paths = []           # files behind the task
        self.raw = ""             # the raw source (unit file texts, cron line, desktop entry)
        self.ops = set()          # run end enable disable delete edit change revert export autoruns
        self.note = ""
        self.admin = False        # a change needs root: red warning + polkit
        self.fragment = ""        # the timer's unit file
        self.ours = []            # this app's drop-ins (90-nfua-tasksched.conf) of a timer not created here
        self.cron = None          # cron lines: {"file" (local), "etc" (real /etc path or ""), "line", "text", "system"}
        self.exec_count = 0       # ExecStart lines of the service
        self.__dict__.update(kw)

    @property
    def location(self):
        return "\\" + self.folder if self.folder else "\\"

    @property
    def trigger_text(self):
        return sched.triggers_summary(self.triggers)

    def as_json(self):
        return {"id": self.id, "name": self.name, "folder": self.folder or "Task Scheduler Library",
                "location": self.location, "kind": self.kind, "scope": self.scope,
                "status": self.status, "enabled": self.enabled, "running": self.running,
                "triggers": [{"text": t, "raw": r} for t, r in self.triggers],
                "next_run": self.next_run, "last_run": self.last_run,
                "last_result_code": self.last_code, "last_result": self.last_result,
                "author": self.author, "created": self.created, "description": self.description,
                "actions": self.actions, "settings": self.settings, "owned": self.owned,
                "unit": self.unit, "service": self.service, "paths": self.paths,
                "allowed": sorted(self.ops), "note": self.note}


class Snapshot:
    def __init__(self, tasks, errors, took):
        self.tasks = tasks
        self.errors = errors
        self.took = took
        self.at = time.time()

    def by_folder(self):
        out = {f: [] for f in FOLDERS}
        for t in self.tasks:
            out.setdefault(t.folder, []).append(t)
        for v in out.values():
            v.sort(key=lambda t: t.name.lower())
        return out

    def counts(self):
        bf = self.by_folder()
        return {(f or "Task Scheduler Library"): len(bf.get(f, [])) for f in FOLDERS}

    def get(self, tid):
        for t in self.tasks:
            if t.id == tid:
                return t
        return None

    def next_wake(self):
        """The earliest next run in the future (for one single-shot refresh), or None."""
        now = time.time()
        times = [t.next_run for t in self.tasks if t.next_run and t.next_run > now and t.kind == "timer"]
        return min(times) if times else None


def active_order(tasks):
    """The Active Tasks order: next run time, ties by name (case-insensitive, then exact),
    tasks without a next run last. Stable for equal times whatever the clock says."""
    return sorted(tasks, key=lambda t: (t.next_run is None, t.next_run or 0, t.name.lower(), t.name))


# ------------------------------------------------------------------ timers
def _read(path):
    try:
        with open(local_path(path), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _exec_actions(svc_sections):
    out = []
    s = svc_sections.get("Service", {})
    wd = (s.get("WorkingDirectory") or [""])[-1].lstrip("-!")
    for line in s.get("ExecStart", []):
        line = line.lstrip("@-:+!")
        try:
            words = shlex.split(line.replace("$$", "\0D").replace("%%", "\0P"))
        except ValueError:
            words = line.split()
        words = [w.replace("\0D", "$").replace("\0P", "%") for w in words]
        if not words:
            continue
        out.append({"program": words[0], "arguments": " ".join(shlex.quote(w) for w in words[1:]),
                    "start_in": "" if wd in ("", "%h", "~") else wd})
    return out


# the folder that holds this shell's apps side by side (this app's parent folder)
SHELL_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
def _shell_marks():
    """What a command of this shell's own programs contains: an app's folder next to this one or
    its command in ~/.local/bin, new and old names (the shell's transition table)."""
    out = []
    for n in wire.shell_names():
        out += [SHELL_ROOT + "/" + n + "/", "/.local/bin/" + n + " ", "/.local/bin/" + n + "\n"]
    return tuple(out)


SHELL_MARKS = _shell_marks()


def _is_shell_job(actions):
    return any(any(m in (a["program"] + " " + a["arguments"] + "\n") for m in SHELL_MARKS) for a in actions)


def read_timers(tools, scope, errors, journal_cache=None):
    rc, out, err = tools.systemctl(scope, "list-unit-files", "--type=timer", "--no-pager", "-o", "json")
    if rc != 0:
        errors.append("%s timers: %s" % (scope, (err or out).strip()[:200]))
        return []
    try:
        files = json.loads(out or "[]")
    except ValueError:
        files = []
    names = [f["unit_file"] for f in files if "@" not in f.get("unit_file", "")
             and f.get("unit_file", "").endswith(".timer")]
    states = {f["unit_file"]: f.get("state", "") for f in files}
    # user unit files the manager has not read yet (written but no daemon-reload): shown too
    if scope == "user":
        for p in sorted(glob.glob(os.path.join(unit_dir(), "*.timer"))):
            n = os.path.basename(p)
            if n not in names and "@" not in n:
                names.append(n)
                states[n] = "not loaded"
    if not names:
        return []
    rc, out, _ = tools.systemctl(scope, "list-timers", "--all", "--no-pager", "-o", "json")
    listed = {}
    if rc == 0:
        try:
            for x in json.loads(out or "[]"):
                listed[x.get("unit")] = x
        except ValueError:
            pass
    rc, out, err = tools.systemctl(scope, "show", "--timestamp=unix", "-p", ",".join(TIMER_PROPS),
                                   "--no-pager", *names)
    shows = {d.get("Id"): d for d in parse_show(out)} if rc == 0 else {}
    if rc != 0:
        errors.append("%s timers show: %s" % (scope, err.strip()[:200]))
    services = {}
    for n in names:
        d = shows.get(n, {})
        services[n] = d.get("Unit") or n[:-6] + ".service"
    svc_names = sorted(set(services.values()))
    rc, out, _ = tools.systemctl(scope, "show", "--timestamp=unix", "-p", ",".join(SERVICE_PROPS),
                                 "--no-pager", *svc_names)
    svc_show = {d.get("Id"): d for d in parse_show(out)} if rc == 0 else {}
    me = user_name()
    tasks = []
    for n in names:
        d = shows.get(n, {})
        svc = services[n]
        sd = svc_show.get(svc, {})
        tpath = d.get("FragmentPath") or (os.path.join(unit_dir(), n) if scope == "user" else "")
        spath = sd.get("FragmentPath") or (os.path.join(unit_dir(), svc) if scope == "user" else "")
        ttext = _read(tpath) if tpath else ""
        stext = _read(spath) if spath else ""
        tdrop = [p for p in (d.get("DropInPaths") or "").split() if p]
        sdrop = [p for p in (sd.get("DropInPaths") or "").split() if p]
        tsec = units.merge(units.parse(ttext), *[units.parse(_read(p), keep_reset=True) for p in tdrop])
        ssec = units.merge(units.parse(stext), *[units.parse(_read(p), keep_reset=True) for p in sdrop])
        timer = tsec.get("Timer", {})
        actions = _exec_actions(ssec)
        own = (scope == "user" and units.is_own_file(tpath) and os.path.dirname(tpath) == unit_dir())
        spec = units.read_spec(ttext) if own else None
        if own and spec is None:
            own = False
        t = Task(id="%s:%s" % (scope, n), kind="timer", scope=scope, unit=n, service=svc,
                 paths=[p for p in [tpath, spath] + tdrop + sdrop if p])
        t.name = (spec or {}).get("name") or n[:-6]
        t.description = (spec or {}).get("description") or d.get("Description") or \
            ((tsec.get("Unit", {}).get("Description") or [""])[-1])
        t.owned = own
        t.spec = spec
        t.triggers = sched.timer_triggers(timer, user=(scope == "user"))
        t.actions = actions
        t.raw = "# %s\n%s\n# %s\n%s" % (tpath, ttext.rstrip(), spath, stext.rstrip())
        state = d.get("UnitFileState") or states.get(n, "")
        active = d.get("ActiveState") == "active"
        t.enabled = active or state in ("enabled", "enabled-runtime", "linked", "linked-runtime")
        if state == "not loaded":
            t.note = "The unit files exist but the user manager has not read them yet."
            t.enabled = False
        rd = sched.parse_span((timer.get("RandomizedDelaySec") or [""])[-1])
        to = (ssec.get("Service", {}).get("TimeoutStartSec") or [""])[-1]
        t.settings = {
            "persistent": (timer.get("Persistent") or ["false"])[-1].lower() in ("true", "yes", "1", "on"),
            "random_delay": rd or 0,
            "timeout": (None if to in ("", "infinity") else sched.parse_span(to)),
            "ac_power": (ssec.get("Unit", {}).get("ConditionACPower") or ["false"])[-1].lower() in ("true", "yes", "1"),
        }
        lt = listed.get(n) or {}
        t.next_run = usec(lt.get("next")) if lt else unix_ts(d.get("NextElapseUSecRealtime"))
        t.last_run = usec(lt.get("last")) if lt.get("last") else unix_ts(d.get("LastTriggerUSec"))
        sact = sd.get("ActiveState", "")
        t.running = sact in ("activating", "active", "deactivating", "reloading") and \
            sd.get("SubState", "") not in ("exited", "dead")
        started = unix_ts(sd.get("ExecMainStartTimestamp"))
        if t.running:
            t.status = "Running"
            t.last_result = HRESULT_RUNNING
            t.last_code = 0x41301
            if started:
                t.last_run = max(t.last_run or 0, started)
        else:
            t.status = "Ready" if t.enabled else "Disabled"
            if started:
                code = int(sd.get("ExecMainStatus") or 0)
                t.last_code = code
                t.last_result = result_text(code, sd.get("Result"))
                t.last_run = t.last_run or started
            elif t.last_run:
                code, res = last_result_from_journal(tools, scope, svc, journal_cache)
                if code is not None or res:
                    t.last_code = code if code is not None else (0 if res in ("done", "success") else 1)
                    t.last_result = result_text(code, res)
            else:
                t.last_result = HRESULT_NEVER
                t.last_code = 0x41303
        if own:
            t.author = spec.get("author") or me
            t.created = spec.get("created")
        else:
            t.author = me if scope == "user" else _package_owner(tpath)
        if not t.created:
            try:
                t.created = os.stat(tpath).st_mtime
            except OSError:
                pass
        t.fragment = tpath
        t.ours = [p for p in tdrop + sdrop if p.endswith(tuple("/" + d for d in DROPINS))]
        t.exec_count = len((ssec.get("Service", {}).get("ExecStart") or []))
        t.ops = {"run", "end", "enable", "disable", "delete"}
        if own:
            t.ops |= {"edit", "export"}
        else:
            t.ops.add("change")
            if t.ours:
                t.ops.add("revert")
        if scope == "user":
            if own:
                t.folder = "NFUA shell" if _is_shell_job(actions) else ""
            else:
                t.folder = "NFUA shell" if _is_shell_job(actions) else "User timers"
        else:
            t.folder = "System timers"
            t.admin = True
            t.note = t.note or ("System timer: every change asks for your password (polkit) and shows a warning "
                                "first.")
        tasks.append(t)
    return tasks


def _package_owner(path):
    if path.startswith("/usr/lib/") or path.startswith("/lib/"):
        return "System (package)"
    if path.startswith("/etc/"):
        return "Administrator (/etc)"
    return "System"


def last_result_from_journal(tools, scope, service, cache=None):
    """(exit code or None, result word) of the newest finished run of `service` in the
    journal (any boot), or (None, '') when there is none."""
    key = (scope, service)
    if cache is not None and key in cache:
        return cache[key]
    rc, out, _ = tools.journal(scope, "-u", service, "-r", "-n", "60",
                               "--output-fields=MESSAGE_ID,JOB_RESULT,EXIT_STATUS,EXIT_CODE,MESSAGE", timeout=10)
    code, res, word = None, "", ""
    if rc == 0:
        for line in out.splitlines():           # newest first
            try:
                e = json.loads(line)
            except ValueError:
                continue
            mid = e.get("MESSAGE_ID")
            if mid in (MSG_DONE, MSG_FAILED) and not res:
                res = e.get("JOB_RESULT") or ("done" if mid == MSG_DONE else "failed")
            elif mid == MSG_RESULT and res and not word:
                m = re.search(r"result '([^']+)'", e.get("MESSAGE") or "")
                word = m.group(1) if m else ""
            elif mid == MSG_EXIT and res and code is None:
                try:
                    code = int(e.get("EXIT_STATUS") or 0)
                except ValueError:
                    code = None
            elif mid == MSG_START and res:
                break                           # the start of the newest finished run
    if res == "done" and code is None:
        code = 0
    if word and word != "exit-code":
        res = word
    r = (code, res)
    if cache is not None:
        cache[key] = r
    return r


# ------------------------------------------------------------------ cron
DISABLED_TAG = "#nfua-task-disabled# "
# the tag of a line disabled before the rename: "#<old prefix>disabled# " (transition table)
DISABLED_TAGS = (DISABLED_TAG,) + tuple("#%sdisabled# " % p for p in wire.old_task_prefixes())


def _disabled_tag(s):
    """The disabled tag (stripped) that S starts with, or None."""
    return next((t.strip() for t in DISABLED_TAGS if s.startswith(t.strip())), None)


CRON_FILE = re.compile(r"^/etc/(crontab|cron\.d/[A-Za-z0-9_-]+)$")


def _cron_lines(text, system):
    """[(line_no, schedule, user, command, enabled)] of a crontab (lines this app disabled are
    comments starting with DISABLED_TAG and come back as enabled=False)."""
    out = []
    for i, line in enumerate((text or "").splitlines(), 1):
        s = line.strip()
        enabled = True
        tag = _disabled_tag(s)
        if tag:
            s = s[len(tag):].strip()
            enabled = False
        if not s or s.startswith("#"):
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*=", s):
            continue
        if s.startswith("@"):
            parts = s.split(None, 2 if system else 1)
            if len(parts) < (3 if system else 2):
                continue
            sched_, rest = parts[0], parts[1:]
        else:
            parts = s.split(None, 6 if system else 5)
            if len(parts) < (7 if system else 6):
                continue
            sched_, rest = " ".join(parts[:5]), parts[5:]
        user = rest[0] if system else None
        cmd = rest[-1]
        out.append((i, sched_, user, cmd, enabled))
    return out


def read_cron(tools, errors):
    tasks = []
    me = user_name()
    sources = []
    has_crontab = (os.access(os.path.join(tools.bin, "crontab"), os.X_OK)
                   if getattr(tools, "bin", "") else shutil.which("crontab") is not None)
    if has_crontab:
        rc, out, err = tools.run(["crontab", "-l"])
        if rc == 0:
            sources.append(("crontab of " + me, out, False, "crontab -l"))
        elif "no crontab" not in (err or "").lower():
            errors.append("crontab: " + (err or "").strip()[:200])
    root = etc_root()
    for p in [os.path.join(root, "crontab")] + sorted(glob.glob(os.path.join(root, "cron.d", "*"))):
        if os.path.isfile(p) and not os.path.basename(p).startswith(".") and \
                not p.endswith((".dpkg-old", ".dpkg-dist", "~")):
            sources.append((p, _read(p), True, p))
    last = _cron_last_runs(tools)
    for label, text, system, where in sources:
        lines = text.splitlines()
        real = etc_path(where) if system else ""
        for no, spec, user, cmd, enabled in _cron_lines(text, system):
            base = cron_name(cmd)
            name = "%s (%s, line %d)" % (base, os.path.basename(where) if system else "crontab", no)
            t = Task(id="cron:%s:%d" % (where, no), kind="cron", scope="system" if system else "user",
                     name=name, folder="Cron", unit=where, paths=[] if not system else [where])
            t.triggers = [(sched.cron_text(spec), spec)]
            try:
                t.next_run = sched.cron_next(spec) if enabled else None
            except (ValueError, IndexError):
                t.next_run = None
            t.actions = [{"program": "/bin/sh", "arguments": "-c " + shlex.quote(cmd), "start_in": ""}]
            t.author = user or me
            t.description = "%s line %d: %s" % (label, no, cmd)
            t.raw = "%s %s%s" % (spec, (user + " ") if user else "", cmd)
            t.enabled = enabled
            t.status = "Ready" if enabled else "Disabled"
            t.cron = {"file": where, "etc": real, "line": no, "text": lines[no - 1], "system": system,
                      "schedule": spec, "user": user, "command": cmd}
            hit = last.get(((user or me), cmd.strip()))
            if hit:
                t.last_run = hit
            if system and not CRON_FILE.match(real):
                t.note = "This cron file is shown read-only (its name is not one cron reads from /etc/cron.d)."
            else:
                t.ops = {"enable", "disable", "delete", "change"}
                t.admin = system
                t.note = ("A line of %s: changes show a warning and ask for your password (polkit); the whole file "
                          "is backed up first." % real) if system else \
                    "A line of your crontab: changes back up the crontab first (crontab FILE restores it)."
            try:
                t.created = os.stat(where).st_mtime if system else None
            except OSError:
                pass
            tasks.append(t)
    return tasks


def cron_name(cmd):
    """A short name for a cron command: the run-parts folder, the first program named by a
    path, or the first word."""
    paths = re.findall(r"/[\w.+-]+(?:/[\w.+-]+)*", cmd)
    if "run-parts" in cmd and paths:
        return os.path.basename(paths[-1])
    for p in paths:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return os.path.basename(p)
    words = cmd.split()
    return os.path.basename(words[0]) if words else "command"


def _cron_last_runs(tools):
    """{(user, command): time} from cron's 'CMD' journal lines of the last 8 days."""
    rc, out, _ = tools.journal("system", "-u", "cron.service", "--since=-8d",
                               "--output-fields=MESSAGE", timeout=10)
    found = {}
    if rc != 0:
        return found
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        m = re.match(r"^\((\S+)\) CMD \((.*)\)$", e.get("MESSAGE") or "")
        if m:
            t = usec(e.get("__REALTIME_TIMESTAMP"))
            k = (m.group(1), m.group(2).strip())
            if t and t > found.get(k, 0):
                found[k] = t
    return found


# ------------------------------------------------------------------ at log on
def _desktop(text):
    d = {}
    sec = None
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("["):
            sec = s
            continue
        if sec == "[Desktop Entry]" and "=" in s and not s.startswith("#"):
            k, v = s.split("=", 1)
            d.setdefault(k.strip(), v.strip())
    return d


def autostart_dirs():
    user = os.path.join(config_home(), "autostart")
    sysdirs = [os.path.join(p, "autostart") for p in
               (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if p]
    return user, sysdirs


def session_start():
    """When this desktop session began (the log on), or None."""
    sid = os.environ.get("XDG_SESSION_ID")
    if not sid or os.environ.get("NFUA_TASKSCHED_BIN"):
        return None
    try:
        p = subprocess.run(["loginctl", "show-session", sid, "-p", "Timestamp", "--timestamp=unix", "--value"],
                           capture_output=True, text=True, timeout=3)
        return unix_ts(p.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return None


def read_logon(errors, desktop="XFCE"):
    user, sysdirs = autostart_dirs()
    seen = {}
    for d in [user] + sysdirs:
        for p in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            n = os.path.basename(p)
            if n not in seen:
                seen[n] = p
    logon = session_start()
    me = user_name()
    tasks = []
    for n, p in sorted(seen.items()):
        text = _read(p)
        e = _desktop(text)
        if e.get("Type", "Application") != "Application":
            continue
        why = ""
        if e.get("Hidden", "").lower() == "true":
            why = "Hidden=true"
        elif e.get("X-GNOME-Autostart-enabled", "").lower() == "false" or \
                e.get("X-XFCE-Autostart-enabled", "").lower() == "false":
            why = "switched off"
        elif e.get("OnlyShowIn") and desktop not in e["OnlyShowIn"].split(";"):
            why = "only for " + e["OnlyShowIn"].strip(";")
        elif desktop in (e.get("NotShowIn") or "").split(";"):
            why = "not for " + desktop
        elif e.get("TryExec") and not (shutil.which(e["TryExec"]) or os.path.exists(e["TryExec"])):
            why = "program missing"
        t = Task(id="logon:" + n, kind="logon", scope="user" if p.startswith(user) else "system",
                 folder="At log on", unit=n, paths=[p], raw=text)
        t.name = e.get("Name") or n[:-8]
        t.description = e.get("Comment", "")
        t.triggers = [("At log on of " + me, "XDG autostart: " + p)]
        exe = re.sub(r"\s%[fFuUdDnNickvm]", "", e.get("Exec", ""))
        try:
            words = shlex.split(exe)
        except ValueError:
            words = exe.split()
        if words:
            t.actions = [{"program": words[0], "arguments": " ".join(shlex.quote(w) for w in words[1:]),
                          "start_in": e.get("Path", "")}]
        t.enabled = not why
        t.status = "Ready" if t.enabled else "Disabled"
        if why:
            t.note = "Does not start at log on: %s." % why
        if t.enabled and logon:
            t.last_run = logon
        t.author = me if t.scope == "user" else "System"
        try:
            t.created = os.stat(p).st_mtime
        except OSError:
            pass
        t.ops = {"autoruns"}
        tasks.append(t)
    return tasks


# ------------------------------------------------------------------ everything
def scan(tools=None):
    tools = tools or Tools()
    t0 = time.time()
    errors = []
    cache = {}
    tasks = []
    for fn in (lambda: read_timers(tools, "user", errors, cache),
               lambda: read_timers(tools, "system", errors, cache),
               lambda: read_cron(tools, errors),
               lambda: read_logon(errors)):
        try:
            tasks.extend(fn())
        except Exception as e:                       # one broken source never hides the others
            errors.append(repr(e))
    return Snapshot(tasks, errors, time.time() - t0)


def quick_counts(tools=None):
    """Task counts per folder without reading every unit (for --status, well under a second)."""
    tools = tools or Tools()
    counts = {}
    shell = own = user = 0
    for scope in ("user", "system"):
        rc, out, _ = tools.systemctl(scope, "list-unit-files", "--type=timer", "--no-pager", "-o", "json")
        n = 0
        if rc == 0:
            try:
                names = [f["unit_file"] for f in json.loads(out or "[]")
                         if "@" not in f.get("unit_file", "")]
            except ValueError:
                names = []
            if scope == "user":
                for name in names:
                    p = os.path.join(unit_dir(), name)
                    if units.is_own_file(p):
                        own += 1
                    else:
                        user += 1
            n = len(names)
        if scope == "system":
            counts["System timers"] = n
    counts["Task Scheduler Library"] = own
    counts["User timers"] = user
    counts["NFUA shell"] = shell
    errs = []
    counts["Cron"] = len(read_cron(tools, errs))
    counts["At log on"] = len(read_logon(errs))
    counts["note"] = "quick count: shell jobs are counted under their own folder only by --list"
    return counts


# ------------------------------------------------------------------ journal: history and overview
EVENT_NAMES = {
    MSG_START: (100, "Task Started", "Information"),
    MSG_DONE: (102, "Task completed", "Information"),
    MSG_FAILED: (103, "Action start failed", "Error"),
    MSG_EXIT: (201, "Action completed", "Information"),
    MSG_RESULT: (203, "Action failed to start", "Error"),
    MSG_SUCCESS: (102, "Task completed", "Information"),
}


def history(tools, task, limit=300):
    """[{level, time, event_id, category, op, correlation, message}] newest first."""
    if task.kind == "cron":
        return []
    if task.kind != "timer":
        return []
    rc, out, err = tools.journal(task.scope, "-u", task.service, "-u", task.unit, "-r",
                                 "-n", str(limit), timeout=15)
    rows = []
    if rc != 0:
        return [{"level": "Warning", "time": time.time(), "event_id": "", "category": "",
                 "op": "", "correlation": "", "message": "The journal could not be read: " + err.strip()[:200]}]
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        mid = e.get("MESSAGE_ID")
        msg = e.get("MESSAGE") or ""
        if isinstance(msg, list):
            msg = bytes(msg).decode("utf-8", "replace")
        t = usec(e.get("__REALTIME_TIMESTAMP")) or 0
        inv = (e.get("USER_INVOCATION_ID") or e.get("INVOCATION_ID") or
               e.get("_SYSTEMD_INVOCATION_ID") or "")[:8]
        unit = e.get("USER_UNIT") or e.get("UNIT") or ""
        if mid in (MSG_START, MSG_DONE, MSG_FAILED) and unit.endswith(".timer"):
            eid, cat, level = 0, "Trigger", ("Error" if mid == MSG_FAILED else "Information")
        elif mid in EVENT_NAMES:
            eid, cat, level = EVENT_NAMES[mid]
            if mid == MSG_EXIT and (e.get("EXIT_STATUS") not in (None, "0")):
                level = "Warning"
                cat = "Action completed with an error"
            if mid == MSG_DONE and e.get("JOB_RESULT") not in (None, "done"):
                level, cat = "Error", "Task failed"
        else:
            prio = int(e.get("PRIORITY") or 6)
            eid, cat = 0, "Output"
            level = "Error" if prio <= 3 else ("Warning" if prio == 4 else "Information")
        rows.append({"level": level, "time": t, "event_id": eid, "category": cat,
                     "op": "Info" if eid else "", "correlation": inv, "message": msg})
    return rows


def overview(tools, snap, since=24 * 3600):
    """Task Status of the root node: runs in the last `since` seconds.

    [{task, name, start, end, result, code, running}] newest first, plus a summary dict."""
    services = {}
    for t in snap.tasks:
        if t.kind == "timer":
            services[(t.scope, t.service)] = t
    runs = []
    for scope in ("user", "system"):
        args = ["--since=-%ds" % int(since)] + ["MESSAGE_ID=" + m for m in (MSG_START, MSG_DONE, MSG_FAILED, MSG_EXIT)]
        rc, out, _ = tools.journal(scope, *args, timeout=20)
        if rc != 0:
            continue
        open_ = {}
        for line in out.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            unit = e.get("USER_UNIT") if scope == "user" else e.get("UNIT")
            unit = unit or e.get("UNIT") or e.get("USER_UNIT")
            task = services.get((scope, unit))
            if not task:
                continue
            ts = usec(e.get("__REALTIME_TIMESTAMP"))
            mid = e.get("MESSAGE_ID")
            if mid == MSG_START:
                r = {"task": task.id, "name": task.name, "location": task.location, "start": ts,
                     "end": None, "code": None, "result": "", "running": True}
                open_[unit] = r
                runs.append(r)
            elif mid == MSG_EXIT and unit in open_:
                try:
                    open_[unit]["code"] = int(e.get("EXIT_STATUS") or 0)
                except ValueError:
                    pass
            elif mid in (MSG_DONE, MSG_FAILED) and unit in open_:
                r = open_.pop(unit)
                r["end"] = ts
                r["running"] = False
                res = e.get("JOB_RESULT") or ("done" if mid == MSG_DONE else "failed")
                if r["code"] is None:
                    r["code"] = 0 if res == "done" else 1
                r["result"] = result_text(r["code"], res)
        for r in open_.values():
            r["result"] = HRESULT_RUNNING if any(x.id == r["task"] and x.running for x in snap.tasks) else ""
            if not r["result"]:
                r["running"] = False
                r["result"] = "No end recorded"
    runs.sort(key=lambda r: r["start"] or 0, reverse=True)
    summ = {"total": len(runs), "running": sum(1 for r in runs if r["running"]),
            "succeeded": sum(1 for r in runs if not r["running"] and r["code"] == 0),
            "failed": sum(1 for r in runs if not r["running"] and r["code"] not in (0, None)),
            "stopped": sum(1 for r in runs if not r["running"] and r["code"] is None)}
    return runs, summ


# ------------------------------------------------------------------ changes (every timer and cron line)
DROPIN = "90-%s.conf" % wire.APP
# this app's drop-ins written before the rename (transition table): removed when the new one is
# written or the timer is reverted, listed as the app's own meanwhile
OLD_DROPINS = tuple("90-%s.conf" % n for n in wire.old_names())
DROPINS = (DROPIN,) + OLD_DROPINS
TIMER_KEYS = ("OnCalendar", "OnBootSec", "OnStartupSec", "OnActiveSec", "OnUnitActiveSec", "OnUnitInactiveSec")
CRON_WORDS = ("@reboot", "@yearly", "@annually", "@monthly", "@weekly", "@daily", "@midnight", "@hourly")
# The root helper: started by `systemd-run --wait` (systemd asks polkit: the user's password), it
# writes or removes ONE allow-listed file; the content goes in base64 as an argument.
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
ROOT_PATHS = re.compile(r"^/etc/(crontab|cron\.d/[A-Za-z0-9_-]+|systemd/system/[A-Za-z0-9:_.@-]+\.timer|"
                        r"systemd/system/[A-Za-z0-9:_.@-]+\.(timer|service)\.d/(%s))$"
                        % "|".join(re.escape(d) for d in DROPINS))


def package_of(tools, path):
    """The package that ships `path` (dpkg-query -S), or ""."""
    if not path:
        return ""
    rc, out, _ = tools.run(["dpkg-query", "-S", path], timeout=10)
    if rc != 0:
        return ""
    for line in out.splitlines():
        if ": " in line:
            return line.split(": ", 1)[0].split(",")[0].split(":")[0].strip()
    return ""


def warning(task, op, tools=None):
    """The red warning the user confirms before `op` on `task`, or None: {"head", "text"}."""
    verbs = {"run": "Run", "end": "End", "enable": "Enable", "disable": "Disable", "delete": "Delete",
             "change": "Change", "revert": "Go back to the unit file's schedule of"}
    if op not in verbs:
        return None
    q = "%s %s?" % (verbs[op], task.name)
    if task.kind == "cron" and task.admin:
        pkg = package_of(tools or Tools(), task.cron["etc"])
        text = ("%s\n\nThis is a line of %s, a system file: cron runs it as %s." % (
            q, task.cron["etc"], task.cron.get("user") or "root"))
        if pkg:
            text += (" The file belongs to the package %s: at its next update dpkg will ask whether to keep "
                     "your changed file or take the package's new one." % pkg)
        text += ("\n\nThe whole file is copied to %s first. systemd asks for your password (polkit)."
                 % os.path.join(app_data(), "backups"))
        return {"head": "Warning: this changes a system file.", "text": text}
    if task.kind == "timer" and task.admin:
        what = {"run": "starts its job now, as the system runs it (usually root).",
                "end": "stops its running job.",
                "enable": "makes it run on its schedule again.",
                "disable": "stops it from running on its schedule (until you enable it again).",
                "delete": None, "change": None, "revert": None}[op]
        if op == "delete":
            if etc_path(task.fragment).startswith("/etc/systemd/system/"):
                what = ("removes %s (a copy is kept in %s; putting it back needs root)." %
                        (etc_path(task.fragment), os.path.join(app_data(), "deleted")))
            else:
                what = ("masks it: the package's timer file stays, systemd refuses to start it until it is "
                        "unmasked (undo: Enable after `systemctl unmask %s`)." % task.unit)
        elif op == "change":
            what = ("writes a drop-in /etc/systemd/system/%s.d/%s: the package's unit file is not changed, deleting "
                    "the drop-in goes back to it." % (task.unit, DROPIN))
        elif op == "revert":
            what = "deletes this app's drop-ins of it."
        pkg = package_of(tools or Tools(), task.fragment) if task.fragment.startswith(("/usr/", "/lib/")) else ""
        text = "%s\n\nThis is a system task%s: this %s systemd asks for your password (polkit)." % (
            q, (" of the package %s" % pkg) if pkg else "", what)
        return {"head": "Warning: this changes a system task.", "text": text}
    if task.folder == "NFUA shell" and op in ("end", "disable", "delete", "change"):
        return {"head": "Warning: this task belongs to this shell.",
                "text": "%s\n\nIt runs one of this shell's own programs (%s); the shell may not work as expected "
                        "without it." % (q, (task.actions[0]["program"] + " " + task.actions[0]["arguments"])
                                         if task.actions else task.unit)}
    return None


def timer_dropins(new, task):
    """{(unit, text)} of this app's drop-ins for a timer not created here: the schedule (reset +
    the new lines), Persistent / RandomizedDelaySec, and the command when it changed."""
    lines = [x.strip() for x in new.get("schedule", []) if x.strip()]
    if not lines:
        raise ChangeRefused("A task needs at least one trigger (a schedule line).")
    for x in lines:
        k, eq, v = x.partition("=")
        if not eq or k.strip() not in TIMER_KEYS or not v.strip() or "\n" in x:
            raise ChangeRefused("Not a schedule line: %r (one of %s=...)" % (x, ", ".join(TIMER_KEYS)))
        if k.strip() != "OnCalendar" and sched.parse_span(v.strip()) is None:
            raise ChangeRefused("Not a time span: %r" % x)
    stamp = "# Written by Task Scheduler (" + wire.APP + ") on %s. Delete this file (and reload) to go back to " \
            "the unit file.\n" % time.strftime("%Y-%m-%d %H:%M:%S")
    tt = stamp + "[Timer]\n" + "".join("%s=\n" % k for k in TIMER_KEYS) + "".join(
        "%s=%s\n" % tuple(s.strip() for s in x.partition("=")[::2]) for x in lines)
    tt += "Persistent=%s\n" % ("true" if new.get("persistent") else "false")
    tt += "RandomizedDelaySec=%d\n" % int(new.get("random_delay") or 0)
    out = [(task.unit, tt)]
    cmd = (new.get("command") or "").strip()
    old = (task.actions[0]["program"] + (" " + task.actions[0]["arguments"] if task.actions[0]["arguments"] else "")
           if task.actions else "")
    if cmd and cmd != old.strip():
        if task.exec_count > 1:
            raise ChangeRefused("This service runs %d commands: change them in its unit file." % task.exec_count)
        if "\n" in cmd:
            raise ChangeRefused("The command must be one line.")
        out.append((task.service, stamp + "[Service]\nExecStart=\nExecStart=%s\n" % cmd))
    return out


def cron_line(task, new):
    """The new text of a cron line from {"schedule", "command", "user"}."""
    spec = " ".join((new.get("schedule") or "").split())
    cmd = (new.get("command") or "").strip()
    if not cmd or "\n" in cmd:
        raise ChangeRefused("The command must be one line and not empty.")
    if spec.startswith("@"):
        if spec not in CRON_WORDS:
            raise ChangeRefused("Unknown schedule %r (%s)" % (spec, " ".join(CRON_WORDS)))
    else:
        if len(spec.split()) != 5:
            raise ChangeRefused("A cron schedule has five fields: minute hour day month weekday.")
        try:
            sched.cron_next(spec)
        except (ValueError, IndexError, KeyError) as e:
            raise ChangeRefused("Not a cron schedule: %r (%s)" % (spec, e))
    out = spec + " "
    if task.cron["system"]:
        user = (new.get("user") or task.cron.get("user") or "root").strip()
        if not re.match(r"^[a-z_][a-z0-9_-]*\$?$", user):
            raise ChangeRefused("Not a user name: %r" % user)
        out += user + " "
    out += cmd
    return out if task.enabled else DISABLED_TAG + out


def _ensure_private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


class Changes:
    """Every change the window can make. Each one: the gate, the warning's confirmation where
    there is one, a backup of what it replaces, the command(s), a changes.log line with an undo."""

    def __init__(self, tools=None):
        self.tools = tools or Tools()

    def _log(self, what, task, undo):
        p = log_path()
        _ensure_private_dir(os.path.dirname(p))
        line = "%s\t%s\t%s\tundo: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, task, undo)
        with open(p, "a", encoding="utf-8") as f:
            f.write(line)
        os.chmod(p, 0o600)
        return line

    def _need(self, task, op, confirmed=False):
        self.tools.guard()
        if op not in task.ops:
            raise ChangeRefused("%s: '%s' is not possible for this task." % (task.name, op))
        if warning(task, op, self.tools) and not confirmed:
            raise ChangeRefused("%s: the warning was not confirmed; nothing was changed." % task.name)

    def _sc(self, *args, scope="user"):
        rc, out, err = self.tools.systemctl(scope, *args, timeout=600 if scope == "system" else 30)
        if rc != 0:
            raise ChangeRefused("systemctl %s%s: %s" % ("--user " if scope == "user" else "", " ".join(args),
                                                       (err or out).strip()[:300] or "exit %d" % rc))
        return out

    def _backup_dir(self, kind="backups"):
        _ensure_private_dir(app_data())
        kind_dir = _ensure_private_dir(os.path.join(app_data(), kind))
        d = os.path.join(kind_dir, time.strftime("%Y%m%d-%H%M%S"))
        n = d
        i = 1
        while os.path.exists(n):
            i += 1
            n = "%s-%d" % (d, i)
        os.makedirs(n, mode=0o700)
        os.chmod(n, 0o700)
        return n

    def root(self, op, path, text=None):
        """Write / remove one allow-listed /etc file as root: systemd-run --wait starts the helper
        (systemd asks polkit). The result is read back."""
        if op not in ("write", "remove") or not ROOT_PATHS.match(path) or ".." in path:
            raise ChangeRefused("refused root path %r" % path)
        import base64
        argv = ["systemd-run", "--quiet", "--wait", "--collect", "--expand-environment=no",
                "--service-type=oneshot",
                "--unit=%s-write-%d-%d" % (APP, os.getpid(), int(time.time() * 1000) % 10 ** 9),
                "--description=Task Scheduler: %s %s" % (op, path),
                "-p", "NoNewPrivileges=yes", "-p", "PrivateNetwork=yes",
                "/bin/sh", "-c", ROOT_SCRIPT, "sh", op, path]
        if op == "write":
            argv.append(base64.b64encode(text.encode()).decode())
        rc, out, err = self.tools.run(argv, timeout=600)
        if rc != 0:
            raise ChangeRefused("The root helper could not %s %s: %s" % (op, path, (err or out).strip()[:300]
                                                                      or "exit %d (password refused?)" % rc))
        back = _read(path) if os.path.exists(local_path(path)) else None
        if back != (text if op == "write" else None):
            raise ChangeRefused("%s does not hold what was written" % path)

    # ---------------------------------------------------------------- run / end / enable / disable
    def run(self, task, confirmed=False):
        self._need(task, "run", confirmed)
        self._sc("start", "--no-block", task.service, scope=task.scope)
        sc = "--user " if task.scope == "user" else ""
        return self._log("RUN", task.service, "systemctl %sstop %s (End)" % (sc, task.service))

    def end(self, task, confirmed=False):
        self._need(task, "end", confirmed)
        self._sc("stop", task.service, scope=task.scope)
        sc = "--user " if task.scope == "user" else ""
        return self._log("END", task.service, "systemctl %sstart %s (Run)" % (sc, task.service))

    def enable(self, task, confirmed=False):
        self._need(task, "enable", confirmed)
        if task.kind == "cron":
            return self._cron(task, "ENABLE", task.cron["text"].replace(_disabled_tag(task.cron["text"].strip()) or DISABLED_TAG.strip(), "", 1).strip())
        self._sc("enable", "--now", task.unit, scope=task.scope)
        sc = "--user " if task.scope == "user" else ""
        return self._log("ENABLE", task.unit, "systemctl %sdisable --now %s" % (sc, task.unit))

    def disable(self, task, confirmed=False):
        self._need(task, "disable", confirmed)
        if task.kind == "cron":
            return self._cron(task, "DISABLE", DISABLED_TAG + task.cron["text"].strip())
        self._sc("disable", "--now", task.unit, scope=task.scope)
        sc = "--user " if task.scope == "user" else ""
        return self._log("DISABLE", task.unit, "systemctl %senable --now %s" % (sc, task.unit))

    # ---------------------------------------------------------------- delete
    def delete(self, task, confirmed=False):
        self._need(task, "delete", confirmed)
        if task.kind == "cron":
            return self._cron(task, "DELETE", None)
        if task.owned:
            return self._delete_own(task)
        sc = "--user " if task.scope == "user" else ""
        if task.scope == "user" and os.path.dirname(task.fragment) == unit_dir():
            d = self._backup_dir("deleted")
            try:
                self._sc("disable", "--now", task.unit)
            except ChangeRefused:
                pass
            moved_unit = os.path.join(d, task.unit)
            shutil.move(task.fragment, moved_unit)
            os.chmod(moved_unit, 0o600)
            dd = os.path.join(unit_dir(), task.unit + ".d")
            if os.path.isdir(dd):
                moved_dd = os.path.join(d, task.unit + ".d")
                shutil.move(dd, moved_dd)
                os.chmod(moved_dd, 0o700)
                for fn in os.listdir(moved_dd):
                    os.chmod(os.path.join(moved_dd, fn), 0o600)
            self._sc("daemon-reload")
            return self._log("DELETE", task.unit, "mv %s/%s %s/ && systemctl --user daemon-reload && "
                                                  "systemctl --user enable --now %s" % (d, task.unit, unit_dir(), task.unit))
        real = etc_path(task.fragment)
        if task.scope == "system" and real.startswith("/etc/systemd/system/") and real.endswith(".timer"):
            d = self._backup_dir("deleted")
            copied_unit = os.path.join(d, task.unit)
            shutil.copy2(local_path(real), copied_unit)
            os.chmod(copied_unit, 0o600)
            try:
                self._sc("disable", "--now", task.unit, scope="system")
            except ChangeRefused:
                pass
            self.root("remove", real)
            self._sc("daemon-reload", scope="system")
            return self._log("DELETE", task.unit, "a copy is in %s; to put it back (as root): cp %s/%s "
                             "/etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now %s" %
                             (d, d, task.unit, task.unit))
        self._sc("mask", "--now", task.unit, scope=task.scope)
        return self._log("DELETE (mask)", task.unit, "systemctl %sunmask %s%s" % (
            sc, task.unit, (" && systemctl %senable --now %s" % (sc, task.unit)) if task.enabled else ""))

    def _delete_own(self, task):
        d = self._backup_dir("deleted")
        try:
            self._sc("disable", "--now", task.unit)
        except ChangeRefused:
            pass
        if task.running:
            try:
                self._sc("stop", task.service)
            except ChangeRefused:
                pass
        moved = []
        for n in (task.unit, task.service):
            src = os.path.join(unit_dir(), n)
            if os.path.exists(src) and units.is_own_file(src):
                dst = os.path.join(d, n)
                shutil.move(src, dst)
                os.chmod(dst, 0o600)
                moved.append(n)
        self._sc("daemon-reload")
        self._log("DELETE", task.unit, "mv %s/{%s} %s/ && systemctl --user daemon-reload && "
                  "systemctl --user enable --now %s" % (d, ",".join(moved), unit_dir(), task.unit))
        return d

    # ---------------------------------------------------------------- change (timers not created here, cron)
    def change(self, task, new, confirmed=False):
        self._need(task, "change", confirmed)
        if task.kind == "cron":
            return self._cron(task, "CHANGE", cron_line(task, new))
        files = timer_dropins(new, task)
        return self._write_dropins(task, files, "CHANGE")

    def revert(self, task, confirmed=False):
        """Delete this app's drop-ins of a timer: back to its unit files."""
        self._need(task, "revert", confirmed)
        return self._write_dropins(task, [(n, None) for n in (task.unit, task.service)], "REVERT")

    def _dropin_path(self, task, unit, name=DROPIN):
        if task.scope == "system":
            return "/etc/systemd/system/%s.d/%s" % (unit, name)
        return os.path.join(unit_dir(), unit + ".d", name)

    def _write_dropins(self, task, files, what):
        bdir = self._backup_dir()
        saved = []
        # the new drop-in gets the text; one written under an old name goes (it would win: later name)
        todo = []
        for unit, text in files:
            todo.append((unit, DROPIN, text))
            todo += [(unit, old, None) for old in OLD_DROPINS]
        for unit, name, text in todo:
            path = self._dropin_path(task, unit, name)
            if os.path.exists(local_path(path)):
                dd = _ensure_private_dir(os.path.join(bdir, unit + ".d"))
                dst = os.path.join(dd, name)
                shutil.copy2(local_path(path), dst)
                os.chmod(dst, 0o600)
                if unit not in saved:
                    saved.append(unit)
            elif text is None:
                continue
            if task.scope == "system":
                self.root("write" if text is not None else "remove", path, text)
            elif text is None:
                os.remove(path)
                try:
                    os.rmdir(os.path.dirname(path))
                except OSError:
                    pass
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".tmp", "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(path + ".tmp", path)
        self._sc("daemon-reload", scope=task.scope)
        if task.enabled:
            self._sc("restart", task.unit, scope=task.scope)
        undo = ("the previous drop-ins are in %s (copy them back and reload)" % bdir) if saved else \
            "Task Scheduler > Use the unit file's schedule (deletes %s)" % self._dropin_path(task, task.unit)
        return self._log(what, task.unit, undo)

    # ---------------------------------------------------------------- cron lines
    def _cron(self, task, what, new_line):
        c = task.cron
        if c["system"]:
            text = _read(c["etc"])
        else:
            rc, text, err = self.tools.run(["crontab", "-l"])
            if rc != 0:
                raise ChangeRefused("crontab -l: %s" % (err or "").strip()[:200])
        lines = text.splitlines(True)
        no = c["line"]
        if no > len(lines) or lines[no - 1].rstrip("\n") != c["text"]:
            raise ChangeRefused("%s changed since it was read: press Refresh and try again." %
                                (c["etc"] or "The crontab"))
        bdir = self._backup_dir()
        bname = os.path.join(bdir, os.path.basename(c["etc"]) if c["system"] else "crontab.txt")
        with open(bname, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(bname, 0o600)
        if new_line is None:
            del lines[no - 1]
        else:
            lines[no - 1] = new_line + "\n"
        out = "".join(lines)
        if out and not out.endswith("\n"):
            out += "\n"
        if c["system"]:
            self.root("write", c["etc"], out)
            undo = "a copy of the whole file is %s; put it back as root (or Task Scheduler: Edit the line)" % bname
        else:
            tmp = os.path.join(bdir, "crontab.new")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(out)
            os.chmod(tmp, 0o600)
            rc, o, err = self.tools.run(["crontab", tmp])
            if rc != 0:
                raise ChangeRefused("crontab: %s" % (err or o).strip()[:300])
            undo = "crontab %s" % bname
        return self._log("CRON " + what, "%s line %d" % (c["etc"] or "crontab", no), undo)

    def create(self, spec):
        """Write a new own task, reload, enable it if asked. Returns the timer unit name."""
        self.tools.guard()
        spec = dict(spec)
        spec.setdefault("author", user_name())
        spec["created"] = spec.get("created") or time.time()
        ud = unit_dir()
        os.makedirs(ud, exist_ok=True)
        sl = units.free_slug(spec["name"], ud)
        tname, ttext, sname, stext = units.render(spec, sl)
        for n, text in ((sname, stext), (tname, ttext)):
            p = os.path.join(ud, n)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        self._sc("daemon-reload")
        if spec.get("enabled", True):
            self._sc("enable", "--now", tname)
        self._log("CREATE", tname, "Delete it in Task Scheduler, or: systemctl --user disable --now %s; "
                  "rm %s/{%s,%s}; systemctl --user daemon-reload" % (tname, ud, tname, sname))
        return tname

    def update(self, task, spec):
        """Write an own task again (same unit names); old files kept in backups/."""
        self._need(task, "edit")
        if not task.owned:
            raise ChangeRefused("Only tasks created here can be changed.")
        spec = dict(spec)
        spec["created"] = (task.spec or {}).get("created") or task.created or time.time()
        spec["author"] = (task.spec or {}).get("author") or spec.get("author") or user_name()
        ud = unit_dir()
        prefix, sl = units.split_unit(task.unit)
        tname, ttext, sname, stext = units.render(spec, sl, prefix or units.PREFIX)
        bdir = self._backup_dir()
        for n, text in ((sname, stext), (tname, ttext)):
            p = os.path.join(ud, n)
            if os.path.exists(p):
                dst = os.path.join(bdir, n)
                shutil.copy2(p, dst)
                os.chmod(dst, 0o600)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(p + ".tmp", p)
        self._sc("daemon-reload")
        want = spec.get("enabled", True)
        if want and not task.enabled:
            self._sc("enable", "--now", tname)
        elif not want and task.enabled:
            self._sc("disable", "--now", tname)
        elif want:
            self._sc("restart", tname)
        self._log("CHANGE", tname, "cp %s/{%s,%s} %s/ && systemctl --user daemon-reload" % (bdir, tname, sname, ud))
        return tname

    def export(self, task, folder):
        """Copy the task's two unit files into `folder` (no change to the schedule)."""
        if "export" not in task.ops:
            raise ChangeRefused("Only tasks created here can be exported.")
        out = []
        for n in (task.unit, task.service):
            src = os.path.join(unit_dir(), n)
            dst = os.path.join(folder, n)
            shutil.copy2(src, dst)
            out.append(dst)
        return out


def dry_run(spec):
    """The unit files `create` WOULD write: [(path, text)] (nothing is written)."""
    ud = unit_dir()
    spec = dict(spec)
    spec["created"] = spec.get("created") or time.time()
    sl = units.free_slug(spec["name"], ud)
    tname, ttext, sname, stext = units.render(spec, sl)
    return [(os.path.join(ud, tname), ttext), (os.path.join(ud, sname), stext)]
