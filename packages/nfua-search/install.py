#!/usr/bin/env python3
"""Install / remove Search.

    install.py                   install and start: searchd (systemd user unit), the pre-loaded flyout
                                 (login autostart), the `nfua-search` command, launchers, Win+S
    install.py --taskbar-button  also put the magnifier button on the shell's taskbar (its config.json)
    install.py --no-taskbar-button   take that button off again
    install.py --restart         restart searchd and the flyout (after editing the code)
    install.py --status          what is installed and running (and each installed file: installed / changed / missing)
    install.py --undo            stop and remove everything installed here (Win+S, units, launchers,
                                 taskbar button).  Settings, history and the index are kept...
    install.py --undo --purge    ... or deleted too
    install.py --system --destdir DIR
                                 stage the package's /usr + /etc layout under DIR (NFUA OS packaging,
                                 contract K1; nothing else is touched, see system() below)

Nothing outside the user's own folders is touched; no packages are installed.  What was there
before is remembered in ~/.config/nfua/search/install-state.json and put back by --undo: every
file written here (nfua_common.installer: launchers, unit, autostart, icons, the command), the
old Win+S command and the taskbar's item list (this file's own keys in the same state file).

The rename's phase 4 (2026-11-20): the app's folders move to the library's layout once, with
searchd and the flyout stopped: old settings and history folders are COPIED to ~/.config/nfua/search
and ~/.local/share/nfua/search (the old folder is kept, renamed to <old>.migrated-<time>), and the
old index cache is RENAMED to ~/.cache/nfua/search (same disk: no copy, no re-index); --undo moves
the folders back (the .migrated copies are never deleted).

Since wave 2c (2026-11-21) nothing is created under an old name any more: no link at the old folder
names, no old command link, no old icon.  Old names that an earlier install
left are left alone (the coordinator removes them); one that is gone already is forgotten by the
state file, so --status does not call it missing.  --undo still puts back what was there before
Search's first install.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import config as C      # noqa: E402
import libpath          # noqa: E402,F401  (the shared library's folder)
from nfua_common import automation, installer, instance, paths, restart as R    # noqa: E402
import others           # noqa: E402

HOME = os.path.expanduser("~")
CONF = installer.config_home()
DATA = installer.data_home()
BIN = installer.bin_dir()
STATE = os.path.join(C.CONFIG_DIR, "install-state.json")
SERVICE = "nfua-search.service"            # searchd's unit file
APP = C.NAME                                # launchers, autostart, icon, command: nfua-search
OLD = C.OLD_NAME                            # legacy name from the transition table, or ""
SERVICE_DESC = "Search index service"
UNIT = os.path.join(CONF, "systemd", "user", SERVICE)
OLD_SERVICES = (OLD + ".service",) if OLD else ()     # stopped, disabled and their files put back by install
AUTOSTART = os.path.join(CONF, "autostart", APP + "-flyout.desktop")
CLIENT = os.path.join(BIN, APP)
# old names this installer wrote before the rename: put back to what was there before Search's first
# install (normally: nothing) by every install, as --undo would
OLD_FILES = (os.path.join(CONF, "autostart", OLD + "-flyout.desktop"),
             os.path.join(DATA, "applications", OLD + ".desktop"),
             os.path.join(DATA, "applications", OLD + "-settings.desktop")) if OLD else ()
# the old command's path: never created (wave 2c), only recognised (Win+S / the taskbar button
# saved with it are moved to the new command)
OLD_CLIENT = os.path.join(BIN, OLD) if OLD else ""
FLYOUT_UNIT = C.FLYOUT_UNIT                 # the flyout's transient unit (units table of the shell)
FLYOUT_DESC = C.FLYOUT_UNIT_DESC
OLD_FLYOUT_UNITS = C.OLD_FLYOUT_UNITS       # stopped on every start (stop_unit takes their -<n> copies too)
# this installer's own keys in the shared state file (the files are nfua_common.installer's)
OWN_KEYS = ("hotkey_before", "taskbar_backup", "taskbar_had_items", "installed", "moved")
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)
TASKBAR_CFG = others.app_file("taskbar", "config", "config.json")   # the bar's config, new folder first
HOTKEY = "/commands/custom/<Super>s"
PY = "/usr/bin/python3"

UNIT_TEXT = """[Unit]
Description=%(desc)s
Documentation=file://%(here)s/README.md

[Service]
Type=simple
ExecStart=%(py)s %(here)s/searchd.py
Restart=on-failure
RestartSec=3
SyslogIdentifier=nfua-search
# searchd answers queries at normal priority; its child (the indexer) lowers itself to the
# bottom (nice 19, batch scheduling, idle I/O class).  A stop gives both 10 s to finish cleanly.
TimeoutStopSec=10
KillMode=mixed

[Install]
WantedBy=default.target
"""

def autostart_keys(here=HERE):
    return dict(Name="Search box (Win+S)",
                Comment="Keeps the search box loaded so Win+S opens it at once",
                Exec="%s %s/run.py --daemon" % (PY, here), Icon=APP)


def launcher_keys(client=CLIENT):
    return dict(Name="Search", GenericName="Search apps, files and settings",
                Comment="Search apps, files, settings and the web (Win+S)", Exec="%s --show" % client, Icon=APP,
                Categories="Utility;", Keywords="find;search;files;locate;", StartupNotify="false")


def settings_keys(here=HERE, command=None):
    """COMMAND: the package's /usr/bin wrapper; the user install runs the checkout's settings.py."""
    return dict(Name="Search settings", GenericName="Indexing Options",
                Comment="What Search indexes, what it leaves out, and what the indexer is doing",
                Exec=command or "%s %s/settings.py" % (PY, here), Icon=APP, Categories="Settings;System;",
                Keywords="indexing;index;search;excluded;locations;", StartupNotify="true",
                StartupWMClass=APP + "-settings")


# ----------------------------------------------------------------------------- the package (NFUA OS)
# install.py --system --destdir DIR (contract K1): the installed layout under DIR, nothing else (no
# home folder, no xfconf, no taskbar config, no systemctl). searchd's user unit has NO [Install]
# section: it is never enabled for default.target (it would start in every sign-in, text ones and the
# plain Xfce session too; decision Q3). The NFUA session starts it from its own autostart entry
# (SERVICE_AUTOSTART), so only NFUA sign-ins run it; NFUA Startup can switch that entry off.
SYSTEM_SKIP = ("shots", "tools", "packaging")          # repo-only folders (pictures, the icon maker)
SYSTEM_SKIP_FILES = ("install.py", "client.c", ".git")  # the user installer, the client's source, a worktree link
SERVICE_AUTOSTART = APP + "-service"
SETTINGS_CMD = APP + "-settings"                         # the package's wrapper for Search settings

SYSTEM_UNIT_TEXT = """[Unit]
Description=%(desc)s

[Service]
Type=simple
ExecStart=%(py)s %(here)s/searchd.py
Restart=on-failure
RestartSec=3
SyslogIdentifier=nfua-search
# searchd answers queries at normal priority; its child (the indexer) lowers itself to the
# bottom (nice 19, batch scheduling, idle I/O class).  A stop gives both 10 s to finish cleanly.
TimeoutStopSec=10
KillMode=mixed
# No install section: never enabled for default.target. The NFUA session's autostart entry
# %(auto)s.desktop starts it (systemctl --user start %(unit)s).
"""


def system(st):
    app_dir = st.app_dir()
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    client = "/usr/bin/" + APP
    st.cc(client, ["client.c"], defines={"RUN_PY": app_dir + "/run.py"})
    st.desktop_entry(APP, **launcher_keys(client=APP))
    st.launcher(SETTINGS_CMD, script="settings.py")        # /usr/bin/nfua-search-settings
    st.desktop_entry(APP + "-settings", **settings_keys(here=app_dir, command=SETTINGS_CMD))
    st.autostart(APP + "-flyout", **autostart_keys(here=app_dir))
    st.autostart(SERVICE_AUTOSTART, Name="Search index service",
                 Comment="Starts the search index service for this sign-in (it keeps the index of files up to date)",
                 Exec="systemctl --user start " + SERVICE, Icon=APP)
    st.user_unit(SERVICE, SYSTEM_UNIT_TEXT % {"py": PY, "here": app_dir, "desc": SERVICE_DESC,
                                              "auto": SERVICE_AUTOSTART, "unit": SERVICE})
    import appicon
    have = appicon.files()
    for z in ICON_SIZES:
        st.icon_file(APP, z, have[z])
    return 0


def say(msg):
    print(msg, flush=True)


def sh(argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw)


def systemctl(*args):
    """`systemctl --user ...` for the searchd unit.  In a test (the restart test file set by every
    harness of nfua_common) the real user manager is never touched: the call is printed."""
    if R.test_file():
        say("  test mode: systemctl --user %s (not run)" % " ".join(args))
        return subprocess.CompletedProcess(["systemctl"], 0, "", "")
    return sh(["systemctl", "--user", *args])


def open_installer():
    """The library's installer on the one state file.  A state file from before the move (only this
    file's own keys, no "files") keeps those keys: the library would otherwise start it afresh."""
    ins = installer.Installer(APP, here=HERE, state_file=STATE, quiet=True)
    try:
        with open(STATE, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    for k in OWN_KEYS:
        if isinstance(raw, dict) and k in raw and k not in ins.state:
            ins.state[k] = raw[k]
    return ins


# ----------------------------------------------------------------------------- the flyout

def _flyout_sockets():
    """The flyout's socket, and its old name while an older flyout may still run there."""
    return [C.FLYOUT_SOCKET] + ([C.OLD_FLYOUT_SOCKET] if C.OLD_FLYOUT_SOCKET != C.FLYOUT_SOCKET
                                and not C.env("FLYOUT_SOCKET") else [])


def flyout_pid():
    """Pid of the running flyout (it holds its lifetime lock; the new name first), or None."""
    for sock in _flyout_sockets():
        pid = instance.lock_pid(path=sock + ".lock")
        if pid:
            return pid
    return None


def flyout_alive():
    return instance.ask(C.FLYOUT_SOCKET, "PING") is not None


def stop_flyout():
    for sock in _flyout_sockets():
        if not os.path.islink(sock):                 # the old name's link reaches the new one
            instance.ask(sock, "QUIT")
    R.wait_until(lambda: not flyout_pid(), 3)
    for u in (FLYOUT_UNIT,) + OLD_FLYOUT_UNITS:
        R.stop_unit(u)
    pid = flyout_pid()
    if pid:                                          # an old copy that does not answer
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def start_flyout():
    """(Re)start the flyout as a transient user unit with the desktop session's environment
    (nfua_common.restart: donor on the real screen, same home, no agent markers or NFUA_SEARCH_*
    variables).  KillMode=process: programs started from the flyout outlive a restart."""
    env, donor = R.session_env(drop_prefixes=C.ENV_PREFIXES)
    if env is None:
        say("  no Xfce session found: the flyout starts at the next login (or with the first Win+S)")
        return False
    for u in OLD_FLYOUT_UNITS:                       # a copy still under an old name
        R.stop_unit(u)
    ok, detail = R.restart([PY, os.path.join(HERE, "run.py"), "--daemon"], FLYOUT_UNIT, env=env,
                           quit=lambda: instance.ask(C.FLYOUT_SOCKET, "QUIT"), alive=flyout_alive,
                           description=FLYOUT_DESC)
    if not ok:
        say("  could not start the flyout now (%s); it starts with the first Win+S" % detail)
    return ok


# ----------------------------------------------------------------------------- pieces

def build_client(ins):
    """~/.local/bin/nfua-search: the C client (about 1 ms per Win+S), or a shell launcher."""
    return _build_client(ins)


def _build_client(ins):
    import tempfile
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc:
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, APP)
            r = sh([cc, "-O2", "-o", exe, os.path.join(HERE, "client.c"),
                    '-DRUN_PY="%s"' % os.path.join(HERE, "run.py")])
            if r.returncode == 0:
                with open(exe, "rb") as f:
                    ins.write(CLIENT, f.read(), 0o755)
                return "compiled"
        say("  cc failed (%s); using the Python launcher instead" % r.stderr.strip()[:200])
    ins.launcher(APP, [PY, os.path.join(HERE, "run.py")])
    return "script"


def install_icons(ins):
    import appicon                       # the user's set picture (slot search.app), byte for byte
    appicon.install(ins, APP, ICON_SIZES)


def xfconf_get(prop):
    r = sh(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop])
    return r.stdout.strip() if r.returncode == 0 else None


def set_hotkey(st):
    if not shutil.which("xfconf-query"):
        say("  xfconf-query not found: bind Win+S to %s yourself" % CLIENT)
        return
    old = xfconf_get(HOTKEY)
    if old != CLIENT:
        if "hotkey_before" not in st and old != OLD_CLIENT:   # our own old command is not "before"
            st["hotkey_before"] = old
        r = sh(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-n", "-t", "string", "-s", CLIENT])
        if r.returncode != 0:
            say("  could not set Win+S (%s)" % r.stderr.strip())


def unset_hotkey(st):
    if not shutil.which("xfconf-query") or xfconf_get(HOTKEY) not in (CLIENT, OLD_CLIENT):
        return
    old = st.get("hotkey_before")
    if old:
        sh(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-n", "-t", "string", "-s", old])
    else:
        sh(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-r"])


# ----------------------------------------------------------------------------- taskbar button

def taskbar_button(on, st):
    """The search button is a `launcher` part of the shell's taskbar, set up purely in its config.json
    (no taskbar code is changed).  The taskbar watches the file and rebuilds itself."""
    tb = others.folder("taskbar")
    if not tb or not os.path.exists(os.path.join(tb, "taskbar.py")):
        say("  the taskbar is not installed: no button")
        return
    try:
        with open(TASKBAR_CFG, encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        cfg = {}
    except ValueError as e:
        say("  the taskbar's config.json has an error (%s): not touched" % e)
        return
    default_items = ["start", "tasks", "tray", "volume", "layout", "solarclock", "actioncenter", "peek"]
    items = list(cfg.get("items") or default_items)
    custom = dict(cfg.get("custom") or {})
    if on:
        if "search" in items and "search" in custom:
            say("  the taskbar search button is already there")
            return
        os.makedirs(os.path.dirname(TASKBAR_CFG), exist_ok=True)
        if os.path.exists(TASKBAR_CFG) and "taskbar_backup" not in st:
            bak = os.path.join(C.CONFIG_DIR, "taskbar-config.before-search-button.json")
            os.makedirs(C.CONFIG_DIR, exist_ok=True)
            shutil.copyfile(TASKBAR_CFG, bak)
            st["taskbar_backup"] = bak
        st["taskbar_had_items"] = "items" in cfg
        custom["search"] = {"type": "launcher", "icon": os.path.join(HERE, "icons", "search-taskbar_40.png"),
                            "icon_size": 20, "padding": 14, "command": CLIENT, "tooltip": "Search (Win+S)"}
        if "search" not in items:
            i = items.index("start") + 1 if "start" in items else 0
            items.insert(i, "search")
        cfg["custom"], cfg["items"] = custom, items
        say("  taskbar: search button added next to Start")
    else:
        if "search" not in items and "search" not in custom:
            return
        items = [i for i in items if i != "search"]
        custom.pop("search", None)
        if custom:
            cfg["custom"] = custom
        else:
            cfg.pop("custom", None)
        if st.get("taskbar_had_items") is False and items == default_items:
            cfg.pop("items", None)
        else:
            cfg["items"] = items
        st.pop("taskbar_had_items", None)
        say("  taskbar: search button removed")
    tmp = TASKBAR_CFG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, TASKBAR_CFG)


# ----------------------------------------------------------------------------- the folders' move

def _moving():
    """[(kind, old, new)] of the folders still to move: the old one is a real folder, the app uses
    the default places (no test override) and the new one is not there yet."""
    out = []
    for kind, cur in (("config", C.CONFIG_DIR), ("data", C.DATA_DIR), ("cache", C.CACHE_DIR)):
        old, new = C.OLD_DIRS.get(kind), C.NEW_DIRS[kind]
        if not old or cur not in (old, new):
            continue                                 # an override (tests): nothing to move
        if os.path.isdir(old) and not os.path.islink(old) and not os.path.lexists(new):
            out.append((kind, old, new))
    return out


def _backup_name(old):
    b = "%s.migrated-%s" % (old, time.strftime("%Y%m%d-%H%M%S"))
    n = 1
    while os.path.lexists(b + ("" if n == 1 else "-%d" % n)):
        n += 1
    return b + ("" if n == 1 else "-%d" % n)


def move_folders(st):
    """Move the old folders to the new places (see the module text).  searchd and the flyout must
    be stopped (the index and the history are SQLite files in use while they run).  Records what
    was done in the state (key "moved") for --undo."""
    moved = st.setdefault("moved", {})
    for kind, old, new in _moving():
        if kind == "cache":
            os.makedirs(os.path.dirname(new), mode=0o700, exist_ok=True)
            try:
                os.rename(old, new)                  # same disk: the index stays as it is
                rec = {"old": old, "new": new, "how": "renamed"}
            except OSError as e:                     # another disk (an odd XDG_CACHE_HOME): copy
                res = paths.migrate(C.APP, old, kind="cache")
                if not res["done"]:
                    say("  %s: could not move (%s / %s): left where it is" % (old, e, res["why"]))
                    continue
                bak = _backup_name(old)
                os.rename(old, bak)
                rec = {"old": old, "new": new, "how": "copied", "backup": bak}
        else:
            res = paths.migrate(C.APP, old, kind=kind)
            if not res["done"]:
                say("  %s: not copied (%s)" % (old, res["why"]))
                continue
            bak = _backup_name(old)
            os.rename(old, bak)
            rec = {"old": old, "new": new, "how": "copied", "backup": bak}
        moved[kind] = rec
        say("  %s folder: %s -> %s (%s%s)" % (
            kind, old, new, rec["how"], ", old copy kept as %s" % rec["backup"] if "backup" in rec else ""))
    if not moved:
        st.pop("moved", None)


def repoint(ins):
    """After the move: this run's folder names and the state file are the new places (no link is
    left at the old ones, so a write there would make the old folder again)."""
    global STATE
    for kind, attr in (("config", "CONFIG_DIR"), ("data", "DATA_DIR"), ("cache", "CACHE_DIR")):
        old_dir = C.OLD_DIRS.get(kind)
        if old_dir and getattr(C, attr) == old_dir and not os.path.lexists(old_dir):
            setattr(C, attr, C.NEW_DIRS[kind])
    STATE = os.path.join(C.CONFIG_DIR, "install-state.json")
    ins.state_file = STATE


def unmove_folders(moved):
    """--undo: each moved folder back to its old name (with every change made since), the links
    removed.  The .migrated copies are left as they are (never deleted)."""
    for kind, rec in (moved or {}).items():
        old, new = rec.get("old"), rec.get("new")
        if not old or not new:
            continue
        if os.path.islink(old) and os.readlink(old) == new:
            os.unlink(old)
        if os.path.lexists(old):
            say("  %s is there again: %s left as it is" % (old, new))
            continue
        if os.path.isdir(new) and not os.path.islink(new):
            try:
                os.unlink(os.path.join(new, paths.MARK))
            except OSError:
                pass
            os.rename(new, old)
            say("  %s folder moved back: %s -> %s" % (kind, new, old))


def _old_named(path):
    return bool(OLD) and os.path.basename(path).startswith(OLD)


def forget_gone_old(ins):
    """Old-name files an earlier install wrote (the legacy command link, the second icon)
    that are gone now (the coordinator's clean-up moved them out): dropped from the state file.
    Ones still there are left as they are, and --undo still treats them as before."""
    gone = [p for p in ins.state["files"] if _old_named(p) and not os.path.lexists(p)]
    for p in gone:
        del ins.state["files"][p]
    if gone:
        ins._save()
        say("  %d old-name file(s) already removed: forgotten" % len(gone))


def retire_old_files(ins):
    """The launchers / autostart this installer wrote under the old name: put back to what was there
    before Search's first install (normally: nothing), as --undo does for every file."""
    for path in OLD_FILES:
        rec = ins.state["files"].get(path)
        if rec is None:
            continue
        if os.path.lexists(path) and not ins._is_ours(path, rec):
            say("  %s was changed since the install: left as it is" % path)
            continue
        if os.path.lexists(path):
            os.unlink(path)
        before = rec["before"]
        if before.get("kind") == "text":
            with open(path, "w", encoding="utf-8") as f:
                f.write(before["text"])
        elif before.get("kind") == "link":
            os.symlink(before["target"], path)
        if path.endswith(".desktop") and os.sep + "applications" + os.sep in path:
            ins.touched_desktop = True
        del ins.state["files"][path]
        say("  old name retired: %s" % path)
    ins._save()


def taskbar_command(st):
    """A search button saved with the old command path: point it at the new command."""
    try:
        with open(TASKBAR_CFG, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return
    b = (cfg.get("custom") or {}).get("search")
    if not isinstance(b, dict) or b.get("command") != OLD_CLIENT:
        return
    b["command"] = CLIENT
    tmp = TASKBAR_CFG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, TASKBAR_CFG)
    say("  taskbar: the search button runs %s" % CLIENT)


# ----------------------------------------------------------------------------- commands

def install(args):
    automation.refuse(APP)
    ins = open_installer()
    st = ins.state
    say("Installing Search from %s" % HERE)
    for kind in ("config", "data", "cache"):        # both there (the new one made by hand?): not merged
        old, new = C.OLD_DIRS.get(kind), C.NEW_DIRS[kind]
        if old and os.path.isdir(old) and not os.path.islink(old) and os.path.isdir(new):
            say("  %s and %s both exist: the new one is used, the old one is left as it is" % (old, new))
    if _moving():                                    # the folders' move needs both stopped
        stop_flyout()
        for name in (SERVICE,) + OLD_SERVICES:
            systemctl("stop", name)
        move_folders(st)
        repoint(ins)
        ins._save()
    forget_gone_old(ins)
    kind = build_client(ins)
    say("  command: %s (%s)" % (CLIENT, kind))
    install_icons(ins)
    ins.desktop_entry(APP, **launcher_keys())
    ins.desktop_entry(APP + "-settings", **settings_keys())
    say("  launchers: Search, Search settings")
    retire_old_files(ins)
    retire_old_services(ins)
    ins.write(UNIT, UNIT_TEXT % {"py": PY, "here": HERE, "desc": SERVICE_DESC})
    systemctl("daemon-reload")
    r = systemctl("enable", SERVICE)
    if r.returncode != 0:
        say("  could not enable the unit: %s" % r.stderr.strip())
    r = systemctl("restart", SERVICE)
    say("  searchd: systemd user unit %s %s" % (SERVICE, "started" if r.returncode == 0 else "FAILED: " + r.stderr.strip()))
    ins.autostart(APP + "-flyout", **autostart_keys())
    say("  flyout: login autostart written%s" % (", started now" if start_flyout() else ""))
    set_hotkey(st)
    say("  Win+S -> %s" % CLIENT)
    if "--taskbar-button" in args:
        taskbar_button(True, st)
    taskbar_command(st)
    st["installed"] = time.strftime("%Y-%m-%d %H:%M:%S")
    ins.finish()                                   # state saved; desktop database + icon cache refreshed
    for p in ins.problems:
        say("  %s" % p)
    say("Done.  Win+S opens search; `searchd.py status` shows the indexer; undo: install.py --undo")
    return 0


def retire_old_services(ins):
    """searchd's old unit names: stop and disable them, then put their
    files back to what was there before Search's first install (normally: no file), the same
    step --undo takes for every file.  A file this installer did not write is left alone."""
    for name in OLD_SERVICES:
        path = os.path.join(CONF, "systemd", "user", name)
        rec = ins.state["files"].get(path)
        if rec is None and not os.path.lexists(path):
            continue
        r = systemctl("disable", "--now", name)
        systemctl("reset-failed", name)
        if rec is None:
            say("  %s: not written by this installer, left as it is (%s)" % (path, "stopped" if r.returncode == 0
                                                                              else r.stderr.strip()))
            continue
        if os.path.lexists(path) and not ins._is_ours(path, rec):
            say("  %s was changed since the install: stopped, file left as it is" % path)
            continue
        before = rec["before"]
        if os.path.lexists(path):
            os.unlink(path)
        if before.get("kind") == "text":
            with open(path, "w", encoding="utf-8") as f:
                f.write(before["text"])
            say("  %s: stopped, disabled, its earlier file put back" % name)
        else:
            say("  %s: stopped, disabled and removed (now %s)" % (name, SERVICE))
        del ins.state["files"][path]
        ins._save()


def undo(args):
    automation.refuse(APP)
    ins = open_installer()
    st = ins.state
    say("Removing Search")
    moved = dict(st.get("moved") or {})
    unset_hotkey(st)
    taskbar_button(False, st)
    stop_flyout()
    for name in (SERVICE,) + OLD_SERVICES:
        systemctl("disable", "--now", name)
    for k in OWN_KEYS:                             # this file's own part is undone above
        st.pop(k, None)
    clean = ins.undo()                             # every file back to what it was before the install
    for p in ins.problems:
        say("  %s" % p)
    say("  files: %s" % ("all put back" if clean else "some left (see above)"))
    systemctl("daemon-reload")
    for name in (SERVICE,) + OLD_SERVICES:
        systemctl("reset-failed", name)
    unmove_folders(moved)
    if "--purge" in args:
        for d in (C.CACHE_DIR, C.DATA_DIR, C.CONFIG_DIR):
            if os.path.islink(d):
                d = os.path.realpath(d)
            shutil.rmtree(d, ignore_errors=True)
            say("  deleted %s" % d)
    else:
        dirs = [C.OLD_DIRS[k] if k in moved and k in C.OLD_DIRS else d for k, d in
                (("config", C.CONFIG_DIR), ("data", C.DATA_DIR), ("cache", C.CACHE_DIR))]
        say("  kept: settings (%s), history (%s), index (%s); `--undo --purge` deletes them" % tuple(dirs))
    say("Done.  The start menu and Explorer fall back to their own search when searchd is gone.")
    return 0


def restart(_args):
    automation.refuse(APP)
    r = systemctl("restart", SERVICE)
    say("searchd: %s" % ("restarted" if r.returncode == 0 else r.stderr.strip()))
    stop_flyout()
    say("flyout: %s" % ("restarted" if start_flyout() else "not running (starts with Win+S)"))
    return 0


def status(_args):
    ins = open_installer()
    st = ins.state
    active = systemctl("is-active", SERVICE).stdout.strip()
    enabled = systemctl("is-enabled", SERVICE).stdout.strip()
    say("searchd unit:   %s, %s" % (active or "not installed", enabled or "-"))
    pid = flyout_pid()
    say("flyout:         %s; autostart %s" % ("running (pid %s)" % pid if pid else "not running",
                                              "installed" if os.path.exists(AUTOSTART) else "missing"))
    say("command:        %s" % (CLIENT if os.path.exists(CLIENT) else "missing"))
    for kind in ("config", "data", "cache"):
        old, new = C.OLD_DIRS.get(kind), C.NEW_DIRS[kind]
        say("%-15s %s%s" % (kind + " folder:", new if (not old or os.path.isdir(new)) else old,
                            "  (not moved yet: install.py moves it)" if old and os.path.isdir(old) and not os.path.lexists(new) else ""))
    say("Win+S:          %s" % (xfconf_get(HOTKEY) or "not bound"))
    try:
        with open(TASKBAR_CFG) as f:
            tb = "search" in (json.load(f).get("items") or [])
    except (OSError, ValueError):
        tb = False
    say("taskbar button: %s" % ("on" if tb else "off"))
    say("installed:      %s" % st.get("installed", "no"))
    files = [(p, how) for p, how in ins.status() if not (how == "missing" and _old_named(p))]
    bad = [(p, how) for p, how in files if how != "installed"]
    say("files:          %d installed%s" % (len(files) - len(bad), "".join("; %s %s" % (how, p) for p, how in bad)))
    import client
    r = client.call("status", timeout=5)
    if r:
        ix = r["indexer"]
        say("index:          %s entries, %s with text, state: %s%s" % (
            r["stats"].get("entries"), r["stats"].get("content_docs"), ix.get("state"),
            " (%s)" % ix["paused"] if ix.get("paused") else ""))
    return 0


def main():
    args = sys.argv[1:]
    if "--system" in args:              # packaging: before every user-install step
        return installer.main_flags(args, install, undo, system=system, app=APP)
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 0
    if "--undo" in args:
        return undo(args)
    if "--status" in args:
        return status(args)
    if "--restart" in args:
        return restart(args)
    if "--no-taskbar-button" in args:
        automation.refuse(APP)
        ins = open_installer()
        taskbar_button(False, ins.state)
        ins.finish()
        return 0
    if args == ["--taskbar-button"] and os.path.exists(UNIT):
        automation.refuse(APP)
        ins = open_installer()
        taskbar_button(True, ins.state)
        ins.finish()
        return 0
    return install(args)


if __name__ == "__main__":
    sys.exit(main())
