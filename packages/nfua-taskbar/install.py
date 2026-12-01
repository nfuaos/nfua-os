#!/usr/bin/env python3
"""Put the taskbar in place of the Xfce panel, or take it out again.

    install.py            set it up for the next Xfce login (nothing changes on screen now)
    install.py --now      the same, and swap the running Xfce panel for the taskbar right away
    install.py --undo     back to the Xfce panel (now, if Xfce is running, and at login)
    install.py --status   what is set up at the moment
    install.py --icons    only the step below that copies this PC's own power icons
    install.py --undo-rename  the names as before the rename (old command link, autostart, mixer launcher,
                          the old settings folder)

What it changes (all undone by --undo):
  ~/.local/bin/nfua-taskbar                 link to ./launch (start / --quit / --reload / --status)
  (~/.local/bin/win10taskbar, the old name, is no longer made since wave 2c of the rename; one
                                            that is still there is left alone: its removal is not ours)
  ~/.config/autostart/nfua-taskbar.desktop  starts the taskbar at Xfce login
  ~/.local/share/applications/nfua-taskbar-mixer.desktop
                                            hidden launcher "Volume Mixer" (nfua-taskbar --mixer) for Search
  xfce4-session's start list                xfce4-panel is taken out of it; the list as it was
                                            is kept in ~/.config/nfua/taskbar/install-state.json
  ~/.config/autostart/volume-osd.desktop    switched off (Hidden=true): the taskbar shows the volume
                                            pop-up itself; the old copy of the file is kept in the same json
  ~/.config/nfua/taskbar                    the settings folder: the old one (~/.config/win10taskbar) is
                                            copied in once (config.migrate_folder), then renamed to
                                            win10taskbar.migrated-<date> (no link under the old name any
                                            more); --undo / --undo-rename put it back (with today's files)
  ~/.config/nfua/taskbar/icons/power        the pictures of this PC's own "Restart to ..." entries
                                            (config power.others) that the program no longer ships:
                                            copied once from git history, never overwritten (kept by --undo)
The Xfce panel's own settings are not touched, so going back gives exactly the old panel.

Packaging (NFUA OS M3, contract K1):
    install.py --system --destdir DIR   the package's files under DIR only (nothing above changes):
        /usr/lib/nfua/nfua-taskbar/     the program (no tests, shots, design, backup, packaging, *.md,
                                        icon-making tools, no install.py); its launch staged with FALLBACK_DEFAULT=restart
                                        (no Xfce panel on the NFUA desktop: a crashing taskbar is started
                                        again after a growing pause, with one notification)
        /usr/bin/nfua-taskbar           runs that launch
        /usr/share/applications/nfua-taskbar-mixer.desktop   the hidden "Volume Mixer" launcher (X-NFUA-Search)
        /etc/xdg/xdg-nfua/autostart/nfua-taskbar.desktop     the NFUA session's login start (OnlyShowIn=XFCE;)
    The session's start list (no xfce4-panel) belongs to nfua-session; the settings folder is made by the
    taskbar itself at its first start; nothing of a home folder is touched.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the common library)
from nfua_common import restart  # noqa: E402
import config  # noqa: E402
HOME = os.path.expanduser("~")
CONFIG = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
STATE = os.path.join(config.CONFIG_DIR, "install-state.json")
OLD_DIR = config.old_config_dir()
BIN = os.path.join(HOME, ".local", "bin", "nfua-taskbar")
AUTOSTART = os.path.join(CONFIG, "autostart", "nfua-taskbar.desktop")
# the names before the rename (2026-11-20, rebrand 2a): the old launcher stays as a link for the
# programs that still call it by that name (Settings, the Desktop's close command, the Ctrl+Alt+Del
# window, the start menu, the Win+X shortcut, win10shell's apps.toml); the old autostart entry and
# mixer launcher go (install-state.json keeps them for --undo-rename)
OLD_BIN = os.path.join(HOME, ".local", "bin", "win10taskbar")
# (wave 2c: no old name is made any more; every program reads the new ones first)
OLD_AUTOSTART = os.path.join(CONFIG, "autostart", "win10taskbar.desktop")
LAUNCH = os.path.join(HERE, "launch")
# A launcher for the Volume Mixer, for the Search flyout (Win+S: "volume mixer", "sndvol"). Hidden
# from program lists (NoDisplay); Search reads hidden entries that carry X-NFUA-Search.
DATA = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
MIXER = os.path.join(DATA, "applications", "nfua-taskbar-mixer.desktop")
OLD_MIXER = os.path.join(DATA, "applications", "win10taskbar-mixer.desktop")
MIXER_ICON = "nfua-taskbar-mixer"
MIXER_ICON_SIZES = (16, 24, 32, 48, 64, 96, 128, 192, 256)
MIXER_DESKTOP = """[Desktop Entry]
Type=Application
Name=Volume Mixer
Comment=The taskbar's Volume Mixer: one slider per device and per application
Exec=%s --mixer
Icon=%s
Terminal=false
Categories=AudioVideo;Audio;Mixer;
Keywords=sndvol;mmsys.cpl;volume;mixer;sound;
NoDisplay=true
X-NFUA-Search=true
StartupNotify=false
""" % (BIN, MIXER_ICON)


def mixer_icon_sources():
    """[(size_or_scalable, path)] for the Volume Mixer desktop icon (slot taskbar.vol.3)."""
    base = None
    try:
        with open(os.path.join(HERE, "assets", "slots.json"), encoding="utf-8") as f:
            slots = (json.load(f) or {}).get("slots") or []
        cur = next((s.get("current") for s in slots if s.get("id") == "taskbar.vol.3"), None)
        if cur:
            base = os.path.join(HERE, cur)
    except (OSError, ValueError):
        pass
    if not base:
        base = os.path.join(HERE, "icons", "vol", "vol-3")
    out = []
    for sz in MIXER_ICON_SIZES:
        p = "%s_%d.png" % (base, sz)
        if os.path.isfile(p):
            out.append((sz, p))
    svg = base + ".svg"
    if os.path.isfile(svg):
        out.append(("scalable", svg))
    return out
# Separate helper programs whose job the taskbar now does itself: (autostart file, what runs it).
# install: the autostart entry gets Hidden=true and the running copy is stopped; --undo: both back.
# Helpers the taskbar replaced: their autostart entries are hidden by install, written back by --undo.
# (volume-osd.py left this list 2026-11-16: the script is gone, win10osd shows volume changes now.)
RETIRED = []
SESSION = "/sessions/Failsafe"
DESKTOP = """[Desktop Entry]
Type=Application
Name=Taskbar
Comment=Keeps the taskbar running (replaces xfce4-panel). Undo: install.py --undo
Exec=%s
Icon=preferences-desktop
OnlyShowIn=XFCE;
NoDisplay=true
StartupNotify=false
X-GNOME-Autostart-enabled=true
""" % BIN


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


def user_overrides():
    """Did the user's own xfconf file already change the start list (before us)?"""
    path = os.path.join(CONFIG, "xfce4", "xfconf", "xfce-perchannel-xml", "xfce4-session.xml")
    try:
        with open(path, encoding="utf-8") as f:
            return "Failsafe" in f.read()
    except OSError:
        return False


def is_panel(cmd):
    return bool(cmd) and os.path.basename(cmd[0]) == "xfce4-panel"


# ---------------------------------------------------------------- the running session
def xfce_running():
    return "XFCE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() and bool(os.environ.get("DISPLAY"))


def pids(name):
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
    """The environment of the desktop session, for what we start: this one when it already is a
    session's own (a terminal, a hotkey), else taken from one of the session's programs; never
    with anything of a Claude session in it (nfua_common.restart filters it)."""
    env, _donor = restart.session_env()
    return env


def start_detached(argv, env, unit):
    """Start a long-running program outside this shell, with the session's environment.
    With systemd it goes into its own *scope* (not a service): a scope is just a label on the
    processes, so programs later started from the taskbar are not stopped when the taskbar
    quits, and nothing ties it to the terminal / Claude session that ran this installer."""
    ok, detail = restart.start_unit(argv, unit, env=env, fixed=False, scope=True)
    return detail if ok else "NOT started: %s" % detail


def taskbar_running():
    """`--status` answers (exit 0) also when no taskbar runs: read what it says."""
    r = run("/usr/bin/python3", os.path.join(HERE, "taskbar.py"), "--status")
    try:
        return json.loads(r.stdout).get("running") is True
    except ValueError:
        return False


def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


# ---------------------------------------------------------------- state file, retired helpers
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


def helper_pids(pattern):
    """Running copies of a helper in this X session (never anything on another display)."""
    out = []
    mine = os.environ.get("DISPLAY", "").split(".")[0]
    for p in run("pgrep", "-u", str(os.getuid()), "-f", pattern).stdout.split():
        try:
            with open("/proc/%s/environ" % p, "rb") as f:
                env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
            with open("/proc/%s/cmdline" % p, "rb") as f:
                cmd = f.read().split(b"\0")
        except OSError:
            continue
        if int(p) != os.getpid() and b"pgrep" not in cmd[0] and \
                env.get(b"DISPLAY", b"").decode().split(".")[0] == mine:
            out.append(int(p))
    return out


def retire_helpers(st):
    for name, pattern in RETIRED:
        path = os.path.join(CONFIG, "autostart", name)
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        if "\nHidden=true" not in "\n" + text:
            st.setdefault("retired", {})[name] = text
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.rstrip("\n") + "\nHidden=true\n")
            print("retired   %s (the taskbar does this itself now)" % path)
        if xfce_running():
            for pid in helper_pids(pattern):
                try:
                    os.kill(pid, 15)
                    print("retired   stopped the running %s (pid %d)" % (os.path.basename(pattern), pid))
                except OSError:
                    pass


def restore_helpers(st, env):
    for name, pattern in RETIRED:
        text = st.get("retired", {}).get(name)
        if text is None:
            continue
        cmd = next((ln[5:].split() for ln in text.split("\n") if ln.startswith("Exec=")), None)
        if cmd and not any(os.path.exists(os.path.expanduser(a)) for a in cmd if "/" in a):
            print("skipped   %s: its program is gone (%s)" % (name, " ".join(cmd)))
            continue                                         # never write back an entry for a missing script
        path = os.path.join(CONFIG, "autostart", name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print("restored  %s" % path)
        if env is not None and not helper_pids(pattern):
            cmd = next((ln[5:].split() for ln in text.split("\n") if ln.startswith("Exec=")), None)
            if cmd:
                start_detached(cmd, env, name.replace(".desktop", ""))
                print("restored  started %s again" % " ".join(cmd))


# ---------------------------------------------------------------- commands
# where the pictures' history is read (the program folder's git; tests: their own small repository)
HISTORY = os.environ.get("NFUA_TASKBAR_ICON_HISTORY") or HERE


def _git(*args):
    try:
        r = subprocess.run(["git", "-C", HISTORY] + list(args), capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def local_icons():
    """This PC's own power icons into the config folder: every icon that config power.others names
    and that neither the program's icons/power nor the config folder has, at every size, taken from
    the program folder's git history (the program shipped them until the box became one row by
    default). Copies only what is missing, never overwrites; quiet when nothing is needed."""
    config.folder_once()                              # (a PC from before the rename: its folder first)
    dest = os.path.join(config.CONFIG_DIR, "icons", "power")
    own = os.path.join(HERE, "icons", "power")
    try:
        with open(config.CONFIG_FILE, encoding="utf-8") as f:
            others = ((json.load(f) or {}).get("power") or {}).get("others") or []
    except (OSError, ValueError, AttributeError):
        others = []
    names = []
    for e in others if isinstance(others, list) else []:
        n = e.get("icon") or e.get("id") if isinstance(e, dict) else None
        if isinstance(n, str) and n and "/" not in n and n not in names:
            names.append(n)
    copied = []
    for n in names:
        if os.path.exists(os.path.join(own, n + ".svg")):
            continue                                  # still in the program
        gone = _git("rev-list", "-n", "1", "HEAD", "--", "icons/power/%s.svg" % n)
        if not gone or not gone.strip():
            continue                                  # never shipped: the user's own picture
        rev = gone.decode().strip() + "^"
        listing = _git("ls-tree", "--name-only", rev, "icons/power/")
        for path in (listing or b"").decode().split("\n"):
            base = os.path.basename(path)
            if not (base == n + ".svg" or (base.startswith(n + "_") and base[len(n) + 1:-4].isdigit()
                                           and base.endswith(".png"))):
                continue
            target = os.path.join(dest, base)
            if os.path.exists(target):
                continue
            data = _git("show", "%s:%s" % (rev, path))
            if data is None:
                continue
            os.makedirs(dest, exist_ok=True)
            with open(target + ".part", "wb") as f:
                f.write(data)
            os.replace(target + ".part", target)
            copied.append(base)
    if copied:
        print("icons     %d power icon files of this PC's own entries -> %s" % (len(copied), dest))
    return copied


def move_folder():
    """The settings folder: copied to the new place once (config.migrate_folder: byte for byte),
    then the old one is renamed <old>.migrated-<date> (never deleted). No link is made under the
    old name (a link that is there already is left alone)."""
    r = config.migrate_folder()
    if r["done"]:
        print("settings  %s -> %s (%s: %s)" % (r["old"], r["new"], r["why"], ", ".join(r["copied"]) or "nothing"))
    if not OLD_DIR:
        return False
    if os.path.isdir(OLD_DIR) and not os.path.islink(OLD_DIR) and config.migrated_ok():
        base = "%s.migrated-%s" % (OLD_DIR, time.strftime("%Y%m%d"))
        dest, n = base, 1
        while os.path.lexists(dest):
            n += 1
            dest = "%s-%d" % (base, n)
        os.rename(OLD_DIR, dest)
        st = load_state()
        st["old_folder"] = dest
        save_state(st)
        print("settings  the old folder is now %s" % dest)


def folder_back():
    """--undo / --undo-rename: the old settings folder where it was, with today's files in it
    (what changed after the move is not lost); the new folder stays as it is."""
    st = load_state()
    if not OLD_DIR:
        st.pop("old_folder", None)
        return st
    if os.path.islink(OLD_DIR) and os.path.realpath(OLD_DIR) == os.path.realpath(config.CONFIG_DIR):
        os.remove(OLD_DIR)
        print("removed   %s (the link to the new folder)" % OLD_DIR)
    moved = st.get("old_folder")
    if moved and os.path.isdir(moved) and not os.path.lexists(OLD_DIR):
        os.rename(moved, OLD_DIR)
        print("back      %s" % OLD_DIR)
    if os.path.isdir(OLD_DIR) and not os.path.islink(OLD_DIR) and os.path.isdir(config.CONFIG_DIR):
        import shutil as sh
        from nfua_common import paths
        for name in os.listdir(config.CONFIG_DIR):
            if name in (paths.MARK, "install-state.json"):
                continue
            src, dst = os.path.join(config.CONFIG_DIR, name), os.path.join(OLD_DIR, name)
            if os.path.isdir(src) and not os.path.islink(src):
                sh.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            else:
                sh.copy2(src, dst, follow_symlinks=False)
    st.pop("old_folder", None)
    return st


def install(now):
    move_folder()
    os.makedirs(os.path.dirname(BIN), exist_ok=True)
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    st0 = load_state()
    if os.path.islink(BIN) or os.path.exists(BIN):
        os.remove(BIN)
    os.symlink(LAUNCH, BIN)                          # (the old name is not made; one still there stays)
    for old in (OLD_AUTOSTART, OLD_MIXER):              # the old names' entries: kept for --undo-rename, then gone
        if os.path.exists(old) and not os.path.islink(old):
            with open(old, encoding="utf-8") as f:
                st0.setdefault("old_files", {})[old] = f.read()
            os.remove(old)
            print("removed   %s (the name before the rename; install.py --undo-rename brings it back)" % old)
    if st0:
        save_state(st0)
    with open(AUTOSTART, "w", encoding="utf-8") as f:
        f.write(DESKTOP)
    os.makedirs(os.path.dirname(MIXER), exist_ok=True)
    with open(MIXER, "w", encoding="utf-8") as f:
        f.write(MIXER_DESKTOP)
    hicolor = os.path.join(DATA, "icons", "hicolor")
    mixer_icons = []
    for sz, src in mixer_icon_sources():
        folder = "scalable" if sz == "scalable" else "%dx%d" % (sz, sz)
        ext = "svg" if sz == "scalable" else "png"
        dst = os.path.join(hicolor, folder, "apps", "%s.%s" % (MIXER_ICON, ext))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(src, "rb") as sf, open(dst, "wb") as df:
            df.write(sf.read())
        mixer_icons.append(dst)
    if mixer_icons:
        st0["mixer_icons"] = mixer_icons
        save_state(st0)
        try:
            run("gtk-update-icon-cache", "-f", "-t", "-q", hicolor)
        except OSError:
            pass
    print("launcher  %s -> %s" % (BIN, LAUNCH))
    print("mixer     %s (for the Search flyout)" % MIXER)
    print("autostart %s (Xfce only)" % AUTOSTART)
    local_icons()

    st = load_state()
    clients = read_clients()
    if clients is None:
        print("session   could not read xfce4-session's start list (xfconf not reachable); "
              "run this again inside the Xfce session")
    elif any(is_panel(c[0]) for c in clients):
        if "clients" not in st:
            st.update(clients=clients, user_overrides=user_overrides(), when=time.strftime("%F %T"))
            save_state(st)
        write_clients([c for c in clients if not is_panel(c[0])])
        print("session   xfce4-panel taken out of the login start list (old list saved in %s)" % STATE)
    else:
        print("session   xfce4-panel is already out of the login start list")
    retire_helpers(st)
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
    if pids("xfce4-panel"):
        run("xfce4-panel", "--quit", env=env)
        if not wait(lambda: not pids("xfce4-panel"), 6):
            print("xfce4-panel did not quit; leaving everything as it is")
            return 1
        time.sleep(1.0)
        if pids("xfce4-panel"):
            print("xfce4-panel came back by itself (session manager); leaving it")
            return 1
        print("now       xfce4-panel stopped")
    how = start_detached([BIN], env, "nfua-taskbar")
    ok = wait(taskbar_running, 10)
    print("now       taskbar %s (%s)" % ("is up" if ok else "DID NOT START, see %s" % wire.LOG, how))
    if not ok:
        start_detached(["xfce4-panel"], env, "xfce4-panel")
        print("now       started xfce4-panel again")
        return 1
    return 0


def undo():
    env = session_env() if xfce_running() else None
    if taskbar_running():
        run("/usr/bin/python3", os.path.join(HERE, "taskbar.py"), "--quit")
        wait(lambda: not taskbar_running(), 5)
        print("now       taskbar stopped")
    for path in (AUTOSTART, BIN, MIXER, OLD_BIN, OLD_AUTOSTART, OLD_MIXER):
        if os.path.islink(path) or os.path.exists(path):
            os.remove(path)
            print("removed   %s" % path)
    folder_back()
    if os.path.exists(STATE):
        st = load_state()
        for path in st.get("mixer_icons", []):
            if os.path.islink(path) or os.path.exists(path):
                os.remove(path)
                print("removed   %s" % path)
        restore_helpers(st, env)
        if "clients" in st:
            if st.get("user_overrides"):
                write_clients([tuple(c) for c in st["clients"]])
            else:                               # the list was the system default: drop our override
                xq("-p", SESSION, "-r", "-R")
            print("session   login start list is as before (xfce4-panel starts again)")
        os.remove(STATE)
    old_state = os.path.join(OLD_DIR, "install-state.json") if OLD_DIR else None      # (used up too: the old folder's copy)
    if old_state and os.path.isfile(old_state) and not os.path.islink(OLD_DIR):
        os.remove(old_state)
    else:
        clients = read_clients()
        if clients is not None and not any(is_panel(c[0]) for c in clients):
            xq("-p", SESSION, "-r", "-R")
            print("session   login start list reset to the Xfce default")
    if env is not None and not pids("xfce4-panel"):
        how = start_detached(["xfce4-panel"], env, "xfce4-panel")
        ok = wait(lambda: bool(pids("xfce4-panel")), 8)
        print("now       xfce4-panel %s (%s)" % ("is back" if ok else "did not start", how))
    return 0


def undo_rename():
    """The names as they were before the rename: the old command link, its autostart entry and
    mixer launcher (from install-state.json, else written afresh), the old settings folder; the
    nfua-taskbar ones go (the new settings folder stays)."""
    st = folder_back()
    old = st.pop("old_files", {})
    os.makedirs(os.path.dirname(OLD_AUTOSTART), exist_ok=True)
    os.makedirs(os.path.dirname(OLD_MIXER), exist_ok=True)
    if os.path.islink(OLD_BIN) or os.path.exists(OLD_BIN):
        os.remove(OLD_BIN)
    os.symlink(LAUNCH, OLD_BIN)
    for path, text in ((OLD_AUTOSTART, old.get(OLD_AUTOSTART) or DESKTOP.replace(BIN, OLD_BIN)),
                       (OLD_MIXER, old.get(OLD_MIXER) or MIXER_DESKTOP.replace(BIN, OLD_BIN))):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print("back      %s" % path)
    for path in (AUTOSTART, MIXER, BIN):
        if os.path.islink(path) or os.path.exists(path):
            os.remove(path)
            print("removed   %s" % path)
    save_state(st)
    if OLD_DIR and os.path.isdir(OLD_DIR) and not os.path.islink(OLD_DIR):          # the old build reads it there
        import shutil as sh
        sh.copy2(STATE, os.path.join(OLD_DIR, "install-state.json"))
    return 0


def status():
    clients = read_clients()
    print("launcher  ", os.path.realpath(BIN) if os.path.islink(BIN) else "not installed")
    print("old name  ", ("a link left from before (not ours to remove): " + os.path.realpath(OLD_BIN))
          if os.path.islink(OLD_BIN) else "gone (as it should be)")
    print("settings  ", config.CONFIG_DIR, "(migrated: %s)" % (config.migrated_from() or "no"))
    print("old folder", ("a link left from before -> " + os.path.realpath(OLD_DIR)) if bool(OLD_DIR) and os.path.islink(OLD_DIR) else
          "a folder (not moved yet)" if bool(OLD_DIR) and os.path.isdir(OLD_DIR) else "gone (as it should be)")
    print("autostart ", "yes" if os.path.exists(AUTOSTART) else "no")
    print("mixer     ", MIXER if os.path.exists(MIXER) else "no launcher")
    print("login list", "unreadable" if clients is None else
          ", ".join(os.path.basename(c[0][0]) for c in clients if c[0]))
    print("taskbar   ", "running" if taskbar_running() else "not running")
    print("xfce4-panel", "running" if pids("xfce4-panel") else "not running")
    return 0


# ---------------------------------------------------------------- packaging (install.py --system --destdir DIR)
APP = "nfua-taskbar"
# not shipped: tests, pictures and mock-ups of the repo, old backups, the packaging folder, the
# icon-making tools (they need PIL / Qt, the program does not), this user installer, and a git
# worktree's .git file (the library skips only a .git folder)
STAGE_SKIP = ("shots", "design", "backup", "packaging", "./tools_make_icons.py", "./tools_make_light_icons.py",
              "./install.py", "./.git")
FALLBACK_LINE = "FALLBACK_DEFAULT=auto "


def system(st):
    """The package's files under st.destdir (nfua_common.installer.Stage); the user install above is
    not touched."""
    app = st.code(extra_skip=STAGE_SKIP)
    with open(LAUNCH, encoding="utf-8") as f:
        text = f.read()
    if text.count(FALLBACK_LINE) != 1:
        raise SystemExit("install.py --system: launch has no single %r line" % FALLBACK_LINE.strip())
    st.write(app + "/launch", text.replace(FALLBACK_LINE, "FALLBACK_DEFAULT=restart ", 1), 0o755)
    st.launcher(APP, argv=[app + "/launch"])
    st.desktop_entry(APP + "-mixer", Name="Volume Mixer",
                     Comment="The taskbar's Volume Mixer: one slider per device and per application",
                     Exec=APP + " --mixer", Icon=MIXER_ICON, Terminal=False,
                     Categories="AudioVideo;Audio;Mixer;", Keywords="volume;mixer;sound;audio;",
                     NoDisplay=True, StartupNotify=False, **{"X-NFUA-Search": True})
    for sz, src in mixer_icon_sources():
        st.icon_file(MIXER_ICON, sz, src)
    st.autostart(APP, Name="Taskbar", Comment="Keeps the taskbar running", Exec=APP,
                 Icon="preferences-desktop", **{"X-GNOME-Autostart-enabled": True})
    return 0


def _no_user_action():
    print("install.py: --system goes with --destdir DIR", file=sys.stderr)
    return 2


if __name__ == "__main__" and "--system" in sys.argv[1:]:
    # before every user-install step (no home folder, no xfconf, no running program is touched)
    from nfua_common import installer
    sys.exit(installer.main_flags(sys.argv[1:], _no_user_action, _no_user_action, system=system, app=APP))

if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    if arg == "--icons":
        local_icons()
        sys.exit(0)
    if arg == "--undo-rename":
        sys.exit(undo_rename())
    sys.exit(undo() if arg == "--undo" else status() if arg == "--status" else install(arg == "--now"))
