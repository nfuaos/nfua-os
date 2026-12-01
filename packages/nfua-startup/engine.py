"""NFUA Startup back end: inventory, state on disk, saved choices, applying, login check.

No Qt here: the login check (`run.py --check`) imports only this module.

Safety rules kept by every function:
  * autostart files are never deleted: off = Hidden=true in place, or moved to the stash;
  * every file is copied to backups/<time>/ before it is changed (and once to originals/);
  * processes are only stopped by their project's own quit command, their autostart unit,
    or by exact command line (argv) match; never by name;
  * when HOME is not the real home (tests), external commands only run from
    $NFUA_STARTUP_FAKE_BIN, so a test can never touch the real session.
"""

import contextlib
import fcntl
import functools
import itertools
import json
import os
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time

import wire  # noqa: F401  (finds the library)
import catalog
import inifile
from nfua_common import automation
from nfua_common import config as libconfig
from nfua_common import paths as libpaths

APP_ID = "startup"              # ~/.config/nfua/startup, ~/.local/share/nfua/startup, ~/.cache/nfua/startup
OLD_NAME = "autorunstuner"      # the app's folder name before the rename: read until migrated


DE = ("Desktop Entry",)
SESSION_CONFIG_DIR = "/etc/xdg/xdg-nfua"      # the NFUA session's system config folder (its autostart entries)
INTERPRETERS = {"python3", "python", "bash", "sh", "dash"}


# ======================================================================================= paths

SHELLS = ("sh", "bash", "env", "dbus-send")


def entry_programs(text):
    """The programs a system autostart entry starts: [TryExec] or [argv[0]]; for a shell line
    (sh -c "systemctl --user start x || exec /usr/lib/.../x") the absolute paths it execs.
    [] = can't tell (the row is kept)."""
    g = inifile.groups(text).get(DE, {})
    prog = (g.get("TryExec") or "").strip()
    if prog:
        return [prog]
    argv = parse_exec(text)
    if not argv:
        return []
    if os.path.basename(argv[0]) not in SHELLS:
        return [argv[0]]
    if os.path.basename(argv[0]) in ("sh", "bash") and len(argv) > 2 and argv[1] == "-c":
        return re.findall(r"(?:^|[;&|(]\s*|\bexec\s+)(/[^\s;&|)'\"]+)", argv[2])
    return []


def asks_first(it, on, live):
    """What the window's Save dialog would show before this change (empty = it saves without asking):
    turning off an essential or `confirm` item, an item with a `warn` text, turning on one with
    `warn_on`, and every live change.  run.py --set and --profile refuse these without --yes."""
    lines = []
    if not on and (it.get("essential") or it.get("confirm")):
        lines.append(it["confirm"] if isinstance(it.get("confirm"), str) and it["confirm"]
                     else f"{it['name']} is marked essential.")
    if not on and it.get("warn"):
        lines.append(it["warn"])
    if on and it.get("warn_on"):
        lines.append(it["warn_on"])
    if live:
        lines.append("Applies now (starts or stops it)" +
                     (" and closes its open windows." if not on and it.get("closes_windows") else "."))
    return lines


class NoSuchItem(KeyError):
    """item() / apply() on an id that is unknown or whose program is gone."""

    def __init__(self, iid, message):
        super().__init__(iid)
        self.iid = iid
        self.message = message

    def __str__(self):
        return self.message

class Paths:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.home = env.get("HOME") or os.path.expanduser("~")
        self.config = env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")
        self.data = env.get("XDG_DATA_HOME") or os.path.join(self.home, ".local", "share")
        self.cache = env.get("XDG_CACHE_HOME") or os.path.join(self.home, ".cache")
        self.sysroot = env.get("NFUA_STARTUP_SYSROOT", "/")
        # the folder holding the shell apps: this app's own folder's parent (works for any user,
        # home and checkout), or NFUA_STARTUP_PROJECTS (the tests' fake home)
        self.projects = env.get("NFUA_STARTUP_PROJECTS") or \
            os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        self.env = env
        self.migrated = {}
        self.settle(migrate=False)
        self.autostart = os.path.join(self.config, "autostart")
        # the system autostart folders (packaged entries, M3): $XDG_CONFIG_DIRS/autostart in order,
        # with the NFUA session's own folder first when the variable does not name it (NFUA Startup
        # also runs from the sign-in step before the session sets it, and in another session)
        dirs = [d for d in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d.startswith("/")]
        if SESSION_CONFIG_DIR not in [os.path.normpath(d) for d in dirs]:
            dirs.insert(0, SESSION_CONFIG_DIR)
        self.config_dirs = []
        for d in dirs:
            d = os.path.normpath(d)
            if d not in self.config_dirs:
                self.config_dirs.append(d)
        self.shortcuts = os.path.join(self.config, "kglobalshortcutsrc")
        self.fake_bin = env.get("NFUA_STARTUP_FAKE_BIN")
        # the running desktop (XFCE, ...): decides which
        # autostart entries apply here (OnlyShowIn / NotShowIn)
        self.desktops = [d for d in env.get("XDG_CURRENT_DESKTOP", "").upper().split(":") if d]
        self.desktop = self.desktops[0] if self.desktops else ""
        self.renames = catalog.rename_table()

    def own_dirs(self, kind):
        """(new, old) folder of KIND ("config", "data", "cache"): ~/.config/nfua/startup (the
        library's place) and the folder of the name before the rename."""
        base = {"config": self.config, "data": self.data, "cache": self.cache}[kind]
        return libpaths.app_dir(kind, APP_ID, environ=self.env), os.path.join(base, OLD_NAME)

    def settle(self, migrate):
        """Pick the app's own folders. MIGRATE (a writing engine): copy each old folder to the new
        place once (nfua_common.paths.migrate: copies, never deletes; install.sh renames the old
        one afterwards). Without it (read-only) an old folder is read where it is until the new one
        exists. A failed copy keeps the old folder in use (the next start tries again)."""
        use = {}
        for kind in ("config", "data", "cache"):
            new, old = self.own_dirs(kind)
            if migrate:
                try:
                    r = libpaths.migrate(APP_ID, old, kind, environ=self.env)
                    if r.get("done"):
                        self.migrated[kind] = old
                except OSError:
                    pass
            use[kind] = new if os.path.lexists(new) or not os.path.isdir(old) else old
        self.app_config = use["config"]
        self.config_file = os.path.join(self.app_config, "config.json")
        self.app_data = use["data"]
        self.stash = os.path.join(self.app_data, "stash")
        self.backups = os.path.join(self.app_data, "backups")
        self.originals = os.path.join(self.app_data, "originals")
        self.costs_file = os.path.join(use["cache"], "costs.json")

    def expand(self, s):
        if "{projects}/" in s:
            # an app folder that may carry its new name already (rename waves): the one that exists
            s = re.sub(r"\{projects\}/([^/\s\"']+)(/[^/\s\"']+)?", self._project_path, s)
        if "{home}/.local/bin/" in s:
            # a command named after an app (old name → nfua-taskmgr): the one that exists
            s = re.sub(r"\{home\}/\.local/bin/([^/\s\"']+)", lambda m: "{home}/.local/bin/" + self.bin_name(m.group(1)), s)
        return s.replace("{config}", self.config).replace("{projects}", self.projects).replace("{home}", self.home)

    def bin_name(self, name):
        """NAME's command name in ~/.local/bin: the new name if it exists, else the first old one that
        does, else NAME as written."""
        d = os.path.join(self.home, ".local", "bin")
        for n in catalog.name_variants(name, self.renames):
            if os.path.lexists(os.path.join(d, n)):
                return n
        return name

    def argv0_variants(self, a0):
        """Every name argv[0] may have during the rename waves, new first: each path part (an app
        folder, a command) through the rename table; a bare name too."""
        parts = a0.split("/")
        opts = [catalog.name_variants(x, self.renames) if x else [x] for x in parts]
        out = []
        for combo in itertools.product(*opts):
            v = "/".join(combo)
            if v not in out:
                out.append(v)
        return out

    def _project_path(self, m):
        """{projects}/<app folder>[/<file>]: the folder, and a file named after the app inside it
        (nfua-startmenu.py or its old name), under the name that exists, new first."""
        folder = self.app_folder(m.group(1))
        out = "{projects}/" + folder
        if m.group(2):
            f = m.group(2)[1:]
            for n in catalog.name_variants(f, self.renames):
                if os.path.lexists(os.path.join(self.projects, folder, n)):
                    f = n
                    break
            out += "/" + f
        return out

    def app_folder(self, name):
        """NAME's folder name under {projects}: the new name if that folder exists, else the first
        old one that does, else NAME as written."""
        for n in catalog.name_variants(name, self.renames):
            if os.path.isdir(os.path.join(self.projects, n)):
                return n
        return name

    def autostart_file(self, path):
        """An autostart file named after an app: the new name if that file exists, else the first
        old one that does, else the new name (where the app will write it).  Returns (path, all names)."""
        d, n = os.path.split(path)
        names = catalog.name_variants(n, self.renames)
        for v in names:
            if os.path.lexists(os.path.join(d, v)):
                return os.path.join(d, v), names
        return os.path.join(d, names[0]), names

    def sys(self, path):
        return os.path.join(self.sysroot, path.lstrip("/"))

    def system_autostart(self, names):
        """The packaged autostart entry for one of NAMES (file names, first wins): the first
        $XDG_CONFIG_DIRS/autostart/<name> that exists (the order xfce4-session reads them in), as
        a path under the system root; None when no system folder has one."""
        for d in self.config_dirs:
            for n in names:
                p = self.sys(os.path.join(d, "autostart", n))
                if os.path.isfile(p):
                    return p
        return None

    def packaged_command(self, path):
        """A command the catalog names in ~/.local/bin (a development PC's user install) that is
        not there, but is a package's /usr/bin command (the same name or nfua-<name>): (the /usr/bin
        command, the script it runs: the target of a package wrapper `exec /usr/bin/python3 SCRIPT`,
        else the command itself). None when it is in ~/.local/bin or not packaged either."""
        d, n = os.path.split(path)
        if os.path.realpath(d) != os.path.realpath(os.path.join(self.home, ".local", "bin")) or os.path.lexists(path):
            return None
        names = catalog.name_variants(n, self.renames)
        names += ["nfua-" + v for v in names if not v.startswith("nfua-")]
        for v in names:
            cmd = "/usr/bin/" + v
            real = self.sys(cmd)
            if not os.path.isfile(real):
                continue
            text = read(real) or ""
            m = re.match(r'#!/bin/sh\nexec /usr/bin/python3 (/\S+) "\$@"\n?$', text)
            return cmd, (m.group(1) if m else cmd)
        return None


def _real_home():
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None


# ===================================================================================== commands
class Runner:
    """Runs external commands without automation-session markers, logs every call."""

    def __init__(self, paths, readonly=False):
        self.paths = paths
        self.log = []
        self.probe_only = False
        sandboxed = os.path.realpath(paths.home) != os.path.realpath(_real_home() or "/")
        if (sandboxed or os.environ.get("NFUA_STARTUP_SANDBOX")) and not (paths.fake_bin and os.environ.get("NFUA_STARTUP_SANDBOX")):
            if not (readonly and sandboxed and not paths.fake_bin and not os.environ.get("NFUA_STARTUP_SANDBOX")):
                raise RuntimeError("sandbox needs both NFUA_STARTUP_FAKE_BIN and NFUA_STARTUP_SANDBOX (tests only)")
            # a read-only engine on a throwaway HOME (the tests' real-inventory check): it may only
            # read the real units' state, nothing else runs
            self.probe_only = True

    def env(self):
        return {k: v for k, v in os.environ.items() if not automation.is_marker(k)}

    def resolve(self, prog):
        if self.paths.fake_bin:
            p = os.path.join(self.paths.fake_bin, os.path.basename(prog))
            if not os.access(p, os.X_OK):
                raise RuntimeError(f"test sandbox: no fake {os.path.basename(prog)} in NFUA_STARTUP_FAKE_BIN")
            return p
        if prog in ("python3", "python"):     # never a planted python from the cwd's PATH
            return "/usr/bin/python3"
        return shutil.which(prog) or prog

    def run(self, argv, timeout=15, check=False):
        argv = [str(a) for a in argv]
        if self.probe_only and not (argv[0] == "systemctl" and "show" in argv[1:3]):
            raise RuntimeError(f"read-only probe on a throwaway HOME: refusing {' '.join(argv[:3])}")
        real = [self.resolve(argv[0])] + argv[1:]
        t0 = time.monotonic()
        try:
            r = subprocess.run(real, env=self.env(), stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=timeout, start_new_session=True)
            rc, out, err = r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            rc, out, err = -1, "", "timed out"
        except OSError as e:
            rc, out, err = -1, "", str(e)
        self.log.append(dict(argv=argv, rc=rc, ms=round((time.monotonic() - t0) * 1000), err=err.strip()[:300]))
        if check and rc != 0:
            raise RuntimeError(f"{' '.join(argv)} failed: {err.strip()[:200]}")
        return rc, out


# ================================================================================== processes
def _strip_interp(argv):
    if len(argv) > 1:
        b = os.path.basename(argv[0])
        if b in INTERPRETERS or re.match(r"python3(\.\d+)?$", b):
            argv = argv[1:]
            while argv and argv[0] in ("-u", "-I", "-s", "-E", "-B", "-S"):
                argv = argv[1:]
    return argv


def norm_argv(argv):
    """Interpreter dropped; argv[0] compared by basename when the Exec had no path."""
    return list(_strip_interp(list(argv)))


@functools.lru_cache(maxsize=4096)
def _real(p):
    """realpath, once per path per run (status compares every process with every item)."""
    return os.path.realpath(p)


def same_cmd(exec_argv, proc_argv, prefix=False):
    a, b = norm_argv(exec_argv), norm_argv(proc_argv)
    if not a or (len(b) < len(a) if prefix else len(a) != len(b)):
        return False
    if (b[1:len(a)] if prefix else b[1:]) != a[1:]:
        return False
    if "/" in a[0]:
        return a[0] == b[0] or _real(a[0]) == _real(b[0])
    return os.path.basename(b[0]) == a[0]


def processes():
    """[(pid, argv)] of this user's processes."""
    uid = os.getuid()
    out = []
    me = os.getpid()
    tag = os.environ.get("NFUA_STARTUP_SANDBOX")     # tests: only the sandbox's own processes
    tagb = f"NFUA_STARTUP_SANDBOX={tag}".encode() if tag else None
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        pid = int(d)
        if pid == me:
            continue
        try:
            if os.stat(f"/proc/{d}").st_uid != uid:
                continue
            with open(f"/proc/{d}/cmdline", "rb") as f:
                raw = f.read()
        except OSError:
            continue
        if not raw:
            continue
        if tagb is not None:
            try:
                with open(f"/proc/{d}/environ", "rb") as f:
                    if tagb not in f.read().split(b"\0"):
                        continue
            except OSError:
                continue
        out.append((pid, [x.decode("utf-8", "replace") for x in raw.rstrip(b"\0").split(b"\0")]))
    return out


def _read_mem_kb(path, prefixes):
    """Return {prefix: int_kb} for matching lines in a /proc/<pid>/* file."""
    out = {}
    try:
        with open(path, errors="replace") as f:
            for line in f:
                for p in prefixes:
                    if line.startswith(p):
                        try:
                            out[p] = int(line.split()[1])
                        except (IndexError, ValueError):
                            pass
                        break
    except OSError:
        pass
    return out


def proc_info(pid, proc_root="/proc"):
    """Read per-process PSS (from /proc/<pid>/smaps_rollup Pss:), RSS fallback, CPU time, and uptime."""
    info = {"pid": pid}
    base = os.path.join(proc_root, str(pid))
    rollup = _read_mem_kb(os.path.join(base, "smaps_rollup"), ("Pss:", "Rss:"))
    status_mem = _read_mem_kb(os.path.join(base, "status"), ("VmRSS:",))
    rss_kb = status_mem.get("VmRSS:", rollup.get("Rss:"))
    if rss_kb is None:
        try:
            with open(os.path.join(base, "statm"), errors="replace") as f:
                parts = f.read().split()
            if len(parts) >= 2:
                rss_kb = (int(parts[1]) * os.sysconf("SC_PAGESIZE")) // 1024
        except (OSError, ValueError):
            pass
    if rss_kb is not None:
        info["rss"] = rss_kb * 1024
    if "Pss:" in rollup:
        info["pss"] = rollup["Pss:"] * 1024
        info["mem_source"] = "PSS"
    elif rss_kb is not None:
        info["pss"] = rss_kb * 1024
        info["mem_source"] = "RSS"
    try:
        with open(os.path.join(base, "stat"), errors="replace") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        tck = os.sysconf("SC_CLK_TCK")
        info["cpu"] = (int(fields[11]) + int(fields[12])) / tck
        start = int(fields[19]) / tck
        with open(os.path.join(proc_root, "uptime"), errors="replace") as f:
            info["age"] = float(f.read().split()[0]) - start
    except (OSError, ValueError, IndexError):
        pass
    return info


# ==================================================================================== helpers
def systemd_escape(s):
    out = []
    for i, ch in enumerate(s):
        if ch.isascii() and (ch.isalnum() or ch in ":_") or (ch == "." and i > 0):
            out.append(ch)
        elif ch == "/":
            out.append("-")
        else:
            out.extend(f"\\x{b:02x}" for b in ch.encode())
    return "".join(out)


def autostart_unit(path):
    stem = os.path.basename(path)
    if stem.endswith(".desktop"):
        stem = stem[:-8]
    return f"app-{systemd_escape(stem)}@autostart.service"


def read(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except OSError:
        return None


def parse_exec(text):
    """argv of a desktop entry's Exec line (field codes dropped)."""
    ex = inifile.get(text or "", DE, "Exec")
    if not ex:
        return []
    try:
        argv = shlex.split(ex)
    except ValueError:
        argv = ex.split()
    return [a for a in argv if not (len(a) == 2 and a.startswith("%"))]


def show_in(text, desktops):
    """Does an autostart entry apply to these desktops?  (True, None) when it does, else
    (False, label) with a label like "XFCE" / "not XFCE"."""
    g = inifile.groups(text or "").get(DE, {})
    only = [x.strip().upper() for x in (g.get("OnlyShowIn") or "").split(";") if x.strip()]
    nots = [x.strip().upper() for x in (g.get("NotShowIn") or "").split(";") if x.strip()]
    if only and not set(only) & set(desktops):
        names = [x for x in only if not x.startswith("X-")] or only      # X-Cinnamon etc.: vendor extras
        return False, "/".join("Xfce" if x == "XFCE" else x for x in names)
    if nots and set(nots) & set(desktops):
        return False, "not " + "/".join(sorted(set(nots) & set(desktops)))
    return True, None


def _with_newline(text):
    """TEXT as inifile.set_key returns it (the last line ends with a newline)."""
    return text if not text or text.endswith("\n") else text + "\n"


def is_hidden(text):
    g = inifile.groups(text or "").get(DE, {})
    return g.get("Hidden", "").strip().lower() == "true" or \
        g.get("X-GNOME-Autostart-enabled", "").strip().lower() == "false"


def now_stamp():
    return time.strftime("%Y%m%d-%H%M%S")


# ===================================================================================== engine
class Engine:
    def __init__(self, env=None, readonly=False):
        """readonly=True (run.py --status): never writes, renames or deletes any file."""
        self.p = Paths(env)
        self.run = Runner(self.p, readonly=readonly)
        self._stamp = None
        self._units = {}
        self.readonly = readonly
        self._init_ro = bool(readonly or self._agent_readonly_guard())
        if not self._init_ro:
            self.p.settle(migrate=True)
        # system units go through systemd's D-Bus interface + polkit (sysunits.py); True = the
        # administrator password may be asked (the window, run.py --set / --profile), False = never a
        # prompt (the login check at sign-in reports instead)
        self.interactive = False
        if not self._init_ro:
            self._clean_stale_temps()
        self.items = self._build_items()
        self.cfg = self._load_config()

    def _clean_stale_temps(self):
        """Temp files of a writer that was killed between write and rename: our own
        (.<name>.art-<pid>, autostart and unit files) and the library's (<name>.json.tmp<pid>)."""
        for d in (self.p.autostart, self.p.config, self.p.app_config,
                  os.path.join(self.p.config, "systemd", "user"), os.path.dirname(self.p.costs_file)):
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for n in names:
                if n.startswith(".") and ".art-" in n:
                    pid = n.rsplit(".art-", 1)[1]
                elif ".json.tmp" in n:
                    pid = n.rsplit(".json.tmp", 1)[1]
                else:
                    continue
                if pid.isdigit() and not os.path.exists(f"/proc/{pid}"):
                    try:
                        os.unlink(os.path.join(d, n))
                    except OSError:
                        pass

    # ----------------------------------------------------------------------- inventory
    PROGRAM_DIRS = ("/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin", "/usr/games")

    def program_present(self, it):
        """False for a kept-off row whose program no longer exists (package removed; its system
        entry may still be there as a leftover conffile).  Every other kind: True."""
        if it["kind"] == "xdg-gen":     # e.g. the old desktop gadget: its program may have been removed
            return (bool(it.get("script")) and os.path.exists(it["script"])) or os.path.exists(it["file"]) \
                or os.path.exists(self.stash_path(it))
        if it["kind"] != "kept-off":
            return True
        text = read(self.system_entry(it))
        if text is None:
            return False                    # no system entry at all: nothing to keep off
        progs = entry_programs(text)
        if not progs:
            return True                     # a shell line with no program path: can't tell, keep the row
        return any(self.program_exists(p) for p in progs)

    def program_exists(self, prog):
        if "/" in prog:
            return os.path.exists(self.p.sys(prog))
        return any(os.path.exists(self.p.sys(os.path.join(d, prog))) for d in self.PROGRAM_DIRS)

    def _build_items(self):
        self.gone = []
        items = []
        known = set()
        self.catalog = catalog.load(self.p.app_config)
        for d in self.catalog.items:
            it = dict(d)
            for k, v in list(it.items()):
                if isinstance(v, str) and k not in ("id", "group"):
                    it[k] = self.p.expand(v)       # paths and texts ({projects}/x/install.py --undo)
            if it.get("quit"):
                it["quit"] = [self.p.expand(a) for a in it["quit"]]
            self._packaged_paths(it)
            if "XFCE" in self.p.desktops:
                for k in [k for k in it if k.endswith("_xfce")]:
                    it[k[:-5]] = it.pop(k)       # per-desktop text (off_means_xfce → off_means)
            else:
                for k in [k for k in it if k.endswith("_xfce")]:
                    it.pop(k)
            if it.get("packaged"):
                # a different switch where the package ships it (M3): the search service's user unit has
                # no [Install] there, its NFUA session autostart entry starts it
                pk = {k: (self.p.expand(v) if isinstance(v, str) else [self.p.expand(a) for a in v])
                      for k, v in it.pop("packaged").items()}
                if self.p.system_autostart([os.path.basename(pk["file"])]):
                    for k in ("unit", "unit_names"):
                        it.pop(k, None)
                    it.update(pk)
            if it.get("file"):
                if os.path.dirname(it["file"]) == self.p.autostart:
                    it["file"], names = self.p.autostart_file(it["file"])
                    known.update(names)          # an old name's leftover is not an "Other" row
                    if it["kind"] == "xdg" and not any(
                            os.path.lexists(os.path.join(self.p.autostart, n)) for n in names):
                        # no file of the user's own: the package's entry (in $XDG_CONFIG_DIRS/autostart)
                        sys_file = self.p.system_autostart(names)
                        if sys_file:
                            it["file"] = os.path.join(self.p.autostart, os.path.basename(sys_file))
                    if it["kind"] == "xdg":
                        it["sys_file"] = self.p.system_autostart([os.path.basename(it["file"])])
                known.add(os.path.basename(it["file"]))
            if it.get("kind") == "user-unit" and it.get("unit"):
                # a unit renamed in a wave (→ nfua-search.service): refresh_units picks the loaded name
                it["unit_names"] = catalog.name_variants(it["unit"], self.p.renames)
            if it.get("optional") and not self.installed(it):
                continue                 # e.g. the Win key helper before the switch / xcape after it: no row, not "unknown"
            if not self.program_present(it):
                # the package was removed (apt leaves its /etc/xdg/autostart entry as a conffile):
                # nothing can start, so the row is hidden; the override file is left alone
                self.gone.append(it)
                continue
            items.append(it)
        # autostart entries no project told us about (a new project's daemon, say)
        try:
            names = sorted(os.listdir(self.p.autostart))
        except OSError:
            names = []
        for n in names:
            if not n.endswith(".desktop") or n in known or n in self.catalog.ignored_files:
                continue
            path = os.path.join(self.p.autostart, n)
            text = read(path) or ""
            sys_file = self.p.system_autostart([n])
            g = inifile.groups(text).get(DE, {})
            is_bare_kept_off = (not g.get("Exec") and is_hidden(text) and
                                (not sys_file or not sys_file.startswith(self.p.sys(SESSION_CONFIG_DIR) + os.sep)))
            has_exec = bool(g.get("Exec")) or (sys_file is not None and not is_bare_kept_off)
            items.append(dict(id="other:" + n[:-8], group="Other", kind="xdg" if has_exec else "kept-off",
                              file=path, name=g.get("Name", n[:-8]).replace(" (disabled)", ""),
                              owner="not in the catalog", desc=g.get("Comment", "") or (g.get("Exec") or n),
                              off_means="This entry is not started at login.",
                              sys_file=None if is_bare_kept_off else sys_file))
            known.add(n)
        # the NFUA session's packaged entries no catalog item names (M3: a newer package's helper):
        # listed like the user's own unknown files; off = a Hidden=true copy in the user's folder
        try:
            pkg_names = sorted(os.listdir(self.p.sys(os.path.join(SESSION_CONFIG_DIR, "autostart"))))
        except OSError:
            pkg_names = []
        for n in pkg_names:
            if not n.endswith(".desktop") or n in known or n in self.catalog.ignored_files:
                continue
            sys_file = self.p.system_autostart([n])
            g = inifile.groups(read(sys_file) or "").get(DE, {}) if sys_file else {}
            if not sys_file or not g.get("Exec"):
                continue
            items.append(dict(id="other:" + n[:-8], group="Other", kind="xdg", file=os.path.join(self.p.autostart, n),
                              sys_file=sys_file, name=g.get("Name", n[:-8]), owner="package (not in the catalog)",
                              desc=g.get("Comment", "") or g.get("Exec") or n,
                              off_means="This entry is not started at login."))
        for it in items:
            if it["kind"] in ("xdg", "xdg-gen"):
                it["unit_auto"] = autostart_unit(it["file"])
        return items

    def _packaged_paths(self, it):
        """A command the catalog names in ~/.local/bin that only the package has (/usr/bin): its
        script (the process to look for) and quit command follow the package's paths. Nothing
        changes where the ~/.local/bin command exists (this development PC)."""
        if it.get("script"):
            pk = self.p.packaged_command(it["script"])
            if pk:
                it["script"] = pk[1]
        if it.get("quit"):
            pk = self.p.packaged_command(it["quit"][0])
            if pk:
                it["quit"] = [pk[0]] + it["quit"][1:]

    def entry_text(self, it):
        """The text that decides an autostart item: the user's own file, else the package's entry
        (sys_file: $XDG_CONFIG_DIRS/autostart) it would override; None when there is neither."""
        text = read(it["file"])
        if text is None and it.get("sys_file"):
            text = read(it["sys_file"])
        return text

    def item(self, iid):
        """The item with this id.  Raises NoSuchItem (a KeyError with a readable message) for an
        id that is unknown or whose program was removed (a hidden "gone" row)."""
        for v in catalog.name_variants(iid, self.p.renames):    # an item id from before the rename waves
            for it in self.items:
                if it["id"] == v:
                    return it
        for it in self.gone:
            if it["id"] == iid:
                raise NoSuchItem(iid, f"{it['name']} is not installed (its program was removed); nothing to switch")
        raise NoSuchItem(iid, f"unknown item id {iid!r}")

    def name_of(self, iid):
        """Display name for an id, also for a hidden or unknown one (never raises)."""
        for it in list(self.items) + list(self.gone):
            if it["id"] == iid:
                return it["name"]
        return iid

    def exec_argv(self, it):
        if it["kind"] in ("xdg", "xdg-gen"):
            text = self.entry_text(it)
            if text is None and it["kind"] == "xdg-gen":
                text = read(self.stash_path(it)) or self.p.expand(it.get("template", ""))
            return parse_exec(text)
        return []

    def system_entry(self, it):
        """The system autostart entry a kept-off override hides (/etc/xdg/autostart/<name>)."""
        return self.p.sys(os.path.join("etc/xdg/autostart", os.path.basename(it["file"])))

    def runs_here(self, it):
        """(True, None) if the item applies to the running desktop, else (False, "GNOME") etc.
        Only autostart entries carry OnlyShowIn/NotShowIn; units run everywhere."""
        if not self.p.desktops or it["kind"] not in ("xdg", "xdg-gen", "kept-off"):
            return True, None
        if it["kind"] == "kept-off":
            text = read(self.system_entry(it))
            if text is None:
                text = read(it["file"]) or read(self.stash_path(it))
        else:
            text = self.entry_text(it)
            if text is None and it["kind"] == "xdg-gen":
                text = read(self.stash_path(it)) or it.get("template", "")
        return show_in(text, self.p.desktops)

    def stash_path(self, it):
        return os.path.join(self.p.stash, os.path.basename(it["file"]))

    def installed(self, it):
        k = it["kind"]
        if k == "xdg":
            return os.path.exists(it["file"]) or bool(it.get("sys_file") and os.path.exists(it["sys_file"]))
        if k == "xdg-gen":
            return bool(it.get("script")) and os.path.exists(it["script"]) or os.path.exists(it["file"])
        if k == "kept-off":
            return (os.path.exists(it["file"]) or os.path.exists(self.stash_path(it))
                    or os.path.exists(self.system_entry(it)))
        if k == "dropin":
            return os.path.exists(it["file"]) or os.path.exists(it["file"] + ".disabled")
        if k in ("user-unit", "system-unit"):
            return self.unit_props(it).get("LoadState") not in (None, "not-found")
        return False

    def enabled_on_disk(self, it):
        k = it["kind"]
        if k in ("xdg", "xdg-gen"):
            text = self.entry_text(it)
            return text is not None and not is_hidden(text)
        if k == "kept-off":
            return not os.path.exists(it["file"])
        if k == "dropin":
            return os.path.exists(it["file"])
        if k in ("user-unit", "system-unit"):
            return self.unit_props(it).get("UnitFileState") in ("enabled", "enabled-runtime", "static", "linked")
        return False

    # ----------------------------------------------------------------------- systemd info
    PROPS = ("Id,LoadState,ActiveState,SubState,Result,UnitFileState,CPUUsageNSec,MemoryCurrent,"
             "ExecMainStartTimestampMonotonic,ExecMainExitTimestampMonotonic,ExecMainStatus,MainPID,"
             "NextElapseUSecRealtime,LastTriggerUSec")

    def refresh_units(self):
        """One `systemctl show` per manager for every unit we care about (~10 ms)."""
        user = []
        system = []
        for it in self.items:
            if it["kind"] == "user-unit":
                user.extend(it.get("unit_names") or [it["unit"]])
            elif it["kind"] == "system-unit":
                system.append(it["unit"])
            if it.get("unit_auto"):
                user.append(it["unit_auto"])
            if it.get("proof_unit"):
                user.append(it["proof_unit"])
            for u in it.get("stop_units") or ():
                if u not in user:
                    user.append(u)
        self._units = {}
        jobs = [(scope, units) for scope, units in (("--user", user), ("--system", system)) if units]
        res = {}

        def ask(scope, units):
            res[scope] = self.run.run(["systemctl", scope, "show", "-p", self.PROPS, "--"] + units, timeout=10)
        threads = [threading.Thread(target=ask, args=j) for j in jobs[1:]]   # both managers at once
        for t in threads:
            t.start()
        if jobs:
            ask(*jobs[0])
        for t in threads:
            t.join()
        for scope, units in jobs:
            rc, out = res[scope]
            if rc != 0 and not out:
                continue
            for block in out.split("\n\n"):
                kv = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
                if kv.get("Id"):
                    self._units[(scope, kv["Id"])] = kv
            # systemctl prints Id as the canonical name; map requested names that differ
            for u in units:
                self._units.setdefault((scope, u), {})
        for it in self.items:            # a renamed unit: the first name systemd has loaded, else as written
            names = it.get("unit_names") or []
            hit = next((n for n in names if self._units.get(("--user", n), {}).get("LoadState") == "loaded"), None)
            if hit:
                it["unit"] = hit

    def unit_props(self, it, auto=False):
        if not self._units:
            self.refresh_units()
        if auto:
            return self._units.get(("--user", it.get("unit_auto")), {})
        scope = "--system" if it["kind"] == "system-unit" else "--user"
        return self._units.get((scope, it.get("unit")), {})

    # ----------------------------------------------------------------------- live status
    def status(self, procs=None):
        """{id: {...}} running state, PIDs, memory, CPU, start cost."""
        procs = processes() if procs is None else procs
        costs = self.load_costs()
        if not self._units:
            self.refresh_units()        # the proof units too (also when no item is a user unit)
        out = {}
        for it in self.items:
            st = {"installed": self.installed(it), "on_disk": self.enabled_on_disk(it), "pids": [],
                  "desktop": self.p.desktop}
            here, only = self.runs_here(it)
            if not here:
                st["only"] = only            # e.g. "GNOME": shown as "GNOME only", not as broken
            pids = self.matching_pids(it, procs, loose=True)
            st["pids"] = [proc_info(pid) for pid in pids]
            if it.get("proof_unit"):        # a oneshot whose effect is a unit staying active
                unit = self._units.get(("--user", it["proof_unit"]), {})
            elif it.get("unit_auto"):
                unit = self.unit_props(it, auto=True)
            else:
                unit = self.unit_props(it)
            st["unit"] = unit.get("Id")
            st["unit_loaded"] = unit.get("LoadState") not in (None, "", "not-found")
            st["active"] = unit.get("ActiveState")
            st["sub"] = unit.get("SubState")
            st["result"] = unit.get("Result")
            st["exit"] = unit.get("ExecMainStatus")
            if it.get("scheduled"):
                st["next"] = unit.get("NextElapseUSecRealtime") or None
                st["last"] = unit.get("LastTriggerUSec") or None
            try:
                a, b = int(unit.get("ExecMainStartTimestampMonotonic") or 0), int(unit.get("ExecMainExitTimestampMonotonic") or 0)
                if a and b >= a:
                    st["run_ms"] = (b - a) / 1000
            except ValueError:
                pass
            if unit.get("MainPID") not in (None, "", "0") and not st["pids"] and it["kind"] in ("user-unit",):
                st["pids"] = [proc_info(int(unit["MainPID"]))]
            if not st["pids"] and it.get("stop_units"):
                for su in it["stop_units"]:
                    su_props = self._units.get(("--user", su), {})
                    mpid = su_props.get("MainPID")
                    if su_props.get("ActiveState") == "active" and mpid not in (None, "", "0"):
                        st["pids"] = [proc_info(int(mpid))]
                        if not st.get("unit_loaded"):
                            st["unit"] = su_props.get("Id") or su
                            st["unit_loaded"] = su_props.get("LoadState") not in (None, "", "not-found")
                            st["active"] = su_props.get("ActiveState")
                            st["sub"] = su_props.get("SubState")
                        break
            c = costs.get("items", {}).get(it["id"])
            if c:
                st["cost"] = c
                st["cost_time"] = costs.get("time")
            out[it["id"]] = st
        return out

    def match_argv(self, it):
        if it.get("match_prefix"):
            return list(it["match_prefix"])
        if it.get("match"):
            return list(it["match"])
        if it.get("script") and it.get("match_args") is not None:
            return [it["script"]] + it["match_args"]
        return self.exec_argv(it)

    def matching_pids(self, it, procs, loose=False):
        """Exact argv match with the item's Exec; with loose=True also the resident app started
        another way (same script as argv[0] after the interpreter), for display only."""
        prefix = bool(it.get("match_prefix"))
        ex = self.match_argv(it)
        # old and new names (rename waves): a process started before a rename still counts
        ex = norm_argv(ex) if ex else ex
        exs = [[v] + list(ex[1:]) for v in self.p.argv0_variants(ex[0])] if ex else []
        for alt in it.get("match_alt") or ():
            alt_n = norm_argv(alt)
            if alt_n:
                for v in self.p.argv0_variants(alt_n[0]):
                    exs.append([v] + list(alt_n[1:]))
        scripts = self.p.argv0_variants(it["script"]) if it.get("script") else []
        pids = []
        for pid, argv in procs:
            if any(same_cmd(e, argv, prefix=prefix) for e in exs):
                pids.append(pid)
            elif loose and scripts and it.get("match_args") is None:
                n = norm_argv(argv)
                if n and "--quit" not in n and any(n[0] == sc or _real(n[0]) == _real(sc) for sc in scripts):
                    pids.append(pid)
        return pids

    # ----------------------------------------------------------------------- config
    def _load_config(self):
        try:
            with open(self.p.config_file) as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                raise ValueError
        except (OSError, ValueError):
            cfg = {}
            bad = os.path.exists(self.p.config_file)
            if bad and not self._init_ro:      # keep a damaged file for inspection, start fresh
                try:
                    os.replace(self.p.config_file, self.p.config_file + f".damaged-{now_stamp()}")
                except OSError:
                    pass
        cfg.setdefault("version", 1)
        cfg.setdefault("choices", {})
        cfg.setdefault("defaults", {})
        cfg.setdefault("events", [])
        changed = False
        for it in self.items:          # ids from before the rename waves (old → nfua-*): saved under the new id
            for old in catalog.name_variants(it["id"], self.p.renames):
                if old == it["id"]:
                    continue
                for key in ("choices", "defaults"):
                    if old in cfg[key]:
                        v = cfg[key].pop(old)
                        cfg[key].setdefault(it["id"], v)
                        changed = True
        for it in self.items:          # defaults = how the projects installed them, first time seen
            if it["id"] not in cfg["defaults"] and self.installed(it):
                cfg["defaults"][it["id"]] = self.enabled_on_disk(it)
                changed = True
        self.cfg = cfg
        if changed and not self._init_ro:
            self.save_config()
        return cfg

    def save_config(self):
        why = self._agent_readonly_guard()
        if why:
            raise RuntimeError(why)
        if self.readonly:
            raise RuntimeError("read-only engine")
        os.makedirs(self.p.app_config, exist_ok=True)
        libconfig.atomic_write(self.p.config_file, self.cfg)

    def note(self, text):
        self.cfg["events"].append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "text": text})
        self.cfg["events"] = self.cfg["events"][-80:]

    def desired(self, it):
        """What should happen at login: the saved choice, else what is on disk now."""
        return self.cfg["choices"].get(it["id"], self.enabled_on_disk(it))

    # ----------------------------------------------------------------------- file changes
    def _backup(self, path):
        if not os.path.lexists(path):
            return
        if self._stamp is None:
            self._stamp = now_stamp()
        rel = os.path.abspath(path).lstrip("/")
        for root, once in ((os.path.join(self.p.backups, self._stamp), False), (self.p.originals, True)):
            dst = os.path.join(root, rel)
            if once and os.path.lexists(dst):
                continue
            if os.path.lexists(dst) and not once:
                continue                       # first copy of this run is the "before"
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst, follow_symlinks=False)

    def _atomic_write(self, path, text, backup=True):
        if backup:
            self._backup(path)
        d = os.path.dirname(path)
        os.makedirs(d, exist_ok=True)
        mode = None
        try:
            mode = os.stat(path).st_mode & 0o7777
        except OSError:
            pass
        tmp = os.path.join(d, f".{os.path.basename(path)}.art-{os.getpid()}")
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)

    def _move(self, src, dst):
        self._backup(src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.lexists(dst):
            self._backup(dst)
            os.replace(dst, dst + f".replaced-{now_stamp()}")
        shutil.move(src, dst)

    def set_disk(self, it, on):
        """Make the login-time state of ``it`` match ``on``.  Returns True when something changed."""
        why = self._agent_readonly_guard()
        if why:
            raise RuntimeError(why)
        if self.readonly:
            raise RuntimeError("read-only engine")
        if self.enabled_on_disk(it) == on:
            return False
        k = it["kind"]
        f = it.get("file")
        if k == "xdg":
            text = self.entry_text(it)
            if text is None:
                raise RuntimeError(f"{os.path.basename(f)} is missing")
            if on:
                text = inifile.set_key(text, DE, "Hidden", None)
                if inifile.get(text, DE, "X-GNOME-Autostart-enabled", "").strip().lower() == "false":
                    text = inifile.set_key(text, DE, "X-GNOME-Autostart-enabled", "true")
            else:
                text = inifile.set_key(text, DE, "Hidden", "true")
            base = read(it["sys_file"]) if it.get("sys_file") else None
            if base is not None and on and (text == _with_newline(base) or not inifile.get(text, DE, "Exec")):
                # back to exactly the package's entry (or an override with no command of its own): the
                # copy is not needed and would hide a later package update of the entry; a backup is
                # kept like for every change
                if os.path.lexists(f):
                    self._backup(f)
                    os.unlink(f)
            else:
                # a user file, or (off) a copy of the package's entry with Hidden=true: the XDG override
                self._atomic_write(f, text)
        elif k == "xdg-gen":
            if on:
                if os.path.exists(self.stash_path(it)):
                    self._move(self.stash_path(it), f)
                    text = read(f) or ""
                    if is_hidden(text):
                        self._atomic_write(f, inifile.set_key(text, DE, "Hidden", None))
                else:
                    self._atomic_write(f, it["template"])
            else:
                self._move(f, self.stash_path(it))
        elif k == "kept-off":
            if on:
                self._move(f, self.stash_path(it))
            else:
                if os.path.exists(self.stash_path(it)):
                    self._move(self.stash_path(it), f)
                else:
                    name = it["name"]
                    self._atomic_write(f, f"[Desktop Entry]\nType=Application\nName={name} (disabled)\nHidden=true\n")
        elif k == "dropin":
            if on:
                self._move(f + ".disabled", f)
            else:
                self._move(f, f + ".disabled")
            self.run.run(["systemctl", "--user", "daemon-reload"])
        elif k == "user-unit":
            self.unit_props(it)          # resolves a renamed unit's name before enable / disable
            now = ["--now"] if it.get("scheduled") else []      # timers: stop/start the timer too
            rc, _ = self.run.run(["systemctl", "--user", "enable" if on else "disable"] + now + [it["unit"]])
            if rc != 0:
                raise RuntimeError(f"systemctl --user {'enable' if on else 'disable'} {it['unit']} failed")
            self._units = {}
        elif k == "system-unit":
            # systemd's own interface (polkit asks for the administrator password), never sudo
            import sysunits
            (sysunits.enable if on else sysunits.disable)(it["unit"], now=bool(it.get("scheduled")),
                                                          interactive=self.interactive)
            self._units = {}
        return True

    # ----------------------------------------------------------------------- live start / stop
    def _in_test_sandbox(self):
        return bool(
            self.p.fake_bin
            and os.environ.get("NFUA_STARTUP_SANDBOX")
            and libpaths.allow_test_switches()
        )

    def _agent_readonly_guard(self):
        """Refuse disk/unit/process mutations from an agent session outside an explicit test sandbox."""
        if self._in_test_sandbox():
            return None
        import sysunits
        if sysunits.agent_in_tree():
            return f"refused: read-only in an {automation.label()} (use a test sandbox)"
        return None

    def wait_gone(self, pids, timeout):
        end = time.monotonic() + timeout
        left = list(pids)
        while left and time.monotonic() < end:
            left = [p for p in left if os.path.exists(f"/proc/{p}")]
            if left:
                time.sleep(0.05)
        return left

    def stop_now(self, it, standalone=False):
        """Stop the running copy: project quit command → autostart unit → exact argv match."""
        why = self._agent_readonly_guard()
        if why:
            return why
        k = it["kind"]
        if k == "user-unit":
            self.run.run(["systemctl", "--user", "stop", it["unit"]])
            self._units = {}
            return "stopped"
        if it.get("scheduled"):
            if standalone and k == "system-unit":
                import sysunits
                try:
                    sysunits.stop(it["unit"], interactive=self.interactive)
                except Exception as e:       # noqa: BLE001
                    return f"could not stop: {e}"
                self._units = {}
                return "timer stopped"
            return "timer stopped"          # set_disk already ran disable --now
        if k in ("system-unit", "kept-off") or it.get("oneshot"):
            return "takes effect at next login"
        loose = self.matching_pids(it, processes(), loose=True)
        if it.get("quit") and loose:
            self.run.run(it["quit"], timeout=10)
            self.wait_gone(loose, 4)
        unit = self.unit_props(it, auto=True)
        if unit.get("ActiveState") in ("active", "activating", "reloading"):
            self.run.run(["systemctl", "--user", "stop", it["unit_auto"]])
        for u in it.get("stop_units", ()):
            self.run.run(["systemctl", "--user", "stop", u])
        left = self.matching_pids(it, processes())      # exact command line only
        for pid in left:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        left = self.wait_gone(left, 3)
        for pid in left:            # still there and still the exact same command line
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    argv = [x.decode("utf-8", "replace") for x in fh.read().rstrip(b"\0").split(b"\0")]
                if same_cmd(self.match_argv(it), argv, prefix=bool(it.get("match_prefix"))):
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self._units = {}
        return "stopped"

    def start_now(self, it):
        why = self._agent_readonly_guard()
        if why:
            return why
        k = it["kind"]
        if k == "user-unit":
            self.run.run(["systemctl", "--user", "start", it["unit"]])
            self._units = {}
            return "started"
        if k == "system-unit":
            import sysunits
            try:
                sysunits.start(it["unit"], interactive=self.interactive)
            except Exception as e:       # noqa: BLE001 - the switch itself is done; say why it did not start
                return f"could not start: {e}"
            self._units = {}
            return "started"
        if k in ("kept-off", "dropin"):
            return "takes effect at next login"
        here, only = self.runs_here(it)
        if not here:
            return f"takes effect at the next {only} login"
        argv = self.exec_argv(it)
        if not argv:
            return "no command"
        if not it.get("oneshot") and self.matching_pids(it, processes(), loose=True):
            return "already running"
        unit = f"nfua-startup-{systemd_escape(it['id'])}-{int(time.time() * 1000) % 10**8}"
        cmd = ["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}"]
        for var in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"):
            if os.environ.get(var):
                cmd.append(f"--setenv={var}={os.environ[var]}")
        if argv[0] in ("python3", "python"):
            argv = ["/usr/bin/python3"] + argv[1:]
        rc, _ = self.run.run(cmd + ["--"] + argv)
        self._units = {}
        return "started" if rc == 0 else "could not start"

    def restart_now(self, it):
        """Stop and re-start an item live."""
        why = self._agent_readonly_guard()
        if why:
            return why
        s1 = self.stop_now(it, standalone=True)
        if s1.startswith(("could not", "refused", "takes effect")):
            return s1
        s2 = self.start_now(it)
        return "restarted" if s2 == "started" else f"{s1}; {s2}"

    # ----------------------------------------------------------------------- apply
    @contextlib.contextmanager
    def locked(self):
        """One writer at a time (two windows, or a window and the login check)."""
        os.makedirs(self.p.app_config, exist_ok=True)
        with open(os.path.join(self.p.app_config, ".lock"), "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                # another writer may have saved in the meantime: merge its choices/events
                fresh = self._read_config_file()
                if fresh:
                    for k in ("choices", "events", "last_check", "seen_check", "profile", "profile_backups",
                              "profile_target"):
                        if k in fresh:
                            self.cfg[k] = fresh[k]
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def _read_config_file(self):
        try:
            with open(self.p.config_file) as f:
                d = json.load(f)
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    def apply(self, changes, live=False):
        why = self._agent_readonly_guard()
        if why:
            return [(iid, f"failed: {why}") for iid in changes]
        with self.locked():
            return self._apply(changes, live)

    def _apply(self, changes, live=False):
        """changes = {id: bool}.  Writes the login-time state, saves the choices, and with
        live=True also stops/starts now.  Returns a list of (id, message) lines."""
        why = self._agent_readonly_guard()
        if why:
            return [(iid, f"failed: {why}") for iid in changes]
        if self.readonly:
            raise RuntimeError("read-only engine")
        report = []
        self._stamp = None
        order = list(changes)
        for iid in order:
            on = bool(changes[iid])
            try:
                it = self.item(iid)
            except NoSuchItem as e:     # a removed program's row or a stale id: say so, change nothing
                report.append((iid, f"failed: {e}"))
                continue
            iid = it["id"]                  # an old id (rename waves) is saved under the current one
            try:
                changed = self.set_disk(it, on)
                self.cfg["choices"][iid] = on
                msg = ("will start at login" if on else "won't start at login") if changed else "unchanged on disk"
                if live:
                    msg += "; " + (self.start_now(it) if on else self.stop_now(it))
                self.note(f"{it['name']}: {'on' if on else 'off'} ({msg})")
                report.append((iid, msg))
            except Exception as e:          # noqa: BLE001 - report and keep going with the rest
                report.append((iid, f"failed: {e}"))
                self.note(f"{it['name']}: failed to switch {'on' if on else 'off'}: {e}")
        self.save_config()
        self._units = {}
        return report

    def restore_defaults_changes(self):
        ch = {}
        for it in self.items:
            d = self.cfg["defaults"].get(it["id"])
            if d is not None and self.installed(it) and self.enabled_on_disk(it) != d:
                ch[it["id"]] = d
        return ch

    def restore_defaults(self, live=False):
        why = self._agent_readonly_guard()
        if why:
            return [("restore_defaults", f"failed: {why}")]
        with self.locked():
            return self._restore_defaults(live)

    def _restore_defaults(self, live=False):
        why = self._agent_readonly_guard()
        if why:
            return [("restore_defaults", f"failed: {why}")]
        if self.readonly:
            raise RuntimeError("read-only engine")
        rep = self._apply(self.restore_defaults_changes(), live=live)
        # defaults again: the projects' own installs decide from now on
        self.cfg["choices"] = {}
        self.note("Restored defaults")
        self.save_config()
        return rep

    # ----------------------------------------------------------------------- login check
    def check(self, live=True):
        """Run at login: saved choices win over a project that reinstalled its autostart file."""
        why = self._agent_readonly_guard()
        if why:
            return []
        with self.locked():
            return self._check(live)

    def _check(self, live=True):
        import profiles
        fixed = profiles.reconcile(self, live=live)
        for iid, want in list(self.cfg["choices"].items()):
            try:
                it = self.item(iid)
            except KeyError:
                continue
            if not self.installed(it):
                continue
            try:
                if self.enabled_on_disk(it) != want:
                    self.set_disk(it, want)
                    if live:
                        if want:
                            self.start_now(it)
                        else:
                            self.stop_now(it)
                    if iid not in fixed:
                        fixed.append(iid)
                    self.note(f"Login check: {it['name']} was switched {'off' if want else 'on'} "
                              f"outside NFUA Startup (a project reinstall?); saved choice re-applied")
            except Exception as e:     # noqa: BLE001
                self.note(f"Login check: could not re-apply {it['name']}: {e}")
        self.cfg["last_check"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "fixed": fixed}
        self.save_config()
        return fixed

    def _wait_for(self, unit, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self._service_active(unit):
                return True
            time.sleep(1)
        return False

    # ----------------------------------------------------------------------- start cost
    def load_costs(self):
        try:
            with open(self.p.costs_file) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def snapshot_costs(self):
        """CPU and memory each autostarted item used since login (taken ~30 s after login, so
        it is mostly start-up work)."""
        if self._agent_readonly_guard() or self.readonly:
            return {}
        self.refresh_units()
        items = {}
        for it in self.items:
            u = self.unit_props(it, auto=True) if it.get("unit_auto") else self.unit_props(it)
            if not u or u.get("LoadState") in (None, "not-found"):
                continue
            c = {}
            try:
                cpu = int(u.get("CPUUsageNSec") or 0)
                if 0 < cpu < 2**63 - 1:
                    c["cpu_ms"] = round(cpu / 1e6)
                mem = int(u.get("MemoryCurrent") or 0)
                if 0 < mem < 2**63 - 1:
                    c["mem"] = mem
                a, b = int(u.get("ExecMainStartTimestampMonotonic") or 0), int(u.get("ExecMainExitTimestampMonotonic") or 0)
                if a and b >= a:
                    c["run_ms"] = round((b - a) / 1000)
            except ValueError:
                pass
            if c:
                items[it["id"]] = c
        data = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items}
        os.makedirs(os.path.dirname(self.p.costs_file), exist_ok=True)
        libconfig.atomic_write(self.p.costs_file, data)
        return data
