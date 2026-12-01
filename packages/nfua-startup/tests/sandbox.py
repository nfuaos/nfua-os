"""A throwaway "session" for tests: fake HOME, fake systemctl / sudo / systemd-run, dummy daemons.

Nothing here touches the real session:
  * HOME / XDG dirs point into a temp folder;
  * every external command the engine runs comes from the fake bin dir (engine refuses others);
  * the engine only sees processes carrying this sandbox's NFUA_STARTUP_SANDBOX tag.

The fake systemctl mimics what matters on the real desktop:
  * autostart units (app-*@autostart.service) own the dummy process started for them at login.
"""
import atexit
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir     # the account's home, also when $HOME is a sandbox already
SYSTEM_BIN = ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/usr/games")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
REAL_PROJECTS = os.path.dirname(os.path.realpath(APP))      # the folder holding the shell apps (or a test snapshot)
TAG_PREFIXES = ("nfua-startup-test-", "autorunstuner-test-")  # sandbox folder names (the second: before the rename)
FIXTURE_CATALOG = os.path.join(HERE, "fixture_catalog.json")

DUMMY_DAEMON = r'''#!/usr/bin/env python3
import os, signal, sys, time
pidf = os.path.realpath(__file__) + ".pid"
if "--quit" in sys.argv:
    try:
        os.kill(int(open(pidf).read()), signal.SIGTERM)
    except (OSError, ValueError):
        pass
    sys.exit(0)
if len(sys.argv) > 2 and sys.argv[1] == "-b" and sys.argv[2] == "4 5":      # imwheel rewrites argv
    os.execv(sys.executable, [sys.executable, __file__, "-b", "4", "5"])
if sys.argv[1:] == ["--start-daemon"]:      # a launcher that hands over to its unit's `--daemon` (Snip)
    os.execv(sys.executable, [sys.executable, __file__, "--daemon"])
open(pidf, "w").write(str(os.getpid()))
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
# never outlive the test that made the sandbox (a test killed by a time limit runs no clean-up)
owner = int(os.environ.get("NFUA_STARTUP_SANDBOX_OWNER") or 0)
root = os.environ.get("NFUA_STARTUP_SANDBOX_ROOT") or ""
while True:
    time.sleep(1)
    try:
        if owner:
            os.kill(owner, 0)
    except ProcessLookupError:
        sys.exit(0)
    except OSError:
        pass
    if root and not os.path.isdir(root):
        sys.exit(0)
'''

FAKE_SYSTEMCTL = r'''#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
state_f = os.environ["FAKE_STATE"]
log_f = os.environ["FAKE_LOG"]
def load():
    try: return json.load(open(state_f))
    except Exception: return {}
def save(s): json.dump(s, open(state_f + ".tmp", "w"), indent=1); os.replace(state_f + ".tmp", state_f)
args = sys.argv[1:]
open(log_f, "a").write(json.dumps(["systemctl"] + args) + "\n")
scope = "system" if "--system" in args else "user"
args = [a for a in args if a not in ("--user", "--system", "--")]
s = load()
units = s.setdefault(scope, {})
def alive(pid):
    try: os.kill(pid, 0); return not open(f"/proc/{pid}/stat").read().split(") ")[1].startswith("Z")
    except Exception: return False
def active(name):
    u = units.get(name, {})
    if u.get("pid"):
        return alive(u["pid"])
    return u.get("active", False)
CONFIG_OWNERS = {}   # service -> config file it writes back on exit (none in use)
cfg = os.environ["XDG_CONFIG_HOME"]
cmd = args[0] if args else ""
names = [a for a in args[1:] if not a.startswith("-")]
if cmd == "show":
    props = None
    if "-p" in sys.argv:
        names = [a for a in sys.argv[sys.argv.index("--") + 1:]] if "--" in sys.argv else names[1:]
    blocks = []
    for n in names:
        u = units.get(n)
        if u is None:
            blocks.append(f"Id={n}\nLoadState=not-found\nActiveState=inactive\nUnitFileState=")
            continue
        a = active(n)
        b = [f"Id={n}", "LoadState=loaded", f"ActiveState={'active' if a else 'inactive'}",
             f"SubState={'running' if a else 'dead'}", "Result=success",
             f"UnitFileState={'static' if u.get('static') else 'enabled' if u.get('enabled') else 'disabled'}",
             f"MainPID={u.get('pid', 0) if a else 0}", "CPUUsageNSec=123000000", "MemoryCurrent=4194304",
             "ExecMainStartTimestampMonotonic=1000000", "ExecMainExitTimestampMonotonic=" + ("0" if a else "1250000"),
             "ExecMainStatus=0"]
        if n.endswith(".timer"):
            b[3] = f"SubState={'waiting' if a else 'dead'}"
            b.append("NextElapseUSecRealtime=" + ("Fri 2026-11-13 05:18:43 EET" if a else ""))
            b.append("LastTriggerUSec=")
        blocks.append("\n".join(b))
    print("\n\n".join(blocks))
elif cmd == "is-active":
    a = all(active(n) for n in names)
    print("active" if a else "inactive"); sys.exit(0 if a else 3)
elif cmd in ("stop", "start", "restart"):
    for n in names:
        u = units.setdefault(n, {})
        if cmd in ("stop", "restart"):
            if u.get("pid") and alive(u["pid"]):
                os.kill(u["pid"], signal.SIGTERM)
                for _ in range(100):
                    if not alive(u["pid"]): break
                    time.sleep(0.02)
            if active(n) and n in CONFIG_OWNERS and u.get("memory") is not None:
                # the service writes its in-memory config back on exit 
                open(os.path.join(cfg, CONFIG_OWNERS[n]), "w").write(u["memory"])
            u["active"] = False
            u.pop("pid", None)
        if cmd in ("start", "restart"):
            u["active"] = True
            if n in CONFIG_OWNERS:
                try: u["memory"] = open(os.path.join(cfg, CONFIG_OWNERS[n])).read()
                except OSError: u["memory"] = None
                u.setdefault("starts", 0); u["starts"] += 1
    save(s)
elif cmd in ("enable", "disable"):
    for n in names:
        u = units.setdefault(n, {})
        u["enabled"] = (cmd == "enable")
        if "--now" in args:
            u["active"] = (cmd == "enable"); u.pop("pid", None)
    save(s)
elif cmd == "daemon-reload":
    s["reloads"] = s.get("reloads", 0) + 1; save(s)
else:
    pass
'''

FAKE_SUDO = r'''#!/usr/bin/env python3
import json, os, sys
open(os.environ["FAKE_LOG"], "a").write(json.dumps(["sudo"] + sys.argv[1:]) + "\n")
args = [a for a in sys.argv[1:] if a != "-n"]
if args and args[0] == "systemctl":
    os.execv(os.path.join(os.path.dirname(__file__), "systemctl"),
             ["systemctl", "--system"] + args[1:])
sys.exit(1)
'''

FAKE_SYSTEMD_RUN = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
open(os.environ["FAKE_LOG"], "a").write(json.dumps(["systemd-run"] + sys.argv[1:]) + "\n")
argv = sys.argv[sys.argv.index("--") + 1:]
env = dict(os.environ)
for a in sys.argv:
    if a.startswith("--setenv="):
        k, _, v = a[9:].partition("="); env[k] = v
assert not any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in env), "agent marker leaked into a started daemon"
subprocess.Popen(argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
'''


def rewrite(text, home, projects):
    """Real paths of an autostart copy into the sandbox: the apps folder (the real one, or the test
    snapshot's) → <sandbox home>/Claude, any other home path → <sandbox home>."""
    for real in (REAL_PROJECTS, os.path.join(REAL_HOME, "Claude")):
        text = text.replace(real + "/", projects + "/")
    return text.replace(REAL_HOME + "/", home + "/")


def _environ(pid):
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            return dict(kv.split(b"=", 1) for kv in f.read().split(b"\0") if b"=" in kv)
    except OSError:
        return None


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def sweep_orphans():
    """Processes of an earlier sandbox whose test is gone (killed before its clean-up): stopped by pid.
    Only processes carrying a sandbox tag, with no X display of the real session, are touched; the
    folders of such dead sandboxes are removed. Returns the pids stopped."""
    killed, dead_roots = [], set()
    me = os.getpid()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me:
            continue
        env = _environ(int(d))
        if not env:
            continue
        tag = env.get(b"NFUA_STARTUP_SANDBOX", env.get(b"AUTORUNSTUNER_SANDBOX", b"")).decode(errors="replace")
        if not tag.startswith(TAG_PREFIXES) or env.get(b"DISPLAY"):
            continue
        owner = int(env.get(b"NFUA_STARTUP_SANDBOX_OWNER", b"0") or 0)
        if owner and _alive(owner):
            continue                                    # a running test's own sandbox
        if not owner and _alive_sandbox_owner(tag):
            continue
        try:
            os.kill(int(d), signal.SIGKILL)
            killed.append(int(d))
            dead_roots.add(tag)
        except OSError:
            pass
    for tag in dead_roots:
        root = os.path.join(REAL_HOME, ".cache", tag)
        if os.path.basename(root).startswith(TAG_PREFIXES) and not _alive_sandbox_owner(tag):
            shutil.rmtree(root, ignore_errors=True)
    return killed


def _alive_sandbox_owner(tag):
    """True when the sandbox TAG's owner file names a running process (older sandboxes have none:
    then only a folder younger than an hour counts as in use)."""
    root = os.path.join(REAL_HOME, ".cache", tag)
    try:
        return _alive(int(open(os.path.join(root, "owner.pid")).read()))
    except (OSError, ValueError):
        try:
            return time.time() - os.path.getmtime(root) < 3600
        except OSError:
            return False


def expand(s, sb):
    return s.replace("{config}", sb.config).replace("{projects}", sb.projects).replace("{home}", sb.home)


class Sandbox:
    def __init__(self, keep=False):
        self.swept = sweep_orphans()           # leftovers of a test that was killed earlier
        self.root = tempfile.mkdtemp(prefix=TAG_PREFIXES[0], dir=os.path.join(REAL_HOME, ".cache"))
        self.owner = os.getpid()
        with open(os.path.join(self.root, "owner.pid"), "w") as f:
            f.write(str(self.owner))
        self.leaks = []
        self._done = False
        atexit.register(self.cleanup)
        self.home = os.path.join(self.root, "home")
        self.bin = os.path.join(self.root, "bin")
        self.tag = os.path.basename(self.root)
        self.config = os.path.join(self.home, ".config")
        self.projects = os.path.join(self.home, "Claude")      # always here, wherever the app copy runs from
        os.makedirs(os.path.join(self.config, "autostart"))
        os.makedirs(self.bin)
        self.state = os.path.join(self.root, "systemctl-state.json")
        self.logf = os.path.join(self.root, "calls.log")
        self.keep = keep
        self._populate()
        self._system_bus()

    # ---- building the fake session
    def _populate(self):
        for name, src in (("systemctl", FAKE_SYSTEMCTL), ("sudo", FAKE_SUDO), ("systemd-run", FAKE_SYSTEMD_RUN),
                          ("imwheel", DUMMY_DAEMON), ("xcape", DUMMY_DAEMON)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(src)
            os.chmod(p, 0o755)
        os.symlink("/usr/bin/python3", os.path.join(self.bin, "python3"))
        # autostart files of the shell's own items: copies of the real ones with paths moved into the
        # fake home.  A user's own items come from the neutral test user catalog (fixture_catalog.json),
        # never from this PC's real autostart folder or user catalog.
        sys.path.insert(0, APP)
        import catalog
        # every name an item's file may have during the rename waves (new and old)
        builtin = {v for d in catalog.ITEMS if d.get("file") for v in catalog.name_variants(os.path.basename(d["file"]))}
        real_as = os.path.join(REAL_HOME, ".config", "autostart")
        for n in sorted(os.listdir(real_as)):
            if n in builtin:
                t = rewrite(open(os.path.join(real_as, n)).read(), self.home, self.projects)
                open(os.path.join(self.config, "autostart", n), "w").write(t)
        self.app_config = os.path.join(self.config, "nfua", "startup")     # the app's own settings folder
        os.makedirs(self.app_config)
        shutil.copy(FIXTURE_CATALOG, os.path.join(self.app_config, "catalog.json"))
        self.fixture = json.load(open(FIXTURE_CATALOG))["items"]
        stubs = []
        for d in self.fixture:
            if d.get("test_entry"):
                open(expand(d["file"], self), "w").write(expand(d["test_entry"], self))
            for k in ("script", "template"):
                for word in expand(d.get(k, ""), self).replace("=", " ").split():
                    if word.startswith(self.home + "/"):
                        stubs.append(word)
        # dummy daemons where the shell apps' Exec lines and the fixture's scripts point
        for p in [os.path.join(self.projects, rel) for rel in self._real_scripts(catalog, (
                    "startmenu", "explorer", "photoviewer", "clipboard", "actioncenter", "eventwatcher"))] + \
                [os.path.join(self.home, rel) for rel in (".local/bin/snip", ".local/bin/snip-print-watch")] + stubs:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(DUMMY_DAEMON)
            os.chmod(p, 0o755)
        # any other program an autostart copy points at inside the fake home (a project added after
        # this list was written, e.g. edge-grab, the taskbar): a dummy daemon too
        for n in os.listdir(os.path.join(self.config, "autostart")):
            text = open(os.path.join(self.config, "autostart", n)).read()
            for line in text.splitlines():
                if not line.startswith("Exec="):
                    continue
                first = line[5:].split()[0].strip("'\"") if line[5:].split() else ""
                if first and "/" not in first and first not in ("env", "sh", "bash", "python3", "python") and \
                        not any(os.path.exists(os.path.join(d, first)) for d in SYSTEM_BIN):
                    # a bare command that is not a system program (e.g. the power handler from ~/.local/bin):
                    # a stand-in on the sandbox PATH, so neither the real one runs nor its absence breaks us
                    stand = os.path.join(self.bin, first)
                    if not os.path.exists(stand):
                        open(stand, "w").write(DUMMY_DAEMON)
                        os.chmod(stand, 0o755)
                for word in line[5:].split():
                    word = word.strip("'\"")
                    if word.startswith(self.home + "/") and not os.path.exists(word):
                        os.makedirs(os.path.dirname(word), exist_ok=True)
                        open(word, "w").write(DUMMY_DAEMON)
                        os.chmod(word, 0o755)
        self._sysroot()
        # units that exist and are enabled
        st = {"user": {"example-tunnel.service": {"enabled": True},
                       "nfua-search.service": {"enabled": True},      # the search service (a user unit)
                       "example-check.timer": {"enabled": True, "active": True},
                       "example-offsite.timer": {"enabled": True, "active": True},
                       },
              "system": {"example-tweak.service": {"enabled": True},
                         "example-snapshot.timer": {"enabled": True, "active": True}}}
        json.dump(st, open(self.state, "w"))

    @staticmethod
    def _real_scripts(catalog, ids):
        """<app folder>/<file> of these items' scripts, under the names this PC has now (the sandbox
        mirrors the real autostart files): new names where they exist, else the old ones."""
        out = []
        for d in catalog.ITEMS:
            if d["id"] not in ids or not d.get("script", "").startswith("{projects}/"):
                continue
            folder, f = d["script"][len("{projects}/"):].split("/", 1)
            folder = next((v for v in catalog.name_variants(folder) if os.path.isdir(os.path.join(REAL_PROJECTS, v))), folder)
            f = next((v for v in catalog.name_variants(f) if os.path.exists(os.path.join(REAL_PROJECTS, folder, v))), f)
            out.append(folder + "/" + f)
        return out

    def _sysroot(self):
        """The sandbox's own /etc/xdg/autostart + program dirs (NFUA_STARTUP_SYSROOT), so the
        "kept off" rows never depend on which packages the real system has (xiccd and orca were
        removed 2026-11-16 and two tests crashed).  Every kept-off catalog item gets a system entry
        (a copy of the real one when it exists, for its OnlyShowIn lines, else a stand-in) and a
        stub for the program it names; a missing override is written as Hidden=true (kept off)."""
        sys.path.insert(0, APP)
        import catalog
        import engine
        items = catalog.load(self.app_config).items
        self.sysroot = os.path.join(self.root, "sysroot")
        auto = os.path.join(self.sysroot, "etc/xdg/autostart")
        os.makedirs(auto)
        os.makedirs(os.path.join(self.sysroot, "usr/bin"))
        for d in items:
            if d.get("kind") != "kept-off" or not d.get("file"):
                continue
            name = os.path.basename(d["file"])
            real = os.path.join("/etc/xdg/autostart", name)
            try:
                text = open(real).read()
            except OSError:
                stem = name[:-8]
                text = f"[Desktop Entry]\nType=Application\nName={stem}\nExec={stem}\n"
            open(os.path.join(auto, name), "w").write(text)
            for prog in engine.entry_programs(text):
                stub = os.path.join(self.sysroot, prog.lstrip("/") if "/" in prog else os.path.join("usr/bin", prog))
                os.makedirs(os.path.dirname(stub), exist_ok=True)
                open(stub, "w").write("")
            override = os.path.join(self.config, "autostart", name)
            if not os.path.exists(override):
                open(override, "w").write("[Desktop Entry]\nHidden=true\n")

    def _system_bus(self):
        """The stand-in system bus: a private dbus-daemon + a stand-in systemd1 Manager
        (tests/standin_systemd1.py), the address in NFUA_STARTUP_SYSTEM_BUS. Never the real system
        bus; not tagged as a sandbox process (a simulated logout keeps it); stopped by pid in
        cleanup() and with this test process (PR_SET_PDEATHSIG)."""
        import ctypes
        e = {"PATH": "/usr/bin:/bin", "HOME": self.home, "FAKE_STATE": self.state, "FAKE_LOG": self.logf,
             "XDG_RUNTIME_DIR": os.path.join(self.root, "sysbus"), "QT_NO_XDG_DESKTOP_PORTAL": "1",
             "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent", "PYTHONDONTWRITEBYTECODE": "1"}
        os.makedirs(e["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)

        def die_with_parent():
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
        self.sysbus_proc = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "standin_systemd1.py"), "--own-bus", os.path.join(self.root, "sysbus")],
            env=e, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, preexec_fn=die_with_parent)
        line = self.sysbus_proc.stdout.readline().strip()
        if not line.startswith("READY "):
            raise RuntimeError("the stand-in system bus did not start: %r" % line)
        self.sysbus = line.split(" ", 1)[1]

    def set_polkit(self, answer):
        """The stand-in polkit's answer: "ask" (the password prompt; plain calls need it), "no", "yes"."""
        s = self.state_json()
        s["polkit"] = answer
        json.dump(s, open(self.state, "w"))

    def env(self):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) and k not in (
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY")}
        e.update(HOME=self.home, XDG_CONFIG_HOME=self.config,
                 XDG_DATA_HOME=os.path.join(self.home, ".local", "share"),
                 XDG_CACHE_HOME=os.path.join(self.home, ".cache"),
                 NFUA_STARTUP_FAKE_BIN=self.bin, NFUA_STARTUP_SANDBOX=self.tag,
                 NFUA_STARTUP_SYSROOT=self.sysroot, NFUA_STARTUP_PROJECTS=self.projects,
                 FAKE_STATE=self.state, FAKE_LOG=self.logf, NFUA_STARTUP_SYSTEM_BUS=self.sysbus,
                 NFUA_STARTUP_SANDBOX_OWNER=str(self.owner), NFUA_STARTUP_SANDBOX_ROOT=self.root,
                 NFUA_HARNESS=os.environ.get("NFUA_HARNESS", "sandbox"),
                 PATH=self.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
                 DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent", PYTHONDONTWRITEBYTECODE="1",
                 XDG_CURRENT_DESKTOP=os.environ.get("NFUA_STARTUP_TEST_DESKTOP", "XFCE"))
        return e

    def enter(self):
        """Point this test process at the sandbox (engine reads os.environ)."""
        self._saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(self.env())

    def leave(self):
        os.environ.clear()
        os.environ.update(self._saved)

    def systemctl(self, *args):
        return subprocess.run([os.path.join(self.bin, "systemctl")] + list(args), env=self.env(),
                              capture_output=True, text=True)

    def state_json(self):
        return json.load(open(self.state))

    def calls(self):
        try:
            return [json.loads(l) for l in open(self.logf)]
        except OSError:
            return []

    # ---- session simulation
    def procs(self):
        """[(pid, argv)] of live sandbox processes."""
        out = []
        tagb = f"NFUA_STARTUP_SANDBOX={self.tag}".encode()
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == os.getpid():
                continue
            try:
                if tagb not in open(f"/proc/{d}/environ", "rb").read().split(b"\0"):
                    continue
                argv = open(f"/proc/{d}/cmdline", "rb").read().rstrip(b"\0").split(b"\0")
                stat = open(f"/proc/{d}/stat").read()
                if ") Z" in stat:
                    continue
                out.append((int(d), [a.decode() for a in argv]))
            except OSError:
                continue
        return out

    def running(self, fragment):
        return [p for p, argv in self.procs() if any(fragment in a for a in argv)]

    def logout(self):
        for pid, _argv in self.procs():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        for _ in range(100):
            if not self.procs():
                break
            time.sleep(0.02)
        st = self.state_json()
        for scope in st.values():
            if isinstance(scope, dict):
                for u in scope.values():
                    if isinstance(u, dict):
                        u.pop("pid", None)
                        if u.get("active") and "memory" in u:
                            pass        # config stays as written on disk
                        u["active"] = False
        json.dump(st, open(self.state, "w"))

    def login(self, check=True, wait_check=True):
        """New session: every visible autostart entry starts as
        app-<name>@autostart.service (like systemd-xdg-autostart-generator), then our login check."""
        import shlex
        sys.path.insert(0, APP)
        import engine
        self.logout()
        st = self.state_json()
        autodir = os.path.join(self.config, "autostart")
        for n in sorted(os.listdir(autodir)):
            if not n.endswith(".desktop"):
                continue
            text = open(os.path.join(autodir, n)).read()
            if engine.is_hidden(text):
                continue
            argv = engine.parse_exec(text)
            if not argv or n.startswith(("nfua-startup-check", "autorunstuner-check")):
                continue
            if argv[0] in ("sh", "nvidia-settings") or "nvidia-settings" in " ".join(argv):
                continue        # the monitor one-shot: not run in tests
            env = self.env()
            p = subprocess.Popen(argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.home)
            st["user"][engine.autostart_unit(n)] = {"enabled": True, "pid": p.pid, "active": True}
        json.dump(st, open(self.state, "w"))
        time.sleep(0.4)
        if check:
            r = subprocess.run(["python3", os.path.join(APP, "run.py"), "--check", "--no-wait"], env=self.env(),
                               capture_output=True, text=True, timeout=120)
            assert r.returncode == 0, r.stderr
            time.sleep(0.3)
            return r.stdout
        return ""

    def cleanup(self):
        """Stop every sandbox process, then check nothing is left (self.leaks: what had to be killed
        after the normal stop, plus anything still alive). Runs once (also at exit)."""
        if self._done:
            return self.leaks
        self._done = True
        self.logout()
        proc = getattr(self, "sysbus_proc", None)
        if proc is not None and proc.poll() is None:       # by pid: the stand-in stops its own bus
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        left = self.procs()
        for pid, _argv in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.leaks = [" ".join(a)[:160] for _p, a in left]
        if not self.keep:
            shutil.rmtree(self.root, ignore_errors=True)
        return self.leaks
