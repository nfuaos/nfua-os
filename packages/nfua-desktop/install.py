#!/usr/bin/env python3
"""Put the desktop (nfua-desktop) in place of xfdesktop, or take it out again.

    install.py            set it up for the next Xfce login (nothing changes on screen now)
    install.py --now      the same, and swap the running xfdesktop for the new desktop right away
    install.py --undo     back to xfdesktop (now, if Xfce is running, and at login)
    install.py --status   what is set up at the moment
    install.py --system --destdir DIR   packaging only (NFUA OS M3): the package's /usr + /etc layout
                          under DIR (README "Package layout"); writes nothing else
    install.py --retire-old   rename a legacy settings folder (when present and copied to
                          ~/.config/nfua/desktop at the first start) to <legacy>.migrated-<date>;
                          never deleted, --undo puts it back.

What it changes (all undone by --undo):
  ~/.local/bin/nfua-desktop                  link to ./launch (start / --quit / --status / --toggle-icons ...)
                                             legacy command links still present are left alone (--undo
                                             removes one only when it points to this launcher)
  ~/.config/autostart/nfua-desktop.desktop   starts the desktop at Xfce login
  xfce4-session's start list                 xfdesktop is taken out of it (--undo puts it back)
  ~/.local/share/kio/servicemenus/nfua-desktop-wallpaper.desktop
                                             "Set as desktop background" in the Explorer's Actions menu
xfdesktop stays installed and its settings (xfconf channel xfce4-desktop, its icon positions) are
not touched, so going back gives exactly the old desktop.  Any legacy autostart / wallpaper menu
files (from nfua_common.apps) are removed by both, so only one desktop starts at login.
The new desktop's own settings and icon positions (~/.config/nfua/desktop) are kept by --undo too.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                               # noqa: E402  (finds nfua_common)
wire.setup()

# "Set as desktop background" for pictures (the Explorer reads $XDG_DATA_DIRS/kio/servicemenus);
# %s = the command (the user install: ~/.local/bin/nfua-desktop; the package: nfua-desktop)
MENU_TEMPLATE = """[Desktop Entry]
Type=Service
MimeType=image/*;
Actions=setDesktopWallpaper;
X-KDE-MaxNumberOfUrls=1

[Desktop Action setDesktopWallpaper]
Name=Set as desktop background
Icon=preferences-desktop-wallpaper
Exec=%s --set-wallpaper %%f
"""

# ---------------------------------------------------------------- packaging (NFUA OS M3, contract K1)
SYS_APP_DIR = "/usr/lib/nfua/nfua-desktop"
# repo parts that are not the program: docs (the README's picture), the package description, this
# file, the licence (the pipeline writes /usr/share/doc/<pkg>/copyright), a worktree's .git file
SYS_CODE_SKIP = ("docs", "packaging", "./install.py", "./LICENSE", "./.git")
SYS_AUTOSTART = {"Name": "Desktop", "Comment": "Wallpaper and desktop icons", "Exec": "nfua-desktop",
                 "Icon": "user-desktop", "X-GNOME-Autostart-enabled": "true"}
SYS_MENU = "/usr/share/kio/servicemenus/nfua-desktop-wallpaper.desktop"


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR (README "Package layout").
    Nothing in a home folder, no xfconf, no session start list (nfua-session's xfce4-session.xml
    leaves xfdesktop out of the NFUA session), no running process touched."""
    st.code(extra_skip=SYS_CODE_SKIP)
    st.launcher("nfua-desktop", argv=[SYS_APP_DIR + "/launch"])
    st.autostart("nfua-desktop", **SYS_AUTOSTART)
    st.write(SYS_MENU, MENU_TEMPLATE % "nfua-desktop")
    return 0


def _no_user_action():
    return 2


if "--system" in sys.argv[1:]:            # before the settings folder and the user install's names
    from nfua_common import installer     # noqa: E402
    sys.exit(installer.main_flags(sys.argv[1:], _no_user_action, _no_user_action, system=system,
                                  app="nfua-desktop"))

from nfua_common import restart           # noqa: E402
import config as C                        # noqa: E402  (its folder: copied once from the old one)
HOME = os.path.expanduser("~")
CONFIG = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
DATA = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
STATE = os.path.join(C.CONFIG_DIR, "install-state.json")
OLD_CONFIG = os.path.join(CONFIG, C.OLD_NAME) if C.OLD_NAME else None
BIN = os.path.join(HOME, ".local", "bin", "nfua-desktop")
AUTOSTART = os.path.join(CONFIG, "autostart", "nfua-desktop.desktop")
SERVICE_MENU = os.path.join(DATA, "kio", "servicemenus", "nfua-desktop-wallpaper.desktop")
# legacy names from nfua_common.apps (empty when no transition table is installed)
OLD_BIN = os.path.join(HOME, ".local", "bin", C.OLD_NAME) if C.OLD_NAME else None
OLD_FILES = ((os.path.join(CONFIG, "autostart", C.OLD_NAME + ".desktop"),
              os.path.join(DATA, "kio", "servicemenus", C.OLD_NAME + "-wallpaper.desktop"))
             if C.OLD_NAME else ())
LAUNCH = os.path.join(HERE, "launch")
DESKTOP_PY = os.path.join(HERE, "desktop.py")
SESSION = "/sessions/Failsafe"
OLD = "xfdesktop"
DESKTOP = """[Desktop Entry]
Type=Application
Name=Desktop
Comment=Wallpaper and desktop icons (replaces xfdesktop). Undo: install.py --undo
Exec=%s
Icon=user-desktop
OnlyShowIn=XFCE;
NoDisplay=true
StartupNotify=false
X-GNOME-Autostart-enabled=true
""" % BIN
MENU = MENU_TEMPLATE % BIN


def run(*argv, env=None):
    return subprocess.run(argv, capture_output=True, text=True, env=env)


def xq(*args):
    return run("xfconf-query", "-c", "xfce4-session", *args)


# ---------------------------------------------------------------- xfce4-session start list
def read_clients():
    """[(command list, priority, per_screen)] of the session's start list, or None if unreadable."""
    r = xq("-p", SESSION + "/Count")
    if r.returncode != 0:
        return None
    out = []
    for i in range(int(r.stdout.strip() or 0)):
        cmd = xq("-p", "%s/Client%d_Command" % (SESSION, i)).stdout.split("\n")
        cmd = [c for c in cmd if c and not c.startswith("Value is an array")]
        pr = xq("-p", "%s/Client%d_Priority" % (SESSION, i)).stdout.strip() or "50"
        ps = xq("-p", "%s/Client%d_PerScreen" % (SESSION, i)).stdout.strip() or "false"
        out.append((cmd, int(pr), ps == "true"))
    return out


def write_clients(clients):
    xq("-p", SESSION + "/Count", "-n", "-t", "int", "-s", str(len(clients)))
    for i, (cmd, pr, ps) in enumerate(clients):
        args = ["-p", "%s/Client%d_Command" % (SESSION, i), "-n", "-a"]
        for c in cmd:
            args += ["-t", "string", "-s", c]
        xq(*args)
        xq("-p", "%s/Client%d_Priority" % (SESSION, i), "-n", "-t", "int", "-s", str(pr))
        xq("-p", "%s/Client%d_PerScreen" % (SESSION, i), "-n", "-t", "bool", "-s", "true" if ps else "false")


def is_old(cmd):
    return bool(cmd) and os.path.basename(cmd[0]) == OLD


# ---------------------------------------------------------------- the running session
def xfce_running():
    return "XFCE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() and bool(os.environ.get("DISPLAY"))


def pids(name):
    """Processes with this name on this X display (never one of another display / a test screen)."""
    r = run("pgrep", "-u", str(os.getuid()), "-x", name)
    mine = []
    for p in r.stdout.split():
        try:
            with open("/proc/%s/environ" % p, "rb") as f:
                env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
        except OSError:
            continue
        if env.get(b"DISPLAY", b"").decode().split(".")[0] == os.environ.get("DISPLAY", "").split(".")[0]:
            mine.append((int(p), env))
    return mine


def session_env():
    """The environment of the Xfce session itself (nfua_common.restart: our own when this was
    started by the session, else that of xfce4-session, xfsettingsd or xfwm4 on the real screen;
    never one with agent-session variables), so what we start looks like something started at login."""
    env, _donor = restart.session_env()
    return env


def start_detached(argv, env, unit):
    """Start a long-running program outside this shell, with the session's environment, in its own
    systemd scope `<unit>-<time>` (a label on the processes: programs the desktop starts are not
    stopped with it, systemd restarts nothing, and nothing ties it to the terminal / agent
    session that ran this installer).  Without a user manager: plainly detached."""
    ok, detail = restart.start_unit(argv, unit, env, fixed=False, scope=True)
    return detail if ok else "not started: " + detail


def desktop_running():
    return wire.answers()


def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


# ---------------------------------------------------------------- commands
def install(now):
    for d in (os.path.dirname(BIN), os.path.dirname(AUTOSTART), os.path.dirname(STATE), os.path.dirname(SERVICE_MENU)):
        os.makedirs(d, exist_ok=True)
    if os.path.islink(BIN) or os.path.exists(BIN):
        os.remove(BIN)
    os.symlink(LAUNCH, BIN)                 # the old name (OLD_BIN) is never made again (phase 4 wave 2c);
                                            # one still there is left alone: the coordinator removes it
    for old in OLD_FILES:
        if os.path.islink(old) or os.path.exists(old):
            os.remove(old)
            print("removed   %s (the old name)" % old)
    with open(AUTOSTART, "w", encoding="utf-8") as f:
        f.write(DESKTOP)
    with open(SERVICE_MENU, "w", encoding="utf-8") as f:
        f.write(MENU)
    print("launcher  %s -> %s" % (BIN, LAUNCH))
    print("autostart %s (Xfce only)" % AUTOSTART)
    print("menu      %s (Set as desktop background in the Explorer)" % SERVICE_MENU)

    st = load_state()
    clients = read_clients()
    if clients is None:
        print("session   could not read xfce4-session's start list (xfconf not reachable); "
              "run this again inside the Xfce session")
    elif any(is_old(c[0]) for c in clients):
        old = next(c for c in clients if is_old(c[0]))
        st.setdefault("removed", {"command": old[0], "priority": old[1], "per_screen": old[2]})
        st.setdefault("when", time.strftime("%F %T"))
        save_state(st)
        write_clients([c for c in clients if not is_old(c[0])])
        print("session   xfdesktop taken out of the login start list (noted in %s)" % STATE)
    else:
        print("session   xfdesktop is already out of the login start list")
    save_state(st)

    if not now:
        print("\nReady for the next Xfce login. To switch right now:  %s --now" % os.path.basename(__file__))
        return 0
    if not xfce_running():
        print("\nNot inside an Xfce session, so nothing to swap now; it starts at the next Xfce login.")
        return 0
    env = session_env()
    if env is None:
        print("could not find the Xfce session's programs; not swapping now")
        return 1
    if pids(OLD):
        run(OLD, "--quit", env=env)
        if not wait(lambda: not pids(OLD), 6):
            for pid, _e in pids(OLD):
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
        if not wait(lambda: not pids(OLD), 4):
            print("xfdesktop did not quit; leaving everything as it is")
            return 1
        time.sleep(1.0)
        if pids(OLD):
            print("xfdesktop came back by itself (session manager); leaving it")
            return 1
        print("now       xfdesktop stopped")
    how = start_detached([BIN], env, "nfua-desktop")
    ok = wait(desktop_running, 12)
    print("now       desktop %s (%s)" % ("is up" if ok else "DID NOT START, see %s" % C.LOG, how))
    if not ok:
        start_detached([OLD], env, OLD)
        print("now       started xfdesktop again")
        return 1
    return 0


def retire_old():
    """The old settings folder, once copied: renamed to <old>.migrated-<date> (never deleted)."""
    if not OLD_CONFIG or not os.path.isdir(OLD_CONFIG) or os.path.islink(OLD_CONFIG):
        print("old       %s: not there (nothing to retire)" % (OLD_CONFIG or "(none)"))
        return 0
    if os.path.realpath(C.CONFIG_DIR) == os.path.realpath(OLD_CONFIG) or not os.path.isfile(C.POSITIONS) \
            and not os.path.isfile(C.CONFIG):
        print("old       %s is still the folder in use (not copied yet: start the desktop once); kept" % OLD_CONFIG)
        return 1
    dst = OLD_CONFIG + ".migrated-" + time.strftime("%Y%m%d")
    n = 1
    while os.path.exists(dst):
        dst = OLD_CONFIG + ".migrated-%s-%d" % (time.strftime("%Y%m%d"), n)
        n += 1
    os.rename(OLD_CONFIG, dst)
    print("old       %s -> %s (the settings are in %s)" % (OLD_CONFIG, dst, C.CONFIG_DIR))
    return 0


def unretire_old():
    """--undo: the newest <old>.migrated-<date> back under the old name (when that is free)."""
    if not OLD_CONFIG or os.path.exists(OLD_CONFIG):
        return
    base = os.path.dirname(OLD_CONFIG)
    old = sorted((n for n in os.listdir(base) if n.startswith(os.path.basename(OLD_CONFIG) + ".migrated-")),
                 key=lambda n: os.path.getmtime(os.path.join(base, n)))
    if old:
        os.rename(os.path.join(base, old[-1]), OLD_CONFIG)
        print("old       %s back (from %s)" % (OLD_CONFIG, old[-1]))


def undo():
    unretire_old()
    env = session_env() if xfce_running() else None
    if desktop_running():
        r = run("/usr/bin/python3", DESKTOP_PY, "--quit")
        if r.stdout.strip().startswith("error"):
            print("the desktop is busy: %s\nNothing was changed. Run this again when the copy is done."
                  % r.stdout.strip())
            return 1
        if r.returncode != 0:
            print("the desktop did not take the request to quit: %s\nNothing was changed."
                  % (r.stderr.strip() or "exit %d" % r.returncode))
            return 1
        wait(lambda: not desktop_running(), 6)
        print("now       desktop stopped")
    ours_old = bool(OLD_BIN) and os.path.islink(OLD_BIN) and os.path.realpath(OLD_BIN) == os.path.realpath(LAUNCH)
    for path in (AUTOSTART, BIN, SERVICE_MENU) + ((OLD_BIN,) if ours_old else ()) + OLD_FILES:
        if os.path.islink(path) or os.path.exists(path):
            os.remove(path)
            print("removed   %s" % path)
    st = load_state()
    clients = read_clients()
    if clients is None:
        print("session   could not read the login start list; xfdesktop NOT put back. Run this again "
              "inside the Xfce session.")
    elif not any(is_old(c[0]) for c in clients):
        rem = st.get("removed") or {"command": [OLD], "priority": 35, "per_screen": False}
        write_clients(clients + [(list(rem["command"]), int(rem["priority"]), bool(rem["per_screen"]))])
        print("session   xfdesktop is in the login start list again")
    else:
        print("session   xfdesktop is in the login start list")
    if os.path.exists(STATE):
        os.remove(STATE)
    if env is not None and not pids(OLD):
        how = start_detached([OLD], env, OLD)
        ok = wait(lambda: bool(pids(OLD)), 8)
        print("now       xfdesktop %s (%s)" % ("is back" if ok else "did not start", how))
    return 0


def status():
    clients = read_clients()
    print("launcher  ", os.path.realpath(BIN) if os.path.islink(BIN) else "not installed")
    print("autostart ", "yes" if os.path.exists(AUTOSTART) else "no")
    print("login list", "unreadable" if clients is None else
          ", ".join(os.path.basename(c[0][0]) for c in clients if c[0]))
    print("desktop   ", "running" if desktop_running() else "not running")
    print("xfdesktop ", "running" if pids(OLD) else "not running")
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    if arg != "--status":
        from nfua_common import automation
        automation.refuse("nfua-desktop install.py")
    if arg == "--retire-old":
        sys.exit(retire_old())
    sys.exit(undo() if arg == "--undo" else status() if arg == "--status" else install(arg == "--now"))
