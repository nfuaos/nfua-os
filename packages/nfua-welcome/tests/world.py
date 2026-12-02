"""A fenced fake world for Welcome's tests (inside nfua_hidden / nfua_noscreen only).

* HOME is the harness's throwaway home (checked); every write of Welcome must land inside $W
  ($NFUA_WELCOME_FENCE).
* Programs: only the stand-ins of tests/standins ($NFUA_WELCOME_STANDINS, first on a PATH
  without the real ~/.local/bin); their state is JSON files in a fresh folder.
* Autostart folders, /proc and the XKB rules file are the world's own.
* fingerprint(): the real keyboard settings file, the real Studio files and the real Welcome
  marker folder, to prove a test changed none of them.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
STANDINS = os.path.join(HERE, "tests", "standins")
RULES = os.path.join(HERE, "tests", "data", "rules.lst")


def real_home():
    return os.environ.get("REAL_HOME") or ""


def check_harness():
    w = os.environ.get("W")
    home = os.environ.get("HOME", "")
    if not w or not os.path.realpath(home).startswith(os.path.realpath(w) + os.sep):
        sys.exit("FAIL not inside the test harness's throwaway home (W=%r HOME=%r)" % (w, home))
    if os.path.realpath(home) == os.path.realpath(real_home() or "/nonexistent"):
        sys.exit("FAIL HOME is the real home")


REAL_FILES = (".config/xfce4/xfconf/xfce-perchannel-xml/keyboard-layout.xml",
              ".config/nfua/shell/theme.json", ".config/nfua/shell/icons.json",
              ".config/nfua/settings/config.json", ".config/nfua/startmenu/config.json")
REAL_DIRS = (".config/nfua/studio", ".local/share/nfua/studio", ".local/state/nfua/studio",
             ".config/nfua/welcome", ".local/state/nfua/welcome")
SYSTEM_FILES = ("/etc/default/keyboard", "/etc/X11/xorg.conf.d/00-keyboard.conf")


def _sig(p):
    try:
        st = os.lstat(p)
    except OSError:
        return None
    if os.path.isdir(p):
        return "dir"
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            h.update(f.read())
    except OSError:
        return "unreadable %d" % st.st_size
    return h.hexdigest()


def fingerprint():
    rh = real_home()
    out = {}
    if rh:
        for rel in REAL_FILES:
            out[rel] = _sig(os.path.join(rh, rel))
        for rel in REAL_DIRS:
            base = os.path.join(rh, rel)
            out[rel] = _sig(base)
            for root, _dirs, files in os.walk(base):
                for n in files:
                    p = os.path.join(root, n)
                    out[os.path.relpath(p, rh)] = _sig(p)
    for p in SYSTEM_FILES:
        out[p] = _sig(p)
    return out


class World:
    def __init__(self, xkb=None, xfconf=None, shortcuts=None, studio=None, startmenu=None, explorer=None, settings=None,
                 frames=None, install=None, select=False, catalog=None, gaming=None, ge_proton=None, desktops=None,
                 autostart=None, procs=None, programs=None, system_keyboard=None,
                 locale1=None, network=None, restore=None, gpus=None, secure_boot=None):
        check_harness()
        self.root = tempfile.mkdtemp(prefix="world-", dir=os.environ["W"])
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.state)
        self.xdg = os.path.join(self.root, "xdg")
        os.makedirs(os.path.join(self.xdg, "autostart"))
        self.proc = os.path.join(self.root, "proc")
        os.makedirs(self.proc)
        self.bin = STANDINS
        if programs is not None:                    # only some stand-ins (links into the stand-in folder)
            self.bin = os.path.join(self.root, "bin")
            os.makedirs(self.bin)
            for n in programs:
                os.symlink(os.path.join(STANDINS, n), os.path.join(self.bin, n))
        xkb = xkb or {"model": "pc105", "layout": "us", "variant": "", "options": ""}
        self.write("xkb.json", xkb)
        # the system default (/etc/default/keyboard) the installer wrote: the same as the session's
        # unless a test gives its own text
        self.system_keyboard = os.path.join(self.root, "default-keyboard")
        with open(self.system_keyboard, "w") as f:
            f.write(system_keyboard if system_keyboard is not None else
                    'XKBMODEL="%s"\nXKBLAYOUT="%s"\nXKBVARIANT="%s"\nXKBOPTIONS="%s"\n'
                    % (xkb.get("model", ""), xkb.get("layout", ""), xkb.get("variant", ""), xkb.get("options", "")))
        self.write("xfconf-keyboard-layout.json", xfconf if xfconf is not None else {})
        if shortcuts is not None:
            self.write("xfconf-xfce4-keyboard-shortcuts.json", shortcuts)
        if studio is not None:
            self.write("studio.json", studio)
        if startmenu is not None:
            self.write("startmenu.json", startmenu)
        if explorer is not None:
            self.write("explorer.json", explorer)
        if settings is not None:
            self.write("settings.json", settings)
        if frames is not None:
            self.write("frames.json", frames)
        if install is not None:
            self.write("install.json", install)
        if catalog is not None:
            self.write("catalog.json", catalog)
        if gaming is not None:
            self.write("gaming.json", gaming)
        if ge_proton is not None:
            self.write("geproton.json", ge_proton)
        self.app_dir = os.path.join(self.root, "apps")
        os.makedirs(self.app_dir, exist_ok=True)
        for dname in desktops or ():
            with open(os.path.join(self.app_dir, dname), "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=%s\n" % dname)
        if network is not None:
            self.write("network.json", network)
        if restore is not None:
            self.write("restore.json", restore)
        for name, text in (autostart or {}).items():
            with open(os.path.join(self.xdg, "autostart", name), "w") as f:
                f.write(text)
        for pid, comm in (procs or {}).items():
            os.makedirs(os.path.join(self.proc, str(pid)))
            with open(os.path.join(self.proc, str(pid), "comm"), "w") as f:
                f.write(comm + "\n")
        self.env = {"NFUA_WELCOME_STANDINS": STANDINS, "NFUA_WELCOME_STANDIN_STATE": self.state,
                    "NFUA_WELCOME_FENCE": os.environ["W"], "NFUA_WELCOME_TEST": "1",
                    "NFUA_WELCOME_PROC": self.proc, "NFUA_WELCOME_XKB_RULES": RULES,
                    "NFUA_WELCOME_SYSTEM_KEYBOARD": self.system_keyboard,
                    "NFUA_WELCOME_SYSROOT": None,
                    "NFUA_WELCOME_APP_DIRS": self.app_dir,
                    "XDG_CONFIG_DIRS": self.xdg, "PATH": self.bin + ":/usr/bin:/bin",
                    "NFUA_WELCOME_STANDIN_SELECT": "1" if select else "0"}
        if gpus is not None or secure_boot is not None:
            sysroot = os.path.join(self.root, "sysroot")
            pci = os.path.join(sysroot, "sys", "bus", "pci", "devices")
            os.makedirs(pci, exist_ok=True)
            for idx, g in enumerate(gpus or ()):
                slot = g.get("slot") or ("0000:0%d:00.0" % (idx + 1))
                d = os.path.join(pci, slot)
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "vendor"), "w") as f:
                    f.write(str(g.get("vendor", "0x10de")) + "\n")
                with open(os.path.join(d, "class"), "w") as f:
                    f.write(str(g.get("class", "0x030000")) + "\n")
                if g.get("device") is not None:
                    with open(os.path.join(d, "device"), "w") as f:
                        f.write(str(g["device"]) + "\n")
                drv = g.get("driver") or ""
                if drv:
                    os.symlink("../../../../bus/pci/drivers/" + drv, os.path.join(d, "driver"))
            if secure_boot is not None:
                efi = os.path.join(sysroot, "sys", "firmware", "efi", "efivars")
                os.makedirs(efi, exist_ok=True)
                with open(os.path.join(efi, "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"), "wb") as f:
                    f.write(b"\x06\x00\x00\x00" + (b"\x01" if secure_boot else b"\x00"))
            self.env["NFUA_WELCOME_SYSROOT"] = sysroot
        from nfua_common import automation
        for k in automation.keys():
            self.env[k] = None
        # Welcome's "system bus" is always the harness's private bus: the real system bus is never
        # reached; the stand-in localed (tests/standins/locale1.py) runs only when asked for
        self.env["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
        self.locale1_proc = None
        if locale1 is not None:
            self.locale1(locale1)

    def locale1(self, mode="ok"):
        """Start (once) the stand-in localed on the private bus and set its answer: ok / denied / noagent."""
        import subprocess
        import time
        with open(os.path.join(self.state, "locale1-mode"), "w") as f:
            f.write(mode)
        if self.locale1_proc is None:
            env = dict(os.environ, NFUA_WELCOME_STANDIN_STATE=self.state, PYTHONWARNINGS="ignore")
            self.locale1_proc = subprocess.Popen([sys.executable, os.path.join(STANDINS, "locale1.py")], env=env,
                                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            end = time.monotonic() + 10
            line = ""
            while time.monotonic() < end and "ready" not in line:
                line = self.locale1_proc.stdout.readline()
                if not line and self.locale1_proc.poll() is not None:
                    break
            if "ready" not in line:
                raise SystemExit("the stand-in localed did not start")
        return self

    def write(self, name, data):
        with open(os.path.join(self.state, name), "w") as f:
            json.dump(data, f)

    def read(self, name, default=None):
        try:
            with open(os.path.join(self.state, name)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def calls(self, prog=None):
        out = []
        try:
            with open(os.path.join(self.state, "calls.log")) as f:
                for line in f:
                    c = json.loads(line)
                    if prog is None or c["prog"] == prog:
                        out.append(c)
        except OSError:
            pass
        return out

    def apply(self, **extra):
        """Put the world's environment into this process (a later World replaces it)."""
        for k, v in dict(self.env, **extra).items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def child_env(self, **extra):
        env = dict(os.environ)
        for k, v in dict(self.env, **extra).items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        return env

    def clean(self):
        if self.locale1_proc is not None and self.locale1_proc.poll() is None:
            self.locale1_proc.terminate()                    # our own child, by its pid
            try:
                self.locale1_proc.wait(5)
            except Exception:  # noqa: BLE001
                self.locale1_proc.kill()
        shutil.rmtree(self.root, ignore_errors=True)


def clear_home_state():
    """Remove Welcome's own files in the throwaway home (between cases)."""
    check_harness()
    home = os.environ["HOME"]
    for rel in (".config/nfua/welcome", ".local/state/nfua/welcome"):
        p = os.path.join(home, rel)
        if os.path.realpath(p).startswith(os.path.realpath(os.environ["W"]) + os.sep):
            shutil.rmtree(p, ignore_errors=True)
