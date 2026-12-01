#!/usr/bin/python3
"""nfua-shell: one command over all the shell apps in <apps>.

Both `nfua-shell` and its legacy compat link run the same code.

    nfua-shell --status [--json]            one line per app: running, pid, memory, how it starts, git
    nfua-shell --restart [app…] [--dry-run] restart resident apps, each by its own documented path
    nfua-shell --test [app[:suite]…]        run the projects' own safe test suites (--jobs at once);
                                            with NO app named: every app (the whole-shell run).
                                            `--test shell` is only nfua-shell's own suites
                     [--slow] [--force] [--list] [--dry-run]
                     [--jobs N]             up to N suites of this run at once (default: test_slots in
                                            apps.toml, 6); never two of one app, exclusive ones alone
                     [--wait [MIN]|--no-wait]  when the first suite has no slot: wait in line up to MIN
                                            minutes (default 90) instead of being refused; on by itself
                                            (90) when stdin is not a terminal (a non-interactive call)
                     [--orphans]            only list the Xvfb servers that belong to no running test slot
    nfua-shell --brand-check [app…|--all] [--detail] [--json] [--tree PATH]…
                                            banned third-party brand words in tracked text and file
                                            names, known asset hashes, personal details and the slot
                                            manifest, per repo with counts, and the root LICENSE
                                            (needs nfua_common 0.2.0+; every --test run ends with it,
                                            report only). --tree: a worktree OR an exported tree
                                            without git (build/src/<repo>); trees and no app = only them
                     [--shipped]            brand hits of the files the package carries only (no tests/,
                                            docs, packaging; apps.toml not_shipped): gate A's budget
                     [--release]            the release gate (phase 4b): also FAILS on slot origins
                                            that are third-party / unknown, missing sources, known
                                            asset hashes (the library's assets.release_check, 0.2.10+)
                                            and on files with no known licence or no root LICENSE
    nfua-shell --units [--json]             the residents' fixed user units (units.toml): state, old
                                            names still loaded; --restart APP|UNIT uses them
    nfua-shell --copyright APP [--write PATH] [--tree PATH] [--json]
                                            the app's DEP-5 debian/copyright: NFUA code = Unlicense,
                                            NFUA art = CC0-1.0, third-party folders with their own
                                            licence; a dry print by default, --write PATH writes it;
                                            --tree also an exported tree without git
                     [--committed]          test each named app's LAST COMMIT, not its working tree
                     [--live-tree]          whole-shell test: working trees, no commit snapshots
                     [--tree PATH]…         test the HEAD commit of that git worktree of the named
                                            app (e.g. `--test run --tree <apps>/nfua-run-dev`):
                                            exported like --committed, the live folder untouched;
                                            repeatable, one per repo (the library's -dev tree may
                                            go with an app's: both are exported together)
                     [--profile vm|laptop|small|intel|amd|all]
                                            hardware profile: fake /sys + /proc (NFUA_SYSROOT), PATH
                                            without the tools that machine lacks, small = 1366x768 and
                                            1280x800 at 1x; plus a REPORT-ONLY check for tracebacks and
                                            windows bigger than / outside the screen (profiles.py)
    nfua-shell --doctor [--json] [--installed]
                                            consistency checks over the whole shell; --installed (or a
                                            shell run from /usr/lib/nfua): a packaged system, the checks
                                            for a development PC (repos, tests/, code checks) are skipped
    nfua-shell --list                       the app ids

The apps live in apps.toml next to this file (one entry per app).  --status and --doctor only
read; nothing here clicks, types on or pictures the real screen.
"""
import ast
import concurrent.futures
import fcntl
import importlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import tempfile
import threading
import tomllib
import queue

import keyword

import psutil

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import snapshot
try:
    import profiles                 # the test harness's hardware profiles: package nfua-shell-dev
except ImportError:
    profiles = None
import licences
import units as fixed_units

HERE = os.path.dirname(os.path.realpath(__file__))
UNITS = fixed_units.load()
HOME = os.path.expanduser("~")
# the folder holding every app (snapshot.apps_root(): $NFUA_SHELL_ROOT / compat root / $NFUA_APPS_DIR,
# else nfua-shell's parent folder); every suite gets it via the root variables while NFUA_APPS_DIR
# itself stays unset so a --tree export keeps finding its own tree
ROOT = snapshot.apps_root(HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _lib_dir():
    """Shared library path in wire order: $NFUA_COMMON -> sibling nfua-common -> <ROOT>/nfua-common -> None."""
    for cand in (os.environ.get("NFUA_COMMON"),
                 os.path.join(os.path.dirname(HERE), "nfua-common"),
                 os.path.join(ROOT, "nfua-common")):
        if cand:
            p = os.path.abspath(os.path.expanduser(cand))
            if _has_lib(p):
                return p
    return None


def _lib_mod(sub):
    """Import nfua_common.<sub> cleanly via wire order or installed package; None when absent."""
    d = _lib_dir()
    if d and d not in sys.path:
        sys.path.insert(0, d)
    try:
        return importlib.import_module("nfua_common." + sub)
    except Exception:
        return None


_legacy_mod = _lib_mod("legacy")
_automation_mod = _lib_mod("automation")


def _legacy_vals(kind, new):
    """Old names mapped to NEW in legacy-names.txt / nfua_common.legacy, () when absent."""
    vals = list(snapshot.legacy_names(kind).get(new, ()))
    if _legacy_mod is not None:
        try:
            for o in _legacy_mod.old(kind, new):
                if o not in vals:
                    vals.append(o)
        except Exception:
            pass
    if kind == "env" and isinstance(new, str) and new.startswith("NFUA_SHELL_"):
        suffix = new[len("NFUA_SHELL_"):]
        for cmd in snapshot.legacy_names("command").get("nfua-shell", ()):
            for pre in (cmd, (cmd[0] + cmd[3:]) if len(cmd) > 5 and cmd[3:5].isdigit() else ""):
                cand = (pre.upper() + "_" + suffix) if pre else ""
                if cand and cand not in vals:
                    vals.append(cand)
    return tuple(vals)


def _legacy_first(kind, new):
    vals = _legacy_vals(kind, new)
    return vals[0] if vals else ""


def _legacy_getenv(new, default=""):
    val = os.environ.get(new)
    if val:
        return val
    for old_name in _legacy_vals("env", new):
        v = os.environ.get(old_name)
        if v:
            return v
    return default


def _legacy_alt(new, kind="folder"):
    """Regex alternation matching NEW or any legacy name (just NEW when legacy-names.txt is absent)."""
    names = [new] + [v for v in _legacy_vals(kind, new) if v != new]
    return "(?:" + "|".join(re.escape(n) for n in names) + ")" if len(names) > 1 else re.escape(new)


OLD_SHELL_CMD = _legacy_first("command", "nfua-shell") or _legacy_first("name", "nfua-shell")
_CACHE_BASE = os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache")
CACHE = os.path.join(_CACHE_BASE, "nfua-shell")
OLD_CACHE = os.path.join(_CACHE_BASE, OLD_SHELL_CMD) if OLD_SHELL_CMD else ""


def move_cache(new=None, old=None):
    """Move the cache folder (test logs, test slots, committed exports) into ~/.cache/nfua-shell
    ONCE: a rename (open slot locks keep working: same files) with the old name kept as a link.
    Returns: "moved", "new exists", "no old", or "kept old: <why>"."""
    new = new or CACHE
    old = OLD_CACHE if old is None else old
    if not old:
        return "no old"
    if os.path.lexists(new):
        if os.path.isdir(old) and not os.path.islink(old):
            return "new exists"            # both real folders (made by hand): the new one is used, the old left alone
        if not os.path.lexists(old):
            try:
                os.symlink(os.path.basename(new), old)
            except OSError:
                pass
        return "new exists"
    if not os.path.isdir(old) or os.path.islink(old):
        return "no old"
    try:
        os.rename(old, new)
    except OSError as e:
        if os.path.isdir(new):             # another run moved it at the same moment
            return "new exists"
        return "kept old: %s" % e
    try:
        os.symlink(os.path.basename(new), old)
    except FileExistsError:
        pass
    return "moved"


if not os.environ.get("NFUA_SHELL_NO_CACHE_MOVE") and OLD_CACHE:
    if move_cache().startswith("kept old"):
        CACHE = OLD_CACHE
AUTOSTART = os.path.join(HOME, ".config", "autostart")
# Packaged installs (the NFUA OS image, nfua-iso README "Packaging"): app code in /usr/lib/nfua/nfua-<app>,
# commands in /usr/bin, login start files in /etc/xdg/autostart ($XDG_CONFIG_DIRS). They are found as well
# as the <apps> folders, ~/.local/bin and ~/.config/autostart, which win when both exist (a dev checkout,
# a user's own start file: the XDG autostart rule). Only read, never written.
# $NFUA_SHELL_PACKAGED_ROOT / $NFUA_SHELL_SYSTEM_BIN (colon list) point the tests at stand-in folders.
PACKAGED_ROOT = os.environ.get("NFUA_SHELL_PACKAGED_ROOT") or "/usr/lib/nfua"
SYSTEM_BIN = tuple(d for d in (os.environ.get("NFUA_SHELL_SYSTEM_BIN") or "/usr/local/bin:/usr/bin").split(":") if d)
INTERPRETERS = re.compile(r"^(python[0-9.]*|sh|bash|dash)$")
REAL_DISPLAYS = (None, "", ":0", ":0.0")       # the fallback; real_displays() adds the sessions logind knows
# never carried into a restarted app (what systemd sets per unit + agent marker variables)
# exact prefixes and exact names; nothing else is dropped (the NVIDIA settings __GL_* / __NV_*
# and everything else of the session stay)
try:
    AGENT_ENV_PREFIXES = _automation_mod.prefixes() if _automation_mod else ()
except Exception:
    AGENT_ENV_PREFIXES = ()


def is_agent_env_key(name):
    """True when environment variable NAME marks an automation / AI agent session."""
    if _automation_mod is not None:
        try:
            return _automation_mod.is_marker(name)
        except Exception:
            pass
    return isinstance(name, str) and bool(AGENT_ENV_PREFIXES) and name.startswith(AGENT_ENV_PREFIXES)


DROP_PREFIXES = AGENT_ENV_PREFIXES + ("MEMORY_PRESSURE_",)
DROP_NAMES = {"INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "SYSTEMD_EXEC_PID", "MANAGERPID",
              "MANAGERPIDFDID", "_"}            # "_" = the shell's "last command" variable


def keep_env(name, extra_prefixes=()):
    """True if a variable of the session goes into a restarted app."""
    return name not in DROP_NAMES and not name.startswith(DROP_PREFIXES + tuple(extra_prefixes))


# ---------------------------------------------------------------------------- the app list
# apps.toml `packaged` (M3 shell batch): what a package names differently from this PC's checkout. Filled by
# load_apps(); read only where this PC's own name is not there (the checkout, ~/.local/bin, ~/.config/autostart
# always win), so a development PC behaves as before.
PACKAGED_DIRS = {}          # apps.toml dir -> its folder under /usr/lib/nfua (snip -> nfua-snip)
PACKAGED_COMMANDS = {}      # ~/.local/bin name -> a /usr/bin name, or "<folder>/<file>" of a packaged app folder
PACKAGED_LAUNCHERS = {}     # apps.toml launcher -> the package's /usr/bin command (edge-grab -> nfua-edge-grab)
PACKAGED_AUTOSTART = {}     # start file name here -> the package's start file name


def packaged_names(apps):
    """Fill the PACKAGED_* maps from the apps.toml rows' `packaged` tables."""
    for m in (PACKAGED_DIRS, PACKAGED_COMMANDS, PACKAGED_LAUNCHERS, PACKAGED_AUTOSTART):
        m.clear()
    for a in apps:
        pk = a.get("packaged") or {}
        if pk.get("dir"):
            PACKAGED_DIRS[a["dir"]] = pk["dir"]
        if pk.get("launcher") and a.get("launcher"):
            PACKAGED_LAUNCHERS[a["launcher"]] = pk["launcher"]
        PACKAGED_COMMANDS.update(pk.get("commands") or {})
        PACKAGED_AUTOSTART.update(pk.get("autostart") or {})


def packaged_command(name):
    """A command installed by a package (/usr/local/bin, /usr/bin; new name first, then an old one), or None.
    A name apps.toml `packaged.commands` maps: the package's own name (or file of its app folder) after that."""
    for d in SYSTEM_BIN:
        p = os.path.join(d, snapshot.command_name(name, bindir=d))
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    other = PACKAGED_COMMANDS.get(name)
    if other and "/" in other:
        p = path(other)
        return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
    return packaged_command(other) if other and other != name else None


def launcher_path(name):
    """An app's command as it is installed: ~/.local/bin/<name> (a dev checkout's link; new or old name),
    else the packaged one (/usr/bin/<name>, or the package's own command name: apps.toml
    `packaged.launcher`); None when neither runs."""
    p = os.path.join(HOME, ".local", "bin", snapshot.command_name(name))
    if os.path.exists(p) and os.access(p, os.X_OK):
        return p
    if name in PACKAGED_LAUNCHERS:
        return packaged_command(PACKAGED_LAUNCHERS[name])
    return packaged_command(name)


def installed_library_dir():
    """Directory of the installed nfua_common Python package (e.g. /usr/lib/python3/dist-packages/nfua_common),
    or None if not importable."""
    import importlib.util
    try:
        spec = importlib.util.find_spec("nfua_common")
    except (ImportError, ValueError):
        return None
    if spec and spec.origin:
        d = os.path.dirname(os.path.abspath(spec.origin))
        if os.path.isdir(d):
            return d
    return None


def app_folder(name):
    """(base, folder) of an app folder: under <apps> (a dev checkout, new or old name) when it is there,
    else the packaged /usr/lib/nfua/<name> (or its apps.toml `packaged.dir`) when that is there, else
    for nfua-common the installed Python package directory (dist-packages/nfua_common), else
    <apps> with the new name."""
    folder = snapshot.folder_name(name)
    if not os.path.lexists(os.path.join(ROOT, folder)):
        for pk in (PACKAGED_DIRS.get(name), PACKAGED_DIRS.get(folder), snapshot.folder_name(name, base=PACKAGED_ROOT)):
            if pk and os.path.isdir(os.path.join(PACKAGED_ROOT, pk)):
                return PACKAGED_ROOT, pk
        if folder == "nfua-common":
            pkg_dir = installed_library_dir()
            if pkg_dir:
                return os.path.dirname(pkg_dir), os.path.basename(pkg_dir)
    return ROOT, folder


def path(p):
    """apps.toml path: ~ = home, relative = under <apps>.  During the move to NFUA OS a relative
    path's first folder and a ~/.local/bin command are the ones that exist now (legacy-names.txt).
    Packaged apps: a folder missing under <apps> is looked for in /usr/lib/nfua, a ~/.local/bin command
    that is not there in /usr/local/bin and /usr/bin (packaged_command)."""
    if p.startswith("~/.local/bin/"):
        rest = p[len("~/.local/bin/"):]
        if "/" not in rest:
            user = os.path.join(HOME, ".local", "bin", snapshot.command_name(rest))
            return user if os.path.lexists(user) else (packaged_command(rest) or user)
    if p.startswith("~"):
        return os.path.expanduser(p)
    if os.path.isabs(p):
        return p
    first, _, rest = p.partition("/")
    base, folder = app_folder(first)
    return os.path.join(base, folder, rest) if rest else os.path.join(base, folder)


def argv_of(words):
    """A command from apps.toml: words that name an existing file under <apps> or ~ are paths."""
    out = []
    for i, w in enumerate(words):
        if w.startswith("~") or (not w.startswith(("-", "/")) and "/" in w and os.path.exists(path(w))):
            out.append(path(w))
        else:
            out.append(w)
    return out


def load_apps():
    with open(os.path.join(HERE, "apps.toml"), "rb") as f:
        apps = tomllib.load(f)["app"]
    packaged_names(apps)                    # before the paths below: a packaged folder of another name
    seen = set()
    for a in apps:
        for key in ("id", "name", "dir", "kind"):
            if key not in a:
                sys.exit("apps.toml: an entry lacks %r: %r" % (key, a.get("id") or a))
        if a["id"] in seen:
            sys.exit("apps.toml: id %r twice" % a["id"])
        seen.add(a["id"])
        # apps.toml names the NEW folder (nfua-<app>); until the live switch the old one is used
        a["new_dir"], a["old_dirs"] = a["dir"], snapshot.legacy_names().get(a["dir"], [])
        a["dir"] = snapshot.folder_name(a["dir"])
        a["path"] = path(a["dir"])
        if a.get("launcher"):                   # its command as installed now (new name once it is)
            a["launcher"] = snapshot.command_name(a["launcher"])
        a.setdefault("procs", [])
        a.setdefault("autostart", [])
        a.setdefault("test", [])
        a.setdefault("order", 1000)
        # a resident app that is not switched on yet (its install step makes this file): it is
        # shown as "not switched on" and left out of every resident-only check and restart
        a["kind"] = effective_kind(a)
    return apps


def effective_kind(a):
    """"off" for an app whose `switched_on_when` file does not exist yet (checking system autostart dirs
    for ~/.config/autostart/* on packaged installs), else its kind."""
    sw = a.get("switched_on_when")
    if sw:
        if sw.startswith("~/.config/autostart/"):
            if autostart_file(os.path.basename(sw)) is None:
                return "off"
        elif not os.path.exists(path(sw)):
            return "off"
    return a["kind"]


def pick(apps, names, what):
    if not names:
        return list(apps)
    by_id = {a["id"]: a for a in apps}
    for a in apps:                              # the folder names, new and old, work as well
        for n in [a.get("new_dir", a["dir"]), a["dir"]] + a.get("old_dirs", []):
            by_id.setdefault(n, a)
    bad = [n for n in names if n.split(":")[0] not in by_id]
    if bad:
        sys.exit("unknown app%s for %s: %s\nknown: %s" % ("s" if len(bad) > 1 else "", what, ", ".join(bad),
                                                           " ".join(a["id"] for a in apps)))
    out = []
    for n in names:                             # each app once, whichever of its names was given
        a = by_id[n.split(":")[0]]
        if all(a is not b for b in out):
            out.append(a)
    return out


# ---------------------------------------------------------------------------- processes
def proc_env(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    env = {}
    for kv in raw.split(b"\0"):
        k, sep, v = kv.partition(b"=")
        if sep:
            env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return env


def scan():
    """Every process of this user as (pid, set of program files it runs, argv, rss, started)."""
    out = []
    uid = os.getuid()
    me = os.getpid()
    for p in psutil.process_iter(["pid", "cmdline", "uids", "memory_info", "create_time"]):
        i = p.info
        if not i["cmdline"] or i["uids"] is None or i["uids"].real != uid or i["pid"] == me:
            continue
        argv = i["cmdline"]
        files = {os.path.realpath(argv[0])} if os.path.isabs(argv[0]) else set()
        if INTERPRETERS.match(os.path.basename(argv[0])):
            for a in argv[1:]:
                if a.startswith("-"):
                    if a in ("-c", "-m"):       # inline code or a module: not a script file
                        break
                    continue
                if os.path.isabs(a):
                    files.add(os.path.realpath(a))
                break
        out.append({"pid": i["pid"], "files": files, "argv": argv,
                    "rss": i["memory_info"].rss if i["memory_info"] else 0, "started": i["create_time"]})
    return out


def display_key(display):
    """":N" for a local X display name (":N", ":N.S", "unix:N"); "" for none; None for anything else
    (a remote / forwarded "host:N" is never the real desktop)."""
    if not display:
        return ""
    m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", display)
    return ":%d" % int(m.group(1)) if m else None


_REAL_DISPLAYS = None


def logind_displays(loginctl=None):
    """The X displays of this user's local desktop sessions as logind knows them (read only): sessions of
    class "user", type x11, not remote, with a Display; the active one first. [] when loginctl gives none.
    Test displays (:100 and up) and kept ones (KEEP_DISPLAYS, e.g. a hidden browser :99) never count."""
    ask = loginctl or (lambda *a: run(["loginctl", "--no-pager"] + list(a), timeout=5))
    rc, out, _ = ask("show-user", str(os.getuid()), "-p", "Sessions", "--value")
    ids = [i for i in (out or "").split() if re.fullmatch(r"[A-Za-z0-9_-]+", i)] if rc == 0 else []
    if not ids:
        return []
    rc, out, _ = ask("show-session", *ids, "-p", "Display", "-p", "Type", "-p", "Class", "-p", "Remote", "-p", "State")
    if rc != 0:
        return []
    found = []
    for block in re.split(r"\n\s*\n", out or ""):
        props = dict(l.split("=", 1) for l in block.splitlines() if "=" in l)
        key = display_key(props.get("Display", ""))
        if not key or props.get("Type") != "x11" or props.get("Class") != "user" or props.get("Remote") == "yes":
            continue
        if int(key[1:]) >= 100 or key in KEEP_DISPLAYS:
            continue
        found.append((props.get("State") != "active", key))
    out_ = []
    for _, key in sorted(found):
        if key not in out_:
            out_.append(key)
    return out_


def real_displays():
    """The real desktop's displays: logind's sessions of this user (a session LightDM started on :1 or
    higher after Switch user / Other user, when :0 was taken, is the real desktop too), then ":0" (the
    fallback: what every check used before). Read once per run."""
    global _REAL_DISPLAYS
    if _REAL_DISPLAYS is None:
        ds = logind_displays()
        _REAL_DISPLAYS = tuple(ds + [d for d in (":0",) if d not in ds])
    return _REAL_DISPLAYS


def on_real_display(env):
    """True when ENV's DISPLAY is none or one of the real desktop's (real_displays())."""
    key = display_key(env.get("DISPLAY"))
    return key == "" or (key is not None and key in real_displays())


def is_live(pid):
    """True for a copy on the real desktop; False for a test copy (other screen or other HOME);
    None when its environment cannot be read."""
    env = proc_env(pid)
    if env is None:
        return None
    return env.get("HOME", HOME) == HOME and (env.get("DISPLAY") in REAL_DISPLAYS or on_real_display(env))


def find_procs(app, table):
    """The app's processes: (live list, number of test copies).  Each live one has a role."""
    live, tests = [], 0
    for spec in app["procs"]:
        wants = {os.path.realpath(path(spec["script"]))}
        if spec.get("packaged_script"):
            pkp = path(spec["packaged_script"])
            if os.path.exists(pkp):
                wants.add(os.path.realpath(pkp))
        for p in table:
            if not any(w in p["files"] for w in wants) or any(a not in p["argv"] for a in spec.get("args", [])):
                continue
            state = is_live(p["pid"])
            if state is None and not os.path.exists("/proc/%d" % p["pid"]):
                continue                        # a short-lived copy (e.g. `taskbar.py --status`) that ended
            if state is False:
                tests += 1
            else:
                live.append(dict(p, role=spec.get("role", "main"), env_known=state is not None))
    return live, tests


def cgroup_unit(pid):
    try:
        with open("/proc/%d/cgroup" % pid) as f:
            return f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


def clean_env(extra_drop=()):
    return {k: v for k, v in os.environ.items()
            if not (is_agent_env_key(k) or (extra_drop and k.startswith(tuple(extra_drop))))}


def status_env():
    """Environment for asking a running app's --status: fills DISPLAY from real_displays() when unset (e.g. SSH)."""
    env = clean_env()
    if not env.get("DISPLAY"):
        ds = real_displays()
        if ds:
            env["DISPLAY"] = ds[0]
    return env


def run(argv, timeout=10, env=None, cwd=None):
    """(exit code or None, stdout, stderr); None = could not run / timed out."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "", str(e)


# ---------------------------------------------------------------------------- --status
STATUS_LIMIT = 1.0      # seconds a status command may take (doctor)


def read_json(out):
    """The JSON object or list in a command's output, or None."""
    starts = [i for i in (out.find("{"), out.find("[")) if i >= 0]
    if not starts:
        return None
    try:
        return json.loads(out[min(starts):])
    except ValueError:
        return None


def status_cmd(app):
    """Status argv from apps.toml: `packaged.status` when installed_system() or when the dev status
    script does not exist (e.g. nfua-greeter ships greeter.py instead of install.py), else `status`."""
    cmd = app.get("status")
    pk_cmd = (app.get("packaged") or {}).get("status")
    if not cmd or not pk_cmd:
        return cmd
    if installed_system():
        return pk_cmd
    rel = [w for w in cmd if not w.startswith(("-", "/", "~")) and "/" in w]
    if rel and not any(os.path.exists(path(w)) for w in rel):
        pk_rel = [w for w in pk_cmd if not w.startswith(("-", "/", "~")) and "/" in w]
        if not pk_rel or any(os.path.exists(path(w)) for w in pk_rel):
            return pk_cmd
    return cmd


def own_status(app, timing=None):
    """What the app's own status command says: (state, pid, detail).
    state: 'up', 'down', 'silent' (its answer is "running": false with a note: a copy holds the
    socket but does not answer, e.g. old code that does not know today's status line),
    'info' (valid answer that says nothing about a process), 'unknown'
    (command failed in an unexpected way) or None (app has none).
    timing: a dict that gets seconds / valid_json / exit for the doctor."""
    cmd = status_cmd(app)
    if not cmd:
        return None, None, "no status command"
    t0 = time.monotonic()
    rc, out, err = run(argv_of(cmd), timeout=8, env=status_env())
    kind = app.get("status_kind", "json")
    data = read_json(out) if kind != "exit" else None
    if timing is not None:
        timing.update(seconds=time.monotonic() - t0, valid_json=data is not None, exit=rc, data=data)
    text = (out + err).strip()
    if rc is None:
        return "unknown", None, "status command failed: " + text[:80]
    if kind == "exit":
        return ("up" if rc == 0 else "down"), None, ""
    if data is None:
        if "not running" in text.lower() or (rc == 1 and not out.strip()):
            return "down", None, "not running"
        return "unknown", None, "unreadable answer: " + text[:60]
    if kind == "info" or not isinstance(data, dict):
        return "info", None, ""
    if data.get("running") is False:
        if data.get("note"):                # e.g. "an instance holds the socket but did not answer":
            return "silent", None, str(data["note"])[:90]    # something is there; the process list decides
        return "down", None, "not running"
    if "running" not in data and rc != 0:
        return "unknown", None, "exit code %s: %s" % (rc, text[:60])
    pid = data.get("pid")
    if pid is None and isinstance(data.get("daemon"), dict):
        pid = data["daemon"].get("pid")
    pids = [pid] if pid else [p for p in data.get("pids") or [] if isinstance(p, int)]
    extra = ""
    if data.get("config_error"):
        extra = "config error: %s" % str(data["config_error"])[:60]
    return "up", pids or None, extra


def system_autostart_dirs():
    """The system-wide login start folders: /etc/xdg/xdg-nfua/autostart (when /etc/xdg is in
    $XDG_CONFIG_DIRS or unset, so SSH/non-X shells still see NFUA session autostart entries) plus
    <dir>/autostart for each $XDG_CONFIG_DIRS entry."""
    dirs = []
    extra = os.environ.get("NFUA_SHELL_NFUA_AUTOSTART")
    if extra and os.path.isdir(extra):
        dirs.append(extra)
    raw = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    for d in raw.split(":"):
        if not d:
            continue
        if d == "/etc/xdg":
            nfua_auto = "/etc/xdg/xdg-nfua/autostart"
            if os.path.isdir(nfua_auto) and nfua_auto not in dirs:
                dirs.append(nfua_auto)
        ad = os.path.join(d, "autostart")
        if ad not in dirs:
            dirs.append(ad)
    return dirs


_DPKG_CACHE = None


def dpkg_packages(refresh=False):
    """Frozenset of installed Debian package names (`dpkg-query`), or $NFUA_SHELL_DPKG_INSTALLED in tests."""
    global _DPKG_CACHE
    env = os.environ.get("NFUA_SHELL_DPKG_INSTALLED")
    if env is not None:
        return frozenset(p.strip() for p in re.split(r"[\s,]+", env) if p.strip())
    if _DPKG_CACHE is None or refresh:
        rc, out, _ = run(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Abbrev}\n"], timeout=10)
        if rc == 0:
            _DPKG_CACHE = frozenset(
                l.split("\t", 1)[0] for l in out.splitlines()
                if "\t" in l and l.split("\t", 1)[1].startswith("ii")
            )
        else:
            _DPKG_CACHE = frozenset()
    return _DPKG_CACHE


def app_in_dpkg(app):
    """True when APP's package name is installed in dpkg."""
    pkg = (app.get("packaged") or {}).get("package") or app.get("new_dir") or app["dir"]
    return pkg in dpkg_packages()


def app_installed(app):
    """True when an app is present on this machine (checkout folder, packaged /usr/lib/nfua folder,
    /usr/bin launcher, autostart file, or dpkg data package)."""
    if os.path.isdir(app["path"]):
        return True
    if app.get("launcher") and launcher_path(app["launcher"]) is not None:
        return True
    if any(autostart_file(n) is not None for n in app.get("autostart", ())):
        return True
    if app.get("kind") == "data" and app_in_dpkg(app):
        return True
    return False


def autostart_file(name):
    """The start file that decides for NAME (the XDG autostart rule): ~/.config/autostart/NAME when it exists
    (a user's file, also one that hides a system file), else the first system folder's (/etc/xdg/autostart,
    where packages put theirs); None when there is none."""
    user = os.path.join(AUTOSTART, name)
    if os.path.lexists(user):
        return user
    for d in system_autostart_dirs():
        if os.path.isfile(os.path.join(d, name)):
            return os.path.join(d, name)
    other = PACKAGED_AUTOSTART.get(name)          # the package's own file name (apps.toml `packaged.autostart`)
    for d in system_autostart_dirs() if other else ():
        if os.path.isfile(os.path.join(d, other)):
            return os.path.join(d, other)
    return None


def autostart_state(name):
    """'on', 'off' or 'missing' for a login start file (~/.config/autostart, else /etc/xdg/autostart)."""
    try:
        with open(autostart_file(name) or os.path.join(AUTOSTART, name)) as f:
            text = f.read()
    except OSError:
        return "missing"
    if re.search(r"(?mi)^\s*Hidden\s*=\s*true", text) or re.search(r"(?mi)^\s*X-GNOME-Autostart-enabled\s*=\s*false", text):
        return "off"
    return "on"


def started_by(app, main):
    parts = []
    if app.get("unit"):
        rc, out, _ = run(["systemctl", "--user", "is-enabled", app["unit"]], timeout=5)
        parts.append("unit %s (%s)" % (app["unit"].removesuffix(".service"), out.strip() or "unknown"))
    if app["kind"] == "off":
        parts.append("nothing yet (%s missing)" % os.path.basename(app.get("switched_on_when", "")))
    elif app["autostart"]:
        states = {autostart_state(n) for n in app["autostart"]}
        parts.append("autostart" if states == {"on"} else
                     "autostart " + "/".join(sorted(states - {"on"})).upper())
    if not parts:
        parts.append({"ondemand": "on demand", "theme": "xfwm4 theme", "library": "imported by the apps", "data": "data files",
                      "off": "nothing yet (%s missing)" % os.path.basename(app.get("switched_on_when", ""))}.get(app["kind"], app["kind"]))
    if main:
        unit = cgroup_unit(main["pid"])
        if unit and not unit.startswith("session-") and unit != app.get("unit") and "@autostart" not in unit:
            parts.append("now: " + unit.removesuffix(".service").removesuffix(".scope"))
    return ", ".join(parts)


def git_info(folder):
    if not os.path.isdir(os.path.join(folder, ".git")):
        return {"commit": "unknown", "when": "", "dirty": None}
    rc, out, _ = run(["git", "-C", folder, "log", "-1", "--format=%h\t%cd", "--date=format:%m-%d %H:%M"], timeout=10)
    commit, _, when = out.strip().partition("\t")
    rc2, out2, _ = run(["git", "-C", folder, "status", "--porcelain"], timeout=10)
    return {"commit": commit or "none", "when": when,
            "dirty": None if rc2 != 0 else len([l for l in out2.splitlines() if l.strip()])}


_OLD_SHELL_CONFIG = _legacy_first("config", "nfua/shell") or OLD_SHELL_CMD
THEME_FILE = os.path.join(HOME, ".config", "nfua", "shell", "theme.json")     # the library's shell theme file
OLD_THEME_FILE = os.path.join(HOME, ".config", _OLD_SHELL_CONFIG, "theme.json") if _OLD_SHELL_CONFIG else ""


def shell_theme():
    """The shell-wide dark/light file (notes/theme-mode.md): {"apps", "shell"}; anything but "light" = dark."""
    try:
        chosen = installed(THEME_FILE, OLD_THEME_FILE) if OLD_THEME_FILE else (THEME_FILE if os.path.exists(THEME_FILE) else None)
        with open(chosen or THEME_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {k: "light" if d.get(k) == "light" else "dark" for k in ("apps", "shell")}


def theme_of(data, wanted=None):
    """What an app's --status says about dark/light, against the shell-wide file.
    None when it says nothing; else {"shows", "which", "follows" (True/False/None = always dark
    by design), "text"}."""
    if not isinstance(data, dict) or data.get("theme") not in ("dark", "light"):
        return None
    wanted = wanted or shell_theme()
    shows, which = data["theme"], data.get("theme_which")
    setting = data.get("theme_setting")          # library 0.1.20: the app's own switch
    if setting in ("dark", "light"):
        follows, why = False, "pinned " + setting
    elif data.get("theme_pinned") and setting != "follow":   # apps not moved to theme_setting yet
        follows, why = False, "pinned"
    elif which not in ("apps", "shell"):
        follows, why = None, "always dark"
    elif data.get("theme_wanted") and data["theme_wanted"] != shows:
        follows, why = False, "wants %s: %s" % (data["theme_wanted"], data.get("theme_note") or "no %s look yet" % data["theme_wanted"])
    elif shows != wanted[which]:
        follows, why = False, "file says %s" % wanted[which]
    else:
        follows, why = True, "follows"
    return {"shows": shows, "which": which, "follows": follows,
            "text": "%s%s, %s" % (shows, " (%s)" % which if which else "", why)}


def theme_names(app):
    """The xfwm4 theme names that count as this theme app selected: `theme` and its per-scale names
    (`theme_scaled` in apps.toml: nfua-frames installs NFUA = 200 % and NFUA-<percent> for the others)."""
    return [app.get("theme")] + list(app.get("theme_scaled", []))


def app_status(app, table, installed=None):
    if installed is None:
        installed = installed_system()
    if installed and not app_installed(app):
        return {"id": app["id"], "name": app["name"], "kind": app["kind"], "dir": app["path"],
                "pid": None, "rss_mb": None, "processes": [], "test_copies": 0, "own_status": None,
                "own_status_detail": "not installed", "own_status_data": None, "theme": None,
                "state": "not installed", "missing_parts": [], "started_by": "not installed",
                **git_info(app["path"])}
    live, tests = find_procs(app, table)
    mains = [p for p in live if p["role"] == "main"]
    main = min(mains, key=lambda p: p["started"]) if mains else None
    said = {}
    own, own_pid, detail = own_status(app, said)
    if own == "silent" and not main:        # a note but no process at all: plainly not running
        own = "down"                        # (Twin Commander: "no window answers (not running, or …)")
    row = {"id": app["id"], "name": app["name"], "kind": app["kind"], "dir": app["path"],
           "pid": main["pid"] if main else None,
           "rss_mb": round(sum(p["rss"] for p in live) / 1048576, 1) if live else None,
           "processes": [{"pid": p["pid"], "role": p["role"], "rss_mb": round(p["rss"] / 1048576, 1)} for p in live],
           "test_copies": tests, "own_status": own, "own_status_detail": detail,
           "own_status_data": said.get("data"), "theme": theme_of(said.get("data"))}
    seen = bool(main)
    data = said.get("data")
    # an "up" only by default: valid JSON with no "running" field and no pid (nfua-phonelink before
    # 8af755b said nothing about a process when its daemon was down): no claim the process list must
    # match, so a process that is not found decides (stopped) instead of a disagreement (unknown)
    implicit_up = own == "up" and not own_pid and isinstance(data, dict) and "running" not in data
    if app["kind"] == "theme":
        rc, out, _ = run(["xfconf-query", "-c", "xfwm4", "-p", "/general/theme"], timeout=5)
        row["state"] = "unknown" if rc != 0 else "selected" if out.strip() in theme_names(app) else "not selected"
        row["own_status_detail"] = out.strip() if rc == 0 else "xfconf-query failed"
    elif app["kind"] == "off":
        row["state"] = "not switched on" + (" (but running)" if seen else "")
    elif app["kind"] == "data":          # data only (an Xcursor theme ...): no process, no import, no launcher
        row["state"] = "installed" if (os.path.isdir(app["path"]) or app_in_dpkg(app)) else "missing"
    elif app["kind"] == "library":       # no process: there if its folder and launcher are
        there = os.path.isdir(app["path"]) and (not app.get("launcher") or launcher_path(app["launcher"]) is not None)
        row["state"] = "installed" if there else "missing"
    elif own in ("up", "down") and (own == "up") != seen and not (implicit_up and not seen):
        row["state"] = "unknown"        # the process list and the app's own answer disagree: say so
        row["own_status_detail"] = "process %s but own status says %s" % ("found" if seen else "not found", own)
    elif own == "silent":
        # never "down": the process list says whether it runs.  Started before its program file
        # last changed = old code that cannot answer today's question: a restart is pending.
        row["state"] = "running"
        old = [f for f in main["files"] if os.path.isfile(f) and os.path.getmtime(f) > main["started"]]
        row["own_status_detail"] = "%s; %s" % (detail, "old code, restart pending" if old
                                                else "busy or hung, its code has not changed since it started")
    elif own == "down" and not seen and app.get("status_needs") and (live or tests):
        row["state"] = "unknown"        # e.g. a window that is not in single-window mode
        row["own_status_detail"] = "a process runs but its status answers only in " + app["status_needs"]
    elif own == "up" and own_pid and not set(own_pid) & {p["pid"] for p in live}:
        row["state"] = "unknown"
        row["own_status_detail"] = "own status names pid %s, found %s" % (own_pid[0], row["pid"])
    elif mains and not all(p["env_known"] for p in mains):
        row["state"] = "unknown"
        row["own_status_detail"] = "cannot read the process environment"
    else:
        row["state"] = "running" if seen else "stopped" if app["kind"] == "resident" else "not open"
        if implicit_up and not seen:     # it answered, but said nothing about a process: "answers"
            row["own_status"], row["own_status_detail"] = "info", 'its status gives no "running" field'
    missing = [p["role"] for p in app["procs"] if p.get("role", "main") != "main"
               and app["kind"] == "resident" and seen and not p.get("optional")
               and p.get("role") not in [q["role"] for q in live]]
    row["missing_parts"] = missing
    row["started_by"] = started_by(app, main)
    row.update(git_info(app["path"]))
    return row


def table_print(rows, heads):
    widths = [max(len(str(r[i])) for r in [heads] + rows) for i in range(len(heads))]
    for r in [heads] + rows:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip())


def cmd_status(apps, args):
    installed = bool(getattr(args, "installed", False)) or installed_system()
    table = scan()
    real_displays()
    dpkg_packages()
    chosen = pick(apps, args.names, "--status")
    if len(chosen) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(chosen))) as pool:
            rows = list(pool.map(lambda a: app_status(a, table, installed=installed), chosen))
    else:
        rows = [app_status(a, table, installed=installed) for a in chosen]
    if args.json:
        print(json.dumps(rows, indent=1))
    else:
        show_git = not installed and any(r["dirty"] is not None or r["commit"] != "unknown" for r in rows)
        out = []
        for r in rows:
            state = r["state"]
            if r["missing_parts"]:
                state += " (no %s)" % ", ".join(r["missing_parts"])
            if r["test_copies"]:
                state += " +%d test" % r["test_copies"]
            own = {None: "-", "up": "ok", "down": "not running" if r["kind"] != "resident" else "down",
                   "info": "answers", "unknown": "unknown", "silent": "no answer"}[r["own_status"]]
            if r["state"] == "unknown" or (r["own_status_detail"] and r["own_status"] in ("up", "silent")):
                own += " (%s)" % r["own_status_detail"]
            row_cols = [r["id"], state, r["pid"] or "-", "%.0f MB" % r["rss_mb"] if r["rss_mb"] is not None else "-",
                        r["started_by"], own, (r["theme"] or {}).get("text", "-")]
            if show_git:
                dirty = "unknown" if r["dirty"] is None else "clean" if r["dirty"] == 0 else "%d changed" % r["dirty"]
                row_cols += [("%s %s" % (r["commit"], r["when"])).strip(), dirty]
            out.append(row_cols)
        heads = ["APP", "STATE", "PID", "MEMORY", "STARTED BY", "OWN STATUS", "DARK/LIGHT"]
        if show_git:
            heads += ["LAST COMMIT", "REPO"]
        table_print(out, heads)
        w = shell_theme()
        print("\nMEMORY = resident memory of all its processes. OWN STATUS = the app's own status command "
              "(- = it has none). DARK/LIGHT = what its --status says it shows (apps / shell mode) against "
              "%s (apps %s, shell %s); - = it does not say." % (THEME_FILE.replace(HOME, "~"), w["apps"], w["shell"]))
    bad = [r["id"] for r in rows if r["kind"] == "resident" and r["state"] not in ("running", "not installed")]
    return 1 if bad else 0


def proc_agent_leaks(pid, env_of=None):
    """Sorted agent-session marker variables found in PID's environment, or None when unreadable."""
    env = (env_of or proc_env)(pid)
    if env is None:
        return None
    return sorted(k for k in env if is_agent_env_key(k))


def resident_env_leaks(apps, table, env_of=None):
    """(["<app> (<role>, pid <pid>): <KEY>, ... | cannot read process environment"], checked_count)
    for running resident processes carrying agent-session marker variables or whose environment
    cannot be read."""
    bad, n = [], 0
    for a in apps:
        if a.get("kind") != "resident":
            continue
        live, _ = find_procs(a, table)
        for p in live:
            n += 1
            leaks = proc_agent_leaks(p["pid"], env_of=env_of)
            role = p.get("role", "main")
            if leaks is None:
                bad.append("%s (%s, pid %d): cannot read process environment" % (a["id"], role, p["pid"]))
            elif leaks:
                bad.append("%s (%s, pid %d): %s" % (a["id"], role, p["pid"], ", ".join(leaks)))
    return bad, n


def restart_env_problems(app, table=None, env_of=None):
    """Problems across ALL running roles of APP after restart: leaked agent-session variables or
    an unreadable /proc/<pid>/environ."""
    live, _ = find_procs(app, scan() if table is None else table)
    problems = []
    for p in live:
        leaks = proc_agent_leaks(p["pid"], env_of=env_of)
        role = p.get("role", "main")
        if leaks is None:
            problems.append("process %s (%s) environment is unreadable" % (p["pid"], role))
        elif leaks:
            problems.append("process %s (%s) leaked agent-session variable(s): %s" % (
                p["pid"], role, ", ".join(leaks)))
    return problems


# ---------------------------------------------------------------------------- --restart
def session_env():
    """The desktop session's environment, from a process the session itself started: on a real display
    (real_displays(): logind's sessions of this user, the active one first, then :0), with the real HOME
    and no agent-session marker variables. A test session (:100+, throwaway HOME) never qualifies."""
    names = ("xfce4-session", "xfsettingsd", "xfwm4")
    order = real_displays()
    best = None
    for p in psutil.process_iter(["pid", "name", "uids"]):
        if p.info["name"] not in names or p.info["uids"] is None or p.info["uids"].real != os.getuid():
            continue
        env = proc_env(p.info["pid"])
        if not env or env.get("HOME") != HOME or any(is_agent_env_key(k) for k in env):
            continue
        key = display_key(env.get("DISPLAY"))
        if not key or key not in order:
            continue
        rank = (order.index(key), names.index(p.info["name"]), p.info["pid"])
        if best is None or rank < best[0]:
            best = (rank, env, p.info["name"], p.info["pid"])
    if best is None:
        return None, ""
    _, env, name, pid = best
    return {k: v for k, v in env.items() if keep_env(k)}, "%s (pid %d)" % (name, pid)


def restart_plan(apps, names):
    """[(app, reason it is skipped or None)] in restart order."""
    by_id = {a["id"]: a for a in apps}
    chosen = pick(apps, names, "--restart") if names else \
        [a for a in apps if a["kind"] == "resident" or app_units(a["id"])]
    ids = [a["id"] for a in chosen]
    for a in list(chosen):                                  # followers (Explorer → Desktop)
        for other in (a.get("restart") or {}).get("also", []):
            if other not in ids and (names or a.get("restart", {}).get("default", True)):
                ids.append(other)
    plan = []
    for a in sorted((by_id[i] for i in ids), key=lambda a: a.get("order", 999)):
        r = a.get("restart")
        if app_units(a["id"]) and (names or a["kind"] == "resident" or r is None):
            plan.append((a, None if names or not r or r.get("default", True) else "left out: " + r.get("why", "must be named")))
        elif a["kind"] != "resident" or not r:
            plan.append((a, "not resident: nothing to restart (the next start uses the new code)"))
        elif not names and not r.get("default", True):
            plan.append((a, "left out: " + r.get("why", "must be named")))
        else:
            plan.append((a, None))
    return plan


def unit_command(app, env, stamp):
    r = app["restart"]
    env = {k: v for k, v in env.items() if keep_env(k, r.get("drop_env", []))}
    unit = r.get("unit") or "%s-%d" % (os.path.basename(app["path"]), stamp)
    cmd = ["systemd-run", "--user", "--collect", "--quiet", "-p", "KillMode=process", "--unit=" + unit]
    for k, v in sorted(env.items()):
        cmd += ["-E", "%s=%s" % (k, v)]
    return unit, cmd + argv_of(r["exec"])


def wait_until(cond, seconds, step=0.1):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def restart_one(app, env, dry):
    r = app["restart"]
    doc = r.get("doc") or "not documented by the project: systemd-run unit with session environment"
    print("%s  [%s]" % (app["id"], doc))
    mains = lambda: [p for p in find_procs(app, scan())[0] if p["role"] == "main"]
    if r["how"] == "own":
        cmd = argv_of(r["cmd"])
        print("    run: " + shlex.join(cmd))
        if dry:
            return True
        rc, out, err = run(cmd, timeout=60, env=env, cwd=HOME)
        text = (out + err).strip()
        if text:
            print("    " + text.replace("\n", "\n    ")[:600])
        if rc != 0:
            print("    FAILED (exit %s)" % rc)
            return False
    else:
        unit, cmd = unit_command(app, env, int(time.time()))
        if r.get("unit"):
            print("    run: systemctl --user stop %s; programs left in its group move to a %s-leftovers-<time>.scope"
                  " (kept running)" % (unit, unit.removesuffix(".service")))
        if r.get("quit"):
            print("    run: " + shlex.join(argv_of(r["quit"])))
        print("    wait until it is gone (SIGTERM to its own pids after 5 s)")
        shown, n_env, skip = [], 0, False
        for c in cmd:
            if skip:
                skip = False
            elif c == "-E":
                n_env, skip = n_env + 1, True
            else:
                shown.append(c)
        print("    run: %s   (+ %d session variables as -E, no ROOT*)" % (shlex.join(shown), n_env))
        if dry:
            return True
        if r.get("unit"):
            run(["systemctl", "--user", "stop", unit], timeout=20)
            run(["systemctl", "--user", "reset-failed", unit], timeout=10)
        if r.get("quit"):
            run(argv_of(r["quit"]), timeout=20, env=env, cwd=HOME)
        if not wait_until(lambda: not mains(), 5):
            for p in mains():
                try:
                    os.kill(p["pid"], signal.SIGTERM)
                except OSError:
                    pass
            if not wait_until(lambda: not mains(), 5):
                print("    FAILED: still running (pid %s); not started again" % ", ".join(str(p["pid"]) for p in mains()))
                return False
        if r.get("unit") and not fixed_units.keep_leftovers(r["unit"].removesuffix(".service"), app["name"]):
            return False
        rc, out, err = run(cmd, timeout=30, cwd=HOME)
        if rc != 0:
            print("    FAILED: systemd-run exit %s: %s" % (rc, (out + err).strip()[:300]))
            return False
    if not wait_until(mains, 15, 0.25):
        print("    FAILED: no process after 15 s")
        return False
    time.sleep(0.5)
    own, _, detail = own_status(app)
    pid = mains()[0]["pid"] if mains() else None
    if own in ("down", "unknown", "silent"):
        print("    FAILED: process %s is there but its own status says %s (%s)" % (pid, own, detail))
        return False
    probs = restart_env_problems(app)
    if probs:
        print("    FAILED: " + "; ".join(probs))
        return False
    print("    ok: running, pid %s%s" % (pid, "" if own is None else ", own status ok"))
    return True


def busy_reason(app):
    """A bare --restart leaves out an app whose own status says it has something open that a
    restart would close or interrupt (restart.busy_key = "windows": a number above 0;
    restart.busy_keys = [...]: any of them true); naming the app restarts it anyway."""
    r = app.get("restart") or {}
    keys = ([r["busy_key"]] if r.get("busy_key") else []) + list(r.get("busy_keys", []))
    if not keys or not status_cmd(app):
        return None
    try:
        out = subprocess.run(argv_of(status_cmd(app)), capture_output=True, text=True, timeout=5,
                             env=clean_env()).stdout
        d = read_json(out)
    except (OSError, subprocess.TimeoutExpired):
        d = None
    for key in keys:
        n = d.get(key) if isinstance(d, dict) else None
        if n is True or (isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0):
            return "left out: %s = %s (%s); name it to restart it" % (
                key, "true" if n is True else "%d" % n, r.get("why", "a restart would close them"))
    return None


def app_units(app_id):
    """The fixed units (units.toml) of an app, its main one first."""
    return sorted((u for u in UNITS if u["app"] == app_id and app_id and u.get("restart") != "own"),
                  key=lambda u: not u["main"])


def cmd_units(apps, args):
    """--units [--json]: the fixed unit table against the user manager now (read only)."""
    table = fixed_units.list_units()
    rows = [fixed_units.state(u, table) for u in UNITS]
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print("%-32s %-13s %-11s %s" % ("unit", "app", "state", "description"))
    for r in rows:
        print("%-32s %-13s %-11s %s" % (r["name"], r["app"] or "-", r["state"], r["description"]))
        for n, act in r["old"]:
            print("    old name still loaded: %s (%s)" % (n, act))
    old = sum(len(r["old"]) for r in rows)
    print("\n%d units, %d active under the fixed name, %d old-name units still loaded" % (
        len(rows), sum(r["state"] == "active" for r in rows), old))
    return 0


def restart_units(app, us, env, dry):
    """Restart an app's (or a helper's) fixed units through units.restart; the main one is checked like before."""
    ok = True
    mains = (lambda: [p for p in find_procs(app, scan())[0] if p["role"] == "main"]) if app else (lambda: [])
    r = (app or {}).get("restart") or {}
    uenv = {k: v for k, v in env.items() if keep_env(k, r.get("drop_env", []))}

    def gone():
        if not wait_until(lambda: not mains(), 5):
            for p in mains():
                try:
                    os.kill(p["pid"], signal.SIGTERM)
                except OSError:
                    pass
            if not wait_until(lambda: not mains(), 5):
                print("    FAILED: still running (pid %s); not started again" % ", ".join(str(p["pid"]) for p in mains()))
                return False
        return True
    for u in us:
        print("%s  [fixed unit %s: %s]" % ((app or {}).get("id", u["name"]), u["name"], u["description"]))
        if u["main"] and r.get("quit") and not dry:
            run(argv_of(r["quit"]), timeout=20, env=env, cwd=HOME)
        if not fixed_units.restart(u, uenv, argv_of, dry=dry, wait_gone=gone if u["main"] and app else None,
                                   app_name=(app or {}).get("name")):
            ok = False
            continue
        if dry or not u["main"] or not app:
            continue
        if not wait_until(mains, 15, 0.25):
            print("    FAILED: no process after 15 s")
            ok = False
            continue
        time.sleep(0.5)
        own, _, detail = own_status(app)
        if own in ("down", "unknown", "silent"):
            print("    FAILED: its own status says %s (%s)" % (own, detail))
            ok = False
            continue
        probs = restart_env_problems(app)
        if probs:
            print("    FAILED: " + "; ".join(probs))
            ok = False
            continue
        print("    ok: %s active, pid %s" % (u["name"], mains()[0]["pid"] if mains() else "?"))
    return ok


def cmd_restart(apps, args):
    by_unit = {u["name"]: u for u in UNITS}
    unit_names = [n for n in args.names if n in by_unit and not any(a["id"] == n for a in apps)]
    args.names = [n for n in args.names if n not in unit_names]
    plan = restart_plan(apps, args.names) if args.names or not unit_names else []
    if not args.names and not unit_names:       # a bare --restart: the shell helpers without an app too
        unit_names = [u["name"] for u in UNITS if not u["app"]]
    env, source = session_env()
    if env is None:
        if not args.dry_run:
            sys.exit("no Xfce session found on :0 to take the environment from: nothing restarted")
        env, source = {}, "NOT FOUND (a real run would stop here)"
    print("session environment from %s%s\n" % (source, "   (dry run: nothing is changed)" if args.dry_run else ""))
    failed = []
    for app, skip in plan:
        if not skip and not args.names:
            skip = busy_reason(app)
        if skip:
            print("%s  %s" % (app["id"], skip))
            continue
        us = app_units(app["id"])
        if not (restart_units(app, us, env, args.dry_run) if us else restart_one(app, env, args.dry_run)):
            failed.append(app["id"])
    for n in unit_names:
        if not restart_units(None, [by_unit[n]], env, args.dry_run):
            failed.append(n)
    if failed:
        print("\nFAILED: " + " ".join(failed))
    return 1 if failed else 0


# ---------------------------------------------------------------------------- --test
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
COUNT_PATTERNS = [   # (regex, how to turn the groups into (passed, failed))
    (re.compile(r"(\d+) checks?,\s*(\d+) failed"), lambda m: (int(m[1]) - int(m[2]), int(m[2]))),
    (re.compile(r"(\d+)(?: checks?)? passed,\s*(\d+) (?:failed|failure)"), lambda m: (int(m[1]), int(m[2]))),
    (re.compile(r"(\d+)\s*/\s*(\d+)(?: checks?)? passed"), lambda m: (int(m[1]), int(m[2]) - int(m[1]))),
    (re.compile(r"(\d+) ok,\s*(\d+) failed"), lambda m: (int(m[1]), int(m[2]))),
    (re.compile(r"(\d+) checks?, ALL OK"), lambda m: (int(m[1]), 0)),
    # the Explorer's style: "176 checks (120 engine), errors 0 -> ALL OK"
    (re.compile(r"(\d+) checks?(?: \([^)]*\))?, errors (\d+) ->"), lambda m: (int(m[1]) - int(m[2]), int(m[2]))),
    (re.compile(r"errors (\d+) ->"), lambda m: (0, int(m[1]))),
    (re.compile(r"(?:^|[:\s])(\d+) (?:failed|failures?|problems?|FAILED)\b"), lambda m: (0, int(m[1]))),
]


BARE_TOTAL = re.compile(r"^\s*((all|total|TOTAL|All)\s*:?\s*)?\d+(?: checks?)? passed,\s*\d+ failed\s*$")


def parse_counts(text):
    """(passed, failed, summary lines found) from a suite's output, whatever its summary style."""
    rows, extra_failed, last_line = [], 0, ""
    for line in ANSI.sub("", text).splitlines():
        for i, (rx, conv) in enumerate(COUNT_PATTERNS):
            m = rx.search(line)
            if m:
                if i < 6:
                    rows.append(conv(m))
                    last_line = line
                else:                   # the last two styles count failures only: passed stays unknown
                    extra_failed += conv(m)[1]
                break
    # a BARE last result line ("N passed, M failed", maybe after "all:" / "TOTAL") that equals the sum
    # of the result lines before it is the suite's total (summary helper after the steps' own lines,
    # library 0.1.27): count it alone, not twice (startmenu:sandbox counted 138 for 69 checks)
    if len(rows) >= 2 and BARE_TOTAL.match(last_line) and \
            (sum(p for p, _ in rows[:-1]), sum(f for _, f in rows[:-1])) == rows[-1]:
        rows = rows[-1:]
    # a last line that repeats the sum of the lines before it is the suite's grand total
    # (it may count a little more than its parts, never less): use it alone
    elif len(rows) >= 3:
        parts = sum(p + f for p, f in rows[:-1])
        if parts and parts <= sum(rows[-1]) <= parts * 1.1 and rows[-1][1] >= sum(f for _, f in rows[:-1]):
            rows = rows[-1:]
    elif len(rows) == 2 and rows[0] == rows[1] and re.match(r"\s*(all|total|sum)\b", last_line, re.I):
        rows = rows[-1:]                # one part and its "all: …" line
    if not rows:
        # no summary line with a total: count the suite's own "PASS …" / "FAIL …" lines
        lines = ANSI.sub("", text).splitlines()
        # ("ok   name" lines count as passes too: the taskbar's test_ics.py)
        p = sum(1 for l in lines if re.match(r"\s*(PASS\b|ok\s+\S)", l))
        f = sum(1 for l in lines if re.match(r"\s*FAIL\b", l))
        if p or f:
            return p, max(f, extra_failed), 1
    return sum(p for p, _ in rows), sum(f for _, f in rows) + extra_failed, len(rows)


def xvfb_pids():
    return {p.info["pid"] for p in psutil.process_iter(["pid", "name"]) if p.info["name"] == "Xvfb"}


def explorer_busy(trees=True):
    """Why a suite that uses the Explorer/Desktop code must not run now, or ''.
    trees=False: the suite runs them from commit snapshots, so uncommitted changes do not matter."""
    for d in (snapshot.folder_name("nfua-explorer"), snapshot.folder_name("nfua-desktop")) if trees else ():
        info = git_info(os.path.join(ROOT, d))
        if info["dirty"]:
            return "%d uncommitted change(s) in %s (its chat may be editing)" % (info["dirty"], d)
    me = os.getpid()
    _ed_rx = re.compile(r"/(?:%s|%s)/tests/" % (_legacy_alt("nfua-explorer"), _legacy_alt("nfua-desktop")))
    _sh_rx = re.compile(_legacy_alt("nfua-shell", "command"))
    for p in scan():
        line = " ".join(p["argv"])
        if p["pid"] != me and _ed_rx.search(line) and not _sh_rx.search(line):
            return "another test of theirs is running (pid %d)" % p["pid"]
    return ""


FAIL_LINE = re.compile(r"^\s*(\[?(FAIL|FAILED|ERROR|not ok|MISSING)\b|✗|✘|Traceback \(most recent)|\b(FAIL|FAILED)\b\s*[:\]-]|"
                       r"\b(AssertionError|Segmentation fault|core dumped)\b")
FAIL_SHOWN = 8


def failing_lines(text):
    """The lines of a suite's output that name what failed (at most FAIL_SHOWN); when no line
    looks like one, the last lines of the output."""
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    hits = [l.strip()[:200] for l in lines if FAIL_LINE.search(l)]
    if not hits:
        return ["(no line names a failed check; the output ends:)"] + [l.strip()[:200] for l in lines[-4:]]
    more = len(hits) - FAIL_SHOWN
    return hits[:FAIL_SHOWN] + (["… and %d more in the log" % more] if more > 0 else [])


# ------------------------------------------------------------------ processes tests leave behind
LEFT_KNOWN = {"ssh-agent", "gpg-agent", "Xvfb", "Xephyr", "dbus-daemon", "xfce4-session", "xfwm4", "xfconfd", "lightdm"}


def user_procs():
    """{pid: {"name", "ppid", "started"}} of this user's processes."""
    out = {}
    for p in psutil.process_iter(["pid", "name", "ppid", "create_time", "uids"]):
        i = p.info
        if i["uids"] is None or i["uids"].real != os.getuid():
            continue
        out[i["pid"]] = {"name": i["name"] or "?", "ppid": i["ppid"], "started": i["create_time"] or 0}
    return out


def reapers(procs):
    """pid 1 and this user's service managers (systemd --user): where a detached process ends up."""
    r = {1}
    for pid, p in procs.items():
        if p["name"] == "systemd":
            r.add(pid)
    return r


def left_behind(before, after, t0):
    """Processes a suite started that are still alive after it and detached from it.
    before/after: user_procs() tables; t0: when the suite started.  A process counts when it is
    new (not in `before`, started at or after t0) and its parent is not new: it was reparented
    to a reaper, or started by a service that existed before.  Unknown names count only when
    the parent is pid 1 or the user manager (a browser's helpers are not the suite's).
    Returns [(name, [pids], known)] sorted by name."""
    rp = reapers(after)
    groups = {}
    for pid, p in after.items():
        if pid in before or p["started"] < t0 - 1:
            continue
        parent = after.get(p["ppid"])
        parent_new = parent is not None and p["ppid"] not in before and parent["started"] >= t0 - 1
        if parent_new:
            continue
        known = p["name"] in LEFT_KNOWN
        if not known and p["ppid"] not in rp:
            continue
        groups.setdefault(p["name"], []).append(pid)
    return [(n, sorted(v), n in LEFT_KNOWN) for n, v in sorted(groups.items())]


def private_bus_service(pid, env_of=None):
    """True for a process of a test's private session bus (D-Bus activated xfconfd, dconf-service,
    gvfsd …): its environment names a runtime folder other than /run/user/<uid> or a bus address
    outside it.  They exit by themselves some seconds after that bus closes."""
    env = (env_of or proc_env)(pid)
    if not env:
        return False
    real = "/run/user/%d" % os.getuid()
    rt = env.get("XDG_RUNTIME_DIR", "")
    bus = env.get("DBUS_SESSION_BUS_ADDRESS", "")
    return bool((rt and rt != real) or (bus and real + "/" not in bus))


def real_session_service(pid, env_of=None):
    """True for a service of the user's REAL session (settle_left_behind also wants the user manager
    as its parent: the real bus activates through systemd) (runtime folder /run/user/<uid>, its bus, display
    :0 or none), e.g. xfconfd that the real bus re-activated: never a leftover of a suite (if a suite
    caused that, real_bus_activations() says so)."""
    env = (env_of or proc_env)(pid)
    if not env:
        return False
    real = "/run/user/%d" % os.getuid()
    bus = env.get("DBUS_SESSION_BUS_ADDRESS", "")
    return env.get("XDG_RUNTIME_DIR", "") == real and (not bus or real + "/" in bus) and on_real_display(env)


def real_bus_pids():
    """pids of the user's real session bus: dbus-daemon / dbus-broker started by the user manager
    with --session (tests run their own buses with dbus-run-session, never like this)."""
    out = set()
    for p in psutil.process_iter(["pid", "name", "uids", "cmdline"]):
        i = p.info
        if i["uids"] is None or i["uids"].real != os.getuid() or i["name"] not in ("dbus-daemon", "dbus-broker"):
            continue
        argv = i["cmdline"] or []
        if "--session" in argv and any(a.startswith("--address=systemd:") for a in argv) or \
                (i["name"] == "dbus-broker" and "--scope" in argv and "user" in argv):
            out.add(i["pid"])
    return out


ACTIVATING = re.compile(r"Activating (?:via systemd: )?service name='([^']+)'.*?requested by '[^']*' "
                        r"\(uid=\d+ pid=(\d+) comm=\"([^\"]*)\"")


def split_activations(acts, tree):
    """(those whose requester pid was seen in the suite's own tree: the suite is not ok,
    the rest: listed only; live apps such as the Action Center's xfconf-query re-activate
    idle services on the real bus all the time)."""
    return [a for a in acts if a[1] in tree], [a for a in acts if a[1] not in tree]


def journal_activations(t0, t1):
    """[(bus pid, message)] of dbus-daemon lines in the user journal between t0 and t1."""
    rc, out, _ = run(["journalctl", "--user", "-o", "json", "--no-pager", "_COMM=dbus-daemon",
                      "--since", "@%d" % int(t0), "--until", "@%d" % (int(t1) + 1)], timeout=10)
    lines = []
    for l in (out or "").splitlines():
        try:
            d = json.loads(l)
        except ValueError:
            continue
        m = d.get("MESSAGE")
        if isinstance(m, str) and "Activating" in m and str(d.get("_PID", "")).isdigit():
            lines.append((int(d["_PID"]), m))
    return lines


def real_bus_activations(before, t0, t1, bus_pids, lines):
    """Activations on the REAL session bus that a suite caused: requested by a process that did not
    exist before the suite (it was started during it).  lines: journal_activations().
    Returns [(comm, pid, service)]."""
    hits = []
    for bus, msg in lines:
        if bus not in bus_pids:
            continue
        m = ACTIVATING.search(msg)
        if m and int(m[2]) not in before:
            hits.append((m[3].split()[0] if m[3] else "?", int(m[2]), m[1]))
    return hits


def settle_left_behind(before, t0, ended, grace=5, bus_grace=30, procs_now=user_procs, env_of=None, clock=time,
                       ours=lambda pid: True):
    """left_behind() after the grace times: anything still there 5 s after the suite ended counts;
    services of a private test bus get up to 30 s to exit by themselves.  Polls once a second
    and stops as soon as nothing is left.  ours(pid): the process is the suite's (seen in its tree,
    or its environment carries the suite's NFUA_SHELL_SUITE mark); other tests run meanwhile."""
    def judged():
        now = procs_now()
        managers = reapers(now) - {1}            # the user manager: what the real bus activates through
        return [(n, v2, k) for n, v, k in left_behind(before, now, t0)
                for v2 in [[p for p in v if ours(p) and
                            not (now[p]["ppid"] in managers and real_session_service(p, env_of))]] if v2]
    behind = judged()
    private = set()
    while behind:
        now = clock.time()
        pids = {p for _n, v, _k in behind for p in v}
        private |= {p for p in pids if p not in private and private_bus_service(p, env_of)}
        waiting_for = (pids if now < ended + grace else set()) | (private & pids if now < ended + bus_grace else set())
        if not waiting_for:
            break
        clock.sleep(1)
        behind = judged()
    return behind


def left_text(groups):
    return ", ".join("%s x%d (pid %s)" % (n, len(v), " ".join(map(str, v[:8])) + (" …" if len(v) > 8 else ""))
                     for n, v, _k in groups)


# the user's own settings of this PC (untracked): ~/.config/nfua/shell/config.toml (nfua_common.paths.config_dir("shell")),
# falling back to any legacy config folder if it exists. Nothing is copied here: making the new folder first
# would stop the library's own one-time move of that folder.
_CONFIG_BASE = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
USER_CONFIG = os.path.join(_CONFIG_BASE, "nfua", "shell", "config.toml")
OLD_USER_CONFIG = os.path.join(_CONFIG_BASE, _OLD_SHELL_CONFIG, "config.toml") if _OLD_SHELL_CONFIG else ""


def user_config(path=None):
    """The user's own settings ({} when the file is missing or broken)."""
    cands = [path] if path else [p for p in (USER_CONFIG, OLD_USER_CONFIG) if p]
    for p in cands:
        try:
            with open(p, "rb") as f:
                return tomllib.load(f)
        except FileNotFoundError:
            continue
        except (OSError, tomllib.TOMLDecodeError):
            return {}
    return {}


# displays a non-test X server of this PC keeps for good (e.g. a hidden browser): never called
# leftovers or orphans.  config.toml: keep_displays = [":99"]; none by default
KEEP_DISPLAYS = {":%s" % str(d).lstrip(":") for d in user_config().get("keep_displays", [])}


def real_agents():
    """pids of the real session's agents: SSH_AGENT_PID as the session's own programs on :0 see it
    (xfce4-session itself starts before the agent, so its children are asked), and the main pid
    of the user unit ssh-agent.service."""
    pids = set()
    panel_names = ("xfwm4", "xfsettingsd", "xfce4-panel", "nfua-taskbar") + _legacy_vals("command", "nfua-taskbar")
    for p in psutil.process_iter(["pid", "name", "uids"]):
        if p.info["name"] not in panel_names or \
                p.info["uids"] is None or p.info["uids"].real != os.getuid():
            continue
        env = proc_env(p.info["pid"]) or {}
        if env.get("DISPLAY") and on_real_display(env) and env.get("SSH_AGENT_PID", "").isdigit():
            pids.add(int(env["SSH_AGENT_PID"]))
    rc, out, _ = run(["systemctl", "--user", "show", "-p", "MainPID", "--value", "ssh-agent.service"], timeout=5)
    if rc == 0 and out.strip().isdigit() and int(out.strip()):
        pids.add(int(out.strip()))
    return pids


def test_leftovers(procs, now, env_of, args_of, real_agent, min_age=1800):
    """Doctor: orphaned test leftovers older than min_age seconds: ssh-agent other than the real
    session's (real_agent: a set of pids, real_agents()); Xvfb (not a KEEP_DISPLAYS one), and dbus-daemon / xfconfd of a test
    display or runtime folder.  Only processes whose parent is pid 1 or the user manager count
    (a running test's own are still its children).  env_of(pid) / args_of(pid) -> dict / list or
    None.  Returns ["name pid (why)"]."""
    rp = reapers(procs)
    uid_dir = "/run/user/%d" % os.getuid()
    found = []
    for pid, p in sorted(procs.items()):
        if now - p["started"] < min_age or p["ppid"] not in rp:
            continue
        name = p["name"]
        if name == "ssh-agent":
            if pid not in real_agent:
                found.append("ssh-agent %d (orphaned)" % pid)
        elif name == "Xvfb":
            argv = args_of(pid) or []
            if not KEEP_DISPLAYS & set(argv):
                found.append("Xvfb %d (orphaned hidden screen)" % pid)
        elif name == "lightdm":                  # the greeter suite's lightdm --test-mode (user-owned)
            argv = args_of(pid) or []
            if "--test-mode" in argv:
                found.append("lightdm %d (orphaned --test-mode)" % pid)
        elif name in ("dbus-daemon", "xfconfd"):
            env = env_of(pid)
            if env is None:
                continue
            disp, rt = env.get("DISPLAY", ""), env.get("XDG_RUNTIME_DIR", "")
            why = []
            if disp and not on_real_display(env) and disp.split(".")[0] not in KEEP_DISPLAYS:
                why.append("DISPLAY " + disp)
            if rt and rt != uid_dir:
                why.append("runtime " + rt)
            if why:
                found.append("%s %d (%s)" % (name, pid, ", ".join(why)))
    return found


# ------------------------------------------------------------------ test slots (parallel --test runs)
# How many suites of ALL `nfua-shell --test` runs (every concurrent run) go at once: `test_slots`
# at the top of apps.toml (6 since 2026-11-18; read by every run, so one commit changes it for all),
# `$NFUA_SHELL_TEST_SLOTS` overrides it.  `test_slots_light`: up to this many when the suites above
# `test_slots` are `light = true` ones (no X server, no Qt / GTK, no build).  Hard caps: a heavy suite
# never starts while HEAVY_MAX suites run, nothing starts while LIGHT_MAX run (GUI / Qt / build suites
# start several processes each and have 150 ms timing limits: never 12 at once).
SLOTS_DEFAULT = 3           # only when apps.toml names no test_slots
HEAVY_MAX, LIGHT_MAX = 6, 8
REFUSED = "another `nfua-shell --test` is running"     # callers grep this text and retry: keep it


def test_config():
    """{"slots": n, "light": m, "source": where n came from}: the slot counts every --test run uses."""
    try:
        with open(os.path.join(HERE, "apps.toml"), "rb") as f:
            top = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        top = {}
    slots, source = top.get("test_slots"), "apps.toml test_slots"
    if not isinstance(slots, int) or slots < 1:
        slots, source = SLOTS_DEFAULT, "built-in default (apps.toml has no test_slots)"
    light = top.get("test_slots_light")
    extra = (light - top["test_slots"]) if isinstance(light, int) and isinstance(top.get("test_slots"), int) else 0
    env = _legacy_getenv("NFUA_SHELL_TEST_SLOTS") or (
        next((os.environ[o.upper() + "_TEST_SLOTS"] for o in _legacy_vals("command", "nfua-shell")
              if os.environ.get(o.upper() + "_TEST_SLOTS")), ""))
    if env.strip().isdigit() and int(env) >= 1:      # the override sets both counts (no extra light slots)
        slots, source, extra = int(env), "$NFUA_SHELL_TEST_SLOTS", 0
    slots = min(slots, HEAVY_MAX)
    return {"slots": slots, "light": max(slots, min(slots + max(extra, 0), LIGHT_MAX)), "source": source}


def slot_dir():
    return os.path.join(CACHE, "test-slots")


def conflict_key(app, suite=None):
    """Runs that share a key never run at once: the app itself, and the Explorer and Desktop
    (shared code) plus every suite that uses their code share one key."""
    if app["id"] in ("explorer", "desktop") or app.get("shares") == "explorer" or (suite or {}).get("shares") == "explorer":
        return "explorer+desktop"
    return app["id"]


def conflict_keys(app, suite=None):
    """conflict_key() plus the suite's `locks` (apps.toml): extra keys for suites of DIFFERENT apps
    that must never overlap (e.g. both Xfce session rehearsals kill every new ssh / gpg agent)."""
    extra = (suite or {}).get("locks", [])
    return [conflict_key(app, suite)] + [k for k in ([extra] if isinstance(extra, str) else extra)]


def slot_holders():
    """[{slot, pid, apps, keys, exclusive, started, what}] of the slots held now (a slot whose
    lock can be taken is free, whatever its file says)."""
    out = []
    d = slot_dir()
    try:
        names = sorted(n for n in os.listdir(d) if n.startswith("slot-") and n.endswith(".lock"))
    except OSError:
        return out
    for n in names:
        p = os.path.join(d, n)
        try:
            with open(p, "r+") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    continue                            # free
                except OSError:
                    pass
                f.seek(0)
                info = json.loads(f.read() or "{}")
        except (OSError, ValueError):
            info = {}
        info["slot"] = int(n[5:-5]) if n[5:-5].isdigit() else -1
        out.append(info)
    return out


def holders_text(holders):
    return "; ".join("%s (pid %s, since %s%s)" % (h.get("what", "?"), h.get("pid", "?"),
                     time.strftime("%H:%M:%S", time.localtime(h.get("started", 0))),
                     ", exclusive" if h.get("exclusive") else "") for h in holders)


def claim_slot(keys, exclusive, what, slots=None, ticket=None, light=False, light_slots=None, owner=None, reason=None):
    """Take a test slot, or return (None, why). Up to `slots` suites at once (a `light` one: up to
    `light_slots`); never two with a common conflict key; an exclusive one needs every slot free
    and blocks new ones.  Returns (open file holding the slot's lock, None). The decision is made
    under a short gate lock, so two runs that start together cannot both take the last slot.
    ticket: the waiter's id (default: the caller's parent, a chat's retry loop); owner: the pid
    that keeps that ticket alive (default: the id when it is a number); reason: a list that gets
    "key" (another run tests the same app), "full" or "first" (slots, exclusive, older requests)."""
    if slots is None:
        cfg = test_config()
        slots, light_slots = cfg["slots"], cfg["light"] if light_slots is None else light_slots
    light_slots = max(slots, light_slots or slots)
    cap = light_slots if light else slots
    d = slot_dir()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "gate"), "a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        held = slot_holders()
        if legacy_lock_held():                  # a run of the code before the slots (single lock)
            held.append({"slot": -1, "what": "a run of the older %s (single lock)" % (OLD_SHELL_CMD or "nfua-shell"),
                         "exclusive": True, "pid": "?", "started": 0, "keys": []})
        why, code = None, "full"
        me = str(ticket or os.getppid())        # the waiter: a chat's retry loop, or a running run (its pid)
        tickets = waiting_tickets(d)
        mine = tickets.get(me)
        first = mine["first"] if mine else time.time()
        older = [t for k, t in tickets.items() if k != me and t["first"] < first]
        if any(h.get("exclusive") for h in held):
            why = "an exclusive run holds the machine"
        elif exclusive and held:
            why = "this suite is exclusive and waits until no other suite runs"
        else:
            clash = [h for h in held if set(h.get("keys", [])) & set(keys)]
            if clash:
                why, code = "the same app (%s) is being tested" % ", ".join(sorted(set(keys) & {k for h in clash for k in h.get("keys", [])})), "key"
            elif len(held) >= cap:
                why = "all %d test slots are busy" % cap if cap == slots else \
                    "all %d test slots are busy (%d for light suites)" % (slots, cap)
        if not why and older:                    # first come, first served: older requests go first
            ahead = None
            if [o for o in older if o["exclusive"]]:
                ahead = [o for o in older if o["exclusive"]]
            elif exclusive:
                ahead = older
            elif [o for o in older if set(o["keys"]) & set(keys)]:
                ahead = [o for o in older if set(o["keys"]) & set(keys)]
            elif len(held) + len(older) >= cap:
                ahead = older
            if ahead:
                code = "first"
                why = "older requests go first: %s" % ", ".join(
                    "%s (waiting since %s%s)" % (o["what"], time.strftime("%H:%M:%S", time.localtime(o["first"])),
                                                 ", exclusive" if o["exclusive"] else "") for o in sorted(ahead, key=lambda o: o["first"])[:4])
        if why:
            write_ticket(d, me, first, keys, exclusive, what, owner)
            if reason is not None:
                reason.append(code)
            return None, "%s: %s; running: %s" % (REFUSED, why, holders_text(held) or "nothing")
        try:
            os.remove(os.path.join(d, "waiting-%s.json" % me))
        except OSError:
            pass
        taken = {h["slot"] for h in held}
        for n in range(cap):
            if n in taken:
                continue
            f = open(os.path.join(d, "slot-%d.lock" % n), "a+")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                continue
            f.seek(0)
            f.truncate()
            f.write(json.dumps({"pid": os.getpid(), "keys": sorted(keys), "exclusive": bool(exclusive), "light": bool(light),
                                "started": time.time(), "what": what, "parallel_with": [h.get("what") for h in held]}))
            f.flush()
            return f, None
        if reason is not None:
            reason.append("full")
        return None, "%s: no free slot; running: %s" % (REFUSED, holders_text(held))


TICKET_FRESH = 120     # s: a ticket not renewed for this long (its waiter stopped retrying) is ignored


def write_ticket(d, me, first, keys, exclusive, what, owner=None):
    """A refused request leaves a ticket (renewed on every retry; `first` = when it first asked).
    New requests that would take what it waits for go behind it: first come, first served.
    A --jobs run waits with one ticket per suite (id "<pid>.<n>", owner its pid)."""
    owner = owner or (int(me) if str(me).isdigit() else os.getppid())
    with open(os.path.join(d, "waiting-%s.json" % me), "w") as f:
        json.dump({"id": str(me), "owner": owner, "first": first, "since": time.time(), "keys": sorted(keys),
                   "exclusive": bool(exclusive), "what": what}, f)


def waiting_tickets(d):
    """{id: ticket} of fresh tickets whose waiter is alive; the others are removed (callers hold the gate). Notes of the older code (exclusive
    waits only, no keys) count as exclusive tickets."""
    out = {}
    for n in os.listdir(d):
        if not (n.startswith("waiting-") and n.endswith(".json")):
            continue
        p = os.path.join(d, n)
        try:
            w = json.load(open(p))
            fresh = time.time() - os.path.getmtime(p) < TICKET_FRESH
        except (OSError, ValueError):
            continue
        owner = int(w.get("owner") or w.get("ppid") or 0)
        if not fresh or not psutil.pid_exists(owner):   # stale or its waiter is gone: never blocks, removed
            try:
                os.remove(p)
            except OSError:
                pass
            continue
        tid = str(w.get("id") or w.get("ppid"))
        out[tid] = {"id": tid, "first": float(w.get("first") or w.get("since") or 0), "keys": w.get("keys", []),
                    "exclusive": bool(w.get("exclusive", "keys" not in w)), "what": w.get("what", "?")}
    return out


def legacy_lock_held():
    """A run started by the code before the slot table holds `test.lock` (whole machine)."""
    try:
        with open(os.path.join(CACHE, "test.lock"), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        pass
    return False


def user_x_servers(procs=None, sockets_of=None):
    """[{pid, name, display, argv}] of this user's X servers (Xvfb, Xephyr, Xorg). The display
    number comes from the command line (`:N`) or, with -displayfd, from the listening socket
    @/tmp/.X11-unix/XN."""
    out = []
    for p in (procs if procs is not None else psutil.process_iter(["pid", "name", "uids", "cmdline"])):
        info = p if isinstance(p, dict) else p.info
        if info["name"] not in ("Xvfb", "Xephyr", "Xorg") or (info.get("uids") and info["uids"].real != os.getuid()):
            continue
        argv = info.get("cmdline") or []
        disp = next((int(a[1:]) for a in argv[1:] if re.fullmatch(r":\d+", a)), None)
        if disp is None:
            try:
                socks = sockets_of(info["pid"]) if sockets_of else \
                    [c.laddr for c in psutil.Process(info["pid"]).net_connections("unix") if c.laddr]
            except psutil.Error:
                socks = []
            m = next((re.search(r"X11-unix/X(\d+)$", s) for s in socks if re.search(r"X11-unix/X(\d+)$", s)), None)
            disp = int(m.group(1)) if m else None
        if disp is not None:
            out.append({"pid": info["pid"], "name": info["name"], "display": disp, "argv": " ".join(argv)})
    return out


_OLD_SETTINGS_DIR = _legacy_first("folder", "nfua-settings")
_OLD_SETTINGS_CMD = _legacy_first("command", "nfua-settings")
HOTKEYS_OVERLAY = os.path.join(_CONFIG_BASE, "nfua", "settings", "hotkeys.json")      # Settings' own folder since its wave 1
OLD_HOTKEYS_OVERLAY = os.path.join(_CONFIG_BASE, _OLD_SETTINGS_DIR, "hotkeys.json") if _OLD_SETTINGS_DIR else ""
SETTINGS_BIN = os.path.join(HOME, ".local", "bin", "nfua-settings")
OLD_SETTINGS_BIN = os.path.join(HOME, ".local", "bin", _OLD_SETTINGS_CMD) if _OLD_SETTINGS_CMD else ""


def hotkeys_overlay_check(check_json=None, live=None):
    """(name, problems, ok text) for the doctor. check_json: the text of
    `nfua-settings --apply-hotkeys --check` (read-only); live(path) -> the live value in the
    xfce4-keyboard-shortcuts channel or None."""
    name = "Settings' keyboard-shortcut overlay is live and its programs exist"
    if check_json is None:
        overlay = installed(HOTKEYS_OVERLAY, OLD_HOTKEYS_OVERLAY)
        settings = installed(SETTINGS_BIN, OLD_SETTINGS_BIN)
        if not overlay:
            return name, [], "no overlay (%s): nothing of the user's to check" % tilde(HOTKEYS_OVERLAY)
        if not settings:
            return name, ["Settings is not installed (no nfua-settings command) to check the overlay"], ""
        rc, out, err = run([settings, "--apply-hotkeys", "--check"], timeout=20, env=clean_env())
        check_json = out
    try:
        data = json.loads(check_json)
    except ValueError:
        return name, ["`nfua-settings --apply-hotkeys --check` gave no JSON"], ""
    if live is None:
        def live(path):
            rc, out, _ = run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", path], timeout=5)
            return out.strip() if rc == 0 else None
    bad = []
    for c in data.get("commands", []):
        now = live(c["path"])
        if now is None:
            bad.append("%s (%s): not in the live channel" % (c.get("keys") or c["path"], c["command"][:60]))
        elif now != c["command"]:
            bad.append("%s: live %r, overlay %r" % (c.get("keys") or c["path"], now[:50], c["command"][:50]))
        if not c.get("exists"):
            bad.append("%s: program %s does not exist" % (c.get("keys") or c["path"], c.get("program")))
    return name, bad, "%d command(s) in the overlay, all live" % len(data.get("commands", []))


HELPER_COPIES = [   # (app, files whose presence means "installed" (this PC's place), status command)
    ("accounts", ["/usr/local/libexec/nfua-accounts/nfua-accounts-helper"],
     ["/usr/bin/python3", os.path.join(ROOT, snapshot.folder_name("nfua-accounts"), "install.py"), "--status"]),
]


def helper_copies_check(status_of=None, exists=os.path.exists, layout=None):
    """(name, problems, ok text): each installed root-owned helper copy matches its source
    (`install.py --status`: helper_files[*].current). Read-only: a stale copy is reported for the
    USER to reinstall. LAYOUT "distro" (the library runs from dist-packages, plan 3.3): the helpers
    are packaged in /usr/libexec/nfua and dpkg owns them: nothing to compare."""
    name = "root-owned helper copies match their source (install.py --status)"
    if layout == "distro":
        return name, [], "packaged helpers (/usr/libexec/nfua, owned by dpkg): not compared with a source"
    bad, seen = [], []
    for app, markers, argv in HELPER_COPIES:
        markers = [markers] if isinstance(markers, str) else list(markers)
        marker = next((m for m in markers if exists(m)), None)
        if marker is None:
            continue
        seen.append(app)
        if status_of:
            text = status_of(app)
        else:
            rc, text, _ = run(argv, timeout=20, env=clean_env())
        try:
            data = json.loads(text)
        except ValueError:
            bad.append("%s: install.py --status gave no JSON" % app)
            continue
        stale = [p for p, f in (data.get("helper_files") or {}).items() if f.get("present") and f.get("current") is False]
        if data.get("helper_current") is False and not stale:
            stale = [marker]
        bad += ["%s: %s is older than its source (the user reruns install.py --helper)" % (app, p) for p in stale]
    return name, bad, ("%s current" % ", ".join(seen)) if seen else "none installed"


# ---- the library's layout (M3 wave 0b): distro (dist-packages, /usr/libexec/nfua) or this development PC
LAYOUT_CHECK = "library layout: where apps find the library and root helpers (distro or development PC; report only)"
LIBRARY_LAYOUT_PROBE = r"""
import json, os, sys
root = sys.argv[1]
if root:
    sys.path.insert(0, root)
out = {}
try:
    import nfua_common
    from nfua_common import legacy
    out["root"] = os.path.dirname(os.path.dirname(os.path.realpath(nfua_common.__file__)))
    out["version"] = getattr(nfua_common, "__version__", None)
    out["installed"] = bool(legacy.installed())
    out["apps_dir"] = legacy.apps_dir()
    from nfua_common import paths
    if hasattr(paths, "helper_layout"):
        out["layout"] = paths.helper_layout()
        out["helper_dir"] = paths.HELPER_DIR
        out["local_root"] = paths.LOCAL_HELPER_ROOT
except BaseException as e:
    out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
print("\n@@" + json.dumps(out))
"""
DISTRO_HELPER_DIR = "/usr/libexec/nfua"
LOCAL_HELPER_ROOT = "/usr/local/libexec"


def library_layout(apps, probe=None):
    """{"apps": what the apps import (the library folder under <apps>, else the installed package),
    "plain": what a plain `python3 -I` finds (dist-packages or nothing)}: each the probe's answer
    {root, version, installed, apps_dir, layout, helper_dir, local_root} or {"error"} / None (none)."""
    def ask(root):
        if probe is not None:
            return probe(root)
        env = {k: v for k, v in clean_env().items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "PYTHONPATH")}
        env.update(QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
        rc, out, err = run(["/usr/bin/python3", "-I", "-c", LIBRARY_LAYOUT_PROBE, root], timeout=20, env=env, cwd="/")
        m = re.search(r"^@@(\{.*\})$", out or "", re.M)
        if not m:
            return {"error": "the probe did not answer (exit %s): %s" % (rc, (err or "").strip()[-160:])}
        got = json.loads(m[1])
        if not root and str(got.get("error", "")).startswith(("ModuleNotFoundError", "ImportError")):
            return None                              # no installed library: fine on a development PC
        return got
    lib = next((a for a in apps if a["kind"] == "library"), None)
    folder = lib["path"] if lib and os.path.isfile(os.path.join(lib["path"], "nfua_common", "__init__.py")) else ""
    plain = ask("")
    return {"apps": ask(folder) if folder else plain, "plain": plain, "folder": folder}


def library_layout_check(apps, state=None, listdir=os.listdir):
    """(name, problems, ok text, note): REPORT ONLY (never a problem): which library the apps import (a
    checkout on this development PC, or python3-nfua-common in dist-packages on the distro), its helper
    layout (nfua_common.paths.helper_layout, 0.2.42+: distro = /usr/libexec/nfua/<name>, development PC =
    /usr/local/libexec/nfua-<app>/<name>), what a plain python3 finds, and which helper places hold files.
    A packaged copy beside the checkout (both on one PC) is said in the note, not counted."""
    st = state if state is not None else library_layout(apps)
    a, plain = st.get("apps"), st.get("plain")

    def where(x):
        if x is None:
            return "no library"
        if x.get("error"):
            return "could not be asked (%s)" % x["error"]
        kind = "installed package" if x.get("installed") else "checkout"
        lay = x.get("layout")
        if lay:
            place = x.get("helper_dir") + "/<name>" if lay == "distro" else x.get("local_root", LOCAL_HELPER_ROOT) + "/nfua-<app>/<name>"
            lay = "helper layout %s (%s)" % (lay, place)
        else:
            lay = "no paths.helper_layout in %s (0.2.42+): helpers in %s/nfua-<app>/" % (x.get("version"), LOCAL_HELPER_ROOT)
        return "nfua_common %s from %s (%s): %s" % (x.get("version"), (x.get("root") or "?").replace(HOME, "~"), kind, lay)

    def entries(d, pre=""):
        try:
            return sorted(n for n in listdir(d) if n.startswith(pre))
        except OSError:
            return []
    distro_files, local_dirs = entries(DISTRO_HELPER_DIR), entries(LOCAL_HELPER_ROOT, "nfua-")
    parts = ["apps import " + where(a)]
    if st.get("folder"):
        parts.append("a plain python3 finds " + ("no installed library (no python3-nfua-common)" if plain is None else where(plain)))
    parts.append("helpers: %d in %s, %d folders %s/nfua-*" % (len(distro_files), DISTRO_HELPER_DIR, len(local_dirs), LOCAL_HELPER_ROOT))
    notes = []
    lay = (a or {}).get("layout") or ("distro" if (a or {}).get("installed") else "local")
    if plain and not plain.get("error") and st.get("folder") and plain.get("root") != (a or {}).get("root"):
        notes.append("an installed library (%s, %s) sits beside the checkout the apps use: packaged programs use it" % (
            plain.get("version"), (plain.get("root") or "?")))
    if lay == "local" and distro_files:
        notes.append("packaged helpers in %s (%s): this PC's apps use %s/nfua-<app>/" % (
            DISTRO_HELPER_DIR, ", ".join(distro_files[:6]), LOCAL_HELPER_ROOT))
    if lay == "distro" and local_dirs:
        notes.append("old helper folders under %s (%s): the packaged apps use %s" % (
            LOCAL_HELPER_ROOT, ", ".join(local_dirs[:6]), DISTRO_HELPER_DIR))
    return LAYOUT_CHECK, [], "; ".join(parts), "; ".join(notes), lay


# ---- gate A (M3 decision Q2): every repo has the Unlicense as its root LICENSE (missing = hard 0)
LICENCE_CHECK = "release: every repo has the Unlicense as its root LICENSE (gate A, decision Q2)"


def licence_files_check(apps):
    """(name, problems, ok text, known, note): per repo (once per folder) whether its root LICENSE is the
    Unlicense; repos with `distro = false` in apps.toml (personal tools of this PC) are named, not counted.
    KNOWN while the M3 licence sweep runs: gate A (nfua-iso) is the hard stop for a pinned repo."""
    seen, missing, other, ok, personal = set(), [], [], 0, []
    for a in apps:
        if a["dir"] in seen or not os.path.isdir(a["path"]):
            continue
        seen.add(a["dir"])
        lf = licences.root_licence_file(a["path"])
        expected = a.get("root_licence") or licences.CODE
        if a.get("distro") is False:
            if not licences.root_matches(lf["spdx"], expected):
                personal.append(a["dir"])
            continue
        if not lf["present"]:
            missing.append(a["dir"])
        elif not licences.root_matches(lf["spdx"], expected):
            other.append("%s (%s in %s)" % (a["dir"], lf["spdx"], lf["file"]))
        else:
            ok += 1
    bad = ["no root LICENSE in %d repo%s: %s" % (len(missing), "" if len(missing) == 1 else "s", " ".join(missing))] if missing else []
    bad += ["root LICENSE is not the Unlicense: " + ", ".join(other)] if other else []
    note = "not in the distro (distro = false, not counted): %s" % " ".join(personal) if personal else ""
    return (LICENCE_CHECK, bad, "%d repos, each with the Unlicense" % ok,
            "gate A refuses a pinned repo without it; the M3 licence sweep adds them (%d of %d have it now)"
            % (ok, ok + len(missing) + len(other)) if bad else "", note)


_OLD_SYSPROP_CMD = _legacy_first("command", "nfua-sysprop-signin")
SYSPROP_SIGNIN = os.path.join(HOME, ".local", "bin", "nfua-sysprop-signin")
OLD_SYSPROP_SIGNIN = os.path.join(HOME, ".local", "bin", _OLD_SYSPROP_CMD) if _OLD_SYSPROP_CMD else ""


def installed(new, old, exists=os.path.exists):
    """The new command when it is installed, else the old one when that is, else None."""
    return new if exists(new) else old if old and exists(old) else None
XSESSIONRC = os.path.join(HOME, ".xsessionrc")


def sysprop_signin_checks(check_out=None, rc=None, xsessionrc_text=None, exists=os.path.exists):
    """Doctor checks for System Properties' sign-in importer: `nfua-sysprop-signin --check` (names
    only, read-only) has no error; and, as information, whether ~/.xsessionrc imports it and which
    names it skips. [] when the importer is not installed."""
    signin = installed(SYSPROP_SIGNIN, OLD_SYSPROP_SIGNIN, exists)
    if not signin:
        return []
    if check_out is None:
        rc, check_out, _ = run([signin, "--check"], timeout=20, env=clean_env())
    try:
        data = json.loads(check_out or "")
    except ValueError:
        data = {"error": "no JSON (exit code %s)" % rc}
    err = data.get("error") or ("exit code %s" % rc if rc else "")
    out = [("the sign-in importer of environment variables works (%s --check)" % os.path.basename(signin),
            [err] if err else [], "%d variable(s), PATH %d folder(s)" % (len(data.get("export", [])), len(data.get("path_after", []))))]
    if xsessionrc_text is None:
        try:
            xsessionrc_text = open(XSESSIONRC).read()
        except OSError:
            xsessionrc_text = ""
    info = []
    if "nfua-sysprop-signin" not in xsessionrc_text:
        old_hit = next((o for o in _legacy_vals("command", "nfua-sysprop-signin") if o in xsessionrc_text), "")
        info.append("~/.xsessionrc %s" % (("still imports it by its old name %s (works while that link stays,"
                                           " the coordinator changes the line)" % old_hit) if old_hit
                                          else "does not import it yet (the coordinator adds the line once the user ran install.py)"))
    for name, why in sorted((data.get("skipped") or {}).items()):
        info.append("skipped %s: %s" % (name, why))
    out.append(("System Properties' sign-in import is in ~/.xsessionrc and skips nothing", info,
                "imported, nothing skipped", "information, not an error"))
    return out


_AGENT_TMP_TAG = "(?:%s)" % "|".join(re.escape(p.rstrip("_").lower()) for p in AGENT_ENV_PREFIXES) if AGENT_ENV_PREFIXES else "agent"
_TM_DIR_RX = _legacy_alt("nfua-taskmgr")
_CLIP_DIR_RX = _legacy_alt("nfua-clipboard")
_SYSP_DIR_RX = _legacy_alt("nfua-sysprop")
_DEVM_DIR_RX = _legacy_alt("nfua-devmgr")

# root calls of tests that are known and handled (still listed by the doctor, not counted)
KNOWN_ROOT_INCIDENTS = [
    # 2026-11-16 09:59: a session profiled Task Manager by hand from its tests folder (perf record into its
    # scratchpad, then chown of the two perf data files back to the user); checked: nothing else touched
    {"pwd": r"/%s/tests$" % _TM_DIR_RX,
     "command": r"^/usr/bin/(perf record .* -o /tmp/%s-1000/\S+/scratchpad/\S+\.data .*|chown 1000 /tmp/%s-1000/\S+/scratchpad/\S+\.data)$" % (_AGENT_TMP_TAG, _AGENT_TMP_TAG),
     "day": "2026-11-16"},
    # 2026-11-16 10:07: gdb attached by hand (scratchpad gdbcatch.py) to a Task Manager test process
    {"pwd": r"/%s/tests$" % _TM_DIR_RX, "command": r"^/usr/bin/gdb -q -batch -x /tmp/[a-z0-9]+tm-test\.\w+/g\.cmd -p \d+$", "day": "2026-11-16"},
    # until 20:4x on 2026-11-16 the test profiles allowed these (tmpfs mounts for snip / clipboard, Task
    # Manager's kills / tm-crit / chown, gdb backtraces); removed under the rule "tests never use real sudo
    # to change anything": earlier calls of the day are known, any later one is a problem
    {"pwd": r"", "command": r"^/usr/bin/(u?mount)( -t tmpfs .*)? " + re.escape(HOME) + r"/\.cache/(snip|%s)-test/" % _CLIP_DIR_RX, "day": "2026-11-16"},
    {"pwd": r"/%s(/tests)?$|/committed-\d+/[^/]+/%s" % (_TM_DIR_RX, _TM_DIR_RX),
     "command": r"^(/usr/bin/kill( -\w+)? \d+|/tmp/[a-z0-9]+tm-test\.\w+/bin/tm-crit [01]|/usr/bin/chown \d+ \S+)$", "day": "2026-11-16"},
    {"pwd": r"/%s" % _CLIP_DIR_RX, "command": r"^/usr/bin/gdb -batch -p \d+", "day": "2026-11-16"},
    {"pwd": r"/%s(/tests)?$|/committed-\d+/[^/]+/%s" % (_TM_DIR_RX, _TM_DIR_RX),
     "command": r"^/usr/bin/(true|cat /proc/\d+/task/\d+/syscall( /proc/\d+/task/\d+/syscall)*)$", "day": "2026-11-16"},
    # 2026-11-16 13:42: a read of grub.cfg by hand from System Properties' test fixtures folder
    {"pwd": r"/%s/tests/fixtures$" % _SYSP_DIR_RX, "command": r"^/usr/bin/sed -n \d+,\d+p /boot/grub/grub\.cfg$", "day": "2026-11-16"},
    # 2026-11-16 15:58:12: devmgr's install test ran `install.py --undo` before its fake root and removed
    # the freshly installed helper files (moved out of real root later)
    {"pwd": r"/committed-\d+/[^/]+/%s$" % _DEVM_DIR_RX, "command": r"^/usr/bin/rm -r?f /(usr|etc|var)/",
     "day": "2026-11-16"},
]


def _allow_module():
    spec = importlib.util.spec_from_file_location("nfua_test_allow", os.path.join(SUDO_SHIM, "allow.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_pwd(pwd):
    """A sudo call's working folder that belongs to a test: a commit export, a project's tests
    folder, a test run folder or a test HOME."""
    c = os.path.join(HOME, ".cache") + "/"
    sh_rx = _legacy_alt("nfua-shell")
    run_rx = _legacy_alt("nfua-run-", "name")
    return bool(re.search(r"/\.cache/%s/committed-\d+/" % sh_rx, pwd)
                or re.search(r"^%s[\w.-]+/tests(/|$)" % re.escape(ROOT + "/"), pwd)
                or re.match(r"^/tmp/%s" % run_rx, pwd)
                or re.match(r"%s(?:[a-z]\d+sh-|nfua-sh-|[\w-]+-test/)" % re.escape(c), pwd))


def root_calls_of_tests(records=None):
    """(new problems, known incidents) from this boot's sudo records ({time, pwd, command})."""
    if records is None:
        rc, out, _ = run(["sudo", "-n", "journalctl", "-b", "_COMM=sudo", "-o", "json", "--no-pager"], timeout=30)
        records = []
        for l in (out or "").splitlines():
            try:
                d = json.loads(l)
            except ValueError:
                continue
            m = d.get("MESSAGE")
            if not isinstance(m, str) or "COMMAND=" not in m:
                continue
            pwd = re.search(r"PWD=(.*?) ;", m)
            cmd = m.split("COMMAND=", 1)[1]
            records.append({"time": int(d.get("__REALTIME_TIMESTAMP", 0)) / 1e6, "pwd": pwd.group(1) if pwd else "",
                            "command": cmd})
    allow = _allow_module()
    found, known = [], []
    counts = {}
    for r in records:
        if not test_pwd(r["pwd"]):
            continue
        try:
            argv = shlex.split(r["command"])
        except ValueError:
            argv = r["command"].split()
        if allow.allowed(argv, allow.PROFILES, check_pids=False):
            k = (crash_project(r["pwd"]) or r["pwd"], allow.kind(argv))
            counts[k] = counts.get(k, 0) + 1
            continue
        day = time.strftime("%Y-%m-%d", time.localtime(r["time"]))
        text = "%s %s: %s  (in %s)" % (day, time.strftime("%H:%M:%S", time.localtime(r["time"])), r["command"][:100], r["pwd"])
        if any(re.search(k["pwd"], r["pwd"]) and re.search(k["command"], r["command"]) and day == k["day"]
               for k in KNOWN_ROOT_INCIDENTS):
            known.append(text)
        else:
            found.append(text)
    root_calls_of_tests.allowed_counts = counts
    return found, known


SUMMARY_COUNT_CALL = re.compile(r"\b(?:nfua|[a-z]\d+)_count\b([^;|&\n]*)")


def summary_count_args(line):
    """The argument list of each nfua_count / legacy count call on a line of shell ([[...], ...]);
    [] on a line that defines or mentions it (function definition, comment)."""
    code = line.split("#", 1)[0] if not line.lstrip().startswith("#") else ""
    out = []
    for m in SUMMARY_COUNT_CALL.finditer(code):
        rest = m.group(1)
        if rest.lstrip().startswith("()"):
            continue                                       # the function's own definition
        try:
            out.append(shlex.split(rest))
        except ValueError:
            out.append(rest.split())
    return out


def summary_count_without_status(root=None):
    """{project: ["tests/x.sh:LINE", …]} of test count helper calls with no exit-status argument
    (`nfua_count "$out"` or `nfua_count -f FILE`)."""
    root = root or ROOT
    common_dirs = {"nfua-common"} | set(_legacy_vals("folder", "nfua-common"))
    found = {}
    for proj in sorted(os.listdir(root)):
        tests = os.path.join(root, proj, "tests")
        if proj.endswith("-dev") or proj in common_dirs or not os.path.isdir(tests):
            continue
        for dirpath, dirs, files in os.walk(tests):
            dirs[:] = [x for x in dirs if x not in (".git", "__pycache__")]
            for f in files:
                if not f.endswith(".sh"):
                    continue
                path = os.path.join(dirpath, f)
                try:
                    lines = open(path, errors="replace").read().splitlines()
                except OSError:
                    continue
                for no, line in enumerate(lines, 1):
                    for args in summary_count_args(line):
                        need = 3 if args[:1] == ["-f"] else 2
                        if len(args) < need:
                            found.setdefault(proj, []).append("%s:%d" % (os.path.relpath(path, os.path.join(root, proj)), no))
    return found


_OLD_FILEDIALOG_CMD = _legacy_first("folder", "nfua-filedialog")
FILEDIALOG_BIN = os.path.join(HOME, ".local", "bin", "nfua-filedialog")
OLD_FILEDIALOG_BIN = os.path.join(HOME, ".local", "bin", _OLD_FILEDIALOG_CMD) if _OLD_FILEDIALOG_CMD else ""


def filedialog_checks(status_text=None, exists=os.path.exists):
    """Doctor checks of the file dialog (`nfua-filedialog`) once installed: every file of its
    `install.py --status` "installed"; the portals.conf FileChooser line present (information when
    missing: the portal then uses GTK's dialog). [] when not installed. Read-only."""
    if not installed(FILEDIALOG_BIN, OLD_FILEDIALOG_BIN, exists):
        return []
    if status_text is None:
        rc, status_text, _ = run(["/usr/bin/python3", os.path.join(ROOT, snapshot.folder_name("nfua-filedialog"), "install.py"), "--status"],
                                 timeout=20, env=clean_env())
    try:
        data = json.loads(status_text)
    except ValueError:
        return [("the file dialog's portal backend is installed (install.py --status)",
                 ["install.py --status gave no JSON"], "")]
    bad = ["%s: %s" % (p, v) for p, v in sorted((data.get("files") or {}).items()) if v != "installed"]
    out = [("the file dialog's portal backend is installed (install.py --status)", bad,
            "%d files installed, unit %s" % (len(data.get("files") or {}), data.get("unit_load_state", "?")))]
    line = data.get("filechooser_line")
    first = (line or "").split("=", 1)[-1].split(";")[0].strip() if line else ""
    allowed_first = ("nfua",) + tuple(o.removesuffix("filedialog") for o in _legacy_vals("folder", "nfua-filedialog")
                                      if o.endswith("filedialog"))
    out.append(("the portals use the shell's file dialog first (FileChooser line in %s)" % tilde(data.get("portals_conf", "")),
                [] if first in allowed_first else ["no FileChooser=nfua line first: the %s dialog is used" % (first or "GTK")],
                line or "", "information, not an error"))
    return out


def tilde(p):
    return p.replace(HOME, "~", 1) if p.startswith(HOME) else p


def test_running():
    """True while some `nfua-shell --test` holds a test slot."""
    return bool(slot_holders()) or legacy_lock_held()


SUITE_GROUPS = set()           # process groups of the suites this run has going (stopped if the run is interrupted)
_GROUPS = threading.Lock()


def stop_suites():
    """SIGTERM, then SIGKILL after 3 s, to the process group of every suite of this run that still
    runs (each suite starts in its own session: its group id is its shell's pid)."""
    with _GROUPS:
        groups = list(SUITE_GROUPS)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        alive = []
        for g in groups:
            try:
                os.killpg(g, sig)
                alive.append(g)
            except OSError:
                pass
        if not alive or sig == signal.SIGKILL:
            break
        end = time.time() + 3
        while time.time() < end and any(psutil.pid_exists(g) for g in alive):
            time.sleep(0.1)
        groups = [g for g in alive if psutil.pid_exists(g)]


class Stopped(KeyboardInterrupt):
    """SIGTERM / SIGHUP to a --test run (a chat's timeout or task stop): handled like Ctrl-C, so the
    run's suites (each in its own process group) are stopped and its tickets dropped, never left
    running outside every slot."""


def stop_on_signals():
    def handler(signum, _frame):
        raise Stopped("signal %d" % signum)
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, handler)


def drop_tickets(pid):
    """Remove the waiting tickets of run `pid` (its own pid and the per-suite ones "<pid>.<n>")."""
    d = slot_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        if n == "waiting-%d.json" % pid or (n.startswith("waiting-%d." % pid) and n.endswith(".json")):
            try:
                os.remove(os.path.join(d, n))
            except OSError:
                pass


def ancestors(pid):
    out = []
    try:
        p = psutil.Process(pid)
        while p is not None and p.pid > 1:
            p = p.parent()
            if p is not None:
                out.append(p.pid)
    except psutil.Error:
        pass
    return out


def orphan_xvfb(servers=None, holders=None, ancestors_of=ancestors, env_of=None):
    """Brief point 4 (report only, nothing is killed): this user's Xvfb servers that belong to no
    running test slot.  One belongs to a slot when a run holding a slot now is among its ancestors,
    or its environment carries the NFUA_SHELL_SUITE mark of such a run.  Kept displays
    (KEEP_DISPLAYS, config.toml) and the real display are never listed.  Returns ["Xvfb pid N (:D, since T, parent …)"]."""
    servers = [x for x in (user_x_servers() if servers is None else servers) if x["name"] == "Xvfb"]
    holders = slot_holders() if holders is None else holders
    live = {int(h["pid"]) for h in holders if str(h.get("pid", "")).isdigit()}
    out = []
    for x in servers:
        if ":%d" % x["display"] in KEEP_DISPLAYS or x["display"] == 0:
            continue
        chain = ancestors_of(x["pid"])
        if live & set(chain):
            continue
        e = (env_of or proc_env)(x["pid"]) or {}
        mark = _env_with_legacy(e, "NFUA_SHELL_SUITE")
        if mark.split("-")[0].isdigit() and int(mark.split("-")[0]) in live:
            continue
        try:
            since = time.strftime("%H:%M:%S", time.localtime(psutil.Process(x["pid"]).create_time()))
        except psutil.Error:
            since = "?"
        parent = chain[0] if chain else None
        try:
            pname = psutil.Process(parent).name() if parent else "?"
        except psutil.Error:
            pname = "?"
        out.append("Xvfb pid %d (:%d, since %s, parent %s %s) belongs to no running test slot"
                   % (x["pid"], x["display"], since, pname, parent if parent else "?"))
    return out


# ------------------------------------------------------------------ isolation seen while a suite runs
QT_GUI, GTK_GUI = "libQt6Gui", ("libgtk-3", "libgtk-4")
# the platform a Qt program really uses: a harness may set QT_QPA_PLATFORM / drop DISPLAY inside the
# program (os.environ) after start, which /proc/<pid>/environ never shows
QT_PLATFORMS = (("libqoffscreen", "offscreen"), ("libqminimal", "offscreen"), ("libqxcb", "xcb"))
INSPECT_TRIES = 20             # sightings to wait for a Qt program to load its platform plugin
EPHEMERAL_FIRST = 32768        # Linux's default ip_local_port_range starts here: a port below was chosen


def gui_toolkit(pid, platform=False):
    """"qt", "gtk" or "" from the libraries a process has mapped.  platform=True: (toolkit, plugin)
    where plugin is "offscreen" / "xcb" for a Qt program that has loaded one, else ""."""
    try:
        with open("/proc/%d/maps" % pid, errors="replace") as f:
            maps = f.read()
    except OSError:
        maps = ""
    kit = "qt" if QT_GUI in maps else "gtk" if any(g in maps for g in GTK_GUI) else ""
    if not platform:
        return kit
    plugin = next((v for lib, v in QT_PLATFORMS if lib in maps), "") if kit == "qt" else ""
    return kit, plugin


def isolation_note(proc, env, toolkit, listen, x_display=None, plugin=""):
    """Lines (listed only) about one process of a suite: what it shares with the real session or
    with other suites.  proc: {"pid", "name"}; env: its environment; toolkit: gui_toolkit();
    listen: its listening TCP ports; x_display: its display number when it is an X server;
    plugin: the Qt platform plugin it mapped ("offscreen" / "xcb"; wins over its start-up environment)."""
    out = []
    uid_dir = "/run/user/%d" % os.getuid()
    name, pid = proc["name"], proc["pid"]
    if x_display is not None and x_display < 100:
        out.append("X server %s %d on :%d (test screens are :100 and up)" % (name, pid, x_display))
    if name in ("dbus-daemon", "dbus-broker") and env is not None:
        rt = env.get("XDG_RUNTIME_DIR", "")
        if not rt or rt == uid_dir:
            out.append("private bus %s %d runs with %s (services it activates see the real one)"
                       % (name, pid, "XDG_RUNTIME_DIR=" + rt if rt else "no XDG_RUNTIME_DIR"))
    if toolkit and env is not None:
        offscreen = toolkit == "qt" and (plugin == "offscreen" if plugin
                                         else env.get("QT_QPA_PLATFORM", "").split(":")[0] == "offscreen")
        disp = env.get("DISPLAY", "")
        m = re.fullmatch(r"[^:]*:(\d+)(\.\d+)?", disp)
        if not offscreen and m and int(m.group(1)) < 100 and ":%s" % m.group(1) not in KEEP_DISPLAYS:
            out.append("%s program %s %d on DISPLAY %s" % (toolkit, name, pid, disp))
        if toolkit == "qt" and not offscreen and env.get("QT_NO_XDG_DESKTOP_PORTAL") != "1":
            out.append("qt program %s %d without QT_NO_XDG_DESKTOP_PORTAL=1" % (name, pid))
        if env.get("HOME") == HOME:
            out.append("%s program %s %d with the real HOME" % (toolkit, name, pid))
        if env.get("XDG_RUNTIME_DIR", "") == uid_dir:
            out.append("%s program %s %d with the real XDG_RUNTIME_DIR" % (toolkit, name, pid))
    for port in sorted(set(listen)):
        if port < EPHEMERAL_FIRST:
            out.append("%s %d listens on TCP port %d (a fixed port: two runs would clash)" % (name, pid, port))
    return out


def inspect_process(c, last=True):
    """isolation_note() for a psutil.Process of a suite's tree (read on its second sighting); None
    when it is a Qt program that has not loaded its platform plugin yet and last is False (ask again)."""
    try:
        name = c.name()
        env = proc_env(c.pid)
        disp = None
        if name in ("Xvfb", "Xephyr", "Xorg"):
            argv = c.cmdline()
            disp = next((int(a[1:]) for a in argv[1:] if re.fullmatch(r":\d+", a)), None)
            if disp is None:
                socks = [x.laddr for x in c.net_connections("unix") if x.laddr]
                m = next((re.search(r"X11-unix/X(\d+)$", x) for x in socks if re.search(r"X11-unix/X(\d+)$", x)), None)
                disp = int(m.group(1)) if m else None
        listen = [x.laddr.port for x in c.net_connections("inet") if x.status == psutil.CONN_LISTEN and x.laddr]
    except (psutil.Error, OSError):
        return []
    kit, plugin = gui_toolkit(c.pid, platform=True)
    if kit == "qt" and not plugin and not last:
        return None
    return isolation_note({"pid": c.pid, "name": name}, env, kit, listen, disp, plugin)


def _env_with_legacy(env, new, default=""):
    """Read NEW (or any legacy env alias from legacy-names.txt) from ENV dict."""
    v = env.get(new)
    if v:
        return v
    for old_name in _legacy_vals("env", new):
        ov = env.get(old_name)
        if ov:
            return ov
    return default


# ------------------------------------------------------------------ crashes of test processes
COREDUMP_ID = "fc2e22bc6ee647b6b90729ab34a250b1"     # systemd-coredump's "process dumped core"
# crashes a suite makes on purpose (Event Viewer's crash check, the lock screen's helper-crash test)
DELIBERATE_CRASH = re.compile(r"authproto_crash|crash[-_]dummy|crash[-_]standin")


def coredumps(since, until=None, reader=None):
    """[{pid, signal, cmdline, cwd, time}] of this user's core dumps from the user journal."""
    if reader is None:
        argv = ["journalctl", "--user", "-o", "json", "--no-pager", "MESSAGE_ID=" + COREDUMP_ID,
                "--since", "@%d" % int(since)] + (["--until", "@%d" % (int(until) + 1)] if until else [])
        rc, out, _ = run(argv, timeout=15)
        lines = (out or "").splitlines()
    else:
        lines = reader()
    out = []
    for l in lines:
        try:
            d = json.loads(l)
        except ValueError:
            continue
        try:
            t = int(d.get("COREDUMP_TIMESTAMP") or d.get("__REALTIME_TIMESTAMP")) / 1e6
        except (TypeError, ValueError):
            t = 0
        out.append({"pid": int(d.get("COREDUMP_PID") or 0), "signal": d.get("COREDUMP_SIGNAL_NAME") or "?",
                    "cmdline": d.get("COREDUMP_CMDLINE") or d.get("COREDUMP_COMM") or "?",
                    "cwd": d.get("COREDUMP_CWD") or "", "time": t})
    return out


def crash_project(cwd):
    """The project a crashed process ran in, from its working folder: <apps>/<p>[-dev]/…, or the
    commit export ~/.cache/nfua-shell/committed-N/<tree>/<p>/…; '' when neither."""
    for root in (ROOT, os.path.join(CACHE, "")):
        if cwd.startswith(root):
            rest = cwd[len(root):].strip("/").split("/")
            if root != ROOT:                     # committed-N/<tree>/<p>
                rest = rest[2:] if len(rest) > 2 and rest[0].startswith("committed-") else []
            return rest[0] if rest else ""
    return ""


def suite_crashes(dumps, tree, cwd, expected=()):
    """The dumps that belong to a suite: the process was seen in its tree, or ran in its folder
    (cwd under the suite's own folder). Deliberate crashes and the suite's `expected_crashes`
    patterns are left out."""
    cwd = os.path.realpath(cwd) + "/"
    pats = [re.compile(p) for p in expected]
    out = []
    for d in dumps:
        if not (d["pid"] in tree or (d["cwd"] + "/").startswith(cwd)):
            continue
        if DELIBERATE_CRASH.search(d["cmdline"]) or any(p.search(d["cmdline"]) for p in pats):
            continue
        out.append(d)
    return out


def crash_text(d):
    return "%s %s (pid %d, %s)" % (d["signal"], d["cmdline"][:90], d["pid"], time.strftime("%H:%M:%S", time.localtime(d["time"])))


SUDO_SHIM = os.path.join(HERE, "tools", "test-sudo")
HARNESS_PACKAGE = "nfua-shell-dev"


def test_harness():
    """"" when the test harness is here (the repo, or the nfua-shell-dev package beside nfua-shell), else
    why not: the package nfua-shell ships the command only (status / restart / doctor / copyright)."""
    missing = [p for p in (os.path.join(SUDO_SHIM, "sudo"), os.path.join(SUDO_SHIM, "allow.py"),
                           os.path.join(HERE, "profiles.py")) if not os.path.isfile(p)]
    if not missing:
        return ""
    return "the test harness is not installed (package %s: %s missing)" % (HARNESS_PACKAGE, ", ".join(
        os.path.relpath(p, HERE) for p in missing))


CRASH_TEXT = re.compile(r"^\s*(Traceback \(most recent call last\):\s*$|Segmentation fault\b|Fatal Python error\b)|\(core dumped\)")
SUMMARY_ONLY = re.compile(r"^\s*(ALL OK|all ok)\s*$")


def output_problems(text, rc, timed_out=False, need_summary=True):
    """Why a suite's output is not a clean pass, whatever its counts say ([] when it is): a non-zero
    exit code, a traceback / segmentation fault at the start of a line (quoted ones in a check's text
    do not count), or no summary line of any known style ("N passed, M failed", "N checks, ALL OK",
    "errors N ->", "N failed", a bare "ALL OK")."""
    out = []
    if rc not in (0, None) and not timed_out:
        out.append("exit code %s: the suite's command failed" % rc)
    clean = ANSI.sub("", text)
    for no, line in enumerate(clean.splitlines(), 1):
        if CRASH_TEXT.search(line):
            out.append("crash text in its output, line %d: %s" % (no, line.strip()[:120]))
            break
    has = any(rx.search(l) for l in clean.splitlines() for rx, _c in COUNT_PATTERNS) or \
        any(SUMMARY_ONLY.match(l) for l in clean.splitlines())
    if not has and need_summary:
        out.append("no summary line (no \"N passed, M failed\" or another known style): it may have stopped part-way")
    return out


def root_calls(path):
    """Every sudo call the test shim saw during a suite ([{argv, cwd, allowed, …}])."""
    out = []
    try:
        with open(path) as f:
            for l in f:
                try:
                    out.append(json.loads(l))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def run_suite(app, t, log_dir, cwd=None, env=None):
    log = os.path.join(log_dir, "%s-%s.log" % (app["id"], t["name"]))
    t0 = time.time()
    before = user_procs()
    # every process of the suite inherits this mark (unless it clears its environment), so what it
    # leaves behind can be told from what other chats' tests start meanwhile
    mark = "%d-%s-%s-%d" % (os.getpid(), app["id"], t["name"], int(t0))
    env = dict(env if env is not None else os.environ, NFUA_SHELL_SUITE=mark, NFUA_SHELL_ROOT=ROOT)
    for o in _legacy_vals("env", "NFUA_SHELL_SUITE"):
        env[o] = mark
    for o in _legacy_vals("command", "nfua-shell"):
        env[o.upper() + "_ROOT"] = ROOT
    # no root for tests (2026-11-16: a suite's install test removed real root files through sudo):
    # a sudo shim first on PATH passes only the allow-list of the suite's `root` profiles
    root_log = os.path.join(log_dir, "%s-%s.root.log" % (app["id"], t["name"]))
    open(root_log, "w").close()             # present = the shim was set up for this suite (empty = no root call)
    prof = t.get("root") or []
    prof = [prof] if isinstance(prof, str) else list(prof)
    shim_env = {"NO_ROOT": "1", "ROOT": ",".join(prof), "ROOT_LOG": root_log, "SUDO_SHIM": SUDO_SHIM,
                "ANCESTOR": str(os.getpid())}
    env["PATH"] = SUDO_SHIM + ":" + env.get("PATH", "/usr/bin:/bin")
    for k, v in shim_env.items():
        env["NFUA_TEST_" + k] = v
        for o in _legacy_vals("env", "NFUA_TEST_" + k):
            env[o] = v
    tree = set()                # every process seen in the suite's tree
    mine = set()                # Xvfb servers this suite itself started (seen among its descendants)
    watch = profiles.Watcher(env.get("NFUA_TEST_SCREEN")) if env.get("NFUA_TEST_PROFILE") else None
    with open(log, "w") as f:
        p = subprocess.Popen(["bash", "-c", t["cmd"]], cwd=cwd or app["path"], stdout=f, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True, env=env)
        with _GROUPS:
            SUITE_GROUPS.add(p.pid)
        timed_out = False
        end = t0 + t.get("timeout", 600)
        seen_once, inspected, iso, tries = set(), set(), [], {}
        while True:
            try:
                for c in psutil.Process(p.pid).children(recursive=True):
                    tree.add(c.pid)
                    if c.name() == "Xvfb":
                        mine.add(c.pid)
                    if c.pid in inspected:
                        continue
                    if c.pid not in seen_once:          # read on the second sighting: an X server has its
                        seen_once.add(c.pid)            # socket, a server its port, a Qt program its libraries
                        continue
                    tries[c.pid] = tries.get(c.pid, 0) + 1
                    notes = inspect_process(c, last=tries[c.pid] >= INSPECT_TRIES)
                    if notes is None:
                        continue
                    inspected.add(c.pid)
                    iso += [n for n in notes if n not in iso]
            except psutil.Error:
                pass
            if watch:
                watch.poll(mine & xvfb_pids())
            try:
                rc = p.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if time.time() < end:
                    continue
            timed_out = True
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    break
                try:
                    p.wait(timeout=5)
                    break
                except subprocess.TimeoutExpired:
                    pass
            rc = p.poll()
            break
    with _GROUPS:
        SUITE_GROUPS.discard(p.pid)
    with open(log, errors="replace") as f:
        text = f.read()
    passed, failed, found = parse_counts(text)
    # what the whole-shell test says about the commit snapshots it ran from
    said = re.findall(r"^(from a snapshot: .*|   not copied: .*|   \S+ is a compiled program: .*)$", text,
                      re.M) if t.get("snapshots") else []
    time.sleep(0.3)
    left = sorted(mine & xvfb_pids())
    # anything detached the suite left: checked again 5 s after its end (a slow exit is not a leak)
    t1 = time.time()
    def ours(pid):
        e = proc_env(pid) or {}
        return pid in tree or mark == _env_with_legacy(e, "NFUA_SHELL_SUITE")
    behind = settle_left_behind(before, t0, t1, ours=ours)
    acts = real_bus_activations(before, t0, t1, real_bus_pids(), journal_activations(t0, t1))
    reached, maybe = split_activations(acts, tree)
    time.sleep(1)                                # systemd-coredump writes its journal entry a moment after the crash
    crashes = suite_crashes(coredumps(t0, time.time()), tree, cwd or app["path"], t.get("expected_crashes", ()))
    calls = root_calls(root_log)
    ok_pats = [re.compile(x) for x in t.get("root_refused_ok", [])]

    def handled(c):                              # a refusal the suite expects and skips (apps.toml root_refused_ok)
        argv = [a for a in c.get("argv", []) if a not in ("-n", "--")]
        line = " ".join([os.path.basename(argv[0])] + argv[1:]) if argv else ""
        return any(p.search(line) for p in ok_pats)
    refused_ok = [c for c in calls if not c.get("allowed") and handled(c)]
    refused = [c for c in calls if not c.get("allowed") and not handled(c)]
    broken = output_problems(text, rc, timed_out, need_summary=t.get("summary") != "pass-lines")
    ok = not timed_out and rc == 0 and failed == 0 and not any(k for _n, _v, k in behind) and not reached \
        and not crashes and not refused and not broken
    failing = [] if ok else failing_lines(text)
    return {"app": app["id"], "suite": t["name"], "ok": ok, "rc": rc, "timed_out": timed_out,
            "passed": passed if found else None, "failed": failed, "seconds": round(time.time() - t0),
            "log": log, "failing": failing, "leftover_xvfb": left, "left_behind": behind, "real_bus": reached, "real_bus_maybe": maybe, "crashes": crashes, "root_refused": refused, "root_refused_ok": len(refused_ok),
            "root_allowed": len(calls) - len(refused) - len(refused_ok), "broken": broken, "note": t.get("note", ""), "snapshots": said, "isolation": iso[:12],
            "profile": watch.report(text, env.get("NFUA_TEST_GEOMETRY_LOG")) if watch else None}


def tree_list(args):
    """The --tree paths of a run: args.trees, or the single args.tree of callers that set only that."""
    trees = getattr(args, "trees", None)
    if trees:
        return list(trees)
    return [args.tree] if getattr(args, "tree", None) else []


def trees_sources(paths, chosen, apps=None):
    """Every --tree PATH -> {app dir: PATH}: each a worktree of one chosen app's repo, or of the
    library (it is exported with every --tree run, named or not); two trees of one repo: refused."""
    pool = list(chosen) + [a for a in (apps or []) if a["kind"] == "library" and a not in chosen]
    out = {}
    for p in paths:
        one = tree_sources(p, pool)
        for d, src in one.items():
            if d in out and out[d] != src:
                sys.exit("--tree: two worktrees of %s (%s, %s): give one" % (d, out[d], src))
            out.update(one)
    return out


def tree_sources(path, chosen):
    """--tree PATH -> {app dir: PATH}: PATH must be a git worktree of one chosen app's project
    (same repository as <apps>/<dir>), e.g. <apps>/nfua-run-dev for `run`."""
    path = os.path.realpath(os.path.expanduser(path))
    def common(p):
        r = subprocess.run(["git", "-C", p, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True)
        return os.path.realpath(r.stdout.strip()) if r.returncode == 0 else None
    mine = common(path)
    if not mine:
        sys.exit("--tree %s: not a git worktree" % path)
    hits = [a for a in chosen if common(a["path"]) == mine]
    if not hits:
        sys.exit("--tree %s: a worktree of none of the named apps (%s)" % (path, ", ".join(a["id"] for a in chosen)))
    return {hits[0]["dir"]: path}


def wanted_suites(apps, names):
    """{app id: set of suite names (empty = all)} from APP[:SUITE] words; APP may be any of the app's
    names (id, new or old folder)."""
    wanted = {}
    for n in names:
        a, _, s = n.partition(":")
        app_id = pick(apps, [a], "--test")[0]["id"]
        wanted.setdefault(app_id, set())
        if s:
            wanted[app_id].add(s)
    return wanted


def _common_toolkit_imports(repo):
    """Return list of forbidden top-level toolkit imports (PyQt*/PySide*/gi) in neutral nfua_common/*.py."""
    hits = []
    pkg = os.path.join(repo, "nfua_common")
    if not os.path.isdir(pkg):
        return hits
    bad_mods = {"PyQt6", "PyQt5", "PySide6", "PySide2", "gi"}
    for name in sorted(os.listdir(pkg)):
        if not name.endswith(".py"):
            continue
        p = os.path.join(pkg, name)
        try:
            tree = ast.parse(open(p, encoding="utf-8", errors="replace").read(), p)
        except (OSError, SyntaxError, ValueError):
            continue
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in bad_mods:
                        hits.append("%s:%d imports %s at top level" % (os.path.join("nfua_common", name), node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in bad_mods:
                    hits.append("%s:%d imports %s at top level" % (os.path.join("nfua_common", name), node.lineno, node.module))
    return hits


QT_CRASH_HOOK_REPOS = {
    "nfua-alttab", "nfua-bench", "nfua-cad", "nfua-clipboard", "nfua-clock", "nfua-devices",
    "nfua-games", "nfua-network", "nfua-osd", "nfua-polkit-agent", "nfua-presets", "nfua-search",
    "nfua-settings", "nfua-startmenu", "nfua-sticky", "nfua-syscheck", "nfua-welcome",
    "nfua-lockscreen", "nfua-filedialog",
}


def static_gate_problems(chosen, tree_map=None):
    """<1 s pre-test static gate (M-67/M-68): py_compile syntax, nfua_common neutral import layer,
    personal-data scan (0 hits), and GUI sudo -n ban across CHOSEN target repos."""
    tree_map = tree_map or {}
    problems = []
    targets = []
    seen = set()
    for a in chosen:
        d = a["dir"]
        if d in seen:
            continue
        seen.add(d)
        folder = tree_map.get(d, a["path"])
        if os.path.isdir(folder):
            targets.append((d, folder))
    # 1. Python syntax check (in-memory compile: writes no __pycache__ into read-only/worktrees)
    for d, folder in targets:
        for rel in licences.repo_files(folder):
            if not rel.endswith(".py"):
                continue
            p = os.path.join(folder, rel)
            if not os.path.isfile(p) or os.path.islink(p):
                continue
            try:
                src = open(p, "rb").read()
                compile(src, p, "exec", dont_inherit=True)
            except (OSError, SyntaxError, ValueError) as e:
                problems.append("syntax: %s/%s: %s" % (d, rel, e))
        # 2. AST import-layer check on neutral nfua_common/*.py
        if snapshot_name(d) == "nfua-common":
            for hit in _common_toolkit_imports(folder):
                problems.append("import-layer: %s/%s" % (d, hit))
    # 3. Personal-data hard gate via nfua_common.brand
    brand, assets, _lib = brand_library()
    if brand is not None and targets:
        for r in brand_scan(targets, brand, assets):
            for p in r["report"].get("personal", []):
                problems.append("personal: %s/%s:%s (%s)" % (r["repo"], p.get("file", "?"), p.get("line", "?"), p.get("term", "?")))
    # 4. GUI sudo -n ban (M-49)
    bad_sudo, _listed, _probes, _n = sudo_change_findings(chosen, tree_map=tree_map)
    for hit in bad_sudo:
        problems.append("sudo-n: %s" % hit)
    # 5. Qt crash hook coverage for autostarted Qt residents & filedialog portal (AUD-04)
    for d, folder in targets:
        if snapshot_name(d) not in QT_CRASH_HOOK_REPOS:
            continue
        ok = False
        for rel in licences.repo_files(folder):
            if not rel.endswith(".py") or rel.startswith("tests/") or "/tests/" in rel:
                continue
            p = os.path.join(folder, rel)
            if not os.path.isfile(p) or os.path.islink(p):
                continue
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if ("nfua_common.qt" in txt and ("crash" in txt or "install_crash_hook" in txt)) or "sys.excepthook" in txt:
                ok = True
                break
        if not ok:
            problems.append("qt-crash-hook: %s has no crash.install / install_crash_hook / sys.excepthook in runtime code" % d)
    return problems


def cmd_test(apps, args):
    why = test_harness()
    if why:                                        # the package nfua-shell without nfua-shell-dev
        print("--test: %s" % why, file=sys.stderr)
        return 2
    if getattr(args, "profile", None) and getattr(args, "variant", None) is None and not args.list \
            and not args.dry_run and not getattr(args, "orphans", False):
        return profile_runs(apps, args)
    wanted = wanted_suites(apps, args.names)
    chosen = pick(apps, list(wanted), "--test") if wanted else list(apps)
    todo = []
    for a in chosen:
        only = wanted.get(a["id"], set())
        unknown = only - {t["name"] for t in a["test"]}
        if unknown:
            sys.exit("%s has no suite %s (it has: %s)" % (a["id"], ", ".join(sorted(unknown)),
                                                          ", ".join(t["name"] for t in a["test"]) or "none"))
        for t in a["test"]:
            if only and t["name"] not in only:
                continue
            if not only and t.get("slow") and not args.slow:
                continue
            if not wanted and a["id"] == "shell" and _legacy_getenv("NFUA_SHELL_INSIDE_TEST"):
                continue
            todo.append((a, t))
    if getattr(args, "orphans", False):         # report only: Xvfb servers that belong to no running test slot
        found = orphan_xvfb()
        print("\n".join(found) if found else "every test Xvfb belongs to a running test slot")
        return 0
    if args.list:
        for a in chosen:
            for t in a["test"]:
                kind = "slow" if t.get("slow") else ""
                kind += ("," if kind else "") + ("excl" if t.get("exclusive") else "light" if t.get("light") else "")
                print("%-22s %-10s %5d s  %s%s" % (a["id"] + ":" + t["name"], kind,
                                                 t.get("timeout", 600), t["cmd"][:90], "  # " + t["note"] if t.get("note") else ""))
            if not a["test"]:
                print("%-22s no safe suite: %s" % (a["id"], a.get("no_test", "none named in its README")))
        return 0
    sources = {}
    if tree_list(args):                          # --tree PATH (repeatable): each worktree's HEAD for its repo
        sources = trees_sources(tree_list(args), chosen, load_apps())
        args.tree_dirs = set(sources)
        args.tree_map = dict(sources)
        args.committed = True
    if not args.list and not args.dry_run and not getattr(args, "orphans", False) \
            and not getattr(args, "no_static_gate", False) and not os.environ.get("NFUA_SHELL_NO_STATIC_GATE"):
        gate_bad = static_gate_problems(chosen, tree_map=sources)
        if gate_bad:
            print("STATIC GATE FAIL (%d problem%s before launching test suites):" % (len(gate_bad), "" if len(gate_bad) == 1 else "s"), file=sys.stderr)
            for g in gate_bad[:40]:
                print("  " + g, file=sys.stderr)
            return 1
    args.brand_step = not getattr(args, "variant_index", 0)   # the report-only brand check at the end of the run
    cfg = test_config()
    args.jobs = max(1, min(args.jobs or cfg["slots"], cfg["light"]))
    todo = job_order(todo, args.jobs)
    if args.dry_run:                             # the slot timeline this run would follow; nothing runs
        return slot_plan(todo, jobs=args.jobs)
    os.makedirs(CACHE, exist_ok=True)
    # test slots are taken per SUITE (test_slots suites of all runs at once, never the same app twice,
    # exclusive suites alone): a long run interleaves with other chats' runs, and with --jobs N it
    # has up to N suites going itself. The FIRST suite's slot is taken here and a refusal ends the
    # run with the usual text (other chats' retry loops grep it); later suites wait for their slot
    # inside the run.
    stop_on_signals()
    # --wait N: instead of a refusal the run waits in line up to N minutes (default
    # when stdin is not a terminal, i.e. a chat's call: WAIT_DEFAULT).
    first = None
    if todo:
        a0, t0 = todo[0]
        keys0, what0 = conflict_keys(a0, t0), "%s:%s" % (a0["id"], t0["name"])
        wait = getattr(args, "wait", 0)
        if wait:
            ticket = "%d.0" % os.getpid() if args.jobs > 1 else os.getpid()    # run_all's id for suite 0
            try:
                first, why = wait_in_line(keys0, bool(t0.get("exclusive")), what0, bool(t0.get("light")), ticket, wait)
            finally:
                if first is None:
                    drop_tickets(os.getpid())
        else:
            first, why = claim_slot(keys0, bool(t0.get("exclusive")), what0, light=bool(t0.get("light")))
        if first is None:
            sys.exit(why)
    args.first_slot = first
    parallel = json.loads(open(first.name).read() or "{}").get("parallel_with") or [] if first else []
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_dir = os.path.join(CACHE, "test-logs", stamp)
    if os.path.exists(log_dir):                                 # two runs started in the same second
        log_dir += "-%d" % os.getpid()
    os.makedirs(log_dir)
    last = os.path.join(CACHE, "test-logs", "last")         # always the newest run
    if os.path.islink(last):
        os.remove(last)
    if not os.path.lexists(last):
        os.symlink(os.path.basename(log_dir), last)
    print("logs: %s  (jobs %d; test slots %d, %d with light suites: %s)%s\n" % (
        log_dir, args.jobs, cfg["slots"], cfg["light"], cfg["source"],
        "  (in parallel with: %s)" % ", ".join(parallel) if parallel else ""))
    results, skipped = [], []
    tree = None                 # --committed: a source tree with the tested apps at their last commit
    if args.committed and any(not t.get("snapshots") for _a, t in todo):
        tree = os.path.join(CACHE, "committed-%d" % os.getpid(), os.path.basename(ROOT))
        os.makedirs(os.path.dirname(tree))
        # the tested apps and the library they import are always taken from their last commit
        everyone = load_apps()
        libs = {a["dir"] for a in everyone if a["kind"] == "library"}
        by_id = {a["id"]: a for a in everyone}       # apps a suite imports (`reads`): from their commits too
        libs |= {by_id[r]["dir"] for _a, t in todo for r in t.get("reads", []) if r in by_id}
        done = snapshot.build_tree(tree, always={a["dir"] for a, t in todo if not t.get("snapshots")} | libs,
                                   sources=sources)
        print("--committed: suites run from %s" % tree)
        for d in done:
            print("  %-18s commit %s%s%s" % (d["dir"], d["commit"], "  from " + d["from"] if d.get("from") else "",
                                            "  (%d uncommitted change%s left out)" % (
                d["changed"], "" if d["changed"] == 1 else "s") if d["changed"] else ""))
            for l in d["left"]:
                print("     not copied: %s" % l)
        print("  every other project is a link to its working tree (no uncommitted changes)")
        n = snapshot.repoint_files(tree, done)
        if n:
            print("  %d start file%s (.service / .desktop) in the snapshots now name the snapshot, not the working tree"
                  % (n, "" if n == 1 else "s"))
        print(flush=True)
    try:
        return run_all(chosen, wanted, todo, args, log_dir, results, skipped, tree)
    finally:
        if tree:
            snapshot.remove_tree(tree)
            os.rmdir(os.path.dirname(tree))


SLOT_WAIT_LIMIT = 3 * 3600      # s a suite of a running run waits for its slot before it is listed NOT RUN
SLOT_RETRY = 15
WAIT_DEFAULT = 90              # min: --wait without a number, and the default when stdin is not a terminal
WAIT_SAY_EVERY = 300           # s between the WAIT lines of a run waiting in line for its first slot


def wait_in_line(keys, exclusive, what, light, ticket, max_min, say=print, sleep=time.sleep, clock=time.time):
    """--wait: the first suite's claim, repeated in line instead of refused.  The run keeps its
    ticket (renewed on every try, so first come, first served holds for it) and says WAIT at once,
    then every WAIT_SAY_EVERY s.  Returns (slot file, None), or (None, why) after max_min minutes;
    `why` starts with REFUSED like a plain refusal."""
    t0, said = clock(), None
    while True:
        f, why = claim_slot(keys, exclusive, what, light=light, ticket=ticket, owner=os.getpid())
        if f is not None:
            if said is not None:
                say("%-26s START    after %d min in line" % (what, (clock() - t0) // 60), flush=True)
            return f, None
        waited = clock() - t0
        if waited >= max_min * 60:
            return None, "%s (gave up after %d min in line: --wait %d)" % (why, waited // 60, max_min)
        if said is None or clock() - said >= WAIT_SAY_EVERY:
            say("%-26s WAIT     in line, %d of at most %d min: %s" % (what, waited // 60, max_min, why[len(REFUSED) + 2:][:220]),
                flush=True)
            said = clock()
        sleep(SLOT_RETRY)


def slot_plan(todo, held=None, jobs=1):
    """--test … --dry-run: per suite, in the order the run starts them, the slot it takes (conflict
    key, EXCLUSIVE or light), its time limit, and what would make it wait right now."""
    held = slot_holders() if held is None else held
    legacy = legacy_lock_held() if held is not None else False
    cfg = test_config()
    print("jobs %d; test slots %d (%d with light suites), from %s" % (jobs, cfg["slots"], cfg["light"], cfg["source"]))
    print("%-28s %-18s %6s  %s" % ("SUITE", "SLOT KEY", "LIMIT", "WOULD WAIT NOW FOR"))
    for a, t in todo:
        keys, ex = conflict_keys(a, t), bool(t.get("exclusive"))
        key = "+".join(keys)
        why = []
        if legacy:
            why.append("a run of the older %s (whole machine)" % (OLD_SHELL_CMD or "nfua-shell"))
        why += ["%s (exclusive)" % h.get("what") for h in held if h.get("exclusive")]
        if ex and held:
            why.append("every running suite (%d) to end" % len(held))
        why += ["%s (same key)" % h.get("what") for h in held if set(keys) & set(h.get("keys", [])) and not h.get("exclusive")]
        if not why and len(held) >= (cfg["light"] if t.get("light") else cfg["slots"]):
            why.append("a free slot")
        print("%-28s %-18s %5ds  %s" % ("%s:%s" % (a["id"], t["name"]), "EXCLUSIVE" if ex else key + (" (light)" if t.get("light") else ""),
                                       t.get("timeout", 600), "; ".join(why)[:110] or "-"), flush=True)
    print("\nEach suite holds its slot only while it runs; between suites other chats' runs get theirs.")
    if jobs > 1:
        print("With --jobs %d up to %d suites of this run go at once (never two of one app); its exclusive "
              "suites come last, each alone." % (jobs, jobs))
    return 0


def profile_runs(apps, args):
    """--profile NAME: the normal run once per variant (small = two screens; all = every profile, one
    after the other, each under the usual test slots), then the profile report.  Report only: the exit
    code is 0 unless a variant could not run at all."""
    # outside HOME: suites drop PATH folders under the real home (nfua-studio's fixtures do)
    base = tempfile.mkdtemp(prefix="nfua-shell-profile-%d-" % os.getpid(), dir="/tmp")
    args.profile_rows = []
    rc_all = 0
    try:
        for n, v in enumerate(profiles.variants(args.profile)):
            v = dict(v, env=profiles.prepare(v, base, os.environ.get("PATH", "/usr/bin:/bin"), skip=(SUDO_SHIM,)))
            args.variant, args.variant_index = v, n
            args.variant_logs = os.path.join(base, v["label"])
            print("=== profile %s: sysroot %s, missing tools: %s%s" % (
                v["label"], v["env"]["NFUA_SYSROOT"], v["env"]["NFUA_TEST_NO_TOOLS"],
                ", screen %s at 1x" % v["screen"] if v["screen"] else ""), flush=True)
            before = len(args.profile_rows)
            try:
                cmd_test(apps, args)
            except SystemExit as e:              # a refused slot ends only this variant
                print("profile %s: not run: %s" % (v["label"], e), flush=True)
                rc_all = 2
            for _l, r in args.profile_rows[before:]:   # keep the geometry log next to the suite's log
                g = os.path.join(args.variant_logs, "%s-%s.geometry.jsonl" % (r["app"], r["suite"]))
                if os.path.exists(g):
                    shutil.copy(g, os.path.join(os.path.dirname(r["log"]), "%s.%s" % (v["label"], os.path.basename(g))))
            print(flush=True)
    finally:
        args.variant = None
        if base.startswith("/tmp/nfua-shell-profile-"):
            shutil.rmtree(base, ignore_errors=True)
    profiles.print_report(args.profile_rows)
    return rc_all


def suite_place(a, t, args, tree):
    """(cwd, env, shares, snaps) of one suite: where it runs and with which environment."""
    shares = a["id"] == "explorer" or a.get("shares") == "explorer" or t.get("shares") == "explorer"
    snaps = bool(t.get("snapshots")) and not args.live_tree      # the suite snapshots dirty projects itself
    cwd = env = None
    if tree and not t.get("snapshots"):
        cwd = os.path.join(tree, a["dir"])
        lib = os.path.join(tree, snapshot.folder_name("nfua-common", base=tree))
        env = dict(os.environ, NFUA_COMMON=lib)
        for o in _legacy_vals("env", "NFUA_COMMON"):
            env[o] = lib
    elif tree and a["dir"] in getattr(args, "tree_dirs", ()):
        cwd = os.path.join(tree, a["dir"])    # --tree: a suite that snapshots the others itself still
                                             # runs its OWN files from the tested worktree's export
    elif args.live_tree and t.get("snapshots"):
        env = dict(os.environ, NFUA_SHELL_LIVE_TREE="1")
        for o in _legacy_vals("command", "nfua-shell"):
            env[o.upper() + "_LIVE_TREE"] = "1"
    elif not t.get("snapshots") and not _legacy_getenv("NFUA_COMMON"):
        # a plain run on the live folders: pass the live library explicitly so apps find it
        # the same way a --tree run passes the exported library
        lib = os.path.join(ROOT, snapshot.folder_name("nfua-common"))
        env = dict(os.environ, NFUA_COMMON=lib)
        for o in _legacy_vals("env", "NFUA_COMMON"):
            env[o] = lib
    variant = getattr(args, "variant", None)
    if variant:                                  # --profile: sysroot, tool folder, screen of the variant
        env = profiles.suite_env(env if env is not None else os.environ, variant, args.variant_logs,
                                 "%s-%s" % (a["id"], t["name"]))
    return cwd, env, shares, snaps


def broken_result(a, t, log_dir, err):
    """The result of a suite whose runner itself failed (an exception in run_suite): not ok."""
    return {"app": a["id"], "suite": t["name"], "ok": False, "rc": None, "timed_out": False, "passed": None,
            "failed": 0, "seconds": 0, "log": os.path.join(log_dir, "%s-%s.log" % (a["id"], t["name"])),
            "failing": ["nfua-shell could not run it: %s" % err], "leftover_xvfb": [], "left_behind": [],
            "real_bus": [], "real_bus_maybe": [], "crashes": [], "root_refused": [], "root_refused_ok": 0,
            "root_allowed": 0, "broken": ["runner: %s" % err], "note": t.get("note", ""), "snapshots": [], "isolation": []}


def print_result(r, label):
    counts = "%s passed, %d failed" % ("?" if r["passed"] is None else r["passed"], r["failed"])
    verdict = "PASS" if r["ok"] else "TIMEOUT" if r["timed_out"] else "FAIL"
    extra = ""
    if not r["ok"] and not r["timed_out"] and r["failed"] == 0:
        extra = "  (exit code %s)" % r["rc"] if r["rc"] else \
            "  (a process crashed)" if r.get("crashes") else \
            "  (asked for root)" if r.get("root_refused") else \
            "  (%s)" % r["broken"][0].split(":")[0] if r.get("broken") else \
            "  (reached the real session bus)" if r.get("real_bus") else "  (left processes behind)"
    if r["leftover_xvfb"]:
        extra += "  left its Xvfb running: pid %s" % " ".join(map(str, r["leftover_xvfb"]))
    if r.get("root_refused_ok"):
        extra += "  (%d root call%s refused as expected)" % (r["root_refused_ok"], "" if r["root_refused_ok"] == 1 else "s")
    if r.get("root_allowed"):
        extra += "  (%d allow-listed root call%s)" % (r["root_allowed"], "" if r["root_allowed"] == 1 else "s")
    if r["note"]:
        extra += "  [%s]" % r["note"]
    print("%-26s %-7s  %-24s %4d s%s" % (label, verdict, counts, r["seconds"], extra), flush=True)
    for line in r["snapshots"]:
        print("    " + line.strip(), flush=True)
    known = [g for g in r["left_behind"] if g[2]]
    other = [g for g in r["left_behind"] if not g[2]]
    if known:
        print("    WARN left behind (makes the suite not ok): " + left_text(known), flush=True)
    if other:
        print("    left behind (listed only): " + left_text(other), flush=True)
    for why in r.get("broken", []):
        print("    WARN " + why, flush=True)
    for x in r.get("root_refused", []):
        print("    WARN the suite asked for root (refused, makes it not ok): sudo %s  (in %s)" % (
            " ".join(x["argv"])[:110], x.get("cwd", "?")), flush=True)
    for d in r.get("crashes", []):
        print("    WARN a process of the suite crashed (makes it not ok): " + crash_text(d), flush=True)
    for comm, pid, service in r.get("real_bus", []):
        print("    WARN the suite reached the REAL session bus: %s pid %d activated %s" % (comm, pid, service), flush=True)
    for comm, pid, service in r.get("real_bus_maybe", []):
        print("    listed only: real bus activated by %s pid %d during the suite (%s; not from this suite's "
              "processes as far as seen)" % (comm, pid, service), flush=True)
    for line in r.get("isolation", []):
        print("    listed only: isolation: " + line, flush=True)
    if not r["ok"]:
        print("    log: %s" % r["log"])
        for line in r["failing"]:
            print("    | " + line, flush=True)


def job_order(todo, jobs):
    """With --jobs above 1 the run's exclusive suites go after its ordinary ones (each alone, once
    the run's own other suites have ended); with --jobs 1 the order of apps.toml stays."""
    if jobs <= 1:
        return list(todo)
    return [x for x in todo if not x[1].get("exclusive")] + [x for x in todo if x[1].get("exclusive")]


def run_all(chosen, wanted, todo, args, log_dir, results, skipped, tree):
    """Run the suites, up to args.jobs at once (each in its own test slot, so every rule of the
    slots holds across all chats' runs: one suite per conflict key, exclusive ones alone, older
    requests first).  Inside the run: never two suites with one key, an exclusive suite starts only
    when none of the run's own suites runs, and nothing starts beside it.  A suite refused a slot
    waits (WAIT line, retry every SLOT_RETRY s, NOT RUN after SLOT_WAIT_LIMIT); with --jobs 1 the
    run waits for it in order, with more jobs later suites whose slot is free go meanwhile, unless
    the refusal was for room (all slots busy, an exclusive run, older requests), which holds them all."""
    for a in chosen:
        if not a["test"] and (a["id"] in wanted or not wanted):
            skipped.append((a["id"], "no safe suite: " + a.get("no_test", "none named in its README")))
    jobs = max(1, getattr(args, "jobs", 1) or 1)
    pending = list(enumerate(todo))
    running = {}                  # idx -> {"key", "exclusive", "slot", "label"}
    done = queue.Queue()
    first = getattr(args, "first_slot", None)     # cmd_test took the first suite's slot already
    args.first_slot = None
    asked, retry_at, room, said = {}, {}, {}, set()
    order = {}

    def work(idx, a, t, cwd, env):
        try:
            r = run_suite(a, t, log_dir, cwd, env)
        except Exception as e:                     # never lose a suite's verdict to a runner error
            r = broken_result(a, t, log_dir, "%s: %s" % (type(e).__name__, e))
        done.put((idx, r))

    def finish(idx, r):
        job = running.pop(idx)
        job["slot"].close()                       # the slot is free for other runs between suites
        order[id(r)] = idx
        results.append(r)
        print_result(r, job["label"])
        retry_at.clear()                          # a slot of ours is free: the waiting suites ask again now

    try:
        while pending or running:
            for item in list(pending):
                idx, (a, t) = item
                if len(running) >= jobs or any(j["exclusive"] for j in running.values()):
                    break
                ex = bool(t.get("exclusive"))
                if ex and running:
                    break                          # the run's own suites end first, then it goes alone
                keys = conflict_keys(a, t)
                if set(keys) & {k for j in running.values() for k in j["keys"]}:
                    continue                       # one suite per app (and per lock) at a time, inside the run too
                if time.time() < retry_at.get(idx, 0):
                    if jobs == 1 or room.get(idx):
                        break                      # it waits for room: nothing after it goes first
                    continue
                label = "%s:%s" % (a["id"], t["name"])
                cwd, env, shares, snaps = suite_place(a, t, args, tree)
                # the whole-shell test has its own screen, bus, HOME and source tree: with snapshots it
                # waits for nobody, neither for clean working trees nor for the other chats' test runs
                if shares and not args.force and not snaps:
                    why = explorer_busy(trees=not cwd)
                    if why:
                        pending.remove(item)
                        skipped.append((label, "uses Explorer/Desktop code and " + why + "; --force to run anyway"))
                        print("%-26s SKIPPED  %s" % (label, why), flush=True)
                        if first is not None and idx == 0:
                            first.close()
                            first = None
                        continue
                if first is not None and idx == 0:
                    slot, first = first, None
                else:
                    reason = []
                    slot, why = claim_slot(keys, ex, label, ticket="%d.%d" % (os.getpid(), idx) if jobs > 1 else os.getpid(),
                                           owner=os.getpid(), light=bool(t.get("light")), reason=reason)
                    if slot is None:
                        asked.setdefault(idx, time.time())
                        if time.time() - asked[idx] >= SLOT_WAIT_LIMIT:
                            pending.remove(item)
                            skipped.append((label, "no test slot within %d min" % (SLOT_WAIT_LIMIT // 60)))
                            print("%-26s NOT RUN  no test slot within %d min" % (label, SLOT_WAIT_LIMIT // 60), flush=True)
                            continue
                        if idx not in said:
                            print("%-26s WAIT     %s" % (label, why[len(REFUSED) + 2:][:200]), flush=True)
                            said.add(idx)
                        retry_at[idx] = time.time() + SLOT_RETRY
                        room[idx] = not reason or reason[-1] != "key"
                        if jobs == 1 or room[idx]:
                            break                  # no room: later suites wait behind it (first come, first served)
                        continue
                pending.remove(item)
                if jobs == 1 and sys.stdout.isatty():
                    print("%-26s running… (limit %d s)" % (label, t.get("timeout", 600)), end="\r", flush=True)
                running[idx] = {"keys": keys, "exclusive": ex, "slot": slot, "label": label}
                threading.Thread(target=work, args=(idx, a, t, cwd, env), daemon=True,
                                 name="suite-" + label).start()
                if ex:
                    break
            if not running and not pending:
                break
            waits = [retry_at[i] for i, _x in pending if i in retry_at]
            timeout = max(0.2, min(waits) - time.time()) if waits else (None if running else 0.2)
            try:
                idx, r = done.get(timeout=timeout)
            except queue.Empty:
                continue
            finish(idx, r)
            while True:                            # everything else that ended meanwhile
                try:
                    idx, r = done.get_nowait()
                except queue.Empty:
                    break
                finish(idx, r)
    except BaseException:
        stop_suites()                              # Ctrl-C / a fatal error: no suite runs on without its run
        raise
    finally:
        if first is not None:
            first.close()
        for job in running.values():
            job["slot"].close()
        drop_tickets(os.getpid())
    results.sort(key=lambda r: order.get(id(r), 0))
    if getattr(args, "variant", None):
        args.profile_rows += [(args.variant["label"], r) for r in results]
    print()
    per_app = {}
    for r in results:
        d = per_app.setdefault(r["app"], {"passed": 0, "failed": 0, "bad": 0, "n": 0, "unknown": False})
        d["passed"] += r["passed"] or 0
        d["unknown"] |= r["passed"] is None
        d["failed"] += r["failed"]
        d["bad"] += not r["ok"]
        d["n"] += 1
    for app_id, d in per_app.items():
        print("%-18s %s  %d%s passed, %d failed  (%d suite%s%s)" % (
            app_id, "PASS" if not d["bad"] else "FAIL", d["passed"], "+?" if d["unknown"] else "", d["failed"],
            d["n"], "" if d["n"] == 1 else "s", ", %d not ok" % d["bad"] if d["bad"] else ""))
    planned = {}
    for a, t in todo:
        planned[a["id"]] = planned.get(a["id"], 0) + 1
    unverified = [(i, n) for i, n in planned.items() if i not in per_app]
    for app_id, n in unverified:          # every suite of this app was skipped: not a pass
        print("%-18s NOT VERIFIED: 0 of %d suite%s ran" % (app_id, n, "" if n == 1 else "s"))
    for label, why in skipped:
        print("%-18s NOT RUN  %s" % (label, why))
    bad = [r for r in results if not r["ok"]]
    for r in bad:
        print("not ok: %s:%s  %s" % (r["app"], r["suite"], r["log"]))
    orphans = orphan_xvfb()
    print("\norphan check: %s" % ("; ".join(orphans) if orphans else
                                  "every test Xvfb belongs to a running test slot"))
    brand_rows = run_brand_step(chosen, args) if results and getattr(args, "brand_step", False) else []
    print("\nTOTAL: %d checks passed, %d failed; %d of %d suites ok%s" % (
        sum(r["passed"] or 0 for r in results), sum(r["failed"] for r in results),
        len(results) - len(bad), len(results), ("; %d not run" % len(skipped) if skipped else "")
        + ("; NOT VERIFIED: %s" % ", ".join(i for i, _n in unverified) if unverified else "")))
    if [a["id"] for a in chosen] == ["shell"]:
        print("(this ran only nfua-shell's own suites; all apps: nfua-shell --test)")
    if args.json:
        print(json.dumps({"results": results, "skipped": skipped, "orphan_xvfb": orphans, "brand": brand_rows}, indent=1))
    return 1 if bad else 0


# ---------------------------------------------------------------------------- --brand-check
def _import_library_from(base):
    """(brand, assets) of the nfua_common package in folder BASE, and from nowhere else: BASE goes to the
    FRONT of sys.path (also when it was in the list already, further back), a copy of nfua_common imported
    earlier from another folder is dropped first, and the modules must come from BASE (else ImportError).
    Before, BASE was only added when it was missing, so a library earlier on sys.path (PYTHONPATH, an
    installed python3-nfua-common in dist-packages, one imported before) was checked under BASE's name."""
    import importlib
    base = os.path.realpath(base)
    while base in sys.path:
        sys.path.remove(base)
    sys.path.insert(0, base)
    loaded = sys.modules.get("nfua_common")
    if loaded is not None and not os.path.realpath(getattr(loaded, "__file__", "") or "").startswith(base + os.sep):
        for n in [n for n in sys.modules if n == "nfua_common" or n.startswith("nfua_common.")]:
            del sys.modules[n]
    importlib.invalidate_caches()
    mods = importlib.import_module("nfua_common.brand"), importlib.import_module("nfua_common.assets")
    for m in mods:
        if not os.path.realpath(m.__file__).startswith(base + os.sep):
            raise ImportError("%s came from %s, not from %s" % (m.__name__, m.__file__, base))
    return mods


def brand_library():
    """(nfua_common.brand, nfua_common.assets, folder) from the library: $NFUA_COMMON (or its legacy alias),
    else the apps folder's nfua-common, imported from that folder only (_import_library_from); with none
    of those folders there, the installed package found through sys.path (python3-nfua-common in
    dist-packages, a packaged system). (None, None, why) when the library is missing or incomplete."""
    named = _legacy_getenv("NFUA_COMMON")
    base = os.path.abspath(os.path.expanduser(named or os.path.join(ROOT, snapshot.folder_name("nfua-common"))))
    if os.path.isfile(os.path.join(base, "nfua_common", "brand.py")):
        try:
            brand, assets = _import_library_from(base)
        except Exception as e:
            return None, None, "the library at %s does not import: %s: %s" % (base, type(e).__name__, e)
        return brand, assets, base
    if not named and not os.path.exists(base):  # no library folder at all (a packaged system): the installed one
        import importlib.util
        try:
            spec = importlib.util.find_spec("nfua_common.brand")
        except (ImportError, ValueError):
            spec = None
        if spec and spec.origin:
            inst = os.path.dirname(os.path.dirname(spec.origin))
            try:
                brand, assets = _import_library_from(inst)
            except Exception as e:
                return None, None, "the installed library at %s does not import: %s: %s" % (inst, type(e).__name__, e)
            return brand, assets, inst
        return None, None, "no library: %s does not exist and no nfua_common is installed (sys.path)" % base
    # the first library named is the one in use (a named folder that is missing is not replaced by another)
    return None, None, "the library at %s has no nfua_common (0.2.0 and up has the brand check)" % base


def _count(hits):
    out = {}
    for h in hits:
        out[h["term"]] = out.get(h["term"], 0) + 1
    return dict(sorted(out.items()))


def brand_scan(targets, brand=None, assets=None, shipped=False, not_shipped=None, expected_roots=None):
    """[{repo, path, report, slots, ...}] for [(repo name, folder)]: the library's scan of the repo's
    files (banned words in text and file names, known third-party asset hashes, personal details)
    plus the app's slot manifest check (<repo>/assets/slots.json) when it has one.
    The files: a git work tree's tracked files, or every file of an exported tree (`git archive`, the
    ISO pipeline's build/src/<repo>: no .git; licences.repo_files). Every row also carries
      exported      True for a tree with no git
      all           {files, brand, counts}: every file
      shipped       {files, brand, counts}: only what the package would carry (licences.shipped:
                    no tests/, docs, *.md, packaging, and the app's apps.toml `not_shipped` list)
      scope         "shipped" with SHIPPED (then `report` holds the shipped hits only; personal
                    details are always counted over every file: gate A wants 0 there), else "tracked"
      brand, counts, files   of the scope; personal, personal_counts: every file
      licence_file  {present, file, spdx, unlicense}: the root LICENSE (gate A, Q2: hard 0)
    NOT_SHIPPED: {repo: [patterns]} (apps.toml `not_shipped`)."""
    out = []
    for name, folder in targets:
        exported = not licences.worktree_top(folder)
        if hasattr(brand, "scan_paths"):
            files = licences.repo_files(folder)
            rep_ = brand.scan_paths(folder, files)
        else:                                   # an older or stand-in library
            files = None
            rep_ = brand.scan_repo(folder)
        ship = set(licences.shipped(files, (not_shipped or {}).get(name, ()))) if files is not None else None
        hits = rep_.get("hits", [])
        ship_hits = [h for h in hits if ship is None or h.get("file") in ship]
        ship_files = rep_.get("files", 0) if ship is None else sum(
            1 for r in ship if os.path.isfile(os.path.join(folder, r)) and not os.path.islink(os.path.join(folder, r)))
        row = {"repo": name, "path": folder, "exported": exported,
               "all": {"files": rep_.get("files", 0), "brand": len(hits), "counts": rep_.get("counts", {})},
               "shipped": {"files": ship_files, "brand": len(ship_hits), "counts": _count(ship_hits)},
               "licence_file": licences.root_licence_file(folder, files)}
        if expected_roots and name in expected_roots:
            row["expected_root"] = expected_roots[name]
        if shipped:
            rep_ = dict(rep_, hits=ship_hits, counts=_count(ship_hits), clean=not ship_hits, files=ship_files)
        row["scope"] = "shipped" if shipped else "tracked"
        row.update(files=rep_.get("files", 0), brand=len(rep_.get("hits", [])), counts=rep_.get("counts", {}),
                   personal=len(rep_.get("personal", [])), personal_counts=rep_.get("personal_counts", {}))
        man = os.path.join(folder, "assets", "slots.json")
        slots = assets.check(man) if os.path.isfile(man) else None
        row.update(report=rep_, slots=slots)
        out.append(row)
    return out


def brand_rules_lines(found, brand=None):
    """The lines about the rules themselves, said once per check (nfua_common 0.2.39+): the user's
    local rules file (loaded / absent: fine / unreadable ...) and the bad rule lines that were
    skipped. [] with an older library (its reports carry neither)."""
    rep_ = next((r["report"] for r in found if isinstance(r.get("report"), dict) and r["report"].get("local_rules")), None)
    if rep_ is None:
        return []
    loc = rep_["local_rules"]
    line = getattr(brand, "local_line", None)
    out = [line(loc) if line else "local rules: %s (%s)" % (loc.get("path") or "-", loc.get("state"))]
    out += ["bad rule line (skipped): %s:%s %s: %s" % (p.get("source"), p.get("line"), p.get("why"), p.get("text"))
            for p in rep_.get("rule_problems") or ()]
    return out


_RULES_TEXT = ("  local rules: ", "  bad rule line")


def brand_line(r):
    rep_, s = r["report"], r["slots"]
    top = ", ".join("%s %d" % kv for kv in sorted(rep_["counts"].items(), key=lambda kv: -kv[1])[:4])
    slots = "no slot manifest" if s is None else "slots %d (%s)%s" % (
        s["counts"].get("slots", 0), ", ".join("%s %d" % (k, v) for k, v in s["counts"].items() if k != "slots" and v),
        "; %d problems, %d warnings" % (len(s["problems"]), len(s["warnings"])) if s["problems"] or s["warnings"] else "")
    lf = r.get("licence_file")
    exp = r.get("expected_root") or licences.CODE
    if lf is None:
        lic = ""
    elif not lf["present"]:
        lic = "  LICENSE missing"
    elif lf["unlicense"]:
        lic = "  LICENSE ok"
    elif exp != licences.CODE and licences.root_matches(lf["spdx"], exp):
        lic = "  LICENSE ok (%s)" % lf["spdx"]
    else:
        lic = "  LICENSE %s" % lf["spdx"]
    return "%-20s %5d files  brand %-5s personal %-4s %s%s%s" % (
        r["repo"], rep_["files"], "clean" if rep_["clean"] else len(rep_["hits"]),
        "clean" if rep_["personal_clean"] else len(rep_["personal"]), slots, lic, ("  [" + top + "]") if top else "")


def brand_targets(apps, names, tree_map=None, only_trees=False):
    """[(repo, folder)] once per repo of the named apps (all when none); --tree: that worktree (or
    exported tree) for its repo. ONLY_TREES: just the repos a tree was given for (`--brand-check
    --tree build/src/A --tree build/src/B`: those two, not every repo)."""
    out, seen = [], set()
    tree_map = tree_map or {}
    for a in apps if not names else pick(apps, names, "--brand-check"):
        if a["dir"] in seen or (only_trees and a["dir"] not in tree_map):
            continue
        seen.add(a["dir"])
        out.append((a["dir"], tree_map.get(a["dir"], a["path"])))
    return out


def _app_names(a):
    return [n for n in [a.get("new_dir", a["dir"]), a["dir"]] + list(a.get("old_dirs", [])) if n]


def release_trees(paths, chosen, apps):
    """--tree PATH for --brand-check / --copyright -> {app dir: PATH}. A git work tree (its top folder)
    must be one of the chosen apps' repos (tree_sources). An EXPORTED tree (no git: `git archive` of a
    pinned commit, the ISO pipeline's build/src/<repo>; also a folder inside another repo's work tree,
    where git would answer for that other repo) belongs to the app whose folder name it carries (a
    trailing -dev dropped), or, when exactly one app is named and one tree given, to that app."""
    pool = list(chosen) + [a for a in (apps or []) if a not in chosen]
    out = {}
    for p in paths:
        real = os.path.realpath(os.path.expanduser(p))
        if not os.path.isdir(real):
            sys.exit("--tree %s: not a folder" % p)
        if licences.worktree_top(real):
            one = tree_sources(real, list(chosen) + [a for a in (apps or []) if a["kind"] == "library" and a not in chosen])
        else:
            base = os.path.basename(real)
            base = base[:-4] if base.endswith("-dev") else base
            hit = next((a for a in chosen if base in _app_names(a)), None)
            if hit is None and len(chosen) == 1 and len(paths) == 1 and chosen is not apps:
                hit = chosen[0]
            if hit is None and chosen is apps:
                hit = next((a for a in pool if base in _app_names(a)), None)
            if hit is None:
                sys.exit("--tree %s: an exported tree (no git) of %s: name the app, or keep the repo's folder name "
                         "(build/src/<repo>)" % (p, "no app in apps.toml" if chosen is apps else
                                                 "none of the named apps (%s)" % ", ".join(a["id"] for a in chosen)))
            one = {hit["dir"]: real}
        for d, src in one.items():
            if d in out and out[d] != src:
                sys.exit("--tree: two trees of %s (%s, %s): give one" % (d, out[d], src))
            out.update(one)
    return out


def not_shipped_map(apps):
    """{repo dir: [patterns]} of apps.toml `not_shipped` (what the repo's package leaves out besides
    the common rules of licences.shipped)."""
    out = {}
    for a in apps:
        if a.get("not_shipped"):
            out.setdefault(a["dir"], []).extend(a["not_shipped"])
    return out


def cmd_brand(apps, args):
    """--brand-check [APP…|--all] [--detail] [--json] [--tree PATH]… [--shipped] [--release]: banned
    third-party brand words in the repo's text and file names, known asset hashes, personal details
    and the slot manifest, per repo with counts, and whether the repo has the Unlicense as its root LICENSE.
    Unlicense as its root LICENSE. --tree also takes an exported tree (no git, the ISO pipeline's
    build/src/<repo>); with trees and no app named only those repos are checked. --shipped: brand hits
    of the files the package would carry only (gate A's budget, Q2).  Exit 0 all clean, 1 hits, 2 no library."""
    brand, assets, lib = brand_library()
    if brand is None:
        if args.json:
            print(json.dumps({"error": lib}))
        else:
            print("brand check: %s" % lib)
        return 2
    names = [] if args.all else args.names
    tree_map = {}
    chosen = pick(apps, names, "--brand-check") if names else apps
    if tree_list(args):
        tree_map = release_trees(tree_list(args), chosen, apps)
    shipped = bool(getattr(args, "shipped", False))
    expected_map = {a["dir"]: a.get("root_licence") or licences.CODE for a in apps}
    found = brand_scan(brand_targets(apps, names, tree_map, only_trees=bool(tree_map) and not names and not args.all),
                       brand, assets, shipped=shipped, not_shipped=not_shipped_map(apps),
                       expected_roots=expected_map)
    if getattr(args, "release", False):
        for r in found:
            r["release"] = release_problems(r["path"], assets, shipped=shipped,
                                            not_shipped=not_shipped_map(apps).get(r["repo"], ()),
                                            expected_root=expected_map.get(r["repo"], licences.CODE))
    if args.json:
        print(json.dumps(found, indent=1))
    else:
        print("brand check (library %s): banned words in text and file names, known asset hashes, personal details, slots%s"
              % (lib.replace(HOME, "~"), "; brand hits counted on the SHIPPED files only (no tests/, docs, packaging)"
                 if shipped else ""))
        for line in brand_rules_lines(found, brand):
            print(line)
        for r in found:
            print(brand_line(r))
            if args.detail or len(found) == 1:
                for line in brand.report_text(r["report"], limit=60 if not args.detail else 400).splitlines()[1:]:
                    if not line.startswith(_RULES_TEXT):        # said once above
                        print("    " + line)
                for p in (r["slots"] or {}).get("problems", []) + (r["slots"] or {}).get("warnings", []):
                    print("      slots: " + p)
        hits = sum(len(r["report"]["hits"]) for r in found)
        pers = sum(len(r["report"]["personal"]) for r in found)
        print("\nTOTAL: %d repos, %d clean; %d brand hits%s, %d personal details" % (
            len(found), sum(r["report"]["clean"] and r["report"]["personal_clean"] for r in found), hits,
            " in shipped files" if shipped else "", pers))
        nolic = [r["repo"] for r in found if not r["licence_file"]["present"]]
        expected_other = ["%s (%s)" % (r["repo"], r["licence_file"]["spdx"]) for r in found
                          if r["licence_file"]["present"] and not r["licence_file"]["unlicense"]
                          and (r.get("expected_root") or licences.CODE) != licences.CODE
                          and licences.root_matches(r["licence_file"]["spdx"], r.get("expected_root"))]
        other = ["%s (%s)" % (r["repo"], r["licence_file"]["spdx"]) for r in found
                 if r["licence_file"]["present"] and not r["licence_file"]["unlicense"]
                 and not ((r.get("expected_root") or licences.CODE) != licences.CODE
                          and licences.root_matches(r["licence_file"]["spdx"], r.get("expected_root")))]
        print("LICENSE: %d of %d repos have the Unlicense as their root LICENSE%s%s%s" % (
            sum(r["licence_file"]["unlicense"] for r in found), len(found),
            "; missing in %d: %s" % (len(nolic), " ".join(nolic)) if nolic else "",
            "; expected other: %s" % ", ".join(expected_other) if expected_other else "",
            "; another licence: %s" % ", ".join(other) if other else ""))
        if getattr(args, "release", False):
            print("\nRELEASE GATE (icons: origin / source / known hashes; licences: every %sfile, root LICENSE)"
                  % ("shipped " if shipped else ""))
            for r in found:
                rel = r["release"]
                print("%-20s %s" % (r["repo"], "ok" if not rel else "FAIL  %d problem%s" % (len(rel), "" if len(rel) == 1 else "s")))
                for p in rel[:60 if not args.detail else 1000]:
                    print("    - " + p)
                if len(rel) > 60 and not args.detail:
                    print("    - … %d more (--detail)" % (len(rel) - 60))
            print("release gate: %d of %d repos pass" % (sum(not r["release"] for r in found), len(found)))
    clean = all(r["report"]["clean"] and r["report"]["personal_clean"] for r in found)
    if getattr(args, "release", False):
        return 0 if clean and not any(r["release"] for r in found) else 1
    return 0 if clean else 1


def release_problems(folder, assets, shipped=False, not_shipped=(), expected_root=licences.CODE):
    """The release gate of one repo: the library's icon gate over assets/slots.json, plus the licence
    classes of every file (licences.py; SHIPPED: of the files the package carries, the root LICENSE
    still read) and the root LICENSE (EXPECTED_ROOT, default Unlicense)."""
    out = []
    man = os.path.join(folder, "assets", "slots.json")
    if os.path.isfile(man):
        gate = getattr(assets, "release_check", None)
        if gate is None:
            out.append("icons: the library in use has no release gate (assets.release_check, nfua_common 0.2.10+)")
        else:
            out += ["icons: " + p for p in gate(man)["problems"]]
    try:
        files = licences.repo_files(folder)
        if shipped:
            files = licences.shipped(files, not_shipped) + [f for f in files if "/" not in f and licences.LICENCE_NAMES.match(f)]
        out += ["licence: " + p for p in licences.release_problems(
            licences.classify(folder, files=sorted(set(files))), expected_root=expected_root)]
    except SystemExit as e:
        out.append("licence: %s" % e)
    return out


def cmd_copyright(apps, args):
    """--copyright APP [--write PATH] [--tree PATH] [--json]: the app's DEP-5 debian/copyright (dry print
    by default). --tree: a worktree of the app, or an exported tree with no git (`git archive`, the ISO
    pipeline's build/src/<repo>). --json: {app, repo, path, exported, upstream_name, root_licence,
    licence_file, counts, unknown, third_party, derived, text, written}. apps.toml `licence.derived`:
    shipped files the package makes at stage time go into the stanza of their sources (an unmatched
    or mixed one is unknown)."""
    if len(args.names) != 1:
        sys.exit("--copyright takes one app: --copyright settings")
    app = pick(apps, args.names, "--copyright")[0]
    folder = app["path"]
    if args.tree:
        release_trees([args.tree], [app], [app])      # a worktree of this app, or an exported tree
        folder = os.path.realpath(os.path.expanduser(args.tree))
    files = licences.repo_files(folder)
    res = licences.classify(folder, files=files)
    _b, assets, lib_base = brand_library()
    roots = assets.source_roots() if assets is not None and hasattr(assets, "source_roots") else ()
    fluent_dir = os.path.join(lib_base, "nfua_common", "data", "fluent") if lib_base else None
    upstream = app.get("new_dir") or app["dir"]
    derived = (app.get("licence") or {}).get("derived") or {}
    text = licences.dep5(upstream, res, roots, derived=derived,
                         root_licence=app.get("root_licence"),
                         root_copyright=app.get("copyright"),
                         repo_path=folder,
                         fluent_dir=fluent_dir)
    dv = licences.derived_classes(res, derived)
    unknown = res["unknown"] + dv["unknown"]
    as_json = bool(getattr(args, "json", False))
    for f, why in unknown:
        print("UNKNOWN licence: %s (%s)" % (f, why), file=sys.stderr)
    dest = None
    if args.write:
        dest = os.path.abspath(os.path.expanduser(args.write))
        if os.path.exists(dest):
            with open(dest, errors="replace") as f:
                if not f.read(200).startswith("Format: " + licences.DEP5):
                    sys.exit("--write: %s exists and is not a DEP-5 copyright file: left alone" % dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest + ".tmp", "w") as f:
            f.write(text)
        os.replace(dest + ".tmp", dest)
    if as_json:
        main_lic = app.get("root_licence") or licences.CODE
        print(json.dumps({
            "app": app["id"], "repo": upstream, "path": folder, "exported": not licences.worktree_top(folder),
            "upstream_name": upstream, "root_licence": res["root_licence"],
            "licence_file": licences.root_licence_file(folder, files),
            "counts": {"files": len(files), "code": len(res["code"]), "art": len(res["art"]),
                       "third_party_folders": len(res["third"]), "unknown": len(unknown),
                       "derived": len(derived)},
            "unknown": [{"file": f, "why": why} for f, why in unknown],
            "third_party": [{"folder": k, "spdx": v["spdx"], "copyright": v["copyright"]} for k, v in sorted(res["third"].items())],
            "derived": [{"path": dst, "from": derived[dst], "licence": licences.ART if dst in dv["art"] else main_lic
                         if dst in dv["code"] else next((res["third"][k]["spdx"] for k, v in dv["third"].items() if dst in v), None)}
                        for dst in sorted(derived)],
            "text": text, "written": dest}, indent=1))
    elif not args.write:
        print(text, end="")
    else:
        print("wrote %s: %d code, %d art, %d third-party folder%s, %d unknown" % (
            dest, len(res["code"]), len(res["art"]), len(res["third"]), "" if len(res["third"]) == 1 else "s",
            len(unknown)))
    return 1 if unknown else 0


def run_brand_step(chosen, args):
    """The brand check of every official run (report only: never makes the run fail): the tested
    apps' repos, the --tree worktree for its app.  Returns the JSON rows ([] without the library)."""
    brand, assets, lib = brand_library()
    if brand is None:
        print("\nbrand check (report only): %s" % lib)
        return []
    try:
        tree_map = getattr(args, "tree_map", None) or \
            ({d: args.tree for d in getattr(args, "tree_dirs", ())} if getattr(args, "tree", None) else {})
        found = brand_scan(brand_targets(chosen, [a["id"] for a in chosen], tree_map), brand, assets)
    except Exception as e:                     # report only: a broken check never stops the run
        print("\nbrand check (report only): failed: %s: %s" % (type(e).__name__, e))
        return []
    print("\nbrand check (report only; details: --brand-check APP):")
    for line in brand_rules_lines(found, brand):
        print("  " + line)
    for r in found:
        print("  " + brand_line(r))
    return [{"repo": r["repo"], "files": r["report"]["files"], "brand": len(r["report"]["hits"]),
             "counts": r["report"]["counts"], "personal": len(r["report"]["personal"]),
             "personal_counts": r["report"]["personal_counts"],
             "local_rules": (r["report"].get("local_rules") or {}).get("state"),
             "slots": (r["slots"] or {}).get("counts")} for r in found]


# ---------------------------------------------------------------------------- --doctor
_SH_BUILTINS = ("exec", "command", "builtin")       # sh words that run the next word as the program
_SH_STOP = (";", "&", "&&", "|", "||", "(", ")", ";;", "|&", "<", ">", ">>", "<<", "&>")


def _expand_home(word):
    """$HOME / ${HOME} / a leading ~ and the doctor's $B (~/.local/bin) in one word."""
    word = word.replace("$B/", os.path.join(HOME, ".local", "bin") + "/")
    word = word.replace("${HOME}", HOME).replace("$HOME", HOME)
    return os.path.expanduser(word) if word.startswith("~") else word


def _lead_words(words, shell=False):
    """WORDS without the leading parts that are not the program: env (and its options) and
    VAR=value assignments; inside an `sh -c` text also exec / command / builtin (shell words, no
    file) with their options."""
    words = list(words)
    while words:
        w = words[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            words.pop(0)
        elif os.path.basename(w) == "env":
            words.pop(0)
            while words and words[0].startswith("-"):
                opt = words.pop(0)
                if opt in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string") and words:
                    words.pop(0)
        elif shell and w in _SH_BUILTINS:
            words.pop(0)
            while words and words[0].startswith("-") and words[0] != "--":
                opt = words.pop(0)
                if opt == "-a" and words:           # exec -a NAME prog
                    words.pop(0)
            if words and words[0] == "--":
                words.pop(0)
        else:
            break
    return words


def _sh_words(text):
    """The first simple command of an `sh -c` text, as words (shlex with the operators split off)."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    out = []
    for tok in lex:
        if tok in _SH_STOP or set(tok) <= set(";&|()<>"):
            break
        out.append(tok)
    return out


def starts_program(command):
    """The first program `command` starts, expanded ($HOME, ${HOME}, ~, $B), or None. programs_of reports
    each program as written, so the hotkey checks compare through this (2026-11-26: `$HOME/.local/bin/nfua-cad
    --show` in apply-hotkeys.sh was reported as not starting ~/.local/bin/nfua-cad)."""
    progs = programs_of(command)
    return _expand_home(progs[0][0]) if progs else None


def programs_of(command, _shell=False, _depth=0):
    """Program files a command line needs: [(path or name, found?)]. Desktop-file Exec lines:
    shlex words; env / VAR=value prefixes skipped; $HOME, ${HOME} and ~ expanded; `sh -c TEXT`
    (also bash / dash) is followed into TEXT's first command, past exec / command / builtin."""
    try:
        words = _sh_words(command) if _shell else shlex.split(command, comments=True)
    except ValueError:
        return [(command, False)]
    words = _lead_words(words, shell=_shell)
    if not words:
        return []
    prog = _expand_home(words[0])
    found = os.access(prog, os.X_OK) and os.path.isfile(prog) if os.path.isabs(prog) else shutil.which(prog) is not None
    out = [(words[0], bool(found))]
    base = os.path.basename(prog)
    if INTERPRETERS.match(base):
        raw = words[1:]                         # reported as written; checked expanded
        rest = [_expand_home(w) for w in raw]
        if base.startswith("python"):
            for w, x in zip(raw, rest):
                if w.startswith("-"):
                    continue
                if os.path.isabs(x):
                    out.append((w, os.path.isfile(x)))
                break
        elif "-c" in rest and rest.index("-c") + 1 < len(rest):
            if _depth < 4:
                out += programs_of(raw[rest.index("-c") + 1], _shell=True, _depth=_depth + 1)
        elif rest and not rest[0].startswith("-") and os.path.isabs(rest[0]):
            out.append((raw[0], os.path.isfile(rest[0])))
    return out


def name_variants(name, table=None):
    """The names an app-named file may have while the rename waves run, like the Autoruns Tuner
    catalog's own matching: "nfua-edge-grab.desktop" <-> "edge-grab.desktop" (folder rows of
    legacy-names.txt; the longest app name the file name starts with decides). NAME first."""
    table = snapshot.legacy_names("folder") if table is None else table
    groups = {}
    for new, olds in table.items():
        for n in [new] + list(olds):
            groups[n] = [new] + [o for o in olds if o != new]
    best = None
    for n in groups:
        if name == n or name.startswith(n + "-") or name.startswith(n + "."):
            if best is None or len(n) > len(best):
                best = n
    if best is None:
        return [name]
    rest = name[len(best):]
    return [name] + [g + rest for g in groups[best] if g + rest != name]


def catalog_has(name, files, table=None):
    """True when the catalog's file names hold NAME under its new, old, or packaged autostart name."""
    if any(v in files for v in name_variants(name, table)):
        return True
    pkg = PACKAGED_AUTOSTART.get(name)
    if pkg and pkg in files:
        return True
    return any(k in files for k, v in PACKAGED_AUTOSTART.items() if v == name)


def desktop_file(name):
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "applications")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        dirs.append(os.path.join(d, "applications"))
    dirs += ["/usr/share/applications", "/var/lib/snapd/desktop/applications",
             "/var/lib/flatpak/exports/share/applications"]
    for d in dirs:
        for cand in (name, name.replace("-", "/", 1)):
            p = os.path.join(d, cand)
            if os.path.isfile(p):
                return p
    return None


def desktop_exec(file):
    try:
        with open(file, errors="replace") as f:
            for line in f:
                if line.startswith("Exec="):
                    return re.sub(r"%[a-zA-Z]", "", line[5:].strip())
                if line.startswith("[") and "Desktop Entry" not in line:
                    break
    except OSError:
        pass
    return None


def rebound_keys(exe=None):
    """Accelerators of /commands/custom the user rebound in Key Binder (`nfua-keybinder --changed-keys`, read
    only, net of undos). The doctor reports an apps.toml hotkey among them as rebound by the user, not broken."""
    exe = exe or os.path.join(HOME, ".local", "bin", "nfua-keybinder")
    if not os.access(exe, os.X_OK):
        return frozenset()
    rc, out, _ = run([exe, "--changed-keys"], timeout=15)
    if rc != 0:
        return frozenset()
    pre = "/commands/custom/"
    return frozenset(l.strip()[len(pre):] for l in out.splitlines() if l.strip().startswith(pre))


STARTUP_ENV = "NFUA_SHELL_STARTUP"     # tests: a stand-in nfua-startup (else ~/.local/bin/nfua-startup)


def startup_profile(exe=None):
    """The session profile nfua-startup says is in force here (`--profile status --json`, read-only, run
    with no display), and the items it turns off at login (`--profile show NAME --json`: "profile":
    false).  Also handles `current == "custom"` when `applied` + `outdated` point at an outdated named
    profile so newly added startup items do not turn an applied Low-RAM / Headless profile into false
    doctor problems.  {"id", "title", "off": set of item ids, "error"}; None = no nfua-startup or unreadable."""
    exe = exe or os.environ.get(STARTUP_ENV) or os.path.join(HOME, ".local", "bin", "nfua-startup")
    if not os.access(exe, os.X_OK):
        return None
    env = clean_env(("DISPLAY", "WAYLAND_DISPLAY"))
    env["QT_QPA_PLATFORM"] = "offscreen"
    rc, out, _ = run([exe, "--profile", "status", "--json"], timeout=15, env=env)
    st = read_json(out) if rc == 0 else None
    if not isinstance(st, dict) or not isinstance(st.get("current"), str) or not st["current"]:
        return None
    cur = st["current"]
    applied = st.get("applied") if isinstance(st.get("applied"), str) else ""
    outdated = st.get("outdated") if isinstance(st.get("outdated"), dict) else None
    effective = None
    if cur not in ("full", "custom"):
        effective = cur
    elif cur == "custom" and applied not in ("", "full", "custom") and outdated and outdated.get("profile") == applied:
        effective = applied
    prof = {"id": effective or cur, "title": cur, "off": set(), "error": ""}
    if effective is None:
        prof["title"] = {"full": "Full"}.get(cur, cur)
        return prof
    rc, out, _ = run([exe, "--profile", "show", effective, "--json"], timeout=15, env=env)
    sh = read_json(out) if rc == 0 else None
    if not isinstance(sh, dict) or not isinstance(sh.get("items"), list):
        prof["error"] = "`nfua-startup --profile show %s --json` gave no item list" % effective
        return prof
    title = str(sh.get("title") or effective)
    prof["title"] = "%s (customised)" % title if cur == "custom" else title
    if cur == "custom":
        od_items = set(outdated.get("items") or []) if isinstance(outdated.get("items"), list) else set()
        prof["off"] = {i["id"] for i in sh["items"]
                       if isinstance(i, dict) and isinstance(i.get("id"), str)
                       and i.get("profile") is False and (i.get("now") is False or i["id"] not in od_items)}
    else:
        prof["off"] = {i["id"] for i in sh["items"] if isinstance(i, dict) and i.get("profile") is False
                       and isinstance(i.get("id"), str)}
    return prof


def off_by_profile(app, prof, autostart=None, role=None):
    """True when the session profile turns off the nfua-startup item that starts this autostart file /
    process role of the app (apps.toml `startup_items`: item, autostart, role; role "main" = the app)."""
    if not prof or not prof["off"]:
        return False
    for e in app.get("startup_items", []):
        if e.get("item") in prof["off"] and ((autostart and e.get("autostart") == autostart)
                                             or (role and e.get("role") == role)):
            return True
    return False


def start_file_findings(apps, prof=None, installed=False):
    """Doctor check 4: (problems, [what the session profile turned off on purpose])."""
    bad, offp = [], []
    for a in apps:
        if a["kind"] == "off":            # not switched on: its start file and launcher come with the switch
            if not os.path.isdir(a["path"]) and not (installed and a["kind"] == "data" and app_in_dpkg(a)):
                bad.append("%s: folder %s missing" % (a["id"], a["path"]))
            continue
        for n in a["autostart"]:
            state = autostart_state(n)
            if state != "on" and off_by_profile(a, prof, autostart=n):
                offp.append("%s (%s)" % (a["id"], n))       # Hidden / stashed by nfua-startup's profile
                continue
            if state != "on":
                bad.append("%s: autostart %s is %s" % (a["id"], n, state))
                continue
            command = desktop_exec(autostart_file(n) or os.path.join(AUTOSTART, n))
            bad += ["%s: %s starts missing %s" % (a["id"], n, p) for p, found in programs_of(command or "") if not found]
        if a.get("launcher"):
            if launcher_path(a["launcher"]) is None:
                bad.append("%s: ~/.local/bin/%s missing or a dead link (no packaged %s either)"
                           % (a["id"], a["launcher"], " / ".join(os.path.join(d, a["launcher"]) for d in SYSTEM_BIN)))
        if not os.path.isdir(a["path"]) and not (installed and a["kind"] == "data" and app_in_dpkg(a)):
            bad.append("%s: folder %s missing" % (a["id"], a["path"]))
    return bad, offp


def resident_findings(apps, rows, prof=None, live_usb=None):
    """Doctor check 5 over app_status rows: (problems, [what the session profile or environment turned off on purpose]).
    A stopped app whose main item the profile turns off, or a missing part whose item it turns off, is
    not a problem; in Live USB sessions a stopped lockscreen is expected, and a stopped phonelink with
    no paired devices is dormant; anything else not running (or unknown) still is."""
    if live_usb is None:
        live_usb = is_live_usb()
    by_id = {a["id"]: a for a in apps}
    bad, offp = [], []
    for r in rows:
        a = by_id[r["id"]]
        data = r.get("own_status_data")
        if r["state"] == "stopped" and off_by_profile(a, prof, role="main"):
            offp.append(r["id"])
        elif live_usb and r["id"] == "lockscreen" and r["state"] == "stopped":
            offp.append("lockscreen (live USB)")
        elif (r["id"] == "phonelink" and r["state"] == "stopped"
              and isinstance(data, dict)
              and isinstance(data.get("devices"), list) and len(data["devices"]) == 0):
            offp.append("phonelink (no paired phone)")
        elif r["state"] not in ("running", "selected"):
            bad.append("%s: %s%s" % (r["id"], r["state"], " (%s)" % r["own_status_detail"] if r["state"] == "unknown" else ""))
        parts = [m for m in r["missing_parts"] if not off_by_profile(a, prof, role=m)]
        offp += ["%s %s" % (r["id"], m) for m in r["missing_parts"] if m not in parts]
        if parts:
            bad.append("%s: part not running: %s" % (r["id"], ", ".join(parts)))
    return bad, offp


class _Skipped(Exception):
    """A dev-only doctor check that installed mode does not run (doctor_checks)."""


QT_EXIT_CHECK = "Qt test files end with testing.qt_exit / qt.leave, not a bare sys.exit (report only)"
SUDO_CHECK = "no GUI code runs `sudo -n` for a change (polkit / pkexec instead; read-only probes, tests, installers, root helpers excepted)"
# checks that only make sense on a development PC (the apps as git checkouts under <apps> with their
# tests/, this PC's own tools in ~/.local/bin): `--doctor --installed` (or a shell that runs from the
# packaged /usr/lib/nfua) skips them and keeps every other check.  The names are the checks' own.
COUNT_STATUS_CHECK = "tests/*.sh pass exit status to summary count helper (information for adoption)"
PACKAGED_HOTKEYS_CHECK = "packaged hotkeys cover documented shell shortcuts without conflicts"
ELF_AGE_CHECK = "compiled ELF binaries match their C/C++ sources"
POLKIT_AGENTS_CHECK = "exactly one polkit authentication agent is active"

DEV_ONLY_CHECKS = (
    "hotkeys in apply-hotkeys.sh point at existing programs",          # the dev PC's hotkey replay script
    PACKAGED_HOTKEYS_CHECK,
    "check-patches clean",                                             # this PC's patch tool
    "every project repo is clean",
    ELF_AGE_CHECK,
    "every script under tests/ is run or used by a suite in apps.toml, or listed as not run",
    COUNT_STATUS_CHECK,
    "no test or tool file calls `xdotool key` / `xdotool type`",
    "no test or tool file kills by name with pkill or killall (by pid only)",
    "the kill-by-name guard is first in PATH and refuses session-critical names",
    "qfiledialog-direct: no shell app opens QFileDialog itself (use nfua_common.qt.filedialog.open / save / folder)",
    SUDO_CHECK,
    LICENCE_CHECK,                                                     # repos with a root LICENSE (packages carry none)
    QT_EXIT_CHECK,                                                     # scans the repos' tests/
)


_MOD_ALIAS = {"control": "Primary", "ctrl": "Primary", "primary": "Primary", "alt": "Alt",
              "mod1": "Alt", "shift": "Shift", "super": "Super", "mod4": "Super", "meta": "Meta", "hyper": "Hyper"}
_MOD_ORDER = {"Primary": 0, "Alt": 1, "Shift": 2, "Super": 3, "Meta": 4, "Hyper": 5}
CORE_PACKAGED_HOTKEYS = (
    "<Super>e", "<Super>l", "<Super>p", "<Super>i",
    "<Super>a", "<Super>s", "<Super>r", "<Super>v", "<Super>x", "<Super>g",
    "<Primary><Alt>Delete", "<Primary><Shift>Escape",
    "<Super>d", "<Super>Left", "<Super>Right", "<Super>Up", "<Super>Down",
)
_POLKIT_AGENT_RX = re.compile(r"^(?:nfua-polkit-agent|polkit-.*authentication-agent.*|lxqt-policykit-agent|xfce-polkit|mate-polkit)$")
_CPP_SRC_EXTS = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp")


def _canon_hotkey(key):
    """Canonicalize an Xfce shortcut string (<Control><Alt>l -> <Primary><Alt>l)."""
    if not isinstance(key, str):
        return ""
    s = key.strip()
    mods = []
    while s.startswith("<") and ">" in s:
        end = s.index(">")
        m = _MOD_ALIAS.get(s[1:end].lower(), s[1:end])
        if m not in mods:
            mods.append(m)
        s = s[end + 1:]
    mods.sort(key=lambda m: (_MOD_ORDER.get(m, 99), m))
    if len(s) == 1 and s.isalpha():
        s = s.lower()
    return "".join("<%s>" % m for m in mods) + s


def _session_packaged_keys(install_py):
    """(xfwm4_pairs, ignored_names) parsed cleanly via AST from nfua-session/install.py."""
    try:
        tree = ast.parse(open(install_py, encoding="utf-8").read())
    except (OSError, SyntaxError):
        return (), frozenset()
    xfwm4, ignored = (), frozenset()
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in ("NFUA_XFWM4_KEYS", "IGNORED_HOTKEY_NAMES"):
                try:
                    val = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
                if name == "NFUA_XFWM4_KEYS":
                    xfwm4 = tuple(val)
                else:
                    ignored = frozenset(val)
    return xfwm4, ignored


def packaged_hotkeys_check(apps, root=None):
    """N-03: verify packaging/package.toml [[hotkey]] rows + nfua-session NFUA_XFWM4_KEYS
    cover documented shell hotkeys without key conflicts."""
    root = root or ROOT
    session_py = os.path.join(root, snapshot.folder_name("nfua-session", base=root), "install.py")
    xfwm4_keys, ignored = _session_packaged_keys(session_py)
    ignored_norm = {_canon_hotkey(k) for k in ignored}
    seen = {}
    seen_dirs = set()
    for a in apps:
        d = a["dir"]
        if d in seen_dirs:
            continue
        seen_dirs.add(d)
        pt = os.path.join(root, d, "packaging", "package.toml")
        if not os.path.isfile(pt):
            continue
        try:
            data = tomllib.load(open(pt, "rb"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for h in data.get("hotkey", []):
            raw = h.get("key", "")
            ck = _canon_hotkey(raw)
            if not ck or ck in ignored_norm:
                continue
            seen.setdefault(ck, []).append((a["id"], h.get("command", raw)))
    for raw, action in xfwm4_keys:
        ck = _canon_hotkey(raw)
        if ck and ck not in ignored_norm:
            seen.setdefault(ck, []).append(("session-xfwm4", action))
    bad = []
    for ck, owners in sorted(seen.items()):
        if len(owners) > 1:
            bad.append("conflict on %s: %s" % (ck, ", ".join("%s (%s)" % o for o in owners)))
    req = {_canon_hotkey(k) for a in apps for k in a.get("hotkeys", ()) if _canon_hotkey(k) not in ignored_norm}
    if os.path.isfile(session_py):
        req |= {_canon_hotkey(k) for k in CORE_PACKAGED_HOTKEYS if _canon_hotkey(k) not in ignored_norm}
    missing = sorted(k for k in req if k not in seen)
    if missing:
        bad.append("missing from packaged hotkeys: %s" % ", ".join(missing))
    detail = "%d packaged hotkeys (%d WM keys)" % (len(seen), len(xfwm4_keys))
    return PACKAGED_HOTKEYS_CHECK, bad, detail


def polkit_agents_check(table, apps, live_check=is_live):
    """N-09: check that at most one (and when enabled, exactly one) polkit authentication agent runs."""
    polkit_app = next((a for a in apps if a["id"] == "polkit-agent"), None)
    agents = []
    matched_pids = set()
    if polkit_app:
        live, _ = find_procs(polkit_app, table)
        for p in live:
            matched_pids.add(p["pid"])
            agents.append((p["pid"], "nfua-polkit-agent"))
    for p in table:
        if p["pid"] in matched_pids:
            continue
        argv = p.get("argv") or []
        if not argv:
            continue
        exe_base = os.path.basename(argv[0])
        if INTERPRETERS.match(exe_base):
            target = next((a for a in argv[1:] if not a.startswith("-")), "")
            exe_base = os.path.basename(target)
            if exe_base == "run.py" and target:
                exe_base = os.path.basename(os.path.dirname(target))
        if not _POLKIT_AGENT_RX.match(exe_base):
            continue
        if "--daemon" not in argv and exe_base == "nfua-polkit-agent":
            continue
        if live_check(p["pid"]) is False:
            continue
        matched_pids.add(p["pid"])
        agents.append((p["pid"], exe_base))
    agents.sort()
    bad = []
    if len(agents) > 1:
        bad.append("%d active: %s" % (len(agents), ", ".join("%s (pid %d)" % (n, pid) for pid, n in agents)))
    elif len(agents) == 0:
        if polkit_app and polkit_app["kind"] == "resident":
            bad.append("none active (expected nfua-polkit-agent)")
        else:
            return POLKIT_AGENTS_CHECK, [], "none active (optional)"
    return POLKIT_AGENTS_CHECK, bad, "1 active: %s (pid %d)" % (agents[0][1], agents[0][0]) if agents else "none active"


def _is_elf(p):
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def elf_age_check(apps, root=None, tolerance=2.0):
    """N-11: flag compiled ELF launchers / process binaries older than their tracked C/C++ sources."""
    root = root or ROOT
    bad = []
    checked = 0
    seen_dirs = set()
    home_pre = os.path.realpath(HOME) + os.sep
    root_pre = os.path.realpath(root) + os.sep
    for a in apps:
        d = a["dir"]
        if d in seen_dirs:
            continue
        seen_dirs.add(d)
        repo = os.path.join(root, d)
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        rc, out, _ = run(["git", "-C", repo, "ls-files", "-z"], timeout=10, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        if rc != 0 or not out:
            continue
        srcs = [f for f in out.split("\0")
                if f.endswith(_CPP_SRC_EXTS) and not f.startswith(("tests/", "test/", "driver/", "xfwm4-patch/"))]
        mtimes = []
        for f in srcs:
            sp = os.path.join(repo, f)
            if os.path.isfile(sp):
                mtimes.append((os.path.getmtime(sp), f))
        if not mtimes:
            continue
        newest_mt, newest_src = max(mtimes)
        cands = []
        if a.get("launcher"):
            lp = launcher_path(a["launcher"])
            if lp:
                cands.append(lp)
        for pr in a.get("procs", ()):
            cands.append(path(pr["script"]))
        bdir = os.path.join(repo, "build")
        if os.path.isdir(bdir):
            for fn in sorted(os.listdir(bdir)):
                if fn == a.get("new_dir") or fn.startswith((a.get("new_dir", d) + "-", "lib" + a["id"])):
                    cands.append(os.path.join(bdir, fn))
        seen_bins = set()
        for c in cands:
            rp = os.path.realpath(c)
            if rp in seen_bins or not os.path.isfile(rp):
                continue
            if not (rp.startswith(home_pre) or rp.startswith(root_pre)):
                continue
            seen_bins.add(rp)
            if not _is_elf(rp):
                continue
            checked += 1
            if os.path.getmtime(rp) + tolerance < newest_mt:
                bad.append("%s: %s is older than %s (rebuild)" % (a["id"], tilde(rp), newest_src))
    return ELF_AGE_CHECK, bad, "%d compiled binaries current" % checked


def is_live_usb(cmdline_path="/proc/cmdline", casper_dir="/cdrom/casper"):
    """True when running from a Live USB (boot=casper in kernel cmdline or /cdrom/casper directory present)."""
    if casper_dir and os.path.isdir(casper_dir):
        return True
    if cmdline_path:
        try:
            with open(cmdline_path, encoding="utf-8", errors="replace") as f:
                if "boot=casper" in f.read().split():
                    return True
        except OSError:
            pass
    return False


def installed_system():
    """True when this shell itself runs from the packaged folder (/usr/lib/nfua): the non-dev doctor."""
    return os.path.realpath(HERE).startswith(os.path.realpath(PACKAGED_ROOT) + os.sep)


def doctor_checks(apps, prof=False, installed=False):
    """Every doctor check as {check, ok, unknown, known, found, detail[, note][, skipped]}.
    installed: a PC with the apps installed as packages (no git checkouts, no tests/): the checks in
    DEV_ONLY_CHECKS are not run, each listed once as skipped (ok, "skipped": true); the rest run as always."""
    checks = []

    def add(name, bad, detail_ok, unknown=False, known="", note=""):
        # known: findings are listed but do not fail the doctor (a fix is on its way; says which)
        # note: shown with the check whatever its result (e.g. what the session profile turned off)
        checks.append({"check": name, "ok": (not bad or bool(known)) and not unknown, "unknown": unknown,
                       "known": known if bad else "", "found": len(bad),
                       "detail": "; ".join(bad) if bad else detail_ok, **({"note": note} if note else {})})

    def dev(name):
        """False (and the check listed as skipped) for a dev-only check in installed mode: do not run it."""
        assert name in DEV_ONLY_CHECKS, name
        if not installed:
            return True
        checks.append({"check": name, "ok": True, "unknown": False, "known": "", "found": 0, "skipped": True,
                       "detail": "skipped: only for a development PC (--installed)"})
        return False

    if prof is False:                     # the session profile (nfua-startup): what it turns off on purpose
        prof = startup_profile()
    live_usb = is_live_usb()
    active_apps = [a for a in apps if app_installed(a)] if installed else list(apps)
    not_inst = [a["id"] for a in apps if not app_installed(a)] if installed else []
    opt_note = "not installed (optional): %s" % ", ".join(not_inst) if not_inst else ""

    def with_opt(note):
        if note and opt_note:
            return note + "; " + opt_note
        return note or opt_note

    def profile_note(found):
        if prof and prof.get("error"):
            return "session profile %s: %s; today's rules apply" % (prof["title"], prof["error"])
        if not found:
            return ""
        prof_items = [x for x in found if prof and not x.endswith(("(live USB)", "(no paired phone)"))]
        env_items = [x for x in found if x not in prof_items]
        notes = []
        if prof_items:
            notes.append("off by profile %s: %s" % (prof["title"], ", ".join(prof_items)))
        if env_items:
            notes.append("expected off: %s" % ", ".join(env_items))
        return "; ".join(notes)

    # 1 hotkeys: the replay script and the live settings
    rebound = rebound_keys()
    rebound_seen = set()

    def own_keys(pairs, where, skip=frozenset(), check_apps=None):
        """Problems with the keys apps.toml says belong to an app (`hotkeys`): each must start its launcher.
        SKIP: keys the user rebound in Key Binder (not broken: the user's choice)."""
        found = {k: c for k, c in pairs}
        bad = []
        for a in (active_apps if check_apps is None else check_apps):
            lname = a.get("launcher") or a["id"]
            want = os.path.join(HOME, ".local", "bin", lname)
            raw_wants = {want, packaged_command(lname)} - {None}   # a packaged /usr/bin one too
            if lname in PACKAGED_LAUNCHERS:
                raw_wants |= {packaged_command(PACKAGED_LAUNCHERS[lname])} - {None}
            wants = set(raw_wants) | {os.path.realpath(w) for w in raw_wants}
            for key in a.get("hotkeys", []):
                if key in skip:
                    rebound_seen.add(key)
                    continue
                if key not in found:
                    bad.append("%s is not set %s (should start %s)" % (key, where, a["id"]))
                    continue
                got = starts_program(found[key])
                cands = set()
                if got:
                    cands.add(got)
                    if os.path.isabs(got) or "/" in got:
                        cands.add(os.path.realpath(got))
                    else:
                        for w in (packaged_command(got), shutil.which(got)):
                            if w:
                                cands.add(w)
                                cands.add(os.path.realpath(w))
                if not (cands & wants):
                    shown = (packaged_command(lname) if not os.path.exists(want) and packaged_command(lname) else want).replace(HOME, "~")
                    bad.append("%s starts %s %s, not %s" % (key, found[key], where, shown))
        return bad
    n_own = sum(len(a.get("hotkeys", [])) for a in active_apps)
    script = os.path.join(ROOT, "xfce-move", "bin", "apply-hotkeys.sh")
    try:
        if not dev("hotkeys in apply-hotkeys.sh point at existing programs"):
            raise _Skipped
        with open(script) as f:
            lines = re.findall(r'(?m)^\s*cmd\s+"([^"]+)"\s+"((?:[^"\\]|\\.)*)"', f.read())
        bad = ["%s → %s missing" % (key, prog) for key, command in lines
               for prog, found in programs_of(command.replace('\\"', '"')) if not found]
        bad += own_keys(lines, "in the script", check_apps=apps)
        add("hotkeys in apply-hotkeys.sh point at existing programs", bad,
            "%d hotkeys, %d of them named in apps.toml" % (len(lines), sum(len(a.get("hotkeys", [])) for a in apps)),
            unknown=not lines)
    except _Skipped:
        pass
    except OSError as e:
        add("hotkeys in apply-hotkeys.sh point at existing programs", [], str(e), unknown=True)
    rc, out, err = run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-l", "-v"], timeout=10)

    def _parse_keys(prefix):
        rows = [l.split(None, 1) for l in out.splitlines() if l.startswith(prefix)]
        return [(k.rsplit("/", 1)[-1], v) for k, v in (x for x in rows if len(x) == 2)
                if not k.endswith(("/override", "/startup-notify"))]

    custom_override = any(l.split(None, 1) == ["/commands/custom/override", "true"] for l in out.splitlines())
    custom_live = _parse_keys("/commands/custom/")
    default_live = _parse_keys("/commands/default/")
    if custom_override or (custom_live and not default_live):
        live = custom_live
    elif custom_live:
        merged = dict(default_live)
        merged.update(dict(custom_live))
        live = list(merged.items())
    else:
        live = default_live
    bad = ["%s → %s missing" % (key, prog) for key, command in live for prog, found in programs_of(command) if not found]
    if live:
        bad += own_keys(live, "in the live settings", skip=rebound)
    add("live Xfce hotkeys point at existing programs", bad,
        "%d hotkeys, %d of them named in apps.toml%s" % (len(live), n_own, "; rebound by the user (Key Binder): "
                                                          + ", ".join(sorted(rebound_seen)) if rebound_seen else ""),
        unknown=rc != 0 or not live)

    # 2 default apps
    try:
        section, defaults = None, []
        user_mime = os.path.join(HOME, ".config", "mimeapps.list")
        sys_mime = os.environ.get("NFUA_SHELL_SYSTEM_MIMEAPPS") or "/usr/share/applications/nfua-mimeapps.list"
        mime_file = user_mime if (os.path.isfile(user_mime) or not installed or not os.path.isfile(sys_mime)) else sys_mime
        with open(mime_file) as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    section = line
                elif section == "[Default Applications]" and "=" in line:
                    mime, _, names = line.partition("=")
                    defaults += [(mime, n) for n in names.split(";") if n]
        bad = []
        for name in sorted({n for _, n in defaults}):
            file = desktop_file(name)
            n_types = sum(1 for _, n in defaults if n == name)
            if not file:
                bad.append("%s (%d types): no such launcher" % (name, n_types))
                continue
            command = desktop_exec(file)
            miss = [p for p, found in programs_of(command or "") if not found]
            if command is None or miss:
                bad.append("%s: program %s missing" % (name, ", ".join(miss) or "(no Exec line)"))
        add("default apps (mimeapps.list) point at existing launchers", bad,
            "%d types, %d launchers" % (len(defaults), len({n for _, n in defaults})), unknown=not defaults)
    except OSError as e:
        add("default apps (mimeapps.list) point at existing launchers", [], str(e), unknown=True)

    # 3 Autoruns Tuner catalog
    startup_dir = path("nfua-startup")
    try:
        sys.path.insert(0, startup_dir)
        sys.modules.pop("catalog", None)
        import catalog
        files = {os.path.basename(i.get("file", "")) for i in catalog.ITEMS}
        units = {i.get("unit", "") for i in catalog.ITEMS}
        bad = []
        for a in active_apps:
            if a["kind"] != "resident":
                continue
            bad += ["%s: %s not in the catalog" % (a["id"], n) for n in a["autostart"] if not catalog_has(n, files)]
            if a.get("unit") and a["unit"] not in units:
                bad.append("%s: unit %s not in the catalog" % (a["id"], a["unit"]))
        add("every resident app is in the Autoruns Tuner catalog", bad, "%d catalog entries" % len(catalog.ITEMS))
    except Exception as e:                                   # noqa: another project's file
        add("every resident app is in the Autoruns Tuner catalog", [], "cannot read catalog.py: %s" % e, unknown=True)
    finally:
        if startup_dir in sys.path:
            sys.path.remove(startup_dir)

    # 4 login start files and launchers of the apps
    bad, offp = start_file_findings(active_apps, prof, installed=installed)
    add("login start files and launchers of every app exist", bad, "%d apps" % len(active_apps),
        note=with_opt(profile_note(offp)))

    # 4b N-03 packaged hotkeys check
    if dev(PACKAGED_HOTKEYS_CHECK):
        add(*packaged_hotkeys_check(apps))

    # 5 resident apps are up and agree with their own status
    table = scan()
    rows = [app_status(a, table, installed=installed) for a in active_apps if a["kind"] in ("resident", "theme")]
    bad, offp = resident_findings(active_apps, rows, prof, live_usb=live_usb)
    add("every resident app is running", bad, "%d apps" % len(rows), note=with_opt(profile_note(offp)))

    # 5a N-09 single active polkit agent
    add(*polkit_agents_check(table, active_apps))

    bad, n_proc = resident_env_leaks(active_apps, table)
    add("running residents carry no agent-session variables",
        bad, "%d processes clean" % n_proc)

    # 5b every status command answers valid JSON in under a second
    bad, n = [], 0
    silent_theme, not_following = [], []
    for a in active_apps:
        if "status" not in a or a.get("status_kind", "json") == "exit":
            continue
        n += 1
        t = {}
        own_status(a, t)
        limit = a.get("status_limit", STATUS_LIMIT)
        if t.get("exit") is None:
            bad.append("%s: status command did not finish" % a["id"])
        elif not t["valid_json"]:
            bad.append("%s: answer is not valid JSON (exit code %s)" % (a["id"], t["exit"]))
        elif t["seconds"] >= limit:
            bad.append("%s: took %.2f s (limit %g s)" % (a["id"], t["seconds"], limit))
        th = theme_of(t.get("data"))
        if th is None:
            silent_theme.append(a["id"])
        elif th["follows"] is False:
            not_following.append("%s: %s" % (a["id"], th["text"]))
    none = [a["id"] for a in active_apps if "status" not in a and a["id"] != "shell"]
    add("every app's status command answers valid JSON in under %g s" % STATUS_LIMIT, bad,
        "%d apps%s" % (n, "; no status command: " + ", ".join(none) if none else ""))

    # 5c dark/light: who follows the shell-wide file (notes/theme-mode.md); listed, does not fail
    w = shell_theme()
    found = not_following + (["no theme fields: " + ", ".join(silent_theme)] if silent_theme else [])
    add("apps follow the shell-wide dark/light file (apps %s, shell %s)" % (w["apps"], w["shell"]), found,
        "every app with a status command follows", known="being rolled out app by app (notes/theme-mode.md)")

    # 6 failed user units
    rc, out, err = run(["systemctl", "--user", "list-units", "--state=failed", "--no-legend", "--plain"], timeout=10)
    add("no failed user units", [l.split()[0] for l in out.splitlines() if l.strip()], "none failed", unknown=rc != 0)

    # 6c today's crashes of test processes (systemd-coredump), by project
    start = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    dumps = [d for d in coredumps(start) if not DELIBERATE_CRASH.search(d["cmdline"])]
    tests = [d for d in dumps if crash_project(d["cwd"]) or "/tests/" in d["cmdline"] or d["cmdline"].startswith(("python3 tests/", "python3 -u tests/"))]
    add("no test process crashed today (core dumps; deliberate test crashes left out)",
        ["%s: %s" % (crash_project(d["cwd"]) or "?", crash_text(d)) for d in tests], "none today")

    # 6d no test X server on :1-:99 (LightDM starts its Switch user / Other user greeter on the lowest
    # free number: a hidden test screen on :1 made it fail with "server already running", 2026-11-16)
    low = [x for x in user_x_servers() if 1 <= x["display"] <= 99 and ":%d" % x["display"] not in KEEP_DISPLAYS]
    add("no test X server (Xvfb / Xephyr / Xorg of this user) on displays :1-:99 (LightDM needs them)",
        ["%s pid %d on :%d (%s)" % (x["name"], x["pid"], x["display"], x["argv"][:70]) for x in low],
        "none (test screens use :100 and up)")

    # 1b Settings' keyboard-shortcut overlay (~/.config/nfua/settings/hotkeys.json, replayed at the end of
    # apply-hotkeys.sh): each command it sets is live in xfconf and its program exists. Read-only (--check).
    add(*hotkeys_overlay_check())

    # 1b the library's layout: distro (dist-packages, /usr/libexec/nfua) or this development PC (report only)
    try:
        lname, lbad, ldetail, lnote, layout = library_layout_check(apps)
    except Exception as e:                       # report only: never stops the doctor
        lname, lbad, ldetail, lnote, layout = LAYOUT_CHECK, [], "could not be read: %s: %s" % (type(e).__name__, e), "", None
    add(lname, lbad, ldetail, note=lnote)

    # 1c root-owned helper copies installed by the user's install.py are the current code (never reinstalled here)
    add(*helper_copies_check(layout=layout))

    # 1c'' N-11 compiled ELF binaries match their C/C++ sources (dev PC only)
    if dev(ELF_AGE_CHECK):
        add(*elf_age_check(apps))

    # 1c' gate A's licence rule: every repo has the Unlicense as its root LICENSE (Q2; dev PC only)
    if dev(LICENCE_CHECK):
        name, bad, detail, known, note = licence_files_check(apps)
        add(name, bad, detail, known=known, note=note)

    # 1d the sign-in importer of user environment variables (nfua-sysprop): read-only --check
    for c in sysprop_signin_checks():
        add(*c[:3], known=c[3] if len(c) > 3 else "")

    # 6e root calls of tests this boot (sudo's journal records): nothing beyond the test allow-list
    #    (its allow-list is the test harness's, tools/test-sudo: package nfua-shell-dev; without it: skipped)
    harness = test_harness()
    if harness:
        checks.append({"check": "no test ran a root command beyond the test allow-list this boot (sudo journal)",
                       "ok": True, "unknown": False, "known": "", "found": 0, "skipped": True, "detail": "skipped: " + harness})
        found, known = None, None
    else:
        found, known = root_calls_of_tests()
    if found is not None:
        add("no test ran a root command beyond the test allow-list this boot (sudo journal)", found + known,
            "none", known="%d known incident(s), each checked (KNOWN_ROOT_INCIDENTS)" % len(known) if known and not found else "")
        counts = getattr(root_calls_of_tests, "allowed_counts", {})
        add("allow-listed root calls of tests this boot, per project (information: a profile doing more shows here)",
            ["%s: %s x%d" % (p, k, n) for (p, k), n in sorted(counts.items())], "none",
            known="information, not an error")

    # 11b summary count helper also takes the step's exit status; calls without it, per project (information)
    if dev(COUNT_STATUS_CHECK):
        calls = summary_count_without_status()
        add(COUNT_STATUS_CHECK,
            ["%s: %d call(s): %s" % (proj, len(v), ", ".join(v[:4]) + (" …" if len(v) > 4 else "")) for proj, v in sorted(calls.items())],
            "every call passes the status", known="information: adopted as each suite is updated")

    # 1e the file dialog's portal backend is installed (install.py --status), and the FileChooser line is set
    for c in filedialog_checks():
        add(*c[:3], known=c[3] if len(c) > 3 else "")

    # 6b leftovers of tests (orphaned agents, hidden screens, private buses): listed, never killed
    if test_running():
        add("no leftovers of tests (orphaned ssh-agent, Xvfb, test dbus-daemon / xfconfd older than 30 min)", [], "not judged: a `nfua-shell --test` is running")
    else:
        def args_of(pid):
            try:
                return psutil.Process(pid).cmdline()
            except psutil.Error:
                return None
        left = test_leftovers(user_procs(), time.time(), proc_env, args_of, real_agents())
        add("no leftovers of tests (orphaned ssh-agent, Xvfb, test dbus-daemon / xfconfd older than 30 min)",
            left, "none")

    # 7 local patches
    if dev("check-patches clean"):
        rc, out, err = run([os.path.join(HOME, ".local", "bin", "check-patches")], timeout=120, env=clean_env())
        lines = [l for l in out.splitlines() if l.strip()]
        badp = [" ".join(l.split()[:2]) for l in lines if l.split()[0] not in ("OK", "NOT") and not l.startswith("Run ")]
        add("check-patches clean", badp if rc == 1 else [], "%d patches" % len(lines),
            unknown=rc not in (0, 1) or (rc == 1 and not badp))

    # 8 repos
    if dev("every project repo is clean"):
        bad, n = [], 0
        for d in sorted(os.listdir(ROOT)):
            p = os.path.join(ROOT, d)
            if os.path.isdir(os.path.join(p, ".git")):
                n += 1
                info = git_info(p)
                if info["dirty"] is None:
                    bad.append("%s: git status failed" % d)
                elif info["dirty"]:
                    bad.append("%s: %d uncommitted" % (d, info["dirty"]))
        add("every project repo is clean", bad, "%d repos" % n, unknown=n == 0)

    # 9 no test file goes unnoticed
    if dev("every script under tests/ is run or used by a suite in apps.toml, or listed as not run"):
        bad, n = [], 0
        for d in sorted({a["dir"] for a in apps}):
            files, missing = unlisted_tests([a for a in apps if a["dir"] == d])
            n += files
            bad += ["%s/tests/%s" % (d, f) for f in missing]
        add("every script under tests/ is run or used by a suite in apps.toml, or listed as not run",
            bad, "%d scripts" % n)

    # 10 no test or tool sends keys with xdotool
    if dev("no test or tool file calls `xdotool key` / `xdotool type`"):
        bad, n = [], 0
        for d in sorted({a["dir"] for a in apps}):
            for rel in code_files(os.path.join(ROOT, d)):
                n += 1
                lines = xdotool_key_calls(os.path.join(ROOT, d, rel))
                if lines:
                    bad.append("%s/%s: line%s %s" % (d, rel, "" if len(lines) == 1 else "s",
                                                     ", ".join("%d (%s)" % l for l in lines[:12])
                                                     + (" … %d more" % (len(lines) - 12) if len(lines) > 12 else "")))
        # Dictation pastes FOR the user (ctrl+v / type into the window the user dictates into: the product, not a
        # test or tool) and its paste test records a stand-in xdotool; it moves to the library's key helper in its
        # phase 2b (wave 2). Listed as known until then; any other file still fails the doctor.
        dictate = snapshot.folder_name("nfua-dictate")
        known_xdo = [b for b in bad if b.startswith(dictate + "/dictated.py:") or b.startswith(dictate + "/tests/test_paste.py:")]
        other_xdo = [b for b in bad if b not in known_xdo]
        add("no test or tool file calls `xdotool key` / `xdotool type`", other_xdo or known_xdo, "%d code files" % n,
            known="" if other_xdo else ("Dictation's own paste for the user + its stand-in test; moves to the library's"
                                        " key helper in its 2b (wave 2)" if known_xdo else ""))

    # no test or tool kills by name (by pid only)
    if dev("no test or tool file kills by name with pkill or killall (by pid only)"):
        bad, listed, n = [], [], 0
        for d in repo_dirs():
            for rel in code_files(os.path.join(ROOT, d)):
                n += 1
                for no, word, why in kill_by_name_calls(os.path.join(ROOT, d, rel)):
                    (listed if why else bad).append("%s/%s:%d (%s%s)" % (d, rel, no, word, ": " + why if why else ""))
        exceptions = "%d listed exception%s%s" % (len(listed), "" if len(listed) == 1 else "s",
                                                 ": " + ", ".join(listed) if listed else "")
        add("no test or tool file kills by name with pkill or killall (by pid only)",
            bad + (["listed exceptions, not counted: " + ", ".join(listed)] if bad and listed else []),
            "%d code files in %d repos, %s" % (n, len(repo_dirs()), exceptions))
    if dev("the kill-by-name guard is first in PATH and refuses session-critical names"):
        bad = kill_guard()
        add("the kill-by-name guard is first in PATH and refuses session-critical names", bad,
            "both commands in ~/.local/bin are the guard, it refused `%s` with exit 3" % KILL_GUARD_PROBE)

    # qfiledialog-direct (warning): file dialogs go through nfua_common.qt.filedialog
    if dev("qfiledialog-direct: no shell app opens QFileDialog itself (use nfua_common.qt.filedialog.open / save / folder)"):
        bad, n = qfiledialog_findings(apps)
        add("qfiledialog-direct: no shell app opens QFileDialog itself (use nfua_common.qt.filedialog.open / save / folder)",
            bad, "%d Python files outside tests/" % n,
            known="warning only: the apps switch to nfua_common.qt.filedialog one by one" if bad else "")

    # M3 (resmon fit_test, 2026-11-27): a Qt test whose last statement is sys.exit(...) leaves PyQt's own
    # teardown to run at exit, which segfaults some of the time (exit 139, a core). Report only.
    if dev(QT_EXIT_CHECK):
        name, bad, detail, known = qt_exit_check(apps)
        add(name, bad, detail, known=known)

    # M-49 (Wave B2): a fresh install has password sudo, so `sudo -n` in a GUI action fails at once; changes go
    # through polkit. Every hit is a PROBLEM (the groups of the wave route them through polkit / pkexec).
    if dev(SUDO_CHECK):
        bad, listed, probes, n = sudo_change_findings(apps)
        add(SUDO_CHECK, bad + (["listed exceptions, not counted: " + ", ".join(listed)] if bad and listed else []),
            "%d code files, %d read-only probe%s kept, %d listed exception%s%s" % (
                n, probes, "" if probes == 1 else "s", len(listed), "" if len(listed) == 1 else "s",
                ": " + ", ".join(listed) if listed else ""))

    # the residents' user units: one fixed name each (units.toml), no numbered / old names left
    table = fixed_units.list_units()
    rows = [fixed_units.state(u, table) for u in UNITS]
    bad = ["%s still runs as %s" % (r["name"], ", ".join("%s (%s)" % o for o in r["old"])) for r in rows if r["old"]]
    add("every resident user unit has its one fixed name (units.toml), no old or numbered names", bad,
        "%d units, %d active under the fixed name" % (len(rows), sum(r["state"] == "active" for r in rows)),
        known="residents move one by one (`nfua-shell --restart APP`)" if bad else "")

    # the library every app imports from its live folder
    lib = library_state(apps, installed=installed)
    if lib is None:
        add("the shared library folder is committed and every module of it imports", [], "no library entry in apps.toml")
    else:
        bad = []
        if lib["dirty"]:
            bad.append("uncommitted changes in the package that running apps import: " + ", ".join(lib["dirty"][:8])
                       + (" … %d more" % (len(lib["dirty"]) - 8) if len(lib["dirty"]) > 8 else ""))
        bad += ["%s does not import: %s" % (m, e) for m, e in lib["failed"].items()]
        if lib["error"]:
            bad.append(lib["error"])
        add("the shared library folder is committed and every module of it imports", bad,
            "%s %s at commit %s: %d modules import in %.1f s%s" % (
                " + ".join(lib.get("packages") or ["library"]), lib["version"], lib["commit"], lib["imported"], lib["seconds"],
                "; %d skipped: %s" % (len(lib["skipped"]), ", ".join(lib["skipped"])) if lib["skipped"] else ""),
            unknown=lib["version"] is None and not bad)
        if bad:                                         # say what the apps would get, also when it is broken
            checks[-1]["detail"] += "; apps would get: version %s, commit %s%s (%d modules import in %.1f s, %d fail, %d skipped)" % (
                lib["version"], lib["commit"], " + uncommitted changes" if lib["dirty"] else "",
                lib["imported"], lib["seconds"], len(lib["failed"]), len(lib["skipped"]))

    # 11 idle cost: a resident app with nothing open must not keep waking up
    name, bad, rest, unknown, known = idle_check(idle_wakeups(apps))
    add(name, bad, rest, unknown=unknown, known=known)
    return checks


LIBRARY_PROBE = r"""
import importlib, json, os, pkgutil, sys, time
root, name = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
out = {"version": None, "failed": {}, "skipped": [], "imported": 0}
t0 = time.monotonic()
try:
    pkg = importlib.import_module(name)
    out["version"] = getattr(pkg, "__version__", None)
    names = [m.name for m in pkgutil.walk_packages(pkg.__path__, name + ".", onerror=lambda n: None)]
except BaseException as e:
    out["failed"][name] = "%s: %s" % (type(e).__name__, e)
    names = []
for n in names:
    try:
        importlib.import_module(n)
        out["imported"] += 1
    except BaseException as e:
        text = "%s: %s" % (type(e).__name__, e)
        # a module for a toolkit whose Python binding is not installed is skipped, not failed
        if isinstance(e, ImportError) and getattr(e, "name", None) in ("gi", "PyQt6", "PyQt5", "PySide6"):
            out["skipped"].append(n + " (binding missing)")
        elif isinstance(e, SystemExit):                 # a script that refuses to run outside its test setting
            out["skipped"].append(n + " (a script, exits on import: %s)" % str(e)[:60])
        else:
            out["failed"][n] = text[:200]
out["seconds"] = time.monotonic() - t0
print("\n@@" + json.dumps(out))
"""


LIBRARY_PACKAGES = ("nfua_common",) + tuple(n.replace("-", "_") for n in _legacy_vals("folder", "nfua-common"))


def library_packages(repo):
    """The Python packages the library folder holds (nfua_common plus any compat package listed in
    legacy-names.txt), or the folder name as a module name when neither exists."""
    found = [n for n in LIBRARY_PACKAGES if os.path.isfile(os.path.join(repo, n, "__init__.py"))]
    return found or [os.path.basename(os.path.normpath(repo)).replace("-", "_")]


INSTALLED_LIBRARY_PROBE = ("import importlib.util, os; s = importlib.util.find_spec('nfua_common'); "
                           "print(os.path.dirname(os.path.dirname(s.origin)) if s and s.origin else '')")


def library_state(apps, installed=False):
    """The shared library as the apps would import it now: uncommitted package files, modules
    that fail to import in a fresh python3 (offscreen, no screen), version and commit.
    installed: no git questions (a packaged library has no repo; commit "installed"), and with no
    library folder under <apps> the package a plain python3 imports (dist-packages) is the one checked."""
    lib = next((a for a in apps if a["kind"] == "library"), None)
    if not lib:
        return None
    repo = lib["path"]
    drop_vars = ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS",
                 "NFUA_COMMON") + _legacy_vals("env", "NFUA_COMMON")
    env = {k: v for k, v in clean_env().items() if k not in drop_vars}
    env.update(QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1", GIT_OPTIONAL_LOCKS="0")
    if installed and not any(os.path.isfile(os.path.join(repo, n, "__init__.py")) for n in LIBRARY_PACKAGES):
        rc, out, _ = run(["/usr/bin/python3", "-c", INSTALLED_LIBRARY_PROBE], timeout=15, env=env, cwd="/")
        if rc == 0 and out.strip() and os.path.isdir(out.strip()):
            repo = out.strip()
    if os.path.basename(repo) in LIBRARY_PACKAGES and os.path.isfile(os.path.join(repo, "__init__.py")) \
       and not any(os.path.isfile(os.path.join(repo, n, "__init__.py")) for n in LIBRARY_PACKAGES):
        repo = os.path.dirname(repo)
    names = library_packages(repo)
    state = {"dirty": [], "failed": {}, "skipped": [], "imported": 0, "seconds": 0.0, "version": None, "error": ""}
    if installed:
        state["commit"] = "installed"
    else:
        rc, out, _ = run(["git", "-C", repo, "status", "--short", "--"] + [n + "/" for n in names], env=env)
        if rc == 0:
            state["dirty"] = [l[3:].strip() for l in out.splitlines() if l.strip()]
        else:
            state["error"] = "git status of %s failed" % repo
        rc, out, _ = run(["git", "-C", repo, "rev-parse", "--short", "HEAD"], env=env)
        state["commit"] = out.strip() if rc == 0 else "unknown"
    state["packages"] = names
    for name in names:                       # nfua_common, then the old alias package when it is there
        rc, out, err = run(["/usr/bin/python3", "-c", LIBRARY_PROBE, repo, name], timeout=30, env=env, cwd="/")
        m = re.search(r"^@@(\{.*\})$", out or "", re.M)
        if not m:
            state["error"] = (state["error"] + " " if state["error"] else "") + \
                "the import probe of %s did not finish: %s" % (name, (err or "")[-200:])
            continue
        got = json.loads(m[1])
        state["version"] = state["version"] or got.get("version")
        state["failed"].update(got.get("failed", {}))
        state["skipped"] += got.get("skipped", [])
        state["imported"] += got.get("imported", 0)
        state["seconds"] += got.get("seconds", 0.0)
    if state["seconds"] > 3:
        state["failed"]["(all)"] = "importing every module took %.1f s (limit 3 s)" % state["seconds"]
    return state


IDLE_SECONDS, IDLE_LIMIT, IDLE_TRIES = 10, 5, 3


def user_idle_ms():
    """Milliseconds since the user last touched keyboard or mouse on the session's screen, or
    None.  One read-only question to the X server (screen saver extension); nothing is sent."""
    import ctypes
    env, _source = session_env()
    display = (env or {}).get("DISPLAY") or ":0"
    old = os.environ.get("XAUTHORITY")
    try:
        if (env or {}).get("XAUTHORITY"):
            os.environ["XAUTHORITY"] = env["XAUTHORITY"]
        x11 = ctypes.CDLL("libX11.so.6")
        xss = ctypes.CDLL("libXss.so.1")

        class Info(ctypes.Structure):
            _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                        ("til_or_since", ctypes.c_ulong), ("idle", ctypes.c_ulong), ("eventMask", ctypes.c_ulong)]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        xss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Info)]
        dpy = x11.XOpenDisplay(display.encode())
        if not dpy:
            return None
        try:
            info = Info()
            if not xss.XScreenSaverQueryInfo(dpy, x11.XDefaultRootWindow(dpy), ctypes.byref(info)):
                return None
            return int(info.idle)
        finally:
            x11.XCloseDisplay(dpy)
    except OSError:
        return None
    finally:
        if old is None:
            os.environ.pop("XAUTHORITY", None)
        else:
            os.environ["XAUTHORITY"] = old
# status fields that mean "something of mine is open or working right now"
BUSY_FIELDS = ("visible", "open", "shown", "overlay_open", "editor_open", "countdown", "editing", "menu_open",
               "windows", "jobs")


XCB_THREAD = "QXcbEventQueue"       # Qt's thread that reads the X connection: one wake-up per X event batch


def switches(pid):
    """(voluntary context switches of the main thread, of all threads, of Qt's X event thread or
    None when it has none) or None.  Reads /proc only."""
    def one(path):
        with open(path) as f:
            return int(re.search(r"^voluntary_ctxt_switches:\s+(\d+)", f.read(), re.M)[1])
    try:
        total, xcb = 0, None
        for t in os.listdir("/proc/%d/task" % pid):
            try:
                n = one("/proc/%d/task/%s/status" % (pid, t))
                total += n
                with open("/proc/%d/task/%s/comm" % (pid, t)) as f:
                    if f.read().strip() == XCB_THREAD:
                        xcb = (xcb or 0) + n
            except (OSError, TypeError):
                pass
        return one("/proc/%d/status" % pid), total, xcb
    except (OSError, TypeError):
        return None


class XWatch:
    """Counts property changes on the session's root window and on every window in its client
    list while it runs (titles, states, the active window, the stacking order).  It only
    listens: PropertyChangeMask on those windows, nothing is sent, changed or grabbed."""
    def __init__(self, display=None):
        import ctypes
        self.dpy = None
        env = {"DISPLAY": display} if display else session_env()[0]     # display: a test's private screen
        if not env or not env.get("DISPLAY"):
            return
        old = os.environ.get("XAUTHORITY")
        try:
            if env.get("XAUTHORITY"):
                os.environ["XAUTHORITY"] = env["XAUTHORITY"]
            x = self.x = ctypes.CDLL("libX11.so.6")
            ul, vp = ctypes.c_ulong, ctypes.c_void_p
            x.XOpenDisplay.restype = vp
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = ul
            x.XDefaultRootWindow.argtypes = [vp]
            x.XInternAtom.restype = ul
            x.XInternAtom.argtypes = [vp, ctypes.c_char_p, ctypes.c_int]
            x.XSelectInput.argtypes = [vp, ul, ctypes.c_long]
            x.XPending.argtypes = [vp]
            x.XNextEvent.argtypes = [vp, vp]
            x.XSync.argtypes = [vp, ctypes.c_int]
            x.XCloseDisplay.argtypes = [vp]
            x.XFree.argtypes = [vp]
            x.XGetWindowProperty.argtypes = [vp, ul, ul, ctypes.c_long, ctypes.c_long, ctypes.c_int, ul,
                                             ctypes.POINTER(ul), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ul),
                                             ctypes.POINTER(ul), ctypes.POINTER(vp)]
            # a window may close while we ask for its events: that must not end this program
            self.handler = ctypes.CFUNCTYPE(ctypes.c_int, vp, vp)(lambda _d, _e: 0)
            x.XSetErrorHandler(self.handler)
            dpy = x.XOpenDisplay(env["DISPLAY"].encode())
            if not dpy:
                return
            self.root = x.XDefaultRootWindow(dpy)
            kind, fmt, n, left, data = ul(), ctypes.c_int(), ul(), ul(), vp()
            wins = []
            if x.XGetWindowProperty(dpy, self.root, x.XInternAtom(dpy, b"_NET_CLIENT_LIST", 0), 0, 4096, 0, 0,
                                    ctypes.byref(kind), ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(left),
                                    ctypes.byref(data)) == 0 and data and fmt.value == 32:
                wins = list(ctypes.cast(data, ctypes.POINTER(ul))[:n.value])
                x.XFree(data)
            for w in [self.root] + wins:
                x.XSelectInput(dpy, w, 1 << 22)            # PropertyChangeMask
            x.XSync(dpy, 0)
            self.dpy, self.ctypes = dpy, ctypes
        except OSError:
            self.dpy = None
        finally:
            if old is None:
                os.environ.pop("XAUTHORITY", None)
            else:
                os.environ["XAUTHORITY"] = old

    def stop(self):
        """(changes on the root window, changes on other windows) or None when it could not listen."""
        if not self.dpy:
            return None
        ctypes, x = self.ctypes, self.x
        root = other = 0
        buf = ctypes.create_string_buffer(192)              # an XEvent
        x.XSync(self.dpy, 0)
        while x.XPending(self.dpy) > 0:
            x.XNextEvent(self.dpy, buf)
            if ctypes.c_int.from_buffer(buf, 0).value == 28:    # PropertyNotify
                if ctypes.c_ulong.from_buffer(buf, 32).value == self.root:
                    root += 1
                else:
                    other += 1
        x.XCloseDisplay(self.dpy)
        self.dpy = None
        return root, other


def talks_x(pid):
    """True when the process has the X client library loaded (it reads X events itself), False when not,
    None when its maps cannot be read.  /proc/<pid>/maps only."""
    try:
        with open("/proc/%d/maps" % pid) as f:
            return any("/libxcb.so" in line or "/libX11.so" in line for line in f)
    except OSError:
        return None


def idle_not_judged(r):
    """Why a row was not judged ('' = judged)."""
    if r["judged"]:
        return ""
    if r.get("input_seen") is not None:
        return ("not judged (user active): keyboard or mouse use in all %d windows tried; it reads X input on its "
                "main thread" % r["input_seen"] if r["input_seen"] else
                "not judged (user input could not be read): it reads X input on its main thread")
    return "event-driven, not judged: %s window property changes in every window tried" % (
        "unknown number of" if r["changes"] is None else r["changes"])


def idle_check(rows):
    """(name, problems, the rest as text, unknown, known) of the doctor's idle-cost check for the rows of
    idle_wakeups()."""
    def told(r):
        return "%s: %d of its own in %d s (raw %d on the main thread%s, all threads %d)" % (
            r["id"], r["main"], IDLE_SECONDS, r["raw"],
            ", minus %d %s" % (r["x"], r["how"]) if r["how"] else ", no X events to subtract", r["threads"])
    over = lambda r: r["idle"] and r["judged"] and r["main"] > IDLE_LIMIT
    bad = [told(r) for r in rows if over(r)]
    rest = ", ".join("%s %d (raw %d)%s" % (
        r["id"], r["main"], r["raw"],
        " (not idle: %s)" % r["why"] if not r["idle"] else " (%s)" % idle_not_judged(r) if not r["judged"] else "")
        for r in rows if not over(r))
    active = [r["id"] for r in rows if r.get("input_seen")]
    name = ("idle resident apps wake up at most %d times in %d s of their own (main thread, X events not counted)"
            % (IDLE_LIMIT, IDLE_SECONDS))
    known = "known, the library fix is on its way; %s%s; window property changes meanwhile: %s; at or under the limit: %s" % (
        "measured in a window without keyboard or mouse use" if rows and rows[0]["quiet"] else
        "the user was at the desk in all %d windows (smallest of %d)" % (IDLE_TRIES, IDLE_TRIES),
        "; not judged (user active): %s" % ", ".join(active) if active else "",
        "unknown" if not rows or rows[0]["changes"] is None else rows[0]["changes"], rest or "none")
    return name, bad, rest or "no resident app runs", not rows, known


def busy_fields(app):
    """Which of the app's own status fields say it has something open, as text ('' = idle)."""
    cmd = status_cmd(app)
    if not cmd:
        return ""
    _rc, out, _err = run(argv_of(cmd), timeout=8, env=status_env())
    d = read_json(out)
    if not isinstance(d, dict):
        return ""
    on = [k for k in BUSY_FIELDS if d.get(k) and d.get(k) is not None]
    return ", ".join(on)


# the doctor's clock and sleep (tests put a stand-in clock here)
idle_clock, idle_sleep = time.monotonic, time.sleep


def idle_wakeups(apps, seconds=None):
    """[{"id", "pid", "main", "threads", "idle", "why", ...}] for every running resident app: how often
    its main process (and all its threads) woke up in `seconds`.  The apps are asked for their
    status before and after the window, never during it (the question itself wakes them)."""
    seconds = IDLE_SECONDS if seconds is None else seconds
    table = scan()
    rows = []
    for a in apps:
        if a["kind"] != "resident":
            continue
        live, _tests = find_procs(a, table)
        mains = [p for p in live if p["role"] == "main"]
        if mains:
            rows.append({"id": a["id"], "pid": min(mains, key=lambda p: p["started"])["pid"], "app": a,
                         "why": busy_fields(a)})
    idle_sleep(1.5)                                     # let the status questions settle
    # Keyboard and mouse use wakes every program on the screen, so a window counts as quiet only
    # if the user touched nothing during it: the X server's idle time (screen saver extension,
    # one read-only question after the window) is at least the window's length.  Up to IDLE_TRIES
    # windows; per app the smallest count is kept (the idle cost cannot be higher than that); stop
    # at the first quiet window.
    # X events are not the app's own work: every change of the active window or the stacking
    # order wakes every program that watches the root window (every Qt program does).  Judged
    # number = main-thread wake-ups minus X events: for a Qt app the wake-ups of its X event
    # thread in the same window.  An app that reads X on its main thread (no such thread: a
    # single-threaded C daemon such as edge-grab, a GTK program) cannot be corrected by
    # subtraction, and every pointer move may wake it: it is judged only in quiet windows, and
    # "not judged (user active)" when the user was at the desk in every window tried.  An app
    # marked x_events = "windows" in apps.toml (the GTK taskbar: libwnck re-reads several
    # properties per change, about 5 wake-ups each) is in addition judged only in a window in
    # which no window property changed at all, and shown as "event-driven" otherwise.
    quiet = False
    tries = 0
    for _try in range(IDLE_TRIES):
        tries += 1
        t0 = idle_clock()
        for r in rows:
            r["before"] = switches(r["pid"])
        watch = XWatch()
        idle_sleep(seconds)
        after = {r["id"]: switches(r["pid"]) for r in rows}
        idle_ms = user_idle_ms()                            # after the last reading: covers the whole window
        elapsed_ms = (idle_clock() - t0) * 1000
        calm = idle_ms is not None and idle_ms >= elapsed_ms
        seen = watch.stop()                                 # (root changes, other windows' changes)
        changes = None if seen is None else seen[0] + seen[1]
        for r in rows:
            b, a = r["before"], after[r["id"]]
            if not b or not a:
                continue
            raw, threads = a[0] - b[0], a[1] - b[1]
            if a[2] is not None and b[2] is not None:
                x, how = a[2] - b[2], "X event thread"
            else:
                x, how = 0, ""
            d = {"main": max(0, raw - x), "raw": raw, "threads": threads, "x": x, "how": how, "changes": changes,
                 "judged": True, "input_seen": None}
            if not how:
                if "talks_x" not in r:
                    r["talks_x"] = talks_x(r["pid"]) is not False   # unreadable maps: assume it does
                if r["talks_x"] and not calm:
                    d["judged"] = False                     # woken by the user's input: says nothing about idle cost
                    d["input_seen"] = tries if idle_ms is not None else 0
            if r["app"].get("x_events") == "windows" and changes != 0:
                d["judged"] = False                         # woken by window changes: says nothing about idle cost
            key = lambda v: (not v["judged"], v["main"], v["raw"])
            if "best" not in r or key(d) < key(r["best"]):
                r["best"] = d
            elif not r["best"]["judged"] and r["best"].get("input_seen"):
                r["best"]["input_seen"] = tries             # still no quiet window: count this one too
        if idle_ms is None or calm:
            quiet = calm
            break
    out = []
    for r in rows:
        if "best" not in r:
            continue                                    # it went away meanwhile
        why = r["why"] or busy_fields(r["app"])
        out.append(dict(r["best"], id=r["id"], pid=r["pid"], idle=not why, why=why, quiet=quiet))
    return out


def code_files(repo):
    """Tracked Python and shell files of a project (by ending or first line)."""
    rc, out, _ = run(["git", "-C", repo, "ls-files", "-z"], env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    files = []
    for rel in [f for f in (out or "").split("\0") if f]:
        p = os.path.join(repo, rel)
        if rel.endswith((".py", ".sh")):
            files.append(rel)
        elif "." not in os.path.basename(rel) and os.path.isfile(p) and not os.path.islink(p):
            try:
                with open(p, "rb") as f:
                    if re.match(rb"#!.*\b(python[0-9.]*|bash|sh|dash)\b", f.readline(200)):
                        files.append(rel)
            except OSError:
                pass
    return files


NOT_HELPERS = {"get", "pop", "setdefault", "getattr", "hasattr", "setattr", "check", "print", "add_argument",
               "isinstance", "startswith", "endswith", "join", "format", "replace", "split", "append", "dict"}
XDO_NAME = re.compile(r"xdo", re.I)                 # xdo(...), XDO, xdotool, self.xdo
XDO_WORDS = ("key", "type")                         # keydown / keyup / mouse commands are not meant
XDO_SHELL = re.compile(r"""(?:^|[\s;&|(`'"])(?:\S*/)?(?:xdotool|\$\{?XDO\w*\}?"?)(?=\s)([^|;&\n]*?)\s(key|type)(?=\s|$)""")


def is_python(path):
    if path.endswith(".py"):
        return True
    if path.endswith(".sh"):
        return False
    try:
        with open(path, "rb") as f:
            return b"python" in f.readline(200)
    except OSError:
        return False


def passes_keys(text, helper):
    """Does the helper `helper` hand a "key" / "type" command on to xdotool?
    Defined in this file: yes, unless its body looks at the command word itself (`a[0] == "key"`:
    it sends keys another way, e.g. through nfua_common.testing.keys).  Not defined in this file
    (which uses xdotool): counted, it cannot be told apart."""
    m = re.search(r"^([ \t]*)def %s\(.*$" % re.escape(helper), text, re.M)
    if not m:
        return True
    body = []
    for line in text[m.end():].splitlines()[1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= len(m[1]):
            break
        body.append(line)
    return not re.search(r"""(==|\bin\b)\s*\(?\s*["'](key|type)["']""", "\n".join(body))


def xdotool_key_calls(path):
    """[(line, "key" | "type")] where the file CALLS `xdotool key` / `xdotool type`.
    Comments and docstrings never count.  Python: a call or list whose first words are an
    xdotool name and then "key" / "type" (xdo("key", …), [XDO, "key", …], ["xdotool", "type", …]),
    or a command string "xdotool key …" outside a docstring.  Shell: a command line."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    if "xdo" not in text.lower():
        return []
    hits = []
    if is_python(path):
        import io
        import tokenize
        try:
            toks = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)
                    if t.type not in (tokenize.COMMENT, tokenize.NL)]
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return []
        for i, t in enumerate(toks):
            if t.type != tokenize.STRING:
                continue
            try:
                val = eval(t.string) if not t.string.lstrip("rRbBuU").startswith(("f", "F")) else t.string
            except Exception:
                val = t.string
            if not isinstance(val, str):
                continue
            prev = toks[i - 1] if i else None
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            docstring = (prev is None or prev.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)) \
                and (nxt is None or nxt.type in (tokenize.NEWLINE, tokenize.ENDMARKER))
            more = nxt is not None and nxt.string == ","         # the key / text follows as the next argument
            if val in XDO_WORDS and i >= 2 and prev.string in ("(", ","):
                before = toks[i - 2]
                name = before.type == tokenize.NAME and not keyword.iskeyword(before.string)
                literal = before.type == tokenize.STRING and before.string.strip("'\"").endswith("xdotool")
                if prev.string == "(":
                    # x("key", "Print"): in a file that uses xdotool, a helper whose first word is
                    # the xdotool command (whatever the helper is called)
                    hit = name and more and before.string not in NOT_HELPERS \
                        and passes_keys(text, before.string)
                else:
                    # [XDO, "key", …], sh(XDO, "key", …), ["xdotool", "type", …], xdo(win, "key", …)
                    callee = toks[i - 4] if i >= 4 and toks[i - 3].string == "(" else None
                    hit = literal or (name and XDO_NAME.search(before.string)) or (
                        name and more and callee is not None and callee.type == tokenize.NAME
                        and XDO_NAME.search(callee.string))
                if hit:
                    hits.append((t.start[0], val))
            elif not docstring:
                m = XDO_SHELL.search(val + " ")
                if m and val[m.end():].strip():                 # "xdotool key Return", not a mention of the words
                    hits.append((t.start[0], m[2]))
        return hits
    here = None                                         # shell: skip comments and here-documents' ends
    for no, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"(^|\s)#.*$", "", line) if not re.search(r"""['"][^'"]*#""", line) else line
        if re.match(r"\s*(echo|printf)\b", code):
            continue
        m = XDO_SHELL.search(code)
        if m:
            hits.append((no, m[2]))
    return hits


KILL_WORD = re.compile(r"^(?:\S*/)?(pkill|killall)$")                 # a whole word of a command list
KILL_SHELL = re.compile(r"""(?:^|[;&|({'"]|\b(?:then|do|else|sudo|exec|timeout \S+)\s)\s*(?:\S*/)?(pkill|killall)(?=\s)""")
KILL_MARK = re.compile(r"#\s*kill-by-name:\s*reviewed\b[\s,:-]*(.*)$")


QFD_CALL = re.compile(r"\bQFileDialog\s*\.\s*get\w*\s*\(|\bQFileDialog\s*\(")
QFD_EXEMPT_MARK = re.compile(r"#\s*filedialog:\s*exempt\s*\(.+\)")
QFD_EXEMPT_DIRS = ("nfua-filedialog", "mpv-tester")
QFD_EXEMPT_FILES = ("nfua_common/qt/filedialog.py",)


def qfiledialog_calls(path):
    """[(line no, text)] of direct QFileDialog calls in a Python file, comments stripped (tokenize);
    a line marked `# filedialog: exempt (reason)` is left out."""
    import io
    import tokenize
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return []
    raw = src.splitlines()
    code = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                            tokenize.ENDMARKER):
                continue
            for no in range(tok.start[0], tok.end[0] + 1):
                code.setdefault(no, []).append(tok.string if tok.start[0] == tok.end[0] else "")
    except (tokenize.TokenError, IndentationError, SyntaxError):
        code = {i + 1: [l.split("#", 1)[0]] for i, l in enumerate(raw)}
    out = []
    for no, parts in sorted(code.items()):
        text = " ".join(parts)
        if QFD_CALL.search(text.replace(" . ", ".").replace(" (", "(")) or QFD_CALL.search(text):
            line = raw[no - 1] if no - 1 < len(raw) else ""
            if QFD_EXEMPT_MARK.search(line):
                continue
            out.append((no, line.strip()[:120]))
    return out


def qfiledialog_findings(apps):
    """["<repo>/<file>:<line>: <text>"] over every shell app's *.py outside tests/ (doctor rule qfiledialog-direct)."""
    found, n = [], 0
    exempt_dirs = {snapshot.folder_name(d) for d in QFD_EXEMPT_DIRS} | set(QFD_EXEMPT_DIRS)
    for d in sorted({a["dir"] for a in apps}):
        if d in exempt_dirs or not os.path.isdir(os.path.join(ROOT, d)):
            continue
        for rel in code_files(os.path.join(ROOT, d)):
            if not rel.endswith(".py") and not is_python(os.path.join(ROOT, d, rel)):
                continue
            if rel.startswith("tests/") or "/tests/" in rel or rel.endswith(QFD_EXEMPT_FILES):
                continue
            n += 1
            for no, text in qfiledialog_calls(os.path.join(ROOT, d, rel)):
                found.append("%s/%s:%d: %s" % (d, rel, no, text))
    return found, n


# ---------------------------------------------------------------------------- Qt tests that end in sys.exit
QT_MODULES = ("PyQt5", "PyQt6", "PySide2", "PySide6")
QT_LIB_MODULES = tuple(p + ".qt" for p in LIBRARY_PACKAGES)
# a way out that skips PyQt's teardown: the library's qt_exit / leave, or os._exit itself
QT_SAFE_EXIT = re.compile(r"\bqt_exit\s*\(|\bleave\.(?:leave|shutdown)\s*\(|\bqt\.leave\b|\bos\._exit\s*\(")


def qt_imports(tree):
    """True when a parsed file imports Qt itself (PyQt / PySide, or the library's qt package)."""
    for n in ast.walk(tree):
        names = []
        if isinstance(n, ast.Import):
            names = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module:
            names = [n.module] + (["%s.%s" % (n.module, a.name) for a in n.names] if n.module in LIBRARY_PACKAGES else [])
        for m in names:
            if m.split(".")[0] in QT_MODULES or any(m == x or m.startswith(x + ".") for x in QT_LIB_MODULES):
                return True
    return False


def ends_in_sys_exit(tree):
    """The line of a module's LAST statement when it is `sys.exit(...)` (also as the last statement of a
    closing `if __name__ == "__main__":` block), else None."""
    body = tree.body
    while body:
        last = body[-1]
        if isinstance(last, ast.If) and "__name__" in ast.dump(last.test):
            body = last.body
            continue
        if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call):
            f = last.value.func
            if isinstance(f, ast.Attribute) and f.attr == "exit" and isinstance(f.value, ast.Name) and f.value.id == "sys":
                return last.lineno
        return None
    return None


def qt_exit_text(text):
    """The line of the closing bare sys.exit of a Qt test file's TEXT, or None (no Qt, a safe way out
    anywhere in the file, not Python, or another last statement)."""
    if QT_SAFE_EXIT.search(text):
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    return ends_in_sys_exit(tree) if qt_imports(tree) else None


def qt_exit_findings(apps):
    """(["<repo>/<file>:<line>"], number of Qt test files) over the tracked *.py under every app's tests/."""
    found, n = [], 0
    for d in sorted({a["dir"] for a in apps}):
        repo = os.path.join(ROOT, d)
        if not os.path.isdir(repo):
            continue
        for rel in code_files(repo):
            if not rel.endswith(".py") or not (rel.startswith("tests/") or "/tests/" in rel):
                continue
            try:
                with open(os.path.join(repo, rel), encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            if not re.search(r"PyQt|PySide|\bqt\b", text):
                continue
            try:
                if not qt_imports(ast.parse(text)):
                    continue
            except (SyntaxError, ValueError):
                continue
            n += 1
            line = qt_exit_text(text)
            if line:
                found.append("%s/%s:%d" % (d, rel, line))
    return found, n


def qt_exit_check(apps):
    """(name, problems, ok text, known) of the doctor's report-only Qt exit check: one line per repo."""
    files, n = qt_exit_findings(apps)
    by_repo = {}
    for f in files:
        repo, rel = f.split("/", 1)
        by_repo.setdefault(repo, []).append(rel)
    bad = ["%s (%d): %s" % (d, len(v), ", ".join(v)) for d, v in sorted(by_repo.items())]
    known = ("report only: %d file%s in %d repo%s end in a bare sys.exit; end them with testing.qt_exit(t) "
             "(nfua_common.testing)" % (len(files), "" if len(files) == 1 else "s", len(by_repo),
                                        "" if len(by_repo) == 1 else "s")) if files else ""
    return QT_EXIT_CHECK, bad, "%d Qt test files, each ends through qt_exit / leave" % n, known


# ---------------------------------------------------------------------------- M-49: no `sudo -n` for a change
# On a fresh install (password sudo, no NOPASSWD) every `sudo -n` fails at once: a GUI action that CHANGES the
# system goes through polkit (systemd1 / timedate1 / the app's own io.github.nfuaos.* helper over D-Bus, or
# pkexec with the user's password prompt). Read-only probes may keep `sudo -n` and say "not available".
SUDO_READ_ONLY = {"smartctl", "dmidecode", "journalctl", "dmesg", "cat", "head", "tail", "ls", "stat", "test",
                  "true", "id", "lspci", "lsusb", "lsblk", "blkid", "sensors", "wc", "grep", "readlink", "lshw",
                  "getfacl", "nvidia-smi"}
SUDO_READ_VERBS = {"systemctl": {"status", "show", "is-active", "is-enabled", "is-failed", "list-units",
                                 "list-unit-files", "list-timers", "cat"},
                   "localectl": {"status", "list-locales", "list-keymaps", "list-x11-keymap-layouts"},
                   "timedatectl": {"status", "show"}, "loginctl": {"show-session", "show-user", "list-sessions"},
                   "ufw": {"status"}}
SUDO_MARK = re.compile(r"(?:#|//)\s*sudo:\s*read-only\b[\s,:-]*(.*)$")
# read-only probes whose program word is a variable (folder, file, the word as written, why): listed, not counted
SUDO_LISTED = [("nfua-settings", "storage.py", "exe", "smartctl -n standby health read (exe = the smartctl path)")]
SUDO_N = ("-n", "--non-interactive")
SUDO_STR_CMD = re.compile(r"(?:^|[;&|`]\s*|\$\(\s*)(?:\S*/)?sudo((?:\s+-\S+)*)\s+([^\s;&|)`]+)(?:\s+([^\s;&|)`]+))?")
SUDO_SH_CMD = re.compile(r"(?:^|[;&|(`]|\$\(|\b(?:then|do|else|exec|if|!|timeout\s+\S+)\s)\s*(?:\S*/)?sudo"
                         r"((?:\s+-\S+)*)\s+([^\s;&|)`]+)(?:\s+([^\s;&|)`]+))?")
C_LIT = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
C_SEP = re.compile(r'^(?:\s|,|<<|\{|\}|\(|\)|QStringLiteral|QLatin1String|QStringList|QString|u8|L)*$')


def sudo_scope(folder, rel):
    """Why a file may run sudo at all (tests, installers, root helpers, the live image), or None (app code)."""
    parts = rel.split("/")
    base = parts[-1]
    if "tests" in parts[:-1] or "test" in parts[:-1] or base.startswith("test_") or base.endswith("_test.py") \
            or rel.startswith("tools/test-sudo/"):
        return "test"
    if base.startswith("install") or base in ("setup.py", "build.sh", "stage.sh", "Makefile"):
        return "installer"
    if "libexec" in parts[:-1] or any("helper" in p for p in parts):
        return "root helper"
    if snapshot_name(folder) == "nfua-iso" and rel.startswith("config/"):
        return "live image (the live user has password-less sudo)"
    return None


def snapshot_name(folder):
    try:
        return snapshot.folder_name(folder)
    except Exception:
        return folder


def sudo_verdict(program, verb):
    """None = a read-only probe; else the words shown for a change (or an unknown program: counted)."""
    if program is None:
        return "sudo -n <a program from a variable>"
    name = os.path.basename(program)
    if name in SUDO_READ_ONLY:
        return None
    if name in SUDO_READ_VERBS and verb is not None and verb in SUDO_READ_VERBS[name]:
        return None
    return "sudo -n %s%s" % (name, " " + verb if verb else (" <verb from a variable>" if name in SUDO_READ_VERBS else ""))


def _str_cmd(text):
    """[(program, verb)] of `sudo -n PROGRAM [VERB]` commands in a shell-like string."""
    out = []
    for m in SUDO_STR_CMD.finditer(text):
        # a program word as a command has it ("<a program>" or "%s" is a message / format text)
        if any(o in SUDO_N for o in m[1].split()) and re.match(r"^(?:[\w./+-]+|\$\{?\w+\}?)$", m[2]):
            out.append((m[2], m[3]))
    return out


def sudo_calls(path):
    """[(line, program word or None, verb or None)] where the file RUNS `sudo -n` (or --non-interactive).
    Comments, docstrings and messages never count. Python: a command list / call whose elements are a sudo
    word (the literal or a name like `sudo`, `SUDO`, `self.sudo`), "-n", options, then the program (a
    literal, or None for a variable), or a command string that starts a command with sudo -n. Shell: a
    command line. C / C++: a "sudo" literal followed by "-n" and the program literal (QStringList / <<)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    if "sudo" not in text:
        return []
    if path.endswith((".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp")):
        return _sudo_c(text)
    if is_python(path):
        return _sudo_py(text)
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"(^|\s)#.*$", "", line) if not re.search(r"""['"][^'"]*#""", line) else line
        if re.match(r"\s*(echo|printf|:)\b", code):
            continue
        for m in SUDO_SH_CMD.finditer(code):
            if any(o in SUDO_N for o in m[1].split()):
                prog, verb = m[2].strip("\"'"), (m[3] or "").strip("\"'") or None
                prog = None if prog.startswith("$") else prog
                verb = None if verb is None or verb.startswith("$") else verb
                hits.append((no, prog, verb))
    return hits


def _sudo_py(text):
    import io
    import tokenize
    try:
        raw = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)
               if t.type not in (tokenize.COMMENT, tokenize.NL)]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    toks = []                                   # adjacent string literals are one (implicit concatenation)
    for t in raw:
        if t.type == tokenize.STRING and toks and toks[-1][0] == "S" and toks[-1][4] == "plain":
            k, val, line, s, _kind = toks[-1]
            v = _py_str(t.string)
            toks[-1] = (k, val + v if v is not None and val is not None else None, line, s, "plain")
        elif t.type == tokenize.STRING:
            toks.append(("S", _py_str(t.string), t.start[0], t.string, "plain"))
        elif t.type == tokenize.NAME:
            toks.append(("N", t.string, t.start[0], t.string, ""))
        elif t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
            toks.append(("E", "", t.start[0], "", ""))
        else:
            toks.append(("O", t.string, t.start[0], t.string, ""))
    hits = []
    for i, (k, val, line, _s, _x) in enumerate(toks):
        if k != "S" or val is None:
            continue
        prev = toks[i - 1] if i else ("E", "", 0, "", "")
        nxt = toks[i + 1] if i + 1 < len(toks) else ("E", "", 0, "", "")
        if prev[0] == "E" and nxt[0] == "E":
            continue                                # a docstring / bare string statement
        if val in SUDO_N and prev[1] == "," and i >= 2:
            before = toks[i - 2]
            is_sudo = (before[0] == "S" and before[1] is not None and (before[1] == "sudo" or before[1].endswith("/sudo"))) \
                or (before[0] == "N" and "sudo" in before[1].lower())
            if not is_sudo:
                continue
            elems, j = [], i + 1                    # the elements after "-n": literals or "?" (anything else)
            while j < len(toks) and toks[j][1] == "," and len(elems) < 6:
                e = toks[j + 1] if j + 1 < len(toks) else ("E", "", 0, "", "")
                if e[0] == "S" and e[1] is not None and (j + 2 >= len(toks) or toks[j + 2][1] in (",", "]", ")", "}")):
                    elems.append(e[1])
                    j += 2
                else:
                    elems.append(None)
                    break
            while elems and elems[0] is not None and elems[0].startswith("-"):
                elems.pop(0)
            prog = elems[0] if elems and elems[0] not in ("env",) else None
            verb = elems[1] if prog is not None and len(elems) > 1 else None
            hits.append((line, prog, verb))
            continue
        for prog, verb in _str_cmd(val):
            hits.append((line, None if prog.startswith(("$", "{")) else prog,
                         None if not verb or verb.startswith(("$", "{")) else verb))
    return hits


def _py_str(s):
    body = s.lstrip("rRbBuUfF")
    if s[:len(s) - len(body)].lower().count("f"):
        return None if "sudo" not in s else body.strip("'\"")
    try:
        v = eval(s)
    except Exception:
        return None
    return v if isinstance(v, str) else None


def _strip_c_comments(text):
    """C / C++ text with comments blanked (newlines kept), string literals untouched."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            m = C_LIT.match(text, i)
            j = m.end() if m else i + 1
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, j))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _sudo_c(text):
    code = _strip_c_comments(text)
    lits = [(m.start(), m.end(), m[1]) for m in C_LIT.finditer(code)]
    hits = []
    for idx, (s, e, v) in enumerate(lits):
        if v != "sudo" and not v.endswith("/sudo"):
            continue
        stop = code.find(";", code.find(";", e) + 1)
        stop = len(code) if stop < 0 else stop
        after = [x for x in lits[idx + 1:] if x[0] < stop]
        k = next((n for n, x in enumerate(after) if x[2] in SUDO_N), None)
        if k is None:
            continue
        seq, last = [], after[k][1]
        for x in after[k + 1:]:
            if not C_SEP.match(code[last:x[0]]):
                seq.append(None)
                break
            seq.append(x[2])
            last = x[1]
        while seq and seq[0] is not None and seq[0].startswith("-"):
            seq.pop(0)
        prog = seq[0] if seq else None
        verb = seq[1] if prog is not None and len(seq) > 1 else None
        hits.append((code.count("\n", 0, s) + 1, prog, verb))
    return hits


def sudo_change_findings(apps, root=None, tree_map=None):
    """(problems, listed exceptions, read-only probes, files scanned) over every app folder's code outside
    tests / installers / root helpers: each `sudo -n` that is not a read-only probe."""
    tree_map = tree_map or {}
    bad, listed, probes, n = [], [], 0, 0
    seen = set()
    for a in apps:
        d = a["dir"]
        if d in seen:
            continue
        seen.add(d)
        repo = tree_map.get(d) or (os.path.join(root, d) if root is not None else (a.get("path") or os.path.join(ROOT, d)))
        if not os.path.isdir(repo):
            continue
        rc, out, _ = run(["git", "-C", repo, "ls-files", "-z"], env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        cfiles = [f for f in (out or "").split("\0") if f.endswith((".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"))]
        for rel in code_files(repo) + cfiles:
            if sudo_scope(d, rel):
                continue
            n += 1
            p = os.path.join(repo, rel)
            hits = sudo_calls(p)
            if not hits:
                continue
            lines = open(p, encoding="utf-8", errors="replace").read().splitlines()
            for no, prog, verb in hits:
                what = sudo_verdict(prog, verb)
                if what is None:
                    probes += 1
                    continue
                near = [lines[no - 1] if no - 1 < len(lines) else "", lines[no - 2] if no >= 2 else ""]
                mark = next((m for m in (SUDO_MARK.search(l) for l in near) if m), None)
                entry = next((w for f, r, word, w in SUDO_LISTED
                              if snapshot_name(d) == f and rel == r and any(re.search(r"[\[(,]\s*%s\s*[,\])]" % re.escape(word), l)
                                                                           or re.search(r'"-n"\s*,\s*%s\b' % re.escape(word), l)
                                                                           for l in near[:1])), None)
                where = "%s/%s:%d (%s)" % (d, rel, no, what)
                if mark or entry:
                    listed.append("%s: %s" % (where, (mark[1].strip() if mark else entry) or "reviewed"))
                else:
                    bad.append(where)
    return bad, listed, probes, n


def kill_by_name_calls(path):
    """[(line, "pkill" | "killall", reason or None)] where the file CALLS pkill or killall (never kill
    by name: it reaches every display).  Comments, docstrings and words inside a message do not count.  Python: a command list or call with the word as an
    element (["pkill", "-f", …]) or a command string that starts a command with it.  Shell: a
    command line (also inside a trap or `sh -c` string).  reason: the text of the marker
    `# kill-by-name: reviewed <why>` on the same line or the line above = a listed exception."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    if not re.search(r"pkill|killall", text):
        return []
    lines = text.splitlines()

    def marked(no):
        for l in (lines[no - 1], lines[no - 2] if no >= 2 else ""):
            m = KILL_MARK.search(l)
            if m:
                return m[1].strip() or "reviewed"
        return None
    hits = []
    if is_python(path):
        import io
        import tokenize
        try:
            toks = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)
                    if t.type not in (tokenize.COMMENT, tokenize.NL)]
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return []
        for i, t in enumerate(toks):
            if t.type != tokenize.STRING:
                continue
            try:
                val = eval(t.string) if not t.string.lstrip("rRbBuU").startswith(("f", "F")) else t.string[2:-1]
            except Exception:
                val = t.string
            if not isinstance(val, str):
                continue
            prev = toks[i - 1] if i else None
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            docstring = (prev is None or prev.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)) \
                and (nxt is None or nxt.type in (tokenize.NEWLINE, tokenize.ENDMARKER))
            if docstring:
                continue
            m = KILL_WORD.match(val)
            if m and prev is not None and prev.string in ("[", "(", ",") and nxt is not None and nxt.string == ",":
                hits.append((t.start[0], m[1], marked(t.start[0])))
                continue
            m = KILL_SHELL.search(val + " ")
            if m and val[m.end():].strip():
                hits.append((t.start[0], m[1], marked(t.start[0])))
        return hits
    for no, line in enumerate(lines, 1):
        code = re.sub(r"(^|\s)#.*$", "", line) if not re.search(r"""['"][^'"]*#""", line) else line
        if re.match(r"\s*(echo|printf)\b", code):
            continue
        m = KILL_SHELL.search(code + " ")
        if m:
            hits.append((no, m[1], marked(no)))
    return hits


def repo_dirs():
    """Every folder of <apps> that is a git repo (the kill-by-name rule holds for all of them)."""
    return sorted(d for d in os.listdir(ROOT) if os.path.isdir(os.path.join(ROOT, d, ".git"))
                  and not os.path.islink(os.path.join(ROOT, d)))


KILL_GUARD_PROBE = "^xfce4-session"


def kill_guard():
    """Problems with the guard in front of pkill / killall (~/.local/bin/pkill, killall a link to it)."""
    bad = []
    guard = os.path.join(HOME, ".local", "bin", "pkill")
    for name in ("p" "kill", "kill" "all"):          # written apart: this file is scanned too
        mine = os.path.join(HOME, ".local", "bin", name)
        first = shutil.which(name)
        if not (os.path.isfile(mine) and os.access(mine, os.X_OK)):
            bad.append("%s is missing or not executable" % mine.replace(HOME, "~"))
        elif os.path.realpath(mine) != os.path.realpath(guard):
            bad.append("%s is not the guard" % mine.replace(HOME, "~"))
        elif first is None or os.path.realpath(first) != os.path.realpath(guard) \
                or os.path.dirname(first) != os.path.dirname(mine):
            bad.append("`%s` in PATH is %s, not the guard" % (name, first))
        else:
            # asked the way an agent session would ask; the real program is replaced by `true`
            # and HOME by an empty folder (no line in the real kill-guard.log)
            tmp = tempfile.mkdtemp(prefix="nfua-sh-guard-")
            marker_env = {(p + ("1" if p.endswith("_") else "CODE")): "1" for p in AGENT_ENV_PREFIXES}
            try:
                rc, _, err = run([mine, "-9", "-f", KILL_GUARD_PROBE], timeout=5, env=dict(
                    clean_env(), KILL_GUARD_REAL="/bin/true", HOME=tmp, KILL_BY_NAME_REAL="", **marker_env))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if rc != 3:
                bad.append("%s did not refuse a session-critical name (exit %s, not 3)" % (name, rc))
    return bad


TEST_FILE = re.compile(r"^(test_.+\.py|.+_test\.[A-Za-z0-9]+)$")
SCRIPT_WORD = re.compile(r"[\w./*?\[\]${}~-]+\.(?:py|sh)\b")


def test_scripts(root):
    """Scripts under tests/ of a project, as paths relative to tests/: every tracked file there
    (any depth) that ends in .py / .sh or is executable.  Untracked files only when the folder
    is no git repo."""
    tests = os.path.join(root, "tests")
    rc, out, _ = run(["git", "-C", root, "ls-files", "-z", "--", "tests"], env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if rc == 0 and out:
        rels = [f[len("tests/"):] for f in out.split("\0") if f.startswith("tests/")]
    else:
        rels = []
        for d, dirs, files in os.walk(tests):
            dirs[:] = [x for x in dirs if x != "__pycache__" and not x.startswith(".")]
            rels += [os.path.relpath(os.path.join(d, f), tests) for f in files]
    found = []
    for rel in sorted(rels):
        p = os.path.join(tests, rel)
        if os.path.isfile(p) and not os.path.islink(p) and "__pycache__" not in rel \
                and (rel.endswith((".py", ".sh")) or os.access(p, os.X_OK)):
            found.append(rel)
    return found


NOT_RUN_HEADER = re.compile(r"""^\s*(#+|//|r?\"\"\"|\'\'\')?\s*([\w-]+[ ,:]+){0,3}(not run\b|not a test\b)""", re.I)


def not_run_header(path):
    """A script that says in its first 10 lines that it is not a test ("Not run by `nfua-shell
    --test`: a benchmark", "Not a test: a picture tool", "NOT A TEST") counts as listed."""
    try:
        with open(path, errors="replace") as f:
            head = [next(f, "") for _ in range(10)]
    except OSError:
        return False
    return any(NOT_RUN_HEADER.search(l) for l in head)


def unlisted_tests(entries):
    """(number of scripts under tests/, [those no suite reaches and no `not_run` names]) for the
    apps.toml entries of one project folder.  A script is reached when a suite's command names
    it, or a script reached that way names it: by file name (run, sourced, or as an argument),
    by a pattern like test_*.py, or, for Python, by its module name (`import drive`,
    `from drive import`, `-m drive`).  A name built from a variable counts as a pattern
    (`tests/${t}_inner.py`).  `not_run` names a file by its name or its path under tests/, or the
    file says so in its header (not_run_header); the scripts such a file uses are covered with it."""
    import fnmatch
    root = entries[0]["path"]
    tests = os.path.join(root, "tests")
    found = test_scripts(root)
    if not found:
        return 0, []
    texts = [t["cmd"] for a in entries for t in a["test"]]
    # a runner given a script's bare name as an argument ("tests/gui.sh stress_process") runs it
    cmd_words = {w for c in texts for w in re.findall(r"[\w.-]+", c)}
    listed = {n["file"] for a in entries for n in a.get("not_run", [])}
    listed |= {rel for rel in found if not_run_header(os.path.join(tests, rel))}
    # a script listed as not run brings its own helpers with it (xfdesktop_test.sh -> xfdesktop_inner.sh)
    texts += ["tests/" + f if "/" in f or os.path.isfile(os.path.join(tests, f)) else f for f in sorted(listed)]
    seen, i = set(), 0
    while i < len(texts):                               # follow the scripts the commands start
        for w in SCRIPT_WORD.findall(texts[i]):
            base = os.path.basename(w)
            rel = re.sub(r"^(~/|\$\{?\w+\}?/|\./)+", "", w)        # "$HERE/tests/inner/x.sh" -> tests/inner/x.sh
            for p in (os.path.join(root, rel), os.path.join(tests, rel), os.path.join(tests, base),
                      os.path.join(root, base)):
                if p not in seen and os.path.isfile(p):
                    seen.add(p)
                    try:
                        with open(p, errors="replace") as f:
                            texts.append(f.read())
                    except OSError:
                        pass
        i += 1

    def named(rel, text, patterns):
        base = os.path.basename(rel)
        if re.search(r"(?<![\w.-])%s(?![\w])" % re.escape(base), text) or any(fnmatch.fnmatch(base, pat) for pat in patterns):
            return True
        stem, ext = os.path.splitext(base)
        if ext != ".py" and ext:
            return False
        if ext == ".py" and stem in cmd_words:
            return True
        if TEST_FILE.match(base) and re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(stem), text):
            return True                                 # test modules: also in a list of names
        return bool(re.search(r"(?:\bimport\s+(?:[\w.]+\s*,\s*)*|\bfrom\s+(?:[\w.]+\.)?|-m\s+(?:[\w.]+\.)?|import_module\([\"\'](?:[\w.]+\.)?)%s\b"
                              % re.escape(stem), text))
    reached = set()
    while True:                                         # a helper reached by a helper is reached too
        everything = "\n".join(texts)
        patterns = {os.path.basename(w) for w in SCRIPT_WORD.findall(everything) if any(c in w for c in "*?[")}
        # a name built from a variable is a pattern too: "tests/${t}_inner.py" -> *_inner.py, s_$1.py -> s_*.py
        built = {re.sub(r"\$\{?\w+\}?", "*", os.path.basename(w)) for w in SCRIPT_WORD.findall(everything)
                 if "$" in os.path.basename(w)}
        patterns |= {b for b in built if len(b.replace("*", "")) > 4}       # not a bare *.py
        new = [rel for rel in found if rel not in reached and named(rel, everything, patterns)]
        if not new:
            break
        for rel in new:
            reached.add(rel)
            p = os.path.join(tests, rel)
            if p not in seen:
                seen.add(p)
                try:
                    with open(p, errors="replace") as f:
                        texts.append(f.read())
                except OSError:
                    pass
    missing = [rel for rel in found if rel not in reached and rel not in listed and os.path.basename(rel) not in listed]
    return len(found), missing


def cmd_doctor(apps, args):
    installed = bool(getattr(args, "installed", False)) or installed_system()
    checks = doctor_checks(apps, installed=installed)
    if args.json:
        print(json.dumps(checks, indent=1))
    else:
        if installed:
            print("installed system: %d checks for a development PC are skipped (repos, tests/, code checks)"
                  % sum(1 for c in checks if c.get("skipped")))
        for c in checks:
            if c.get("skipped"):
                print("%-8s %s" % ("SKIPPED", c["check"]))
                continue
            word = "UNKNOWN" if c["unknown"] else "KNOWN" if c.get("known") else "OK" if c["ok"] else "PROBLEM"
            print("%-8s %s" % (word, c["check"]))
            detail = c["detail"]
            if c.get("known"):
                print("         (%s; listed, not counted as a problem)" % c["known"])
            if c.get("note"):
                print("         (%s)" % c["note"])
            if c["ok"] and not c.get("known"):
                print("         %s" % detail)
            else:
                for part in detail.split("; "):
                    print("         - %s" % part)
        bad = [c for c in checks if not c["ok"]]
        known = [c for c in checks if c.get("known")]
        if known:
            print("\n%d known finding%s in %d check%s (not counted)" % (
                sum(c["found"] for c in known), "" if sum(c["found"] for c in known) == 1 else "s",
                len(known), "" if len(known) == 1 else "s"), end="")
        skipped = sum(1 for c in checks if c.get("skipped"))
        print("\n%d checks, %d with problems%s%s" % (len(checks) - skipped, len([c for c in bad if not c["unknown"]]),
                                                    ", %d could not be checked" % len([c for c in bad if c["unknown"]])
                                                    if any(c["unknown"] for c in bad) else "",
                                                    ", %d skipped (development PC only)" % skipped if skipped else ""))
    return 1 if any(not c["ok"] for c in checks) else 0


# ---------------------------------------------------------------------------- main
def prog_name(argv0=None):
    """Old alias command name from legacy-names.txt when called by it, else "nfua-shell"."""
    base = os.path.basename(argv0 or sys.argv[0])
    for old in _legacy_vals("command", "nfua-shell"):
        if base.startswith(old):
            return old
    return "nfua-shell"


def usage_text(argv0=None):
    text = __doc__.strip()
    name = prog_name(argv0)
    if name != "nfua-shell":
        text = "(%s is the old name of nfua-shell; both run the same code)\n\n" % name + text
    return text

class Args:
    pass


def main(argv):
    modes = {"--status": cmd_status, "--restart": cmd_restart, "--test": cmd_test, "--doctor": cmd_doctor,
             "--brand-check": cmd_brand, "--copyright": cmd_copyright, "--units": cmd_units}
    flags = {"--json": "json", "--dry-run": "dry_run", "--slow": "slow", "--force": "force", "--list": "list",
             "--committed": "committed", "--live-tree": "live_tree", "--orphans": "orphans",
             "--all": "all", "--detail": "detail", "--release": "release", "--installed": "installed",
             "--shipped": "shipped", "--no-static-gate": "no_static_gate"}
    args = Args()
    for v in flags.values():
        setattr(args, v, False)
    args.names, mode = [], None
    args.tree = None
    args.jobs = None
    args.wait = None
    argv = list(argv)
    for i, a in reversed(list(enumerate(argv))):  # --wait [MAX_MIN] / --wait=MAX_MIN / --no-wait
        if a == "--no-wait":
            args.wait = 0
            del argv[i]
        elif a == "--wait":
            if i + 1 < len(argv) and argv[i + 1].isdigit():
                args.wait = int(argv[i + 1])
                del argv[i:i + 2]
            else:
                args.wait = WAIT_DEFAULT
                del argv[i]
        elif a.startswith("--wait="):
            if not a.split("=", 1)[1].isdigit():
                sys.exit("--wait takes minutes: --wait 90")
            args.wait = int(a.split("=", 1)[1])
            del argv[i]
    if args.wait is None:                       # a chat's call (no terminal) waits in line; a person gets the refusal
        try:
            args.wait = 0 if sys.stdin.isatty() else WAIT_DEFAULT
        except (AttributeError, ValueError):
            args.wait = WAIT_DEFAULT
    while "--jobs" in argv:                     # --jobs N: suites of this run at once
        i = argv.index("--jobs")
        if i + 1 >= len(argv) or not argv[i + 1].isdigit() or int(argv[i + 1]) < 1:
            sys.exit("--jobs needs a number from 1 up: --jobs 6")
        args.jobs = int(argv[i + 1])
        del argv[i:i + 2]
    for a in list(argv):
        if a.startswith("--jobs="):
            if not a.split("=", 1)[1].isdigit() or int(a.split("=", 1)[1]) < 1:
                sys.exit("--jobs needs a number from 1 up: --jobs 6")
            args.jobs = int(a.split("=", 1)[1])
            argv.remove(a)
    args.write = None
    while "--write" in argv:                    # --copyright APP --write PATH
        i = argv.index("--write")
        if i + 1 >= len(argv):
            sys.exit("--write needs a path: --write debian/copyright")
        args.write = argv[i + 1]
        del argv[i:i + 2]
    args.profile = None
    while "--profile" in argv:                  # --profile NAME
        i = argv.index("--profile")
        if i + 1 >= len(argv):
            sys.exit("--profile needs a name: %s or all" % "|".join(profiles.PROFILES if profiles else ("vm", "laptop", "small", "intel", "amd")))
        args.profile = argv[i + 1]
        del argv[i:i + 2]
    for a in list(argv):
        if a.startswith("--profile="):
            args.profile = a.split("=", 1)[1]
            argv.remove(a)
    if args.profile:
        if profiles is None:
            sys.exit("--profile: %s" % test_harness())
        profiles.variants(args.profile)          # unknown names end here
    args.trees = []
    i = 0
    while i < len(argv):                        # --tree PATH, repeatable: one worktree per repo
        if argv[i] == "--tree":
            if i + 1 >= len(argv):
                sys.exit("--tree needs a path: --tree <apps>/<app>-dev")
            args.trees.append(argv[i + 1])
            del argv[i:i + 2]
        elif argv[i].startswith("--tree="):
            args.trees.append(argv[i].split("=", 1)[1])
            del argv[i]
        else:
            i += 1
    args.tree = args.trees[-1] if args.trees else None
    for a in argv:
        if a in ("-h", "--help"):
            print(usage_text())
            return 0
        if a in modes:
            if mode:
                sys.exit("one of --status --restart --test --doctor --brand-check --copyright --units at a time")
            mode = a
        elif a in flags:
            setattr(args, flags[a], True)
        elif a.startswith("-"):
            sys.exit("unknown option %s (see --help)" % a)
        else:
            args.names.append(a)
    apps = load_apps()
    if mode is None:
        if args.list:
            for a in apps:
                print("%-20s %-9s %s" % (a["id"], a["kind"], a["name"]))
            return 0
        print(usage_text())
        return 2
    return modes[mode](apps, args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Stopped as e:
        print("stopped by %s: its suites were stopped" % e, file=sys.stderr)
        sys.exit(143)
    except KeyboardInterrupt:
        sys.exit(130)
