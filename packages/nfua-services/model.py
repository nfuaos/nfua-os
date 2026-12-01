"""What the Services window shows and does, without Qt: the services of both systemd managers
in the classic console's words (Name, Description, Status, Startup Type, Log On As), their properties,
dependencies both ways, the protected set, and the user's changes (each one logged).

Startup Type, mapped honestly (README "Startup types"):
    Automatic            unit file enabled (pulled in at boot / log on by its [Install] target)
    Manual               disabled, static, indirect, generated, transient: starts only when
                         asked or pulled in by another unit
    ... (Trigger Start)  also started by a socket, timer, path or bus name (TriggeredBy=)
    Disabled             masked: systemd refuses to start it at all
"Automatic (Delayed Start)" has no systemd counterpart and is never shown."""

import fnmatch
import json
import os
import pwd
import shutil
import subprocess
import threading
import time

from gi.repository import GLib

import protect
import wire
import sysbus
from nfua_common import automation

APP = wire.APP
STATUS_WORDS = {"active": "Running", "reloading": "Running", "activating": "Starting",
                "deactivating": "Stopping", "failed": "Failed", "inactive": "", "maintenance": "Running",
                "refreshing": "Running"}
STARTUP_TYPES = ("Automatic", "Manual", "Disabled")
ENABLEABLE = ("enabled", "enabled-runtime", "disabled", "linked", "linked-runtime")
NO_FILE_STATES = ("generated", "transient", "bad", "")
UNIT_KEYS = ("Id", "Description", "LoadState", "ActiveState", "SubState", "FreezerState", "UnitFileState",
             "UnitFilePreset", "FragmentPath", "SourcePath", "DropInPaths", "Transient", "CanStart", "CanStop",
             "CanReload", "CanFreeze", "Requires", "Requisite", "Wants", "BindsTo", "PartOf", "RequiredBy",
             "RequisiteOf", "WantedBy", "BoundBy", "ConsistsOf", "After", "Before", "TriggeredBy", "Triggers",
             "Documentation", "ActiveEnterTimestamp", "InactiveEnterTimestamp", "StartLimitBurst",
             "StartLimitIntervalUSec", "StartLimitAction", "Names")
SERVICE_KEYS = ("Type", "ExecStart", "MainPID", "User", "Group", "DynamicUser", "SupplementaryGroups",
                "Restart", "RestartUSec", "NRestarts", "Result", "ExecMainStatus", "StatusText",
                "WorkingDirectory", "Environment", "MemoryCurrent", "TimeoutStartUSec", "TimeoutStopUSec")


def data_dir():
    """~/.local/share/nfua/services: changes.log, backups/."""
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "nfua", wire.FILES)


def me():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


# ------------------------------------------------------------------ this shell's apps
# the folder that holds this shell's apps side by side (this app's parent folder)
SHELL_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def apps_toml():
    env = os.environ.get("NFUA_SERVICES_APPS_TOML")
    if env:
        return env
    from nfua_common import apps
    return os.path.join(apps.folder("nfua-shell") or os.path.join(SHELL_ROOT, "nfua-shell"), "apps.toml")


# unit name starts of this shell's programs: every app name of the transition table, new and old
SHELL_STEMS = tuple(sorted(set(wire.shell_names()) | {"nfua-"}))


def shell_apps():
    """[{id, name, dir, kind, unit, launcher}] from the shell tool's apps.toml ([] when missing)."""
    try:
        import tomllib
        with open(apps_toml(), "rb") as f:
            d = tomllib.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for a in d.get("app", []):
        out.append({k: a.get(k) or "" for k in ("id", "name", "dir", "kind", "unit", "launcher")})
    return out


def shell_match(name, argv, apps, home):
    """(app or None, is_shell): which of this shell's apps a user unit runs."""
    base = name[:-8] if name.endswith(".service") else name
    for a in apps:
        if a["unit"] and a["unit"] == name:
            return a, True
    words = " ".join(argv)
    for a in apps:
        if a["dir"] and ("%s/%s/" % (SHELL_ROOT, a["dir"])) in words:
            return a, True
        if a["launcher"] and ("/.local/bin/%s " % a["launcher"]) in words + " ":
            return a, True
    stem = base.split("@")[0]
    for a in apps:                     # systemd-run units: <launcher>-<time>.service, <dir>-<part>
        for key in (a["launcher"], a["dir"]):
            if key and (stem == key or stem.startswith(key + "-")):
                return a, True
    if stem.startswith(SHELL_STEMS) or (SHELL_ROOT + "/") in words:
        return None, True
    return None, False


# ------------------------------------------------------------------ one service
def exec_text(execs):
    """ExecStart (a(sasbttttuii)) as a command line."""
    out = []
    for e in execs or []:
        path, argv = e[0], list(e[1])
        if argv and argv[0] != path and not path.endswith("/" + argv[0]):
            argv = [path] + argv[1:]
        elif argv:
            argv = [path] + argv[1:]
        else:
            argv = [path]
        out.append(" ".join(_q(a) for a in argv))
    return " ; ".join(out)


def _q(a):
    return a if a and not any(c in a for c in " \t\"'\\") else json.dumps(a)


def startup_type(file_state, triggered_by):
    if file_state in ("masked", "masked-runtime"):
        return "Disabled"
    base = "Automatic" if file_state in ("enabled", "enabled-runtime", "linked", "linked-runtime") else "Manual"
    if triggered_by:
        base += " (Trigger Start)"
    return base


def logon_text(scope, user, dynamic):
    if scope == "user":
        return me()
    if dynamic:
        return "Dynamic User" + (" (%s)" % user if user else "")
    if not user or user in ("root", "0"):
        return "Local System"
    return user


class Service:
    def __init__(self, scope, name):
        self.scope = scope
        self.name = name
        self.display = name[:-8] if name.endswith(".service") else name
        self.description = ""
        self.load = "not-found"
        self.active = "inactive"
        self.sub = "dead"
        self.freezer = "running"
        self.file_state = ""
        self.preset = ""
        self.fragment = ""
        self.dropins = []
        self.transient = False
        self.can_start = True
        self.can_stop = True
        self.can_freeze = False
        self.path = None
        self.props = {}
        self.svc = {}
        self.package = ""
        self.shell_app = None          # the shell tool's app dict when this is one of this shell's units
        self.is_shell = False
        self.protected = None          # the warning (what happens on this PC), or None
        self.blocks = {}               # {action: reason}: actions that would instantly break the session
        self.critical = False          # Disabled (mask) needs the name typed
        self.job = ""
        self.long = ""

    # the classic columns
    @property
    def status(self):
        if self.active == "active" and self.freezer in ("frozen", "freezing"):
            return "Paused"
        if self.job == "start" and self.active != "active":
            return "Starting"
        if self.job == "stop" and self.active == "active":
            return "Stopping"
        return STATUS_WORDS.get(self.active, self.active.capitalize())

    @property
    def startup(self):
        return startup_type(self.file_state, self.props.get("TriggeredBy"))

    @property
    def logon(self):
        return logon_text(self.scope, self.svc.get("User", ""), self.svc.get("DynamicUser", False))

    @property
    def running(self):
        return self.active in ("active", "reloading", "activating", "deactivating", "refreshing")

    @property
    def paused(self):
        return self.freezer in ("frozen", "freezing")

    @property
    def id(self):
        return "%s:%s" % (self.scope, self.name)

    @property
    def command(self):
        return exec_text(self.svc.get("ExecStart"))

    def deps(self, key):
        return [x for x in self.props.get(key, []) or []]

    def allowed(self):
        """{action: (ok, why)} for start, stop, restart, pause, resume, startup."""
        out = {}
        masked = self.file_state in ("masked", "masked-runtime") or self.load == "masked"
        if masked:
            out["start"] = (False, "The service cannot be started, either because it is disabled or because it has no "
                                   "enabled devices associated with it. (masked: Startup type Disabled)")
        elif self.load in ("not-found", "error", "bad-setting"):
            out["start"] = (False, "The unit file cannot be loaded (%s)." % self.load)
        elif self.running and not self.paused:
            out["start"] = (False, "The service is already running.")
        elif not self.can_start:
            out["start"] = (False, "systemd refuses manual starts of this unit (RefuseManualStart=).")
        else:
            out["start"] = (True, "")
        stop_ok = self.running and self.can_stop
        out["stop"] = (stop_ok, "" if stop_ok else ("The service is not running." if not self.running else
                                                    "systemd refuses manual stops of this unit (RefuseManualStop=)."))
        out["restart"] = ((self.running and self.can_stop and self.can_start and not masked),
                          "" if self.running else "The service is not running.")
        out["pause"] = ((self.running and not self.paused and self.can_freeze),
                        "" if self.can_freeze else "systemd cannot freeze this unit's processes (no cgroup v2 freezer)")
        out["resume"] = (self.paused, "")
        if self.file_state in NO_FILE_STATES or self.transient:
            out["startup"] = (False, "This unit has no unit file of its own (%s): its startup type cannot be changed."
                              % (self.file_state or "transient"))
        else:
            out["startup"] = (True, "")
        for k, why in self.blocks.items():
            if k in out and (out[k][0] or k == "startup"):
                out[k] = (False, blocked_text(why))
        out["recovery"] = (True, "") if not (self.file_state in NO_FILE_STATES or self.transient) else \
            (False, "This unit has no unit file of its own (%s): systemd has nowhere to keep recovery settings."
             % (self.file_state or "transient"))
        return out

    def recovery(self):
        """The recovery settings as systemd has them: {restart, restart_sec, burst, interval_sec, ours}."""
        iv = self.props.get("StartLimitIntervalUSec", 0) or 0
        rs = self.svc.get("RestartUSec", 0) or 0
        return {"restart": self.svc.get("Restart", "") or "no",
                "restart_sec": (rs / 1e6 if rs < 2 ** 63 else 0),
                "burst": int(self.props.get("StartLimitBurst", 0) or 0),
                "interval_sec": (iv / 1e6 if iv < 2 ** 63 else 0),
                "ours": any(p.endswith(tuple("/" + d for d in DROPINS)) for p in (self.props.get("DropInPaths") or []))}

    def startup_choices(self):
        """{type: (ok, why)} for the Startup type box."""
        st = self.file_state
        auto = st in ENABLEABLE or (st in ("masked", "masked-runtime"))
        why_auto = "" if auto else ("This unit has no [Install] section (%s): systemd cannot start it at boot by "
                                    "itself; another unit or a trigger starts it." % st)
        return {"Automatic": (auto, why_auto), "Automatic (Delayed Start)":
                (False, "systemd has no delayed start (a unit starts when its target is reached)"),
                "Manual": (True, ""),
                "Disabled": (False, blocked_text(self.blocks["disabled"])) if "disabled" in self.blocks else (True, "")}

    def as_json(self):
        return {"id": self.id, "scope": self.scope, "name": self.name, "display_name": self.display,
                "description": self.description, "long_description": self.long, "status": self.status, "startup_type": self.startup,
                "log_on_as": self.logon, "active_state": self.active, "sub_state": self.sub,
                "unit_file_state": self.file_state, "load_state": self.load, "fragment": self.fragment,
                "command": self.command, "main_pid": self.svc.get("MainPID") or 0,
                "this_shell": self.is_shell, "shell_app": (self.shell_app or {}).get("id") or None,
                "protected": self.protected, "warning": self.protected, "blocked": self.blocks,
                "critical": self.critical, "recovery": self.recovery(), "allowed": sorted(k for k, (ok, _) in self.allowed().items() if ok)}


# ------------------------------------------------------------------ reading a scope
def _variant_dict(d, keys):
    return {k: d[k] for k in keys if k in d}


def read_unit_file(path):
    """Description= and the [Install] targets of a unit file on disk (for units not loaded)."""
    out = {"Description": "", "WantedBy": []}
    try:
        with open(path, errors="replace") as f:
            sec = ""
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    sec = line
                elif sec == "[Unit]" and line.startswith("Description="):
                    out["Description"] = line.split("=", 1)[1].strip()
    except OSError:
        pass
    return out


class Scan:
    def __init__(self):
        self.services = []
        self.errors = {}
        self.took = 0.0
        self.when = time.time()

    def by_id(self):
        return {s.id: s for s in self.services}

    def scope(self, scope):
        return [s for s in self.services if s.scope == scope]

    def counts(self):
        out = {}
        for sc in sysbus.SCOPES:
            ss = self.scope(sc)
            out[sc] = {"services": len(ss), "running": sum(1 for s in ss if s.status == "Running")}
        out["this_shell"] = sum(1 for s in self.services if s.is_shell)
        return out


def read_scope(mgr, apps=None, home=None):
    """Every service of one manager: loaded units with their properties, plus unit files on disk
    that are not loaded (templates left out: only their running instances are services)."""
    apps = shell_apps() if apps is None else apps
    home = home if home is not None else os.path.expanduser("~")
    units = mgr.list_units()
    files = mgr.list_unit_files()
    out = {}
    for u in units:
        name, desc, load, active, sub, _follow, path, _jid, jtype, _jpath = u
        if load == "not-found" and active == "inactive":
            continue                                  # a name something mentions, not a service
        s = Service(mgr.scope, name)
        s.description, s.load, s.active, s.sub, s.path, s.job = desc, load, active, sub, path, jtype
        out[name] = s
    for fpath, state in files:
        name = os.path.basename(fpath)
        if name.endswith("@.service"):
            continue
        s = out.get(name)
        if s is None:
            s = Service(mgr.scope, name)
            s.load = "masked" if state.startswith("masked") else "not-loaded"
            info = read_unit_file(fpath) if not state.startswith("masked") else {"Description": ""}
            s.description = info["Description"]
            s.fragment = fpath
            out[name] = s
        s.file_state = state
    for s in out.values():
        finish(mgr, s, apps, home)
    return sorted(out.values(), key=lambda s: (s.display.lower(), s.name))


def finish(mgr, s, apps, home):
    """Read the loaded unit's properties and work out the columns, the shell app and protection."""
    if s.path:
        try:
            s.props = _variant_dict(mgr.get_all(s.path, sysbus.UNIT), UNIT_KEYS)
            s.svc = _variant_dict(mgr.get_all(s.path, sysbus.SERVICE), SERVICE_KEYS)
        except GLib.Error:
            pass
        p = s.props
        s.description = p.get("Description", s.description)
        s.load = p.get("LoadState", s.load) or s.load
        s.active = p.get("ActiveState", s.active) or s.active
        s.sub = p.get("SubState", s.sub) or s.sub
        s.freezer = p.get("FreezerState", "running") or "running"
        s.file_state = p.get("UnitFileState", s.file_state) or s.file_state
        s.preset = p.get("UnitFilePreset", "")
        s.fragment = p.get("FragmentPath", "") or s.fragment
        s.dropins = list(p.get("DropInPaths", []) or [])
        s.transient = bool(p.get("Transient", False))
        s.can_start = bool(p.get("CanStart", True))
        s.can_stop = bool(p.get("CanStop", True))
        s.can_freeze = bool(p.get("CanFreeze", False))
        if s.transient and not s.file_state:
            s.file_state = "transient"
    if s.description == s.name:
        s.description = ""
    s.display = s.description or (s.name[:-8] if s.name.endswith(".service") else s.name)
    argv = []
    for e in s.svc.get("ExecStart") or []:
        argv = [e[0]] + list(e[1])[1:]
        break
    if mgr.scope == "user":
        s.shell_app, s.is_shell = shell_match(s.name, argv, apps, home)
    resident = s.shell_app.get("id") if (s.shell_app and s.shell_app.get("kind") == "resident") else None
    s.protected = protect.reason(mgr.scope, s.name, resident)
    if not s.protected and s.is_shell and not s.shell_app and s.name.startswith(SHELL_STEMS):
        s.protected = ("a part of this shell that the shell tool does not list yet: it stops working until it is "
                       "started again (its own project's README says how)")
    s.blocks = protect.blocks(mgr.scope, s.name)
    s.critical = protect.critical(mgr.scope, s.name)
    if s.shell_app:
        s.long = "NFUA shell: %s" % s.shell_app.get("name", "")
    return s


def read_one(mgr, old, path):
    """A fresh copy of one service (after a signal or a change); keeps the package text."""
    s = Service(old.scope, old.name)
    s.path = path
    s.file_state = old.file_state
    s.fragment = old.fragment
    s.package = old.package
    s.long = old.long
    s.job = ""
    finish(mgr, s, shell_apps(), os.path.expanduser("~"))
    return s


def fill_packages(services, tool=None):
    """The Description column: the summary of the package that ships each unit file (dpkg-query,
    read-only, one call). This shell's units get the app's name instead."""
    for s in services:
        if s.shell_app:
            s.package = ""
            s.long = "NFUA shell: %s" % s.shell_app.get("name", "")
    tool = tool or os.environ.get("NFUA_SERVICES_DPKG_QUERY") or shutil.which("dpkg-query")
    if not tool or tool == "none":
        return {}
    paths = {}
    for s in services:
        if s.fragment and not s.shell_app and s.fragment.startswith(("/usr/", "/lib/", "/etc/")):
            for p in {s.fragment, s.fragment.replace("/usr/lib/", "/lib/", 1), "/usr" + s.fragment
                      if s.fragment.startswith("/lib/") else s.fragment}:
                paths.setdefault(p, []).append(s)
    if not paths:
        return {}
    try:
        r = subprocess.run([tool, "-S"] + sorted(paths), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    pkg_of = {}
    for line in r.stdout.splitlines():
        if ": " not in line:
            continue
        pk, _, path = line.partition(": ")
        pk = pk.split(",")[0].split(":")[0].strip()
        for s in paths.get(path.strip(), []):
            s.package = pk
            pkg_of[pk] = True
    if not pkg_of:
        return {}
    try:
        r = subprocess.run([tool, "-W", "-f", "${Package}\\t${binary:Summary}\\n"] + sorted(pkg_of),
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    summ = {}
    for line in r.stdout.splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            summ[k.split(":")[0]] = v.strip()
    for s in services:
        if s.package and summ.get(s.package):
            s.long = summ[s.package][:1].upper() + summ[s.package][1:]
    return summ


def scan(managers=None, packages=True):
    t0 = time.time()
    sc = Scan()
    managers = managers or {k: sysbus.Manager(k) for k in sysbus.SCOPES}
    for k in sysbus.SCOPES:
        try:
            sc.services += read_scope(managers[k])
        except (GLib.Error, sysbus.BusRefused, OSError) as e:
            sc.errors[k] = sysbus.error_text(e)
    if packages:
        fill_packages(sc.services)
    sc.took = time.time() - t0
    return sc


def long_text(s):
    return getattr(s, "long", "") or ""


def dependents(services, s, kinds=("RequiredBy", "BoundBy", "ConsistsOf", "RequisiteOf")):
    """The RUNNING services that systemd stops too when `s` stops (transitively): the classic "the
    following services will also stop"."""
    by = {x.name: x for x in services if x.scope == s.scope}
    seen, todo, out = {s.name}, [s], []
    while todo:
        cur = todo.pop()
        for k in kinds:
            for n in cur.deps(k):
                if n in seen:
                    continue
                seen.add(n)
                d = by.get(n)
                if d is not None and d.running:
                    out.append(d)
                    todo.append(d)
                elif d is None and n.endswith(".service"):
                    out.append(Service(s.scope, n))
    return sorted(out, key=lambda x: x.display.lower())


# ------------------------------------------------------------------ the user's changes
class ChangeRefused(Exception):
    pass


def agent_in_chain(pid=None, proc="/proc"):
    """The first process (this one or a parent) that carries an agent-session marker variable, as
    "pid (name)", else None. A program started from an agent session through `env -i` or setsid
    still has a parent with them. Fails closed on invalid pid/ppid, loops, deep chains, unreadable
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
                    with open(os.path.join(base, "comm")) as cf:
                        cname = cf.read().strip()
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


def gate(mgr):
    """None when a change may be sent to this manager, else the reason.
    A stand-in manager (tests) always may. The real ones: never from an automation session
    (marker variable in this process or a parent), never with $NFUA_SERVICES_READONLY, never
    inside a test harness."""
    if mgr.fake:
        return None
    if os.environ.get("NFUA_SERVICES_READONLY"):
        return "read-only mode ($NFUA_SERVICES_READONLY): nothing is changed"
    if sysbus.in_harness():
        return "inside a test harness only the stand-in manager may be changed"
    who = agent_in_chain()
    if who:
        return ("started from a %s (marker variable in process %s): the Services window only shows "
                "services there; start it from the desktop (Start menu, Run box services.msc) to change one"
                % (automation.label(), who))
    return None


def blocked_text(why):
    return "Why: %s.\n\nServices does not do this: it would break the running session at once." % (why[:1].upper() + why[1:])


# ------------------------------------------------------------------ warnings (full control, with warnings)
WARNED = ("stop", "restart", "pause", "startup", "recovery")


def warning(s, action, extra=None):
    """The red warning the user must confirm before `action`, or None:
    {"title", "text", "typed": name or None, "recovery": command or None}."""
    if action not in WARNED:
        return None
    typed = None
    rec = None
    sc = "" if s.scope == "system" else "--user "
    if action == "startup" and extra == "Disabled" and s.critical:
        typed = s.name[:-8] if s.name.endswith(".service") else s.name
        rec = ("sudo systemctl %sunmask %s" % (sc, s.name)) if s.scope == "system" else \
            "systemctl --user unmask %s" % s.name
    if not s.protected and not typed:
        return None
    verb = {"stop": "Stop", "restart": "Restart", "pause": "Pause", "recovery": "Change the recovery settings of",
            "startup": "Set the startup type of"}[action]
    why = s.protected or "needed to start this PC's desktop"
    text = "%s %s%s?\n\nWhat it does: %s." % (
        verb, s.display, (" to %s" % extra) if action == "startup" else "", why)
    if action == "stop":
        text += "\n\nThis lasts until the service is started again (Start, or the next restart of the PC)."
    elif action == "restart":
        text += "\n\nThe service is gone for a moment while it restarts."
    elif action == "pause":
        text += "\n\nIts programs are frozen until you choose Resume."
    if action == "startup" and extra == "Disabled":
        text += ("\n\nDisabled masks the unit: systemd refuses to start it, also at the next boot or log on, "
                 "until its startup type is changed back.")
    if typed:
        text += ("\n\nAfter the next restart this PC may have no desktop and no log-on screen. To undo it from a "
                 "text console (Ctrl+Alt+F3): %s\n\nType the service name (%s) to confirm." % (rec, typed))
    return {"title": "Services", "text": text, "typed": typed, "recovery": rec}


# ------------------------------------------------------------------ recovery drop-in
DROPIN = "90-%s.conf" % wire.APP
# the recovery drop-in written before the rename (transition table): this window's own until it
# writes the new one or removes them (backed up first)
OLD_DROPINS = tuple("90-%s.conf" % n for n in wire.old_names())
DROPINS = (DROPIN,) + OLD_DROPINS
RESTART_VALUES = ("no", "on-failure", "always", "on-abnormal", "on-abort", "on-watchdog", "on-success")


def etc_root():
    """Where /etc is (tests: $NFUA_SERVICES_ETC, the stand-in manager's folder)."""
    return os.environ.get("NFUA_SERVICES_ETC") or "/etc"


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def dropin_path(s, name=DROPIN):
    """The real path of this window's recovery drop-in of `s`."""
    if s.scope == "system":
        return "/etc/systemd/system/%s.d/%s" % (s.name, name)
    return os.path.join(config_home(), "systemd", "user", "%s.d" % s.name, name)


def local_path(path):
    """The file to read for `path` (/etc remapped to the stand-in's folder in tests)."""
    if path.startswith("/etc/") and etc_root() != "/etc":
        return os.path.join(etc_root(), path[len("/etc/"):])
    return path


def _num(v):
    v = float(v)
    return ("%d" % v) if v == int(v) else ("%g" % v)


def dropin_text(s, rec):
    r = rec.get("restart", "no")
    if r not in RESTART_VALUES:
        raise ChangeRefused("Restart must be one of %s" % ", ".join(RESTART_VALUES))
    rsec, burst, iv = float(rec.get("restart_sec", 0)), int(rec.get("burst", 0)), float(rec.get("interval_sec", 0))
    if not (0 <= rsec <= 86400 and 0 <= burst <= 1000 and 0 <= iv <= 86400):
        raise ChangeRefused("values out of range (restart after 0-86400 s, 0-1000 starts in 0-86400 s)")
    return ("# Recovery settings of %s, written by Services (%s) on %s.\n"
            "# Delete this file (and reload systemd) to go back to the unit file's own settings.\n"
            "[Unit]\nStartLimitIntervalSec=%s\nStartLimitBurst=%d\n\n[Service]\nRestart=%s\nRestartSec=%s\n"
            % (s.name, wire.APP, time.strftime("%Y-%m-%d %H:%M:%S"), _num(iv), burst, r, _num(rsec)))


def backup_dir():
    return os.path.join(data_dir(), "backups")


def log_change(scope, unit, action, result, detail=""):
    os.makedirs(data_dir(), exist_ok=True)
    line = "%s\t%s\t%s\t%s\t%s%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), scope, unit, action, result,
                                       ("\t" + detail.replace("\n", " ")) if detail else "")
    with open(os.path.join(data_dir(), "changes.log"), "a") as f:
        f.write(line)
    return line


ACTION_WORDS = {"start": "Start", "stop": "Stop", "restart": "Restart", "pause": "Pause", "resume": "Resume"}


class Changes:
    """Every change the window can make. Each is one user click; each is logged with its result."""

    def __init__(self, managers=None):
        self.managers = managers or {k: sysbus.Manager(k) for k in sysbus.SCOPES}
        self._lock = threading.Lock()

    def _mgr(self, s):
        return self.managers[s.scope]

    def check(self, s, action):
        mgr = self._mgr(s)
        why = gate(mgr)
        if why:
            raise ChangeRefused(why)
        ok, why = s.allowed().get(action, (False, "unknown action"))
        if not ok:
            raise ChangeRefused(why)

    def do(self, s, action, extra=None, confirmed=False):
        """Run one action on service `s` (a Service). Returns the log line; raises ChangeRefused
        or GLib.Error (polkit refusal, systemd error), both logged. A warned action needs
        `confirmed` (True; the typed service name where the warning asks for it)."""
        label = describe(action, extra)
        try:
            self.check(s, action)
            w = warning(s, action, extra)
            if w and not confirmed:
                raise ChangeRefused("the warning was not confirmed: " + w["text"].split("\n")[0])
            if w and w["typed"] and str(confirmed).strip().lower() != w["typed"].lower():
                raise ChangeRefused("the service name was not typed (%s)" % w["typed"])
        except ChangeRefused as e:
            log_change(s.scope, s.name, label, "refused", str(e))
            raise
        mgr = self._mgr(s)
        undo = None
        try:
            with self._lock:
                if action == "start":
                    mgr.change("StartUnit", (s.name, "replace"), "(ss)")
                elif action == "stop":
                    mgr.change("StopUnit", (s.name, "replace"), "(ss)")
                elif action == "restart":
                    mgr.change("RestartUnit", (s.name, "replace"), "(ss)")
                elif action == "pause":
                    mgr.change("FreezeUnit", (s.name,), "(s)")
                elif action == "resume":
                    mgr.change("ThawUnit", (s.name,), "(s)")
                elif action == "startup":
                    self._startup(mgr, s, extra)
                elif action == "recovery":
                    undo = self._recovery(mgr, s, extra)
                else:
                    raise ChangeRefused("unknown action %s" % action)
        except (GLib.Error, sysbus.RootWriteFailed, OSError, ChangeRefused) as e:
            denied = isinstance(e, GLib.Error) and sysbus.access_denied(e)
            log_change(s.scope, s.name, label, "denied" if denied else "failed",
                       sysbus.error_text(e) if isinstance(e, GLib.Error) else str(e))
            raise
        return log_change(s.scope, s.name, label, "done", undo or undo_hint(s, action, extra))

    def _recovery(self, mgr, s, rec):
        """Write (rec = dict) or remove (rec = "remove") this window's drop-in, then reload. The
        old file is copied to backups/ first. Returns the undo hint."""
        path = dropin_path(s)
        text = None if rec == "remove" else dropin_text(s, rec)
        old = None
        try:
            with open(local_path(path)) as f:
                old = f.read()
        except OSError:
            pass
        bdir = os.path.join(backup_dir(), time.strftime("%Y%m%d-%H%M%S-") + s.name)
        if old is not None:
            os.makedirs(bdir, exist_ok=True)
            with open(os.path.join(bdir, DROPIN), "w") as f:
                f.write(old)
        olds = [n for n in OLD_DROPINS if os.path.exists(local_path(dropin_path(s, n)))]
        if text is None and old is None and not olds:
            raise ChangeRefused("there are no recovery settings of this window to remove")
        for n in olds:                      # written before the rename: backed up, then removed
            os.makedirs(bdir, exist_ok=True)
            shutil.copy2(local_path(dropin_path(s, n)), os.path.join(bdir, n))
            if s.scope == "system":
                mgr.root_file("remove", dropin_path(s, n))
            else:
                os.remove(dropin_path(s, n))
        if text is None and old is None:
            mgr.change("Reload", (), None)
            return "undo: copy %s back to %s and reload" % (os.path.join(bdir, olds[0]), dropin_path(s, olds[0]))
        if s.scope == "system":
            mgr.root_file("remove" if text is None else "write", path, text)
            try:
                with open(local_path(path)) as f:
                    back = f.read()
            except OSError:
                back = None
            if back != text:
                raise ChangeRefused("the drop-in %s does not hold what was written" % path)
        else:
            if text is None:
                os.remove(path)
                try:
                    os.rmdir(os.path.dirname(path))
                except OSError:
                    pass
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".tmp", "w") as f:
                    f.write(text)
                os.replace(path + ".tmp", path)
        mgr.change("Reload", (), None)
        if old is not None:
            return "undo: Properties > Recovery > restore, or copy %s back to %s and reload" % (
                os.path.join(bdir, DROPIN), path)
        return "undo: Properties > Recovery > Use the unit file's settings (deletes %s)" % path

    def _startup(self, mgr, s, kind):
        if kind not in STARTUP_TYPES:
            raise ChangeRefused("startup type must be one of %s" % ", ".join(STARTUP_TYPES))
        ok, why = s.startup_choices()[kind]
        if not ok:
            raise ChangeRefused(why)
        masked = s.file_state in ("masked", "masked-runtime")
        if kind == "Disabled":
            if not masked:
                if s.file_state in ENABLEABLE:
                    mgr.change("DisableUnitFiles", ([s.name], False), "(asb)")
                mgr.change("MaskUnitFiles", ([s.name], False, False), "(asbb)")
        else:
            if masked:
                mgr.change("UnmaskUnitFiles", ([s.name], False), "(asb)")
            if kind == "Automatic":
                mgr.change("EnableUnitFiles", ([s.name], False, False), "(asbb)")
            elif s.file_state in ("enabled", "enabled-runtime", "linked", "linked-runtime"):
                mgr.change("DisableUnitFiles", ([s.name], False), "(asb)")
        mgr.change("Reload", (), None)


def describe(action, extra):
    if action == "recovery":
        if extra == "remove":
            return "recovery remove (unit file settings)"
        if isinstance(extra, dict):
            return "recovery Restart=%s RestartSec=%s StartLimitBurst=%s StartLimitIntervalSec=%s" % (
                extra.get("restart"), extra.get("restart_sec"), extra.get("burst"), extra.get("interval_sec"))
    return action + (" " + str(extra) if extra else "")


def parse_dropin(text):
    out = {}
    keys = {"Restart": "restart", "RestartSec": "restart_sec", "StartLimitBurst": "burst",
            "StartLimitIntervalSec": "interval_sec"}
    for line in text.splitlines():
        k, eq, v = line.strip().partition("=")
        if eq and k in keys:
            out[keys[k]] = v.strip() if k == "Restart" else float(v)
    out.setdefault("restart", "no")
    for k in ("restart_sec", "burst", "interval_sec"):
        out.setdefault(k, 0)
    out["burst"] = int(out["burst"])
    return out


def undo_hint(s, action, extra):
    sc = "" if s.scope == "system" else "--user "
    if action == "stop":
        return "undo: systemctl %sstart %s" % (sc, s.name)
    if action == "start":
        return "undo: systemctl %sstop %s" % (sc, s.name)
    if action == "pause":
        return "undo: systemctl %sthaw %s" % (sc, s.name)
    if action == "resume":
        return "undo: systemctl %sfreeze %s" % (sc, s.name)
    if action == "startup":
        before = s.startup.split(" (")[0]
        return "was %s (%s)" % (before, s.file_state)
    return ""


def changes_log_path():
    return os.path.join(data_dir(), "changes.log")


def as_text_rows(services):
    return [(s.display, long_text(s), s.status, s.startup, s.logon) for s in services]


def match(services, text):
    """A service by unit name (with or without .service), display name or id; None when none."""
    t = text.strip()
    if not t:
        return None
    low = t.lower()
    for s in services:
        if s.id == t or s.name == t or s.name == t + ".service":
            return s
    for s in services:
        if s.display.lower() == low or s.name.lower() in (low, low + ".service"):
            return s
    hits = [s for s in services if fnmatch.fnmatch(s.name.lower(), "*%s*" % low)]
    return hits[0] if len(hits) == 1 else None
