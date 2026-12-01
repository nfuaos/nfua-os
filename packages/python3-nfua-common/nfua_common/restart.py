"""Start and restart resident apps cleanly (standard library only).

House rule: a resident app is (re)started as a `systemd-run --user --collect` unit
with the desktop session's environment, taken from a program the session itself started, never
with the variables of an automation shell.

    env, donor = session_env()                       # None, "" when no Xfce session is found
    ok, detail = start_unit(argv, "nfua-alttab", env, restart_on_failure=True)
    ok, detail = restart(argv, "nfua-alttab", quit=lambda: ..., alive=lambda: ...)

Testing an app's own --restart path (it must never stop the real fixed unit): with
`$NFUA_COMMON_RESTART_TEST=<file>` set, which every harness of nfua_common.testing does,
systemd is never touched. `stop_unit` and `start_unit` write what they WOULD have done as one
JSON line each into the file, `start_unit` then starts the command detached (so the new copy
really comes up and `ready()` can be checked), and `session_env()` gives the test's own
environment instead of the real desktop's. `restart.test_calls()` reads the lines back:

    ok, detail = restart.restart(argv, "nfua-x", quit=..., alive=..., restart_on_failure=True)
    calls = restart.test_calls()         # [{"op": "stop", "unit": "nfua-x"}, {"op": "start", ...}]

Fixed unit names (0.2.16, the user's "tidy the services"): data/units.json lists every shell
resident once (the same rows as the shell's units.toml): a fixed name, a plain description and
its old names. `start_unit` / `stop_unit` / `restart` turn any old name an app passes
(its pre-rename unit name, numbered copies such as edge-grab-<n>) into the fixed name, give the
table's description, never number a resident, and stop + reset-failed every old name too.
`unit_for("alttab" | <its old unit name> | "nfua-alttab")` -> ("nfua-alttab", "Task switcher (Alt+Tab)").
Test mode records "unit" as the app asked for it and "real_unit" / "real_description" as used.

Login autostart (0.2.21): a resident's autostart entry starts `run.py --daemon` straight from the
session, outside its fixed unit. `adopt("clipboard", argv)` right after the app's own "already
running?" check moves it: when this process is not in a unit of its own, a user manager exists and
this is not a test, sandbox or agent session, the same command is started as the fixed unit and
True comes back (the caller exits); otherwise False (run inline). Never loops (the unit's copy
carries NFUA_IN_UNIT=<unit> and runs in the unit's cgroup), never stops a running fixed unit and
never stops the old unit the caller itself runs in.

Model: nfua-alttab.py (environment, fixed unit, stop + reset-failed), nfua-shell.py (quit, wait,
refuse to start while the old copy lives), nfua-desktop/install.py (scope variant and the
detached fallback), snip.py (systemd-run can print "Failed" and still exit 0).
"""

import os
import pwd
import shutil
import subprocess
import threading
import time
from nfua_common import automation, legacy

# Never carried into a started app. Prefixes, except the names in DROP_EXACT.
SYSTEMD_DROP_PREFIXES = ("INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "SYSTEMD_EXEC_PID",
                         "MEMORY_PRESSURE_", "MANAGERPID")
DROP_EXACT = ("_",)


def __getattr__(name):
    if name == "AGENT_ENV_PREFIXES":
        return automation.prefixes()
    if name == "DROP_PREFIXES":
        return automation.prefixes() + SYSTEMD_DROP_PREFIXES
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
DONORS = ("xfce4-session", "xfsettingsd", "xfwm4")        # programs the session itself starts
TEST = "NFUA_COMMON_RESTART_TEST"    # test mode: a file that gets one JSON line per unit call
REAL_DISPLAYS = (":0", ":0.0")
LOGIND_MAX_DISPLAY = 98              # 0.2.32: :99 = automation browser, :100+ = test servers: never a donor
SCOPE_SETTLE = 0.5                   # 0.2.32: seconds a scope start is watched for an early failure


def real_home():
    """The user's home from the password database: a test sandbox changes $HOME, not this."""
    return pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (real launches outside tests; tests use restart's test mode)


def clean_env(env=None, drop_prefixes=(), keep_display=True):
    """`env` (default: ours) without the variables that must not travel: agent-session prefixes
    (`automation.prefixes()`), systemd's per-unit variables, `_`, anything in `drop_prefixes`,
    and values with a newline (systemd-run cannot pass them)."""
    env = dict(os.environ if env is None else env)
    drop = automation.prefixes() + SYSTEMD_DROP_PREFIXES + tuple(drop_prefixes)
    out = {k: v for k, v in env.items()
           if not k.startswith(drop) and k not in DROP_EXACT and "\n" not in v and k}
    if not keep_display:
        for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"):
            out.pop(k, None)
    return out


def proc_env(pid):
    """Environment of a process as a dict, or None when it cannot be read."""
    try:
        with open("/proc/%s/environ" % pid, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    env = {}
    for kv in raw.split(b"\0"):
        k, sep, v = kv.partition(b"=")
        if sep and k:
            env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return env


# ----------------------------------------------------------------------------- fixed unit names (0.2.16)
UNITS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "units.json")
_units = None


def units():
    """The resident table: [{"name", "app", "description", "exec", "old", "main"?}] (data/units.json)."""
    global _units
    if _units is None:
        import json
        with open(UNITS_FILE, encoding="utf-8") as f:
            _units = json.load(f)["units"]
    return [dict(u) for u in _units]


def _plain(name):
    return name[:-len(".service")] if name.endswith(".service") else name


def old_matches(name, pattern):
    """NAME is an old name PATTERN stands for: the exact name, or for "<x>-*" `<x>-<digits>` only
    (a named sibling such as <x>-fmproxy is not an old copy)."""
    if pattern.endswith("-*"):
        base = pattern[:-2]
        return name.startswith(base + "-") and name[len(base) + 1:].isdigit()
    return name == pattern


def unit_row(app_or_name):
    """The table row for an app id, a fixed name or an old name (".service" allowed); None."""
    n = _plain(app_or_name or "")
    rows = units()
    for u in rows:
        if n == u["name"]:
            return u
    for u in rows:
        if n and n == u.get("app"):
            return u
    for u in rows:
        if any(old_matches(n, p) for p in u.get("old", ())):
            return u
    base, sep, suffix = n.rpartition("-")
    candidates = [n] + ([base] if sep and suffix.isdigit() else [])
    for cand in candidates:
        mapped = legacy.new_of("name", cand)
        if mapped:
            for u in rows:
                if mapped == u["name"]:
                    return u
    return None


def unit_for(app_or_old_name):
    """(fixed unit, plain description) for an app id, an old unit name or the fixed name; a name
    the table does not know comes back as it is with "" (not a shell resident)."""
    u = unit_row(app_or_old_name)
    if u is None:
        return _plain(app_or_old_name), ""
    return u["name"], u["description"]


def old_names(unit):
    """The old-name globs of a fixed unit for systemctl (`<x>-*` -> `<x>-[0-9]*`), [] for others."""
    u = unit_row(unit)
    if u is None:
        return []
    out = [p[:-1] + "[0-9]*" if p.endswith("-*") else p for p in u.get("old", ())]
    for o in legacy.old("name", u["name"]):
        for g in (o, o + "-[0-9]*"):
            if g not in out:
                out.append(g)
    return out


# ----------------------------------------------------------------------------- moving into the fixed unit (0.2.21)
IN_UNIT = "NFUA_IN_UNIT"


def cgroup_unit(path="/proc/self/cgroup"):
    """The unit this process runs in ("nfua-osd.service", "session-2.scope", "app.slice" ...), or ""."""
    try:
        with open(path) as f:
            return f.read().strip().splitlines()[-1].rsplit("/", 1)[-1]
    except (OSError, IndexError):
        return ""


def unit_active(unit, env=None):
    """systemd's ActiveState of a user unit ("active", "inactive", ...), "" when it cannot be asked."""
    name = unit if "." in unit else unit + ".service"
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "ActiveState", "--value", name],
                           capture_output=True, text=True, timeout=10, env=env)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def adopt_reason(app_id, env=None, cgroup=None, manager=None, active=None):
    """Why `adopt` would run inline (a sentence), or "" when it would start the fixed unit."""
    row = unit_row(app_id)
    if row is None:
        return "not a shell resident"
    env = os.environ if env is None else env
    fixed = row["name"]
    if env.get(IN_UNIT):
        return "already started by its unit (%s=%s)" % (IN_UNIT, env.get(IN_UNIT))
    if automation.in_environ(env):
        return "an " + automation.label()
    if env.get("NFUA_HARNESS") or legacy.getenv(TEST, environ=env):
        return "a test harness"
    home = env.get("HOME") or ""
    if home and os.path.realpath(home) != os.path.realpath(real_home()):
        return "a sandbox (HOME is not the user's)"
    cg = cgroup_unit() if cgroup is None else cgroup
    if cg.endswith(".service"):
        name = cg[:-len(".service")]
        if name == fixed or old_matches(name, fixed + "-*"):
            return "already in its unit %s" % cg
        if unit_row(name) is not None:
            return "in the old unit %s (a restart moves it; stopping it here would end this process)" % cg
    if not (have_user_manager(dict(env)) if manager is None else manager):
        return "no systemd user manager"
    state = unit_active(fixed, env=_manager_env(dict(env))) if active is None else active
    if state in ("active", "activating", "reloading"):
        return "its unit %s is already %s" % (fixed, state)
    return ""


def adopt(app_id, argv, env=None, cgroup=None, manager=None, active=None, runner=None, **start_options):
    """Move a resident that its login autostart started straight from the session into its fixed
    unit (see the module text). ARGV: the full command (e.g. [sys.executable, run.py, "--daemon"]).
    True: the fixed unit now runs it, the caller should exit; False: run inline. Call it AFTER the
    app's own single-instance check. In test mode (no `runner`) nothing is started: the call is
    recorded ({"op": "adopt", "unit", "argv", "reason"}) and False comes back."""
    row = unit_row(app_id)
    if test_file() and runner is None:
        _record({"op": "adopt", "unit": row["name"] if row else app_id, "argv": list(argv), "reason": "test mode"})
        return False
    env = dict(os.environ if env is None else env)
    why = adopt_reason(app_id, env, cgroup, manager, active)
    if why:
        return False
    uenv = clean_env(env)
    uenv[IN_UNIT] = row["name"]
    ok, detail = start_unit(list(argv), row["name"], env=uenv, fallback=False, runner=runner, **start_options)
    if not ok:
        import sys
        print("%s: %s; running inline" % (row["name"], detail), file=sys.stderr)
    return bool(ok)


def test_file():
    """The record file when test mode is on (see the module text), else None."""
    return legacy.getenv(TEST) or None


def _record(entry):
    import json
    try:
        with open(test_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def test_calls(clear=False):
    """The unit calls recorded in test mode, oldest first: dicts with "op" ("stop" / "start"),
    "unit", and for a start "argv", "scope", "fixed", "restart_on_failure", "kill_children",
    "description", "properties", "command" (the systemd-run line that was NOT run) and "env"
    (names only). clear=True empties the record afterwards."""
    import json
    out = []
    p = test_file()
    if not p:
        return out
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
        if clear:
            open(p, "w").close()
    except OSError:
        pass
    return out


def is_agent_env_key(k):
    """True when environment variable name K belongs to an AI agent session."""
    return automation.is_agent_env_key(k)


def agent_env_vars(env=None):
    """Sorted agent-session marker variable names in ENV (default: os.environ)."""
    return automation.agent_env_vars(env)


def agent_in_tree(pid=None, stop_pid=1, proc="/proc", max_depth=None):
    """Pid of the first ancestor from PID up to STOP_PID/1 carrying agent markers, -1 fail-closed, else None."""
    return automation.agent_in_tree(
        pid=pid, stop_pid=stop_pid, proc=proc,
        max_depth=automation.MAX_DEPTH if max_depth is None else max_depth,
    )


def _loginctl(args):
    try:
        r = subprocess.run(["loginctl", "--no-pager"] + list(args), capture_output=True, text=True, timeout=3,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _props(text):
    out = {}
    for line in (text or "").splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip()
    return out


def logind_display(run=None, uid=None):
    """The X display of this user's own logind graphical session (0.2.32), or None. `loginctl
    show-user UID -p Display` names the user's graphical session; its Display counts only when the
    session is this user's (User = UID), local (Remote=no), Type x11, Class user, State active or
    online, and the display is :1 .. :98. Never :99 (automation browser) or :100+ (the test
    servers); :0 is REAL_DISPLAYS already. `run(args) -> stdout` stands in for loginctl in tests."""
    run = run or _loginctl
    uid = os.getuid() if uid is None else uid
    sid = _props(run(["show-user", str(uid), "-p", "Display"])).get("Display", "")
    if not sid:
        return None
    p = _props(run(["show-session", sid, "-p", "Display", "-p", "Type", "-p", "Remote", "-p", "Class",
                    "-p", "State", "-p", "User"]))
    if (p.get("User") != str(uid) or p.get("Remote") != "no" or p.get("Type") != "x11" or p.get("Class") != "user"
            or p.get("State") not in ("active", "online")):
        return None
    return session_display(p.get("Display", ""))


def session_display(d):
    """":N" when D (":N" or ":N.0") may be a user session's display outside :0: N in 1 .. 98, else None."""
    d = d or ""
    num = d[1:-2] if d.endswith(".0") else d[1:]
    if not d.startswith(":") or not num.isdigit() or not 1 <= int(num) <= LOGIND_MAX_DISPLAY:
        return None
    return ":" + str(int(num))


def session_env(drop_prefixes=(), own_ok=True, displays=REAL_DISPLAYS, proc="/proc", logind=None):
    """(env, donor): the desktop session's environment and where it came from.

    Our own environment is used when it is already a session one (no agent-session variable and a
    DISPLAY, e.g. started from a hotkey or the autostart); otherwise it is read from
    xfce4-session, xfsettingsd or xfwm4 of the same user, same home, on the real screen and free
    of agent-session variables. (None, "") when nothing fits. In test mode: always our own
    environment (a test must never start something with the real desktop's).

    The real screen is :0 (REAL_DISPLAYS). 0.2.32: when no donor is on :0 (a Switch user session
    on :1, a machine whose session is not :0), the display of this user's own logind graphical
    session is accepted, and only that one (`logind_display`; never :99 / :100+). `logind` = a
    function giving that display (tests); by default logind is asked only for the real /proc and
    the default `displays`."""
    if test_file():
        return clean_env(os.environ, drop_prefixes), "test mode: own environment"
    if own_ok and not automation.in_environ(os.environ) and os.environ.get("DISPLAY"):
        return clean_env(os.environ, drop_prefixes), "own environment"
    env, donor = _donor_env(drop_prefixes, displays, proc)
    if env is None and tuple(displays) == REAL_DISPLAYS:
        if logind is None and proc == "/proc":
            logind = logind_display
        d = session_display(logind()) if logind else None     # checked here too: never :0 again, :99, :100+
        if d:
            env, donor = _donor_env(drop_prefixes, (d, d + ".0"), proc)
            if env is not None:
                donor += " on %s (this user's logind session)" % d
    return env, donor


def _donor_env(drop_prefixes, displays, proc):
    uid, home = os.getuid(), real_home()
    found = {}
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        pids = []
    for pid in pids:
        try:
            if os.stat("%s/%s" % (proc, pid)).st_uid != uid:
                continue
            with open("%s/%s/comm" % (proc, pid)) as f:
                comm = f.read().strip()
        except OSError:
            continue
        if comm not in DONORS or comm in found:
            continue
        env = proc_env(pid) if proc == "/proc" else _read_env("%s/%s/environ" % (proc, pid))
        if not env or automation.in_environ(env):
            continue
        if env.get("HOME", home) != home or env.get("DISPLAY") not in displays:
            continue
        found[comm] = (env, int(pid))
    for comm in DONORS:
        if comm in found:
            env, pid = found[comm]
            return clean_env(env, drop_prefixes), "%s (pid %d)" % (comm, pid)
    return None, ""


def _read_env(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    return {k.decode("utf-8", "replace"): v.decode("utf-8", "replace")
            for k, _, v in (kv.partition(b"=") for kv in raw.split(b"\0")) if k}


def have_user_manager(env=None):
    """True when `systemd-run --user` can work: the program exists and the user manager's
    private socket is there (without it systemd-run prints "Failed to connect" and may exit 0)."""
    runtime = (env or os.environ).get("XDG_RUNTIME_DIR", "")
    return bool(shutil.which("systemd-run")) and bool(runtime) and \
        os.path.exists(os.path.join(runtime, "systemd", "private"))


def unit_command(argv, unit, env, scope=False, restart_on_failure=False, description="",
                 kill_children=False, properties=()):
    """The systemd-run command line. Service units get the environment as --setenv; a scope
    inherits the caller's, so start it with `env=` on the Popen instead (start_unit does)."""
    cmd = ["systemd-run", "--user", "--collect", "--quiet", "--unit=" + unit]
    if scope:
        cmd.insert(3, "--scope")
    if description:
        cmd.append("--description=" + description)
    if not scope:
        if not kill_children:
            cmd += ["-p", "KillMode=process"]        # programs the app launched outlive its unit
        if restart_on_failure:
            cmd += ["-p", "Restart=on-failure", "-p", "RestartSec=1"]
        cmd += ["-p", "SuccessExitStatus=SIGTERM 143"]
    for p in properties:
        cmd += ["-p", p]
    if not scope:
        cmd += ["--setenv=%s=%s" % kv for kv in sorted(env.items())]
    return cmd + ["--"] + list(argv)


def _systemctl(*args, env=None):
    try:
        subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=20, env=env)
    except (OSError, subprocess.SubprocessError):
        pass


def unit_load_state(unit, env=None):
    """systemd's LoadState of a user unit ("loaded", "not-found", …), "" when it cannot be asked."""
    name = unit if "." in unit else unit + ".service"
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "LoadState", "--value", name],
                           capture_output=True, text=True, timeout=10, env=env)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def stop_unit(unit, env=None, settle=3.0):
    """Stop a fixed-name unit and clear a failed state, so the name can be used again; then wait
    (at most `settle` seconds) until systemd has dropped the transient unit (LoadState not-found).
    A transient unit can stay "loaded, inactive (dead)" for a moment after its program quit, and
    systemd-run then refuses the name ("already loaded", 2026-11-16, Start menu down for 20 s).
    Also stops what a fallback start left: units named `<unit>-<digits>` (start_unit below).
    0.2.16: a shell resident's old name is turned into its fixed name, and every old name of it
    is stopped and reset-failed too. Returns True when the name is free (always True in test mode)."""
    asked = _plain(unit)
    fixed, _desc = unit_for(asked) if "." not in asked else (asked, "")
    olds = old_names(fixed)
    name = fixed if "." in fixed else fixed + ".service"
    if test_file():
        _record({"op": "stop", "unit": asked, "real_unit": fixed, "old": olds})
        return True
    base = name[:-len(".service")] if name.endswith(".service") else None
    extra = [base + "-[0-9]*.service"] if base else []
    extra += [o + ".service" for o in olds]
    _systemctl("stop", name, *extra, env=env)
    _systemctl("reset-failed", name, *extra, env=env)
    if not base or settle <= 0:
        return True
    return wait_until(lambda: unit_load_state(name, env=env) in ("not-found", ""), settle, step=0.1)


def start_detached(argv, env, cwd=None, log=None):
    """Plain detached start (own session, no terminal): the fallback and the test-sandbox way."""
    out = open(log, "ab") if log else subprocess.DEVNULL
    try:
        p = subprocess.Popen(list(argv), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                             start_new_session=True, cwd=cwd or env.get("HOME") or real_home())
        # someone must wait for the child: no zombie while we live, and no "subprocess is still
        # running" ResourceWarning when the Popen object would be dropped
        threading.Thread(target=p.wait, name="nfua-common-child-%d" % p.pid, daemon=True).start()
    finally:
        if log:
            out.close()
    return True, "detached"


def launch(argv, cwd=None, env=None, drop_prefixes=(), log=None):
    """Start a program the user asked for (a file's viewer, a search result, a Run command):
    detached, home as working folder, with `scale.child_env()`: the session's environment
    without what this app set for itself (Qt scaling switched off, agent markers, its own test
    variables in `drop_prefixes`). Raises OSError when the program cannot be started."""
    from nfua_common import scale
    if env is None:
        env = scale.child_env(drop_prefixes=drop_prefixes)
    return start_detached(argv, env, cwd=cwd, log=log)


def start_unit(argv, unit, env=None, fixed=True, scope=False, restart_on_failure=False,
               description="", kill_children=False, properties=(), fallback=True, log=None,
               runner=None):
    """Start `argv` as a user unit with environment `env` (default: session_env()).

    fixed=True  -> unit name as given; an old unit of that name is stopped and reset first.
    fixed=False -> `<unit>-<unix time>` (a second copy may run next to an old one).
    scope=True  -> a scope instead of a service (taskbar, desktop: started programs stay
                   outside, nothing is restarted by systemd). 0.2.32: watched SCOPE_SETTLE s for an
                   early failure (ok False then), reaped when it ends (`_scope_start`).
    Without a user manager (test sandbox, bare console) it falls back to a detached start when
    `fallback` is true. Returns (ok, detail)."""
    if env is None:
        env, donor = session_env()
        if env is None:
            return False, "no desktop session found to take the environment from"
    asked = unit
    row = unit_row(unit)
    if row is not None:                                # 0.2.16: a shell resident: its fixed name, never a number
        unit, fixed, description = row["name"], True, row["description"]
    name = unit if fixed else "%s-%d" % (unit, int(time.time()))
    if test_file() and not runner:
        if fixed:
            stop_unit(asked if row is not None else name)  # recorded under the name the app asked for
        asked_name = asked if (fixed or row is not None) else "%s-%d" % (asked, int(time.time()))
        _record({"op": "start", "unit": asked_name, "real_unit": name, "real_description": description,
                 "argv": list(argv), "scope": bool(scope), "fixed": bool(fixed),
                 "restart_on_failure": bool(restart_on_failure), "kill_children": bool(kill_children),
                 "description": description, "properties": list(properties), "env": sorted(env),
                 "command": unit_command(argv, name, {}, scope=scope, restart_on_failure=restart_on_failure,
                                         description=description, kill_children=kill_children, properties=properties)})
        start_detached(argv, env, log=log)
        return True, "test mode: unit %s recorded, started detached" % name
    if not have_user_manager(env):
        if not fallback:
            return False, "no systemd user manager"
        return start_detached(argv, env, log=log)
    if fixed:
        stop_unit(name, env=_manager_env(env))
    cmd = unit_command(argv, name, env, scope=scope, restart_on_failure=restart_on_failure,
                       description=description, kill_children=kill_children, properties=properties)
    if runner:                                         # tests: see the command, run nothing
        return runner(cmd, env)
    if scope:
        ok, why, _p = _scope_start(cmd, env)
        return (True, "scope " + name) if ok else (False, "scope %s: %s" % (name, why))
    ok, msg = _systemd_run(cmd, env)
    if not ok and fixed and _name_taken(msg):
        # the old unit is still loaded although its program is gone: clear it once more and wait,
        # then use `<unit>-<time>`; never leave the app down with the old copy already gone
        menv = _manager_env(env)
        _systemctl("reset-failed", name + ".service", env=menv)
        wait_until(lambda: unit_load_state(name, env=menv) in ("not-found", ""), 2.0, step=0.1)
        ok, msg = _systemd_run(cmd, env)
        if not ok and _name_taken(msg):
            alt = "%s-%d" % (unit, int(time.time()))
            cmd = unit_command(argv, alt, env, scope=scope, restart_on_failure=restart_on_failure,
                               description=description, kill_children=kill_children, properties=properties)
            ok, msg2 = _systemd_run(cmd, env)
            if ok:
                return True, "unit %s (the name %s was still loaded: started under the fallback name)" % (alt, name)
            msg = msg + "; fallback " + alt + ": " + msg2
    if not ok:
        return False, "systemd-run failed: " + msg
    return True, "unit " + name


def _scope_start(cmd, env, settle=None):
    """(ok, why, Popen or None) of a `systemd-run --scope` start (0.2.32). In scope mode systemd-run
    becomes the program itself, so it is watched for SCOPE_SETTLE seconds: an exit with a non-zero
    status in that time (the scope was refused: no user manager, a name taken; or the program
    failed at once) is a failure; still running = started, and a thread reaps it when it ends (no
    zombie while we live). Its output stays at /dev/null: a pipe would block or break a program that
    lives on."""
    try:
        p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True,
                             cwd=env.get("HOME") or real_home())
    except OSError as e:
        return False, "systemd-run could not be started: %s" % e, None
    try:
        rc = p.wait(timeout=SCOPE_SETTLE if settle is None else settle)
    except subprocess.TimeoutExpired:
        threading.Thread(target=p.wait, name="nfua-common-scope-%d" % p.pid, daemon=True).start()
        return True, "running", p
    if rc != 0:
        return False, "systemd-run --scope exited with %d at once (scope refused or the program failed)" % rc, p
    return True, "ended at once with 0", p


def _name_taken(msg):
    return "already loaded" in msg or "fragment file" in msg


def _systemd_run(cmd, env):
    """(ok, message) of one systemd-run call (it can print "Failed" and still exit 0)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=_manager_env(env),
                           cwd=env.get("HOME") or real_home())
    except (OSError, subprocess.SubprocessError) as e:
        return False, "systemd-run: %s" % e
    msg = " ".join((r.stderr or r.stdout).split())[:300]
    if r.returncode != 0 or "Failed" in msg:
        return False, msg or "exit %d" % r.returncode
    return True, msg


def _manager_env(env):
    """Environment for systemctl / systemd-run themselves: ours, pointed at the same user
    manager as `env`."""
    e = dict(os.environ)
    for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if env.get(k):
            e[k] = env[k]
    return e


def wait_until(cond, seconds, step=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def restart(argv, unit, quit=None, alive=None, ready=None, env=None, quit_wait=5.0,
            ready_wait=10.0, **start_options):
    """Quit the running copy, wait until it is gone, start a clean one, wait until it answers.

    quit():  asks the running copy to end (its own --quit path); may be None.
    alive(): True while the old copy still runs (e.g. `lambda: instance.ask(...) is not None`).
    ready(): True once the new copy answers; default = alive.
    The new copy is NOT started while the old one is still there. Returns (ok, detail)."""
    if env is None:
        env, donor = session_env()
        if env is None:
            return False, "no desktop session found to take the environment from"
    if quit:
        try:
            quit()
        except Exception as e:                       # the old copy may be hung or already gone
            pass
    if (start_options.get("fixed", True) or unit_row(unit) is not None) and not start_options.get("scope") and \
            (test_file() or have_user_manager(env)):
        stop_unit(unit, env=_manager_env(env))
    if alive and not wait_until(lambda: not alive(), quit_wait):
        return False, "the running copy did not quit: not started again"
    ok, detail = start_unit(argv, unit, env, **start_options)
    if not ok:
        return ok, detail
    ready = ready or alive
    if ready and not wait_until(ready, ready_wait):
        return False, "started (%s) but not answering" % detail
    return True, detail
