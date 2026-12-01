"""Test harness: a private X screen, window manager and config folders; never the real desktop.

  * Xvfb on its own display :100 or higher (:0-:99 belong to LightDM's Switch user and Claude's
    browser), 3840x2160 like the real screen
  * the tests run under `dbus-run-session` (tests/all.sh), so the session bus is private
  * XDG_CONFIG_HOME / XDG_DATA_HOME / XDG_CACHE_HOME point into a temp folder
  * the app runs as its own instance (NFUA_TASKMGR_INSTANCE) with the test hook on
  * nothing here signals, renices or stops a process the test did not start itself

The app is driven through its test hook (`nfua-taskmgr --test "<words>"`), which returns JSON.
Confirmation boxes are always read (and their text checked) before they are answered, and
only ever answered by name.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse

REAL_HOME = os.environ.get("REAL_HOME") or os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APPS_DIR = os.path.dirname(os.path.realpath(ROOT))   # the folder holding the shell apps (nfua-common, nfua-startup, ...)
BUILD = os.environ.get("TM_BUILD") or os.path.join(ROOT, "build")     # tests/all.sh picks a fresh one when build/ is stale
BIN = os.environ.get("TM_BIN") or os.path.join(BUILD, "nfua-taskmgr")
DUMMIES = os.path.join(BUILD, "tm-dummies")

PASSED = 0
FAILED = []


def check(name, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
        if os.environ.get("TM_VERBOSE"):
            print(f"  ok   {name}")
    else:
        FAILED.append(name)
        print(f"  FAIL {name} {detail}")
    return bool(cond)


def summary(title):
    print(f"== {title}: {PASSED} checks passed, {len(FAILED)} failed")
    for f in FAILED:
        print(f"   failed: {f}")
    return 1 if FAILED else 0


def wait_for(fn, timeout=6.0, step=0.05):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(") ", 1)[1][0] != "Z"
    except OSError:
        return False


def start_xvfb(size="3840x2160"):
    """A private Xvfb on the first free display from :100 up. Never :0-:99: LightDM takes :1, :2 ... for
    Switch user, :99 is Claude's own browser. Xvfb does not search upward from a given number (a taken
    number is fatal), so try the next number until one starts. Returns (process, ":N")."""
    for n in range(100, 400):
        if os.path.exists(f"/tmp/.X{n}-lock") or os.path.exists(f"/tmp/.X11-unix/X{n}"):
            continue
        r, w = os.pipe()
        p = subprocess.Popen(["Xvfb", f":{n}", "-displayfd", str(w), "-screen", "0", f"{size}x24", "-dpi", "96",
                              "-nolisten", "tcp", "-noreset"], pass_fds=(w,), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        os.close(w)
        num = b""
        end = time.monotonic() + 10
        while not num.endswith(b"\n") and time.monotonic() < end:
            chunk = os.read(r, 16)
            if not chunk:                      # Xvfb ended: the number was taken after all, take the next
                break
            num += chunk
        os.close(r)
        if num.strip() == str(n).encode():
            return p, f":{n}"
        if p.poll() is None:
            p.kill()
        p.wait()
    raise RuntimeError("no free display from :100 to :399 for the test X server")



class Session:
    def __init__(self, wm=True, scale="2", extra_env=None, home=None, screen="3840x2160"):
        self.tmp = tempfile.mkdtemp(prefix="w10tm-test.")
        self.procs = []
        self.own_pids = []
        self.app = None
        self.instance = f"test{os.getpid()}"
        # Inside the shared harness (the library's nfua_hidden, used by the suite that presses real
        # keys): its hidden screen and window manager are used, nothing of them is started or ended here.
        self.shared = os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("W10_HIDDEN_DISPLAY", "")
        if self.shared:
            assert self.shared not in (":0", ":0.0", ":", "") and os.environ.get("DISPLAY") == self.shared
            self.xvfb = None
            self.display = self.shared
            wm = False
        else:
            self.xvfb, self.display = start_xvfb(screen)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) and k not in (
            "SESSION_MANAGER", "QT_QPA_PLATFORMTHEME", "QT_SCREEN_SCALE_FACTORS", "QT_QPA_PLATFORM", "DESKTOP_STARTUP_ID")}
        # Strip temporary FUSE mount entries (e.g. AppImage mounts without icon-theme.cache) from XDG_DATA_DIRS.
        if env.get("XDG_DATA_DIRS"):
            cleaned_dirs = [p for p in env["XDG_DATA_DIRS"].split(":") if p and "/.mount_" not in p]
            env["XDG_DATA_DIRS"] = ":".join(cleaned_dirs) or "/usr/local/share:/usr/share"
        env.update(DISPLAY=self.display, QT_QPA_PLATFORM="xcb",
                   XDG_CONFIG_HOME=os.path.join(self.tmp, "config"), XDG_DATA_HOME=os.path.join(self.tmp, "data"),
                   XDG_CACHE_HOME=os.path.join(self.tmp, "cache"),
                   NFUA_TASKMGR_INSTANCE=self.instance, NFUA_TASKMGR_TEST="1", NFUA_TASKMGR_NO_SUDO="1",
                   NFUA_TASKMGR_NO_BOOST="1",
                   NFUA_SHELL_REGION="en_US:en_US",      # a fixed regional format (test_look.py clears it and uses a file)
                   NFUA_SHELL_THEME="dark")              # a fixed look, whatever the user chose (test_theme.py sets light or a file)
        # sudo is a stand-in that records and answers (tests/fakesudo.py): no test reaches real root
        fakebin = os.path.join(self.tmp, "sudobin")
        os.makedirs(fakebin, exist_ok=True)
        os.symlink(os.path.join(ROOT, "tests", "fakesudo.py"), os.path.join(fakebin, "sudo"))
        # ...and so is pkexec (tests/fakepkexec.py): never the real one, its polkit agent or its dialog
        os.symlink(os.path.join(ROOT, "tests", "fakepkexec.py"), os.path.join(fakebin, "pkexec"))
        self.sudo_log = os.path.join(self.tmp, "sudo-calls.jsonl")
        self.sudo_answers = os.path.join(self.tmp, "sudo-answers.json")
        self.pkexec_log = os.path.join(self.tmp, "pkexec-calls.jsonl")
        self.pkexec_mode = os.path.join(self.tmp, "pkexec-mode")
        env.update(PATH=fakebin + os.pathsep + env.get("PATH", "/usr/bin:/bin"),
                   TM_FAKE_SUDO_LOG=self.sudo_log, TM_FAKE_SUDO_ANSWERS=self.sudo_answers,
                   TM_FAKE_PKEXEC_LOG=self.pkexec_log, TM_FAKE_PKEXEC_MODE_FILE=self.pkexec_mode)
        if scale:
            env["QT_SCREEN_SCALE_FACTORS"] = scale       # as the real Xfce login sets it
        self._fonts = os.path.join(REAL_HOME, ".config", "fontconfig")
        env["HOME"] = home or os.path.join(self.tmp, "home")    # a throwaway HOME: nothing writes the real one
        os.makedirs(env["HOME"], exist_ok=True)
        if extra_env:
            env.update(extra_env)
            if not env["PATH"].startswith(fakebin + os.pathsep):     # a test's own PATH keeps the stand-in first
                env["PATH"] = fakebin + os.pathsep + env["PATH"]
        for d in ("config", "data", "cache"):
            os.makedirs(os.path.join(self.tmp, d), exist_ok=True)
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):   # (a test may point them elsewhere)
            os.makedirs(env[k], exist_ok=True)
        real_fonts = os.path.join(REAL_HOME, ".local", "share", "fonts")
        if os.path.isdir(real_fonts) and not os.path.exists(os.path.join(env["XDG_DATA_HOME"], "fonts")):
            os.symlink(real_fonts, os.path.join(env["XDG_DATA_HOME"], "fonts"))   # the user's own fonts, read only
        if os.path.isdir(self._fonts):                   # a copy of the real font rules (hard pixels)
            shutil.copytree(self._fonts, os.path.join(env["XDG_CONFIG_HOME"], "fontconfig"), dirs_exist_ok=True)
        self.env = env
        if wm:
            self.wm = subprocess.Popen(["xfwm4", "--compositor=off", "--sm-client-disable"], env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            wait_for(lambda: subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], env=env, capture_output=True,
                                            text=True).stdout.count("window id"), 8)
        else:
            self.wm = None

    # ---------------------------------------------------------------- the app
    def start(self, *args, env=None, wait=True):
        e = dict(self.env)
        if env:
            e.update(env)
        self.app_env = e
        self.err = open(os.path.join(self.tmp, "stderr.log"), "ab")
        self.app = subprocess.Popen([BIN] + list(args), env=e, stdout=subprocess.DEVNULL, stderr=self.err,
                                    start_new_session=True)
        if wait:
            ok = wait_for(lambda: self.tm("dump", quiet=True) is not None, 10)
            if not ok:
                raise RuntimeError("the app did not come up: " + self.stderr())
        return self.app

    def client(self, *args, timeout=15):
        """Runs a second launch (what the hotkey does); returns (exit code, stdout, seconds)."""
        t = time.monotonic()
        p = subprocess.run([BIN] + list(args), env=self.app_env, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), time.monotonic() - t

    def tm(self, *words, quiet=False):
        line = " ".join(urllib.parse.quote(str(w), safe="") for w in words)
        try:
            p = subprocess.run([BIN, "--test", line], env=self.app_env, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return None
        if p.returncode != 0 or not p.stdout.strip():
            if not quiet:
                print("   test hook gave no answer for", words, p.stderr[-300:])
            return None
        try:
            return json.loads(p.stdout)
        except ValueError:
            if not quiet:
                print("   test hook answer is not JSON:", p.stdout[:300])
            return None

    def dump(self):
        return self.tm("dump") or {}

    def tab(self, name):
        self.tm("tab", name)
        return wait_for(lambda: (lambda d: d if d.get("tab") == name else None)(self.dump()), 5)

    def refresh(self):
        """Ask for a fresh snapshot and wait until it is shown."""
        before = self.dump().get("stats", {}).get("snapshotMs", 0)
        self.tm("refresh")
        return wait_for(lambda: (lambda d: d if d.get("stats", {}).get("snapshotMs", 0) > before else None)(self.dump()), 5)

    def dialogs(self):
        return self.dump().get("dialogs", [])

    def wait_dialog(self, name, timeout=6):
        return wait_for(lambda: next((d for d in self.dialogs() if d["name"] == name), None), timeout)

    def answer(self, name, button):
        r = self.tm("answer", name, button)
        ok = bool(r and r.get("ok"))
        if ok:
            wait_for(lambda: not any(d["name"] == name for d in self.dialogs()), 4)
        return ok

    def stderr(self):
        try:
            self.err.flush()
            with open(os.path.join(self.tmp, "stderr.log"), "rb") as f:
                return f.read().decode("utf-8", "replace")
        except (OSError, AttributeError):
            return ""

    def app_pid(self):
        return self.app.pid if self.app else 0

    # ---------------------------------------------------------------- helpers processes
    def sudo_calls(self):
        """The calls the sudo stand-in received (argv lists, sudo's options included)."""
        try:
            with open(self.sudo_log) as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def pkexec_calls(self):
        """The calls the pkexec stand-in received (argv lists)."""
        try:
            with open(self.pkexec_log) as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def fake_system_manager(self, units):
        """Starts tests/fakesystemd1.py on this test's private session bus (never the system bus) for the
        units file UNITS (tests/fakesystemctl.py's format). Returns the environment that points the app
        at it (NFUA_TASKMGR_SYSTEM_BUS) and at the systemctl stand-in for the listing; None when the
        private bus or the stand-in is missing."""
        address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        if not address or "/run/user/%d/bus" % os.getuid() in address:
            return None                             # only the private bus of tests/all.sh's dbus-run-session
        ready = units + ".ready"
        self.spawn(["python3", os.path.join(HERE, "fakesystemd1.py"), ready],
                   env={"FAKE_UNITS": units, "FAKE_SYSTEMD_BUS": address})
        if not wait_for(lambda: os.path.exists(ready), 8):
            return None
        return {"NFUA_TASKMGR_SYSTEMCTL": os.path.join(HERE, "fakesystemctl.py"), "FAKE_UNITS": units,
                "NFUA_TASKMGR_SYSTEM_BUS": address}

    @staticmethod
    def system_manager_calls(units):
        """The calls the stand-in system manager received: {"method", "args", "interactive"} dicts."""
        try:
            with open(units + ".dbus.log") as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def spawn(self, argv, **kw):
        """A process owned by this test (killed in close())."""
        e = dict(self.env)
        e.update(kw.pop("env", {}))
        p = subprocess.Popen(argv, env=e, stdout=kw.pop("stdout", subprocess.DEVNULL), stderr=subprocess.DEVNULL,
                             start_new_session=True, **kw)
        self.procs.append(p)
        return p

    def marker(self):
        """What every process this test started carries in its environment."""
        return f"NFUA_TASKMGR_INSTANCE={self.instance}".encode()

    def named(self, name, own=True):
        """PIDs of processes called NAME (comm, or the file name of the program / its script) that this test
        started (own=True: its marker and its hidden DISPLAY are in their environment) or that it
        did NOT start (own=False). Never used to signal anything that is not the test's own."""
        out = []
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == os.getpid():
                continue
            try:
                with open(f"/proc/{d}/comm") as f:
                    comm = f.read().strip()
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    argv = f.read().decode("utf-8", "replace").split("\0")
                if comm != name and name not in [os.path.basename(a) for a in argv[:3]]:
                    continue
                with open(f"/proc/{d}/environ", "rb") as f:
                    env = f.read().split(b"\0")
            except OSError:
                continue
            mine = self.marker() in env and f"DISPLAY={self.display}".encode() in env
            if mine == own:
                out.append(int(d))
        return out

    def started_from(self, folder):
        """PIDs of this user's processes whose program or script (argv[0] / argv[1]) is a file inside
        FOLDER, a folder of this test's own (e.g. its temp folder): what the test may signal, by PID,
        never by name alone."""
        folder = os.path.realpath(folder).rstrip("/") + "/"
        out = []
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == os.getpid():
                continue
            try:
                if os.stat(f"/proc/{d}").st_uid != os.getuid():
                    continue
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    argv = f.read().decode("utf-8", "replace").split("\0")
            except OSError:
                continue
            if any(a.startswith("/") and os.path.realpath(a).startswith(folder) for a in argv[:2]):
                out.append(int(d))
        return out

    def kill_own(self, name, rounds=20):
        """SIGKILL the test's own processes called NAME, by PID, until none is left (they may fork)."""
        assert self.display not in (":0", ":0.0", "")
        for _ in range(rounds):
            pids = self.named(name)
            if not pids:
                return True
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            time.sleep(0.05)
        return not self.named(name)

    def dummies(self, n, busy=False):
        """N idle "tm-dummy" processes under a detached "tm-dummies" parent. Returns the parent's PID."""
        out = subprocess.run([DUMMIES, str(n), "detach"] + (["busy"] if busy else []), env=self.env,
                             capture_output=True, text=True).stdout
        pid = int(out.split()[1])
        self.own_pids.append(pid)
        wait_for(lambda: len(subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()) >= n, 20)
        return pid

    def window(self, title, wm_class="tmtestwin", script_name=None):
        """A small real window owned by the test (python3 + tkinter-free Xlib via xmessage)."""
        path = os.path.join(self.tmp, script_name or f"{wm_class}.py")
        with open(path, "w") as f:
            f.write(WINDOW_SCRIPT)
        p = self.spawn(["python3", path, title, wm_class])
        wait_for(lambda: title in subprocess.run(["xprop", "-root", "_NET_CLIENT_LIST"], env=self.env, capture_output=True,
                                                 text=True).stdout or self._has_window(title), 8)
        return p

    def _has_window(self, title):
        out = subprocess.run(["xwininfo", "-root", "-tree"], env=self.env, capture_output=True, text=True).stdout
        return title in out

    def close(self):
        err = self.stderr()
        for mark in ("AddressSanitizer", "runtime error:", "Segmentation fault", "ASSERT"):
            if mark in err:
                at = err.index(mark)
                check(f"no {mark} in the app's output", False, err[max(0, at - 200):at + 1500])
        if self.app and self.app.poll() is None:
            try:
                self.client("--quit", timeout=5)
            except Exception:                   # noqa: BLE001
                pass
            try:
                self.app.wait(4)
            except subprocess.TimeoutExpired:
                self.app.kill()
        for p in self.procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)       # only process groups this test created
                except OSError:
                    pass
        for pid in self.own_pids:                  # detached dummy parents this test started
            try:
                with open(f"/proc/{pid}/comm") as f:
                    if f.read().strip() == "tm-dummies":
                        os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        for p in (self.wm, self.xvfb):
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
        if os.environ.get("TM_KEEP"):
            print("   kept", self.tmp)
        elif self.tmp.startswith(os.path.join(tempfile.gettempdir(), "w10tm-test.")):
            shutil.rmtree(self.tmp, ignore_errors=True)


# A plain Qt window with a title and WM_CLASS of the test's choosing.
WINDOW_SCRIPT = r'''
import os, signal, sys
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
from PyQt6.QtWidgets import QApplication, QLabel
app = QApplication([sys.argv[0], "-name", sys.argv[2]])
app.setDesktopFileName(sys.argv[2])
w = QLabel("test window")
w.setWindowTitle(sys.argv[1])
w.resize(300, 120)
w.show()
signal.signal(signal.SIGTERM, lambda *a: app.quit())
from PyQt6.QtCore import QTimer
t = QTimer(); t.timeout.connect(lambda: None); t.start(200)
sys.exit(app.exec())
'''


def find_rows(dump, pred, rows=None, out=None):
    """All rows (any depth) of a Processes / Users dump for which pred(row) holds."""
    out = [] if out is None else out
    for r in (dump.get("data", {}).get("rows", []) if rows is None else rows):
        if pred(r):
            out.append(r)
        find_rows(dump, pred, r.get("children", []), out)
    return out
