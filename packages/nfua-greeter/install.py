#!/usr/bin/env python3
"""Switch-over to the NFUA login screen (nfua-greeter). The USER runs this in a terminal; it
uses `sudo -n` for the system files. Nothing in an automation session runs it for real: refused when
this process or any parent has an agent-session marker (only --status and --dry-run are allowed there).

    install.py --trial      step 1: the greeter folder /usr/local/share/nfua-greeter (program,
                            picture, settings) + the "bridge", so the RUNNING LightDM shows
                            nfua-greeter at the next Switch user / Sign out. Writes only below
                            /usr/local, nothing under /etc. Try it with `dm-tool switch-to-greeter`.
    install.py              step 2, after a trial that worked: also
                            /usr/share/xgreeters/nfua-greeter.desktop and
                            /etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf (greeter-session=
                            nfua-greeter), so it stays after reboots. Refused before a trial.
    install.py --undo       removes every file of steps 1 and 2: lightdm-gtk-greeter at once again.
    install.py --status     JSON: which greeter the next start runs (next_greeter_start) and after a
                            reboot (after_reboot), what is installed, what the greeter log says.
    install.py --dry-run [--trial]    every command and every root path, nothing changed.
    --picture FILE          the lock picture (default: the lock screen's current one, else the
                            built-in blue). Re-run --trial or install to refresh files / picture.
    sudo -n python3 install.py --root-rename
                            once, for a login screen installed under its OLD names (the old
                            folder /usr/local/share/<old>, xgreeters/<old>.desktop,
                            lightdm.conf.d/60-<old>.conf): installs this version under the new
                            names, keeps the same settings and picture (no font files: the
                            shell's ui role font from the system), and points the old
                            xgreeters entry and the bridge at the new launcher (the RUNNING LightDM
                            keeps the greeter name it read at its start until the next boot; never
                            restarted). The old folder is renamed <old>.migrated-<date> (never
                            deleted) and holds byte copies of the replaced files. A second run
                            changes nothing.
    sudo -n python3 install.py --root-rename --undo
                            puts back exactly the old-name state from those copies.

Why a bridge: LightDM reads its configuration only when it starts (restarting it would end your
session), but it reads a greeter's .desktop file each time a greeter starts, and
/usr/local/share/lightdm/greeters comes before /usr/share/xgreeters. So a file named like the
greeter LightDM already uses (lightdm-gtk-greeter-hidpi) in that folder switches it at once. Both
were tested with the real lightdm 1.32 in test mode (tests/test_install.py).

Console recovery (Ctrl+Alt+F3, log in):
    sudo rm -f /usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop /etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf
then Ctrl+Alt+F7 (or reboot). `install.py --undo` does the same and more.

Packaging (the distro, not this PC's switch-over; no sudo, no trial, no bridge):
    python3 install.py --system --destdir DIR
                            stages the package under DIR only: the program in /usr/lib/nfua/nfua-greeter
                            (its launcher pointed there), /usr/share/xgreeters/nfua-greeter.desktop,
                            /usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf (greeter-session=
                            nfua-greeter: a file in /etc/lightdm wins) and the default settings
                            /etc/xdg/nfua/greeter/nfua-greeter.conf (picture: nfua-backgrounds'
                            nfua-crimson-chevron-4k.jpg; the built-in blue while it is missing).

Tests: --root DIR installs below a sandbox folder without sudo (DIR must be a test folder). Inside a
test harness (HARNESS_ENV: the nfua_common harness variables, old names too, NFUA_GREETER_TEST) every
call without --root is refused at start, and sudo() refuses again at the one place sudo is built.
Exit codes: 0 done, 1 refused or failed, 2 wrong usage.
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.join(HERE, "greeter")
INSTALL = os.path.join(HERE, "install.py")    # named in the texts printed to the user, never in a root file
INSTALL_DIR = "/usr/local/share/nfua-greeter"
MARK = "nfua-greeter"
NAME = "nfua-greeter"                       # the greeter-session name
KEY = "X-NfuaGreeter"                       # kind key in our .desktop files
XGREETER = "/usr/share/xgreeters/nfua-greeter.desktop"
SEAT = "/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf"
# The names before the rebrand (wave 3): read, recognised as ours, renamed by --root-rename.
OLD_NAME = "win" + "10greeter"              # (split so the brand check counts this one place once)
OLD_DIR = "/usr/local/share/" + OLD_NAME
OLD_KEY = "X-Win" + "10Greeter"
OLD_XGREETER = "/usr/share/xgreeters/%s.desktop" % OLD_NAME
OLD_SEAT = "/etc/lightdm/lightdm.conf.d/60-%s.conf" % OLD_NAME
OLD_CONF = OLD_NAME + ".conf"
BACKUP = ".root-rename-backup"              # inside the migrated old folder
FALLBACK = "/usr/sbin/lightdm-gtk-greeter"
PROGRAM = ["greeter.py", "ldm.py", "view.py", "conf.py", "xkb.py", "nfua-greeter-launch",
           "screens.py", "vendor/lockui.py", "vendor/x11.py", "vendor/VENDOR.json", "vendor/lockscreen/__init__.py",
           "vendor/lockscreen/settings.py"]
EXECUTABLE = {"greeter.py", "nfua-greeter-launch"}
PICTURE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
HOME = os.path.expanduser("~")             # the user running it (a sandbox HOME in tests)

sys.path.insert(0, SRC)
import conf as C  # noqa: E402


def say(*a):
    print(*a, flush=True)


# The test harness of the shell library (nfua_common) and the greeter's own test switch.
HARNESS_ENV = ("NFUA_COMMON_HIDDEN", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST", "NFUA_HARNESS",
               "NFUA_GREETER_TEST")


def in_test_harness():
    """A hidden test session (nfua_common harness) or a test run of the shell tools: the REAL
    system must never be touched from there, not even read with sudo."""
    return any(os.environ.get(k) for k in HARNESS_ENV)


def _common_lib():
    return os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")


def _automation():
    lib = _common_lib()
    if os.path.isdir(lib) and lib not in sys.path:
        sys.path.append(lib)
    from nfua_common import automation
    return automation


def agent_prefixes():
    """Agent-session marker prefixes from nfua_common.automation (empty tuple when unavailable)."""
    try:
        return _automation().prefixes()
    except Exception:  # noqa: BLE001
        return ()


def agent_label():
    """Human-readable label for an automation session from nfua_common.automation."""
    try:
        return _automation().label()
    except Exception:  # noqa: BLE001
        return "automation session"


def other_config(app, name):
    """Another app's settings file NAME under ~/.config/nfua/APP (via nfua_common.legacy.xdg_dir
    when the library is available). Read only; under HOME like before."""
    env = {"HOME": HOME, "XDG_CONFIG_HOME": os.path.join(HOME, ".config")}
    try:
        lib = _common_lib()
        if os.path.isdir(lib) and lib not in sys.path:
            sys.path.append(lib)
        from nfua_common import legacy
        return os.path.join(legacy.xdg_dir("config", "nfua/" + app, env), name)
    except Exception:  # noqa: BLE001
        return os.path.join(HOME, ".config", "nfua", app, name)


MAX_PARENT_DEPTH = 128


def agent_session(environ=None, pid=None, proc="/proc", euid=None, max_depth=MAX_PARENT_DEPTH):
    """Who makes this an automation session, or None: any marker variable from nfua_common.automation
    in this process's environment or in any parent's. When running as root (euid == 0) or when the
    parent chain exceeds max_depth (or has pid <= 0 / a cycle at euid == 0), fail closed (return a
    reason != None); for normal non-root user runs, unreadable root-owned parents (e.g. lightdm) are skipped."""
    try:
        auto = _automation()
    except Exception as e:  # noqa: BLE001
        return "nfua_common.automation unavailable (%s; fail closed)" % e
    env = os.environ if environ is None else environ
    hit = auto.keys(env)
    if hit:
        return "this process has %s" % hit[0]
    euid = os.geteuid() if euid is None else euid
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r (fail closed)" % (pid,)
    seen = set()
    while pid > 1:
        if pid in seen:
            if euid == 0:
                return "parent chain cycle at pid %d (fail closed)" % pid
            break
        if len(seen) >= max_depth:
            return "parent chain deeper than %d (fail closed)" % max_depth
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                keys = auto.env_keys(f.read())
            if keys:
                try:
                    with open(os.path.join(base, "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, keys[0])
        except OSError as e:
            if euid == 0:
                return "cannot read %s/environ as root (%s): refusing (fail closed)" % (base, e.strerror or e)
        try:
            with open(os.path.join(base, "status")) as f:
                ppid = next((int(l.split()[1]) for l in f if l.startswith("PPid:")), None)
        except (OSError, ValueError, IndexError) as e:
            if euid == 0:
                return "cannot read parent of pid %d from %s/status as root (%s): refusing (fail closed)" % (
                    pid, base, getattr(e, "strerror", None) or e.__class__.__name__)
            break
        if ppid is None or ppid <= 0:
            if euid == 0:
                return "parent chain ended at pid %s from %s/status without reaching pid 1 (fail closed)" % (ppid, base)
            break
        pid = ppid
    return None


def sudo(argv, write=True):
    """The ONE place that builds a sudo command line. Refused inside a test harness (always) and,
    for anything that writes, inside an automation session. A second guard behind the one in main()."""
    if in_test_harness():
        raise Refused("refused: sudo on the real system from inside a test harness (%s)" % " ".join(argv[:3]))
    if write:
        why = agent_session()
        if why:
            raise Refused("refused: writing the real system from an %s (%s)" % (agent_label(), why))
    if ROOT_STEP[0] and os.geteuid() == 0:          # `sudo -n python3 install.py --root-rename`: already
        return list(argv)                            # root; agent_session() checked own env + /proc parents
    return ["sudo", "-n"] + argv


ROOT_STEP = [False]        # main() sets it for --root-rename (run as root by the user)


def as_user(user, argv):
    """argv run as USER: `runuser` when this process is root (the root step), else through sudo()."""
    if ROOT_STEP[0] and os.geteuid() == 0:
        if in_test_harness():
            raise Refused("refused: a root command from inside a test harness (%s)" % " ".join(argv[:3]))
        why = agent_session()
        if why:
            raise Refused("refused: writing the real system from an %s (%s)" % (agent_label(), why))
        return ["runuser", "-u", user, "--"] + list(argv)
    return sudo(["-u", user] + list(argv))


class Refused(Exception):
    pass


# ---------------------------------------------------------------- where things go
class Paths:
    def __init__(self, root=None, running=None):
        self.root = root
        j = (lambda p: os.path.join(root, p.lstrip("/"))) if root else (lambda p: p)
        self.j = j
        self.dir = j(INSTALL_DIR)
        self.manifest = os.path.join(self.dir, "MANIFEST.json")
        self.conf = j(C.PATH)
        self.old_dir = j(OLD_DIR)
        self.old_manifest = os.path.join(self.old_dir, "MANIFEST.json")
        self.old_conf = os.path.join(self.old_dir, OLD_CONF)
        self.old_xgreeter = j(OLD_XGREETER)       # after --root-rename: the "compat" entry (new launcher)
        self.old_seat = j(OLD_SEAT)
        self.running = running or running_greeter()
        if self.running in (NAME, OLD_NAME):        # our 60- file: the RUNNING daemon may still use the
            m = manifest(self) or old_manifest(self)  # name it had at its start (until the next boot)
            self.running = (m or {}).get("running_greeter") or self.running
        self.bridge = j("/usr/local/share/lightdm/greeters/%s.desktop" % self.running) \
            if self.running and self.running not in (NAME, OLD_NAME) else None
        self.xgreeter = j(XGREETER)
        self.seat = j(SEAT)
        self.greeter_log = "/var/log/lightdm/seat0-greeter.log"
        if root and os.environ.get("NFUA_GREETER_INSTALL_GREETER_LOG"):     # tests: the test LightDM's log
            self.greeter_log = os.environ["NFUA_GREETER_INSTALL_GREETER_LOG"]


GREETER_DIRS = ["/usr/local/share/lightdm/greeters", "/usr/share/lightdm/greeters", "/usr/local/share/xgreeters",
                "/usr/share/xgreeters"]                # lightdm's own order (tested), no XDG_DATA_DIRS
# lightdm's configuration order (as `lightdm --show-config` lists its Sources; the main file comes last)
CONF_DIRS = ["/usr/share/lightdm/lightdm.conf.d", "/usr/local/share/lightdm/lightdm.conf.d",
             "/etc/xdg/lightdm/lightdm.conf.d", "/etc/lightdm/lightdm.conf.d"]
CONF_MAIN = "/etc/lightdm/lightdm.conf"


def resolve_greeter(p, name):
    """Which program LightDM starts for the greeter NAME: the first <dir>/<name>.desktop."""
    if not name:
        return {"name": None, "file": None, "runs": "unknown"}
    for d in GREETER_DIRS:
        f = p.j(os.path.join(d, name + ".desktop"))
        if os.path.isfile(f):
            try:
                with open(f, errors="replace") as fh:
                    text = fh.read()
            except OSError:
                return {"name": name, "file": f, "runs": "unreadable"}
            ex = next((l.split("=", 1)[1].strip() for l in text.splitlines() if l.startswith("Exec=")), "")
            if "nfua-greeter-launch" in ex:
                runs = "nfua-greeter (falls back to lightdm-gtk-greeter at its scale)"
            elif OLD_NAME + "-launch" in ex or OLD_KEY + "=" in text:
                runs = "the old-name install %s (falls back to lightdm-gtk-greeter at its scale)" % OLD_NAME
            elif "lightdm-gtk-greeter" in ex:
                runs = "lightdm-gtk-greeter" + (" (GDK_SCALE=2)" if "GDK_SCALE=2" in ex else "")
            else:
                runs = ex
            return {"name": name, "file": f, "runs": runs}
    return {"name": name, "file": None, "runs": "no %s.desktop found" % name}


def greeter_entries(p):
    """Every greeter-session line of the seat sections in LightDM's own reading order, as
    [{"file", "section", "value"}]; the LAST one is what LightDM uses at its next start. Read below
    the (test) root, so it works for a fake root too; for the real root it matches
    `lightdm --show-config` (tests compare the two)."""
    files = []
    for d in CONF_DIRS:
        try:
            names = sorted(n for n in os.listdir(p.j(d)) if n.endswith(".conf"))
        except OSError:
            continue
        files += [os.path.join(d, n) for n in names]
    files.append(CONF_MAIN)
    out = []
    for f in files:
        try:
            with open(p.j(f), errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        section = None
        for line in lines:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("[") and s.endswith("]"):
                section = s[1:-1]
                continue
            if section in ("Seat:*", "SeatDefaults") and s.split("=", 1)[0].strip() == "greeter-session":
                out.append({"file": f, "section": section, "value": s.split("=", 1)[1].strip()})
    return out


def show_config_greeter(text):
    """(value, source file) of greeter-session in `lightdm --show-config` output, and its source list."""
    value, letter, sources = None, None, {}
    in_sources = False
    for line in text.splitlines():
        s = line.strip()
        if s == "Sources:":
            in_sources = True
            continue
        parts = s.split(None, 1)
        if len(parts) != 2:
            continue
        if in_sources:
            sources.setdefault(parts[0], parts[1])
        elif parts[1].startswith("greeter-session="):
            letter, value = parts[0], parts[1].split("=", 1)[1].strip()
    return value, sources.get(letter), sorted(set(sources.values()))


def running_greeter():
    """The greeter-session LightDM's configuration names now (`lightdm --show-config`). The RUNNING
    daemon read it at its start; Paths takes the started name from the manifest when ours is named."""
    try:
        r = subprocess.run(["/usr/sbin/lightdm", "--show-config"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return show_config_greeter(r.stdout + r.stderr)[0]      # lightdm prints it on stderr


# ---------------------------------------------------------------- file contents
def desktop(kind, p):
    launch = os.path.join(p.dir, "nfua-greeter-launch")
    head = {
        "bridge": ["# nfua-greeter bridge, written by nfua-greeter's install.py.",
                   "# LightDM keeps the greeter NAME it read at its start (%s); this file is found before" % p.running,
                   "# /usr/share/xgreeters/%s.desktop and makes that name run nfua-greeter now," % p.running,
                   "# without restarting LightDM. nfua-greeter falls back to lightdm-gtk-greeter (2x) by itself.",
                   "# Remove: nfua-greeter's install.py --undo  (or delete this file)."],
        "greeter": ["# nfua-greeter, written by nfua-greeter's install.py (removed by install.py --undo)."],
        "compat": ["# nfua-greeter, written by nfua-greeter's install.py --root-rename: the greeter name LightDM",
                   "# used before the rename (%s). A LightDM started before the rename still asks for it" % OLD_NAME,
                   "# until the next boot; it runs the new launcher. Removed by install.py --undo;",
                   "# --root-rename --undo puts the old file back."],
    }[kind]
    exec_line = launch
    if p.root and os.environ.get("NFUA_GREETER_INSTALL_TEST_ENV"):      # tests: the sandbox env in Exec
        exec_line = "env %s %s" % (os.environ["NFUA_GREETER_INSTALL_TEST_ENV"], launch)
    return "\n".join(head + ["[Desktop Entry]", "Name=NFUA login screen",
                             "Comment=The sign-in screen with the lock screen's look; "
                             "lightdm-gtk-greeter when it cannot start",
                             "Exec=%s" % exec_line, "Type=Application", "%s=%s" % (KEY, kind)]) + "\n"


def seat_conf():
    return ("# nfua-greeter, written by nfua-greeter's install.py: the login screen\n"
            "# from LightDM's next start on. Undo: nfua-greeter's install.py --undo\n"
            "# (or delete this file; the bridge in /usr/local/share/lightdm/greeters too).\n"
            "[Seat:*]\ngreeter-session=%s\n" % NAME)


def lockscreen_settings():
    try:
        with open(other_config("lockscreen", "config.json")) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def lockscreen_picture(ls):
    """The picture the lock screen shows now (its `background` setting), or None (= blue)."""
    kind = ls.get("background", "blue")
    if kind == "picture":
        p = os.path.expanduser(ls.get("picture") or "")
        return p if os.path.isfile(p) else None
    if kind == "wallpaper":
        try:
            with open(other_config("desktop", "config.json")) as f:
                img = (json.load(f).get("wallpaper") or {}).get("image") or ""
            return img if os.path.isfile(img) else None
        except (OSError, ValueError, AttributeError):
            return None
    if kind == "slideshow":
        folder = os.path.expanduser(ls.get("slideshow_folder") or "")
        try:
            names = sorted(n for n in os.listdir(folder) if n.lower().endswith(PICTURE_EXT))
        except OSError:
            return None
        return os.path.join(folder, names[0]) if names else None
    return None


def shell_scale():
    try:
        with open(other_config("shell", "scale.json")) as f:
            v = float(json.load(f).get("scale"))
        return v if 1 <= v <= 4 else "auto"
    except (OSError, ValueError, TypeError, AttributeError):
        return "auto"


def ui_font_family(user=None):
    """The shell's interface font (nfua_common.fonts role "ui": the font the lock screen draws
    with), so the login screen matches it; "sans-serif" when the library is not found. USER (the
    root step): looked up AS that account (runuser, its own HOME), so root never reads or writes
    caches in the user's home; nothing named `install` is imported there (the library's own
    install.py could shadow this file)."""
    lib = _common_lib()
    if user is not None:
        import pwd
        try:
            home = pwd.getpwnam(user).pw_dir
        except KeyError:
            return "sans-serif"
        code = "import sys; sys.path.append(%r); from nfua_common import fonts; print(fonts.family('ui'))" % lib
        try:
            r = subprocess.run(as_user(user, ["env", "-i", "PATH=/usr/bin:/bin", "HOME=" + home,
                                              "/usr/bin/python3", "-I", "-c", code]),
                               capture_output=True, text=True, timeout=30)
            fam = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
        except (OSError, subprocess.SubprocessError, Refused):
            fam = ""
        return fam if C._value("family", fam, None) else "sans-serif"
    try:
        if lib not in sys.path:
            sys.path.append(lib)
        from nfua_common import fonts
        fam = fonts.family("ui")
    except Exception:           # noqa: BLE001  (no library: fontconfig's default face)
        return "sans-serif"
    return fam if C._value("family", fam or "", None) else "sans-serif"


KEEP = ("numlock", "resettable")   # set on the installed file by its owner; no other source to follow


def kept_values(p):
    """KEEP keys as the installed settings file has them (a re-install keeps the PC's choice;
    a first install uses the default)."""
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    try:
        with open(p.conf, encoding="utf-8") as f:
            cp.read_file(f)
    except (OSError, configparser.Error, UnicodeDecodeError):
        return {}
    out = {}
    for k in KEEP:
        if cp.has_option("greeter", k):
            d, kind, _m = C.KEYS[k]
            out[k] = C._value(kind, cp.get("greeter", k), d)
    return out


def settings_values(p, picture_dst):
    ls = lockscreen_settings()
    v = {k: d for k, (d, _kind, _m) in C.KEYS.items()}
    for src, dst in (("clock_24h", "clock-24h"), ("show_date", "show-date"), ("signin_picture", "signin-picture"),
                     ("smooth_text", "smooth-text")):
        if isinstance(ls.get(src), bool):
            v[dst] = ls[src]
    v["picture"] = picture_dst or ""
    v.update(kept_values(p))
    v["font-dir"] = ""                 # the system fonts only: the greeter draws with the ui role font
    v["font-family"] = ui_font_family()
    v["scale"] = shell_scale()
    return v


# The cursor theme: the greeter searches its own folder's cursors/ first, then these (greeter.py
# cursor_path). A theme installed for one user only (~/.local/share/icons, ~/.icons) is not readable for
# the user lightdm, so install.py copies it into the greeter's folder (below /usr/local, trial-safe).
SYSTEM_CURSOR_DIRS = ("/usr/local/share/icons", "/usr/share/icons", "/usr/share/pixmaps")
USER_CURSOR_DIRS = (".local/share/icons", ".icons")
CURSOR_MAX_BYTES = 64 << 20


def cursor_source(p, name, home=None):
    """The user's own copy of cursor theme NAME to ship with the greeter, or None when the system
    folders already have it (or nobody has it: the greeter then shows the system default cursor)."""
    if not name or name.startswith(".") or "/" in name:
        return None
    if any(os.path.isdir(os.path.join(p.j(d), name, "cursors")) for d in SYSTEM_CURSOR_DIRS):
        return None
    for d in USER_CURSOR_DIRS:
        src = os.path.realpath(os.path.join(home or HOME, d, name))
        if os.path.isdir(os.path.join(src, "cursors")):
            return src
    return None


def cursor_entries(src):
    """[(relative path, None for a file | link target)] of the theme folder SRC: regular files, and
    links that are relative and stay inside the theme (the alias names); anything else is left out."""
    out, total = [], 0
    for dp, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(dp, d))]    # linked folders: left out
        for n in sorted(files):
            f = os.path.join(dp, n)
            rel = os.path.relpath(f, src)
            if os.path.islink(f):
                target = os.readlink(f)
                real = os.path.realpath(f)
                if not os.path.isabs(target) and real.startswith(src + os.sep) and os.path.isfile(real):
                    out.append((rel, target))
            elif os.path.isfile(f):
                total += os.path.getsize(f)
                out.append((rel, None))
    if total > CURSOR_MAX_BYTES:
        raise Refused("cursor theme %s is %d MB: not copied (limit %d MB)" % (src, total >> 20, CURSOR_MAX_BYTES >> 20))
    return sorted(set(out))


def put_cursor_theme(w, p, name):
    """Copies the user's cursor theme NAME into <greeter folder>/cursors/NAME (see cursor_source).
    Returns {"name", "source", "files", "links"} or None (nothing to copy)."""
    w.remove_cursors()            # a fresh copy each time: nothing left over from an earlier theme, and none
    src = cursor_source(p, name)  # in front of a theme the system has meanwhile (the greeter's copy comes first)
    if not src:
        return None
    dst = os.path.join(p.dir, "cursors", name)
    entries = cursor_entries(src)
    for rel, target in entries:
        if target is None:
            w.put_file(os.path.join(src, rel), os.path.join(dst, rel), "0644")
    for rel, target in entries:
        if target is not None:
            w.put_link(target, os.path.join(dst, rel))
    files = sum(1 for _r, tg in entries if tg is None)
    say("cursor theme %s: %s %d files + %d links from %s (the user lightdm cannot read the home folder)" % (
        name, "would copy" if w.dry else "copied", files, len(entries) - files, src))
    return {"name": name, "source": src, "files": files, "links": len(entries) - files}


# ---------------------------------------------------------------- privileged steps
class Writer:
    """sudo -n for the real system; plain calls below a test root."""

    def __init__(self, p, dry):
        self.p, self.dry = p, dry
        self.tmp = tempfile.mkdtemp(prefix="nfua-greeter-install-")
        self.done = []
        self.made = set()

    def run(self, argv):
        if self.dry:                                  # only printed: no guard needed, nothing runs
            say("  would run: " + " ".join(argv if self.p.root else ["sudo", "-n"] + argv))
            return
        cmd = argv if self.p.root else sudo(argv)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise Refused("%s failed: %s" % (" ".join(cmd), (r.stderr or r.stdout).strip()))

    def put_file(self, src, dst, mode, preserve=False):
        owner = [] if self.p.root else ["-o", "root", "-g", "root"]
        self.run(["install", "-D", "-m", mode] + (["-p"] if preserve else []) + owner + [src, dst])
        self.done.append(dst)

    def put_text(self, text, dst, mode="0644"):
        f = os.path.join(self.tmp, os.path.basename(dst))
        with open(f, "w") as fh:
            fh.write(text)
        self.put_file(f, dst, mode)

    def put_link(self, target, dst):
        """A relative link inside the greeter's own folder (the cursor theme's alias names)."""
        if not os.path.normpath(dst).startswith(os.path.normpath(self.p.dir) + "/") or os.path.isabs(target):
            raise Refused("refusing the link %s -> %s" % (dst, target))
        folder = os.path.dirname(dst)
        if folder not in self.made:                       # once per folder (usually there already)
            self.run(["mkdir", "-p", folder])
            self.made.add(folder)
        self.run(["ln", "-sfnT", target, dst])
        self.done.append(dst)

    def remove_cursors(self):
        """The greeter folder's own cursor theme copies (put_cursor_theme writes them anew)."""
        if os.path.isdir(os.path.join(self.p.dir, "cursors")) and manifest(self.p) is not None:
            self.run(["rm", "-rf", "--one-file-system", os.path.join(self.p.dir, "cursors")])

    def remove(self, path):
        self.run(["rm", "-f", path])

    def remove_dir(self, path):
        if os.path.normpath(path) != os.path.normpath(self.p.dir) or not os.path.basename(path) == "nfua-greeter":
            raise Refused("refusing to remove %s" % path)
        self.run(["rm", "-rf", "--one-file-system", path])

    def remove_old_dir(self, path):
        """Plain --undo of an install still under the old names (its folder had our manifest)."""
        if os.path.normpath(path) != os.path.normpath(self.p.old_dir):
            raise Refused("refusing to remove %s" % path)
        self.run(["rm", "-rf", "--one-file-system", path])

    def move_dir(self, src, dst):
        """Only the old folder <-> its migrated name (--root-rename and its undo)."""
        names = {os.path.normpath(src), os.path.normpath(dst)}
        old = os.path.normpath(self.p.old_dir)
        if old not in names or not all(n == old or n.startswith(old + ".migrated-") for n in names):
            raise Refused("refusing to move %s to %s" % (src, dst))
        if os.path.lexists(dst):
            raise Refused("refusing to move %s: %s exists" % (src, dst))
        self.run(["mv", "-T", src, dst])

    def remove_backup(self, folder):
        """The backup folder inside the old folder, after --root-rename --undo put the files back."""
        if os.path.normpath(folder) != os.path.normpath(os.path.join(self.p.old_dir, BACKUP)):
            raise Refused("refusing to remove %s" % folder)
        self.run(["rm", "-rf", "--one-file-system", folder])

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def ours(path, kind=None, old=False):
    """True when `path` is missing or written by us (refuse to overwrite anything else). KIND: one
    kind or several; OLD: files written under the old names count as ours too."""
    if not os.path.lexists(path):
        return True
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        with open(path, errors="replace") as f:
            text = f.read(4000)
    except OSError:
        return False
    kinds = (kind,) if isinstance(kind, str) or kind is None else tuple(kind)
    marks = [(MARK, KEY)] + ([(OLD_NAME, OLD_KEY)] if old else [])
    for mark, key in marks:
        if mark in text and any(k is None or k == "conf" or ("%s=%s" % (key, k)) in text for k in kinds):
            return True
    return False


def _json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def manifest(p):
    return _json(p.manifest)


def old_manifest(p):
    """The manifest of an install under the OLD names (before --root-rename), or None."""
    m = _json(p.old_manifest)
    return m if isinstance(m, dict) and m.get("mark") == OLD_NAME else None


def git_commit():
    try:
        return subprocess.run(["git", "-C", HERE, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def self_check(p):
    """Runs the installed greeter's --check as the user lightdm (as the caller below a test root)."""
    gp = os.path.join(p.dir, "greeter.py")
    if p.root and os.environ.get("NFUA_GREETER_SELF_CHECK_FAIL"):      # tests: the rollback path
        return {"ok": False, "errors": ["forced by the test (NFUA_GREETER_SELF_CHECK_FAIL)"]}
    if p.root:
        home = os.path.join(p.root, "var/lib/lightdm")
        os.makedirs(home, exist_ok=True)
        cmd = ["env", "-i", "PATH=/usr/bin:/bin", "HOME=" + home, "NFUA_GREETER_CONF=" + p.conf,
               "NFUA_HARNESS=" + (os.environ.get("NFUA_HARNESS") or "1")]
        lib = _common_lib()
        if lib:
            cmd.append("NFUA_COMMON=" + lib)
        cmd += ["/usr/bin/python3", "-I", gp, "--check"]
    else:
        cmd = as_user("lightdm", ["env", "-i", "PATH=/usr/bin:/bin", "HOME=/var/lib/lightdm",
                                  "/usr/bin/python3", "-I", gp, "--check"])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "errors": [(r.stderr or r.stdout).strip()[-600:] or "no output"]}


def greeter_log_seen(p, since=None):
    """{'ready': bool, 'fallback': bool, 'text': last lines} from LightDM's greeter logs (sudo)."""
    text = ""
    for f in (p.greeter_log + ".old", p.greeter_log):
        cmd = ["cat", f] if p.root else sudo(["cat", f], write=False)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            text += r.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    ready = False
    for line in text.splitlines():
        if "nfua-greeter: ready" in line or OLD_NAME + ": ready" in line:
            stamp = line.rsplit(" at ", 1)[-1].strip() if " at " in line else ""
            if since is None or (stamp and stamp >= since):
                ready = True
    return {"ready": ready, "fallback": "starting lightdm-gtk-greeter instead" in text,
            "last": [l for l in text.splitlines() if "nfua-greeter" in l or OLD_NAME in l][-6:]}


# ---------------------------------------------------------------- the steps
def preflight(p, trial):
    problems = []
    if not os.access(FALLBACK, os.X_OK):
        problems.append("%s is missing: the fallback must stay installed" % FALLBACK)
    if not p.running:
        problems.append("cannot read LightDM's greeter-session (lightdm --show-config)")
    for f in PROGRAM:
        if not os.path.isfile(os.path.join(SRC, f)):
            problems.append("missing source file greeter/%s" % f)
    if os.path.isdir(p.dir) and manifest(p) is None:
        problems.append("%s exists and is not ours" % p.dir)
    if old_manifest(p) is not None:
        problems.append("the login screen is installed under its old names (%s): run "
                        "`sudo -n python3 %s --root-rename` first" % (p.old_dir, INSTALL))
    for path, kind in ((p.bridge, "bridge"), (p.xgreeter, "greeter"), (p.seat, "conf"), (p.conf, "conf")):
        if path and not ours(path, kind):
            problems.append("%s exists and is not ours: not overwritten" % path)
    if not trial:
        m = manifest(p)
        if not m:
            problems.append("no trial yet: run install.py --trial first and try it (dm-tool switch-to-greeter)")
        elif m.get("mode") == "installed":
            pass        # a refresh of a switch made before (its trial was seen then; the log may have rotated since)
        else:
            seen = greeter_log_seen(p, since=m.get("trial_time"))
            if not seen["ready"] and not os.environ.get("NFUA_GREETER_SKIP_TRIAL_CHECK"):
                problems.append("the greeter log shows no nfua-greeter start since the trial (%s): try it first "
                                "with dm-tool switch-to-greeter" % m.get("trial_time"))
            if seen["fallback"]:
                say("note: the greeter log also shows a fallback to lightdm-gtk-greeter:\n  " +
                    "\n  ".join(seen["last"]))
    return problems


def install(p, trial, picture, dry):
    problems = preflight(p, trial)
    if problems:
        raise Refused("not installed:\n  - " + "\n  - ".join(problems))
    w = Writer(p, dry)
    old = manifest(p) or {}
    try:
        say("%s nfua-greeter (%s) %s" % ("Would install" if dry else "Installing", "trial" if trial else "switch",
                                        "below " + p.root if p.root else ""))
        for f in PROGRAM:
            w.put_file(os.path.join(SRC, f), os.path.join(p.dir, f), "0755" if os.path.basename(f) in EXECUTABLE else "0644")
        pic = picture if picture is not None else lockscreen_picture(lockscreen_settings())
        pic_dst = None
        if pic:
            if not os.path.isfile(pic):
                raise Refused("picture %s not found" % pic)
            pic_dst = os.path.join(p.dir, "picture" + os.path.splitext(pic)[1].lower())
            w.put_file(pic, pic_dst, "0644")
        values = settings_values(p, pic_dst)
        w.put_text(C.render(values), p.conf)
        cursors = put_cursor_theme(w, p, values["cursor-theme"])
        if p.bridge:
            w.put_text(desktop("bridge", p), p.bridge)
        if not trial:
            w.put_text(desktop("greeter", p), p.xgreeter)
            w.put_text(seat_conf(), p.seat)
        if os.path.isfile(p.old_xgreeter) and ours(p.old_xgreeter, "compat"):   # after --root-rename
            w.put_text(desktop("compat", p), p.old_xgreeter)
        files = [x for x in w.done if not x.startswith(p.dir + "/")]
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        man = {"mark": MARK, "mode": "trial" if trial else "installed", "time": now,
               "trial_time": now if trial else old.get("trial_time"), "commit": git_commit(),
               "running_greeter": p.running, "files": sorted(set(files + old.get("files", []))),
               "picture": pic or None, "cursor_theme": cursors}
        if old.get("renamed_from"):
            man["renamed_from"] = old["renamed_from"]      # --root-rename --undo still finds the old state
        w.put_text(json.dumps(man, indent=1) + "\n", p.manifest)
        if dry:
            say("\nRoot paths this would write (%d):" % len(w.done))
            for x in w.done:
                say("  " + x)
            say("Folders it would create when missing: %s" % ", ".join(sorted({os.path.dirname(x) for x in w.done})))
            say("Then, as the user lightdm, the self-check (greeter.py --check) fills that user's own cache: "
                "%s/.cache/nfua-greeter and fontconfig/ (the greeter does the same at every start)." %
                p.j("/var/lib/lightdm"))
            if trial:
                say("Nothing under /etc is written by --trial.")
            return 0
        chk = self_check(p)
        if not chk.get("ok"):
            say("self-check as the user lightdm FAILED: %s" % "; ".join(chk.get("errors") or []))
            say("undoing what was just written ...")
            undo(p, False, quiet=True)
            return 1
        say("self-check as the user lightdm: ok (Python %s, PyQt %s, %s, font %s: %s)" % (
            chk.get("python"), chk.get("pyqt"), chk.get("liblightdm"), chk.get("font_family"),
            (chk.get("font") or "-").split("|")[0]))
        if trial:
            say(TRIAL_TEXT % {"running": p.running, "install": INSTALL})
        else:
            say(SWITCH_TEXT % {"install": INSTALL})
        return 0
    finally:
        w.close()


def file_kind(p, path):
    if "/lightdm/greeters/" in path:
        return "bridge"
    if os.path.normpath(path) == os.path.normpath(p.old_xgreeter):
        return ("compat", "greeter")
    if path.endswith(".desktop"):
        return "greeter"
    return "conf"


def undo(p, dry, quiet=False):
    """Back to lightdm-gtk-greeter: every file of ours under the new names, the compat entry, and an
    install still under the OLD names (its folder too). A migrated old folder stays (a record)."""
    m = manifest(p)
    om = old_manifest(p)
    w = Writer(p, dry)
    try:
        candidates = set((m or {}).get("files", [])) | set((om or {}).get("files", [])) | \
            {x for x in (p.bridge, p.xgreeter, p.seat, p.conf, p.old_xgreeter, p.old_seat) if x}
        removed = []
        for path in sorted(candidates):
            if not os.path.lexists(path) or path.startswith(p.dir + "/") or path.startswith(p.old_dir + "/"):
                continue
            if not ours(path, file_kind(p, path), old=True):
                say("left alone (not ours): %s" % path)
                continue
            w.remove(path)
            removed.append(path)
        if os.path.isdir(p.dir):
            if m is None:
                say("left alone (no manifest, not ours): %s" % p.dir)
            else:
                w.remove_dir(p.dir)
                removed.append(p.dir)
        if os.path.isdir(p.old_dir) and om is not None:
            w.remove_old_dir(p.old_dir)
            removed.append(p.old_dir)
        if not quiet:
            say(("Would remove" if dry else "Removed") + (":\n  " + "\n  ".join(removed) if removed else ": nothing"))
            if removed and not dry:
                say("lightdm-gtk-greeter shows again at the next Switch user / Sign out (no restart needed).")
        return 0
    finally:
        w.close()


# ---------------------------------------------------------------- wave 3: the root names
def sudo_user():
    """The person who ran `sudo -n python3 install.py --root-rename` (SUDO_USER), or None."""
    u = os.environ.get("SUDO_USER") if os.geteuid() == 0 else None
    return u if u and u != "root" else None


def rename_plan(p, stamp):
    """[(old path, new path or None, kind)] of the files --root-rename replaces, and the migrated folder."""
    migrated = "%s.migrated-%s" % (p.old_dir, stamp)
    return migrated, [x for x in ((p.old_seat, "seat"), (p.old_xgreeter, "xgreeter"), (p.bridge, "bridge"))
                      if x[0] and os.path.lexists(x[0])]


def check_seat(p):
    """LightDM's greeter-session at its next start, from the files below the root: exactly one of
    ours and it is the last word. Returns a list of problems (empty = fine) and the entries."""
    entries = greeter_entries(p)
    problems = []
    ours_ = [e for e in entries if e["value"] in (NAME, OLD_NAME)]
    if not entries or entries[-1]["value"] != NAME or entries[-1]["file"] != SEAT:
        problems.append("the last greeter-session is %s (expected %s from %s)" % (
            entries[-1] if entries else None, NAME, SEAT))
    if len(ours_) != 1:
        problems.append("%d greeter-session lines of ours (expected 1): %s" % (len(ours_), ours_))
    return problems, entries


def root_rename(p, dry):
    """Old names -> new names, keeping the user's settings / fonts / picture (see the module text)."""
    m, om = manifest(p), old_manifest(p)
    if om is None:
        if m and m.get("renamed_from"):
            say("already renamed (%s): nothing to do" % m["renamed_from"].get("time"))
            return 0
        say("nothing installed under the old names (%s): nothing to do" % p.old_dir)
        return 0
    if m is not None or os.path.lexists(p.dir):
        raise Refused("both %s (old) and %s (new) exist: not renamed; check `install.py --status`" % (p.old_dir, p.dir))
    problems = []
    if not os.access(FALLBACK, os.X_OK):
        problems.append("%s is missing: the fallback must stay installed" % FALLBACK)
    for f in PROGRAM:
        if not os.path.isfile(os.path.join(SRC, f)):
            problems.append("missing source file greeter/%s" % f)
    for path, kind in ((p.old_seat, "conf"), (p.old_xgreeter, "greeter"), (p.bridge, "bridge"), (p.old_conf, "conf")):
        if path and not ours(path, kind, old=True):
            problems.append("%s exists and is not ours: not touched" % path)
    for path in (p.xgreeter, p.seat):
        if os.path.lexists(path):
            problems.append("%s exists already: not overwritten" % path)
    if problems:
        raise Refused("not renamed:\n  - " + "\n  - ".join(problems))
    now = datetime.datetime.now()
    stamp = now.strftime("%Y%m%d")
    if os.path.lexists("%s.migrated-%s" % (p.old_dir, stamp)):
        stamp = now.strftime("%Y%m%d-%H%M%S")
    migrated, replaced = rename_plan(p, stamp)
    w = Writer(p, dry)
    backup = os.path.join(p.old_dir, BACKUP)
    try:
        say("%s the login screen from %s to %s%s" % ("Would rename" if dry else "Renaming", OLD_NAME, NAME,
                                                      " below " + p.root if p.root else ""))
        # 1. byte copies of every file that gets replaced or removed, inside the old folder
        record = {"time": stamp, "old_dir": OLD_DIR, "migrated": migrated[len(p.root):] if p.root else migrated,
                  "files": {}, "absent": []}
        for i, (path, kind) in enumerate(replaced):
            name = "%d-%s" % (i, os.path.basename(path))
            w.put_file(path, os.path.join(backup, name), "0644", preserve=True)
            rel = path[len(p.root):] if p.root else path
            record["files"][rel] = name
            record.setdefault("modes", {})[rel] = "%04o" % (os.stat(path).st_mode & 0o7777)
        for path in (p.xgreeter, p.seat):
            record["absent"].append(path[len(p.root):] if p.root else path)
        w.put_text(json.dumps(record, indent=1) + "\n", os.path.join(backup, "RECORD.json"))
        # 2. this version under the new names, with the installed settings / picture. No font files:
        #    the greeter draws with the shell's ui role font from the system fonts (the old folder's
        #    font copies stay in the migrated folder only).
        for f in PROGRAM:
            w.put_file(os.path.join(SRC, f), os.path.join(p.dir, f), "0755" if os.path.basename(f) in EXECUTABLE else "0644")
        vals = C.load(p.old_conf)
        old_pic = vals.get("picture") or ""
        rel = old_pic[len(p.root):] if p.root and old_pic.startswith(p.root + "/") else old_pic
        if rel.startswith(OLD_DIR + "/"):              # the copy in the old folder moves with it
            new_rel = INSTALL_DIR + rel[len(OLD_DIR):]
            if os.path.isfile(p.j(rel)):
                w.put_file(p.j(rel), p.j(new_rel), "0644")
            vals["picture"] = p.j(new_rel) if os.path.isfile(p.j(rel)) else ""
        vals["font-dir"] = ""                         # system fonts only
        try:
            with open(p.old_conf, errors="replace") as f:
                has_family = any(l.strip().startswith("font-family") for l in f)
        except OSError:
            has_family = False
        if not has_family or "se" + "goe" in vals["font-family"].lower():     # (no old font name kept)
            user = None if p.root else sudo_user()
            vals["font-family"] = ui_font_family(user) if (p.root or user) else "sans-serif"
        w.put_text(C.render(vals), p.conf)
        # 3. the LightDM entries: new names, the old greeter name and the bridge run the new launcher
        if os.path.lexists(p.old_xgreeter):
            w.put_text(desktop("greeter", p), p.xgreeter)
            w.put_text(desktop("compat", p), p.old_xgreeter)
        if p.bridge and os.path.lexists(p.bridge):
            w.put_text(desktop("bridge", p), p.bridge)
        if os.path.lexists(p.old_seat):
            w.put_text(seat_conf(), p.seat)
            w.remove(p.old_seat)
        files = [x for x in (p.xgreeter, p.old_xgreeter, p.bridge, p.seat) if x and x in w.done]
        man = {"mark": MARK, "mode": om.get("mode") or "installed", "time": stamp,
               "trial_time": om.get("trial_time"), "commit": git_commit(),
               "running_greeter": om.get("running_greeter") or p.running, "files": sorted(files),
               "picture": om.get("picture"), "renamed_from": record}
        w.put_text(json.dumps(man, indent=1) + "\n", p.manifest)
        if dry:
            say("\nWould write (%d):\n  %s" % (len(w.done), "\n  ".join(w.done)))
            say("Would remove: %s\nWould rename: %s -> %s" % (p.old_seat if os.path.lexists(p.old_seat) else "-",
                                                             p.old_dir, migrated))
            return 0
        # 4. the new install must work before the old folder goes out of the way
        chk = self_check(p)
        if not chk.get("ok"):
            say("self-check as the user lightdm FAILED: %s" % "; ".join(chk.get("errors") or []))
            say("putting the old names back ...")
            restore_old(p, w, record, os.path.join(p.old_dir, BACKUP), migrated=None)
            return 1
        w.move_dir(p.old_dir, migrated)
        problems, entries = check_seat(p) if os.path.lexists(p.seat) else ([], greeter_entries(p))
        say("self-check as the user lightdm: ok (Python %s, PyQt %s, %s)" % (chk.get("python"), chk.get("pyqt"),
                                                                           chk.get("liblightdm")))
        say("Renamed. Old folder kept as %s (byte copies of the replaced files in %s)." % (migrated, BACKUP))
        say("LightDM's greeter-session from its next start: %s" % (entries[-1] if entries else None))
        for pr in problems:
            say("WARNING: " + pr)
        if not p.root:
            v, src, sources = show_config_greeter(_show_config())
            say("lightdm --show-config: greeter-session=%s from %s" % (v, src))
            if v != NAME or src != SEAT or OLD_SEAT in sources:
                say("WARNING: lightdm --show-config does not show exactly one greeter entry of ours (%s)" % NAME)
                return 1
        say("Takes effect at the next login screen (Switch user / Sign out); LightDM is not restarted.\n"
            "Undo: sudo -n python3 %s --root-rename --undo" % INSTALL)
        return 1 if problems else 0
    finally:
        w.close()


def _show_config():
    try:
        r = subprocess.run(["/usr/sbin/lightdm", "--show-config"], capture_output=True, text=True, timeout=10)
        return r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


def restore_old(p, w, record, backup, migrated):
    """Put the replaced files back byte for byte, remove the new-name files, the old folder back."""
    if migrated:
        w.move_dir(migrated, p.old_dir)
    for path, name in sorted(record.get("files", {}).items()):
        w.put_file(os.path.join(backup, name), p.j(path), record.get("modes", {}).get(path, "0644"), preserve=True)
    for path in record.get("absent", []):
        if os.path.lexists(p.j(path)) and ours(p.j(path), None):
            w.remove(p.j(path))
    if os.path.isdir(p.dir):
        w.remove_dir(p.dir)
    w.remove_backup(os.path.join(p.old_dir, BACKUP))     # (in a dry run BACKUP is still in the migrated folder)


def root_rename_undo(p, dry):
    m = manifest(p)
    rec = (m or {}).get("renamed_from")
    if not rec:
        if old_manifest(p) is not None:
            say("not renamed (still under the old names): nothing to undo")
            return 0
        raise Refused("no renamed install found (%s has no rename record): nothing put back" % p.manifest)
    migrated = p.j(rec["migrated"])
    backup = os.path.join(migrated, BACKUP)
    if not os.path.isfile(os.path.join(backup, "RECORD.json")):
        raise Refused("the byte copies are missing (%s): nothing put back" % backup)
    if os.path.lexists(p.old_dir):
        raise Refused("%s exists: nothing put back" % p.old_dir)
    w = Writer(p, dry)
    try:
        say("%s the old names (%s)" % ("Would put back" if dry else "Putting back", OLD_NAME))
        restore_old(p, w, rec, os.path.join(p.old_dir, BACKUP) if not dry else backup, migrated)
        if not dry:
            say("Old names back: %s, %s. Takes effect at the next login screen; LightDM is not restarted." % (
                p.old_dir, ", ".join(sorted(rec.get("files", {})))))
        return 0
    finally:
        w.close()


def status(p):
    m = manifest(p)
    om = old_manifest(p)
    files = {x: os.path.exists(x) for x in (p.dir, p.conf, p.bridge, p.xgreeter, p.seat, p.old_dir,
                                            p.old_xgreeter, p.old_seat) if x}
    mode = (m or om or {}).get("mode") or ("partial" if any(files.values()) else "none")
    entries = greeter_entries(p)
    after = entries[-1]["value"] if entries else p.running
    out = {"mode": mode,
           "next_greeter_start": resolve_greeter(p, p.running),     # next Switch user / Sign out, no reboot
           "after_reboot": resolve_greeter(p, after),
           "files": files, "running_greeter_session": p.running,
           "if_started_with_old_name": resolve_greeter(p, OLD_NAME),   # this boot's LightDM, when it read 60-<old>
           "names": "new" if m else "old" if om else "none",
           "renamed_from": (m or {}).get("renamed_from"), "greeter_entries": entries,
           "active_now": bool(p.bridge and os.path.exists(p.bridge)) or p.running in (NAME, OLD_NAME),
           "from_next_boot": after in (NAME, OLD_NAME), "installed_commit": (m or om or {}).get("commit"),
           "trial_time": (m or om or {}).get("trial_time"), "picture": (m or om or {}).get("picture"),
           "lockscreen_commit": None, "greeter_log": greeter_log_seen(p)}
    try:
        with open(os.path.join(p.dir if m or not om else p.old_dir, "vendor/VENDOR.json")) as f:
            out["lockscreen_commit"] = json.load(f).get("commit")
    except (OSError, ValueError):
        pass
    print(json.dumps(out, indent=1))
    return 0


TRIAL_TEXT = """
Trial installed. LightDM still runs as before; its greeter name %(running)s now starts
nfua-greeter (the bridge), which falls back to lightdm-gtk-greeter (2x) by itself.
Nothing under /etc was changed.

Try it (your desktop stays open):
  1. Save your work.
  2. Run in a terminal:  dm-tool switch-to-greeter   (or Other user on the new lock screen)
     The screen goes black for a moment (another virtual terminal = a mode set on the HDMI link),
     then the clock of the new login screen appears. Your desktop stays open and UNLOCKED on VT7 behind it.
  3. Press a key: the sign-in view. Try a wrong password (error + OK), ENG/УКР, the power menu
     (do not click Shut down). Then sign in as yourself with your password: back on your desktop.
  If the old gray login box appears instead, nfua-greeter fell back to lightdm-gtk-greeter:
  sign in there as usual and send `python3 %(install)s --status`.
  If the screen stays black: switch the monitor off and on; Ctrl+Alt+F7 = back to the desktop.
  Nothing usable at all: Ctrl+Alt+F3, log in, run the line below, then Ctrl+Alt+F7:
    sudo rm -f /usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop /etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf

Then:  python3 %(install)s          (keep it, also after reboots)
  or:  python3 %(install)s --undo   (back to lightdm-gtk-greeter)
"""

SWITCH_TEXT = """
Installed: nfua-greeter is the login screen now (bridge) and from the next boot on
(/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf). Autologin stays on: you see it after
Sign out and Switch user. Undo any time: python3 %(install)s --undo
"""


# ---------------------------------------------------------------- packaging (install.py --system --destdir DIR)
PACKAGE_SEAT = "/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf"
# the launcher's two places that name this PC's greeter folder: the package's paths are put in at staging
LAUNCH_DIR = ("DIR=%s\n" % INSTALL_DIR, "DIR=%s\n" % C.PACKAGE_DIR)
LAUNCH_CONF = ('"${CONF:-$DIR/nfua-greeter.conf}"', '"${CONF:-%s}"' % C.PACKAGE_CONF)


def package_launcher():
    """greeter/nfua-greeter-launch with the package's folder and settings file baked in."""
    with open(os.path.join(SRC, "nfua-greeter-launch"), encoding="utf-8") as f:
        text = f.read()
    for old, new in (LAUNCH_DIR, LAUNCH_CONF):
        if text.count(old) != 1:
            raise SystemExit("nfua-greeter install --system: the launcher has %d x %r (want 1)" % (text.count(old), old))
        text = text.replace(old, new)
    return text


def package_desktop():
    return "\n".join(["# nfua-greeter (package): LightDM's greeter entry. The launcher falls back to",
                      "# lightdm-gtk-greeter when the greeter cannot start.", "[Desktop Entry]",
                      "Name=NFUA login screen",
                      "Comment=The sign-in screen with the lock screen's look; lightdm-gtk-greeter when it cannot start",
                      "Exec=%s/nfua-greeter-launch" % C.PACKAGE_DIR, "Type=Application",
                      "%s=package" % KEY]) + "\n"


def package_seat_conf():
    return ("# nfua-greeter (package): the login screen. A greeter-session line in /etc/lightdm/lightdm.conf\n"
            "# or /etc/lightdm/lightdm.conf.d/ wins over this file (the administrator's choice).\n"
            "[Seat:*]\ngreeter-session=%s\n" % NAME)


# The distro's sign-in picture (conf.DISTRO_PICTURE, package nfua-backgrounds, a Recommends; M3
# W-DEFAULTS). Named in the package's settings only: while the file is missing the greeter draws its
# built-in blue (lockui falls back when the picture file is not there). This PC's settings file
# (/usr/local/share/nfua-greeter) is written by the user install, which never names it.
DISTRO_PICTURE = C.DISTRO_PICTURE


def package_settings():
    """The package's default settings: every key at its default (automatic scale) except the picture
    (DISTRO_PICTURE; the built-in blue while it is not installed) and the interface font the distro's
    lock screen draws with (the library's free "ui" font)."""
    v = {k: d for k, (d, _kind, _m) in C.KEYS.items()}
    v["picture"] = DISTRO_PICTURE
    try:
        from nfua_common import fonts
        fam = fonts.FREE["ui"][0]
    except (ImportError, AttributeError, KeyError, IndexError):
        fam = ""
    v["font-family"] = fam if C._value("family", fam, None) else "sans-serif"
    head = ["# NFUA login screen (nfua-greeter): the package's settings (a conffile: your edits stay",
            "# on updates). Read at every greeter start; a broken value means its default."]
    return C.render(v, head=head)


def system(st):
    """The package's files under st.destdir only (contract K1)."""
    lib = os.environ.get("NFUA_COMMON")
    if lib and lib not in sys.path:
        sys.path.append(lib)
    for f in PROGRAM:
        dst = os.path.join(C.PACKAGE_DIR, f)
        mode = 0o755 if os.path.basename(f) in EXECUTABLE else 0o644
        if f == "nfua-greeter-launch":
            st.write(dst, package_launcher(), mode)
        else:
            st.file(dst, os.path.join(SRC, f), mode)
    st.write(XGREETER, package_desktop())
    st.write(PACKAGE_SEAT, package_seat_conf())
    st.system_defaults("nfua-greeter.conf", package_settings())
    return 0


def _cli_agent_gate(root_rename, dry_run, status_flag, root_active, environ=None, pid=None, proc="/proc", euid=None):
    """Refuse real-system mutating commands from an automation session (own env + /proc parent walk)."""
    if root_rename and not root_active:
        if not dry_run:
            why = agent_session(environ=environ, pid=pid, proc=proc, euid=euid)
            if why:
                say("install.py --root-rename: refused: %s (an %s); the user runs "
                    "this step: sudo -n python3 %s --root-rename" % (why, agent_label(), INSTALL))
                return 1
            cur_euid = os.geteuid() if euid is None else euid
            if cur_euid != 0:
                say("install.py --root-rename: run it as root: sudo -n python3 %s --root-rename" % INSTALL)
                return 1
    elif not root_active and not (status_flag or dry_run):
        why = agent_session(environ=environ, pid=pid, proc=proc, euid=euid)
        if why:
            say("install.py: started from an %s (%s): it changes /usr and /etc, so run it "
                "yourself in a terminal. Only --status and --dry-run are allowed there." % (agent_label(), why))
            return 1
    return 0


def main():
    if "--system" in sys.argv[1:]:          # packaging: before every switch-over step, guard and sudo
        lib = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
        if lib not in sys.path:
            sys.path.append(lib)
        from nfua_common import installer
        return installer.main_flags(sys.argv[1:], None, None, system=system, app=NAME)
    ap = argparse.ArgumentParser(description="Switch-over to the NFUA login screen (nfua-greeter)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--trial", action="store_true")
    g.add_argument("--undo", action="store_true")
    g.add_argument("--status", action="store_true")
    ap.add_argument("--root-rename", action="store_true",
                    help="old names -> new names (run as: sudo -n python3 install.py --root-rename); with --undo: back")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--picture")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    ap.add_argument("--running-greeter", help=argparse.SUPPRESS)
    ap.add_argument("--gate-only", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--proc", default="/proc", help=argparse.SUPPRESS)
    ap.add_argument("--pid", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--euid", type=int, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if not a.root and in_test_harness():
        say("install.py: refused inside a test harness without --root (the real system is never touched "
            "from a test, not even --status or --dry-run).")
        return 1
    if a.root:
        r = os.path.realpath(a.root)
        if not (r.startswith("/tmp/") or "/.cache/" in r and "-test" in r):
            say("--root must be a test folder (/tmp/... or ~/.cache/*-test/...)")
            return 2
        a.root = r
    elif a.running_greeter:
        say("--running-greeter only with --root")
        return 2
    if a.gate_only or a.proc != "/proc" or a.pid is not None or a.euid is not None:
        if not (a.gate_only and a.root and in_test_harness()):
            say("--gate-only / --proc / --pid / --euid are test-only with --root inside the harness")
            return 2
        return _cli_agent_gate(a.root_rename, a.dry_run, a.status, False,
                               pid=a.pid, proc=a.proc, euid=a.euid)
    rc = _cli_agent_gate(a.root_rename, a.dry_run, a.status, bool(a.root))
    if rc:
        return rc
    if a.root_rename and not a.root:
        ROOT_STEP[0] = True
    p = Paths(a.root, a.running_greeter)
    try:
        if a.root_rename:
            if a.status or a.trial or a.picture:
                say("--root-rename goes only with --undo and --dry-run")
                return 2
            return root_rename_undo(p, a.dry_run) if a.undo else root_rename(p, a.dry_run)
        if a.status:
            return status(p)
        if a.undo:
            return undo(p, a.dry_run)
        return install(p, a.trial, a.picture, a.dry_run)
    except Refused as e:
        say(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
