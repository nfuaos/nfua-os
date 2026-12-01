#!/usr/bin/python3
"""Take Alt+Tab over from xfwm4, or give it back.

  install.py            link ~/.local/bin/nfua-alttab, add the autostart entry, save and clear
                        xfwm4's own Alt+Tab / Alt+Shift+Tab bindings, start the switcher. If the
                        switcher cannot take the keys, xfwm4's bindings are put back at once.
                        Rename clean-up (NFUA phase 4): the settings folder of the old name is
                        copied to ~/.config/nfua/alttab (once) and renamed <old>.migrated-<date>;
                        the old autostart entry is replaced by the new one. No command link of
                        the old name is made (wave 2c); one that is still there is left alone
                        (its removal is the coordinator's).
  install.py --undo     stop the switcher, restore xfwm4's bindings exactly as saved, remove the
                        autostart entries and the links, put the old settings folder back.
  install.py --status   what is installed, what xfwm4 has bound, what is saved.
  install.py --system --destdir DIR
                        the package layout for the distro (nfua_common Stage, contract K1): the
                        code in DIR/usr/lib/nfua/nfua-alttab, the command DIR/usr/bin/nfua-alttab and
                        the NFUA session's login entry DIR/etc/xdg/xdg-nfua/autostart/nfua-alttab.desktop
                        (OnlyShowIn=XFCE;). Writes nothing else: no xfconf (the NFUA session's
                        shortcut table already has no xfwm4 cycle keys, and its Win+Ctrl desktop keys
                        come from packaging/package.toml), no home folder, nothing started.

Manual one-line undo (xfwm4's own switcher back, works from any terminal):
  nfua-alttab --quit; xfconf-query -c xfce4-keyboard-shortcuts -p '/xfwm4/custom/<Alt>Tab' -n -t string -s cycle_windows_key

Saved values (never in this repo): ~/.local/state/nfua/alttab/xfconf-before.json (xfwm4's cycle
bindings; Super+Tab stays) and desktop-keys-before.json (the Win+Ctrl+D / F4 / Left / Right Xfce
commands this installer moved from the old command name to nfua-alttab). A backup/xfconf-before.json
left in this folder by an older install is still read (once; the next install saves it in the new place).
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
_LIB = os.environ.get("NFUA_COMMON")
if not (_LIB and os.path.isfile(os.path.join(_LIB, "nfua_common", "__init__.py"))):
    _LIB = os.path.join(os.path.dirname(HERE), "nfua-common")
if os.path.isfile(os.path.join(_LIB, "nfua_common", "__init__.py")) and _LIB not in sys.path:
    sys.path.insert(0, _LIB)
if HERE not in sys.path:
    sys.path.insert(1, HERE)
import oldnames  # noqa: E402
from nfua_common import paths as npaths  # noqa: E402
from nfua_common import restart  # noqa: E402

SCRIPT = os.path.join(HERE, "nfua_alttab.py")
COMMAND = "nfua-alttab"
CHANNEL = "xfce4-keyboard-shortcuts"
PREFIX = "/xfwm4/custom/"
ACTIONS = ("cycle_windows_key", "cycle_reverse_windows_key")
FALLBACK = {PREFIX + "<Alt>Tab": "cycle_windows_key", PREFIX + "<Alt><Shift>Tab": "cycle_reverse_windows_key"}
TEST = bool(restart.test_file())                   # inside an nfua_common test harness


def _old_script():
    old = oldnames.old_name()
    return os.path.join(HERE, old + ".py") if old else None


def paths():
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    bindir = oldnames.getenv("BIN_DIR") or os.path.expanduser("~/.local/bin")
    old = oldnames.old_name()
    return {"bin": os.path.join(bindir, COMMAND),
            "old_bin": os.path.join(bindir, old) if old else None,
            "autostart": os.path.join(cfg, "autostart", COMMAND + ".desktop"),
            "old_autostart": os.path.join(cfg, "autostart", old + ".desktop") if old else None,
            "old_config": oldnames.old_config_dir(),
            "backup": os.path.join(state_dir(), "xfconf-before.json"),
            "keys_backup": os.path.join(state_dir(), "desktop-keys-before.json"),
            "repo_backup": os.path.join(HERE, "backup", "xfconf-before.json")}     # read only (older installs)


def state_dir():
    """Where the saved values live: $NFUA_ALTTAB_STATE_DIR (tests), else ~/.local/state/nfua/alttab."""
    return oldnames.getenv("STATE_DIR") or npaths.state_dir(oldnames.CONF)


def ours(path):
    """A link of this program (to the new script or a legacy stub) or a missing file."""
    old_script = _old_script()
    targets = (SCRIPT, old_script) if old_script else (SCRIPT,)
    return not os.path.lexists(path) or (
        os.path.islink(path) and os.path.realpath(path) in targets)


def autostart_ours(path):
    """An autostart entry this installer wrote (its Exec runs a script of this folder)."""
    if not path:
        return False
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    return any(d + "/" in text for d in {HERE, os.path.realpath(HERE)} | set(dirs_of_old_name()))


def dirs_of_old_name():
    """This project's folder under its legacy name too (a compat link until the final clean-up)."""
    old = oldnames.old_name()
    if not old:
        return []
    parent = os.path.dirname(HERE)
    return [os.path.join(parent, old)]


def link(path):
    """PATH -> the new script, unless PATH is somebody else's file."""
    if not ours(path):
        print("kept %s (not a link of ours)" % path)
        return
    if os.path.lexists(path):
        os.remove(path)
    os.symlink(SCRIPT, path)


def migrate_config():
    """Copy the old settings folder once, then rename the old one <old>.migrated-<date> (never
    deleted). Returns a line for the output."""
    old = paths()["old_config"]
    if not old or not os.path.isdir(old) or os.path.islink(old):
        return "settings: no folder of the old name"
    res = oldnames.migrate()
    if not res.get("done") and res.get("why") != "new exists":
        return "settings: not copied (%s); the old folder stays" % res.get("why")
    dest = "%s.migrated-%s" % (old, time.strftime("%Y%m%d"))
    n = 1
    while os.path.lexists(dest):
        n += 1
        dest = "%s.migrated-%s-%d" % (old, time.strftime("%Y%m%d"), n)
    os.rename(old, dest)
    return "settings: %s (%s), old folder renamed %s" % (res.get("new"), res.get("why"), dest)


def unmigrate_config():
    """Undo: the newest <old>.migrated-* folder gets its old name back (when that name is free)."""
    old = paths()["old_config"]
    if not old:
        return "settings: no folder of the old name"
    if os.path.lexists(old):
        return "settings: %s is there" % old
    parent, base = os.path.split(old)
    try:
        found = sorted(n for n in os.listdir(parent) if n.startswith(base + ".migrated-"))
    except OSError:
        found = []
    if not found:
        return "settings: no renamed old folder"
    newest = max(found, key=lambda n: os.path.getmtime(os.path.join(parent, n)))
    os.rename(os.path.join(parent, newest), old)
    return "settings: %s back as %s" % (newest, old)


def fence():
    """Tests may only touch their sandbox; a normal run only the real desktop."""
    display = os.environ.get("DISPLAY", "")
    real = display in (":0", ":0.0")
    if TEST:
        import pwd                                 # the REAL home: a test sandbox has its own HOME
        home = pwd.getpwuid(os.getuid()).pw_dir
        for var in ("XDG_CONFIG_HOME", "BIN_DIR", "STATE_DIR"):
            v = os.environ.get(var, "") if var.startswith("XDG") else oldnames.getenv(var, "")
            if not v or os.path.realpath(v) in (home, os.path.join(home, ".config"), os.path.join(home, ".local/bin")):
                sys.exit("install.py: test mode needs its own %s" % (
                    var if var.startswith("XDG") else oldnames.NEW_ENV + "_" + var))
        if real or "DBUS_SESSION_BUS_ADDRESS" not in os.environ:
            sys.exit("install.py: test mode refuses the real screen / needs a private D-Bus")
    elif not real:
        sys.exit("install.py: DISPLAY is %r, not the desktop (:0). Tests: tests/all.sh" % display)


def xq(*args):
    r = subprocess.run(["xfconf-query", "-c", CHANNEL] + list(args), capture_output=True, text=True, timeout=20)
    return r.returncode, r.stdout.strip()


def bound():
    """{property: action} of xfwm4's window-cycling bindings that exist now."""
    rc, out = xq("-l", "-v")
    found = {}
    if rc == 0:
        for line in out.splitlines():
            prop, _, value = line.strip().partition(" ")
            value = value.strip()
            if prop.startswith(PREFIX) and value in ACTIONS:
                found[prop] = value
    return found


def load_backup():
    """The saved xfwm4 bindings: the state folder's file, else one an older install left in this repo."""
    p = paths()
    for path in (p["backup"], p["repo_backup"]):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return None


def write_json(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(path + ".tmp", path)


# ---- the Win+Ctrl virtual-desktop keys (Xfce custom commands) that run this program
DESKTOP_KEYS = tuple("/commands/custom/<Primary><Super>" + k for k in ("d", "F4", "Left", "Right"))


def runs(value, name):
    """True when the command line VALUE starts with the command NAME (a bare name or a path)."""
    words = (value or "").split()
    return bool(words) and os.path.basename(words[0]) == name


def switch_desktop_keys():
    """Commands of DESKTOP_KEYS that run the old command name now run nfua-alttab (the link this
    installer makes); the old values are saved for --undo (a value saved earlier is never lost).
    Commands that run anything else are left alone. Returns {property: new value}."""
    old = oldnames.old_name()
    if not old:
        return {}
    p = paths()
    try:
        with open(p["keys_backup"], encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    changed = {}
    for prop in DESKTOP_KEYS:
        rc, value = xq("-p", prop)
        if rc != 0 or not runs(value, old):
            continue
        new = " ".join([p["bin"]] + value.split()[1:])
        saved.setdefault(prop, value)
        write_json(p["keys_backup"], saved)        # saved before the change
        xq("-p", prop, "-n", "-t", "string", "-s", new)
        changed[prop] = new
    return changed


def restore_desktop_keys():
    """--undo: each moved command gets its old value back (only while it still runs nfua-alttab)."""
    p = paths()
    try:
        with open(p["keys_backup"], encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return {}
    back = {}
    for prop, old in saved.items():
        rc, value = xq("-p", prop)
        if rc == 0 and runs(value, COMMAND):
            xq("-p", prop, "-n", "-t", "string", "-s", old)
            back[prop] = old
    os.remove(p["keys_backup"])
    return back


def clear_bindings():
    """Save xfwm4's cycle bindings, then remove them. Returns the saved {property: action}."""
    now = bound()
    saved = load_backup() or {"props": {}}
    saved["props"].update(now)                     # never lose a value saved earlier
    if not saved["props"]:
        saved["props"] = dict(FALLBACK)
    saved["saved"] = time.strftime("%Y-%m-%d %H:%M:%S")
    saved["note"] = "xfwm4 window-cycling bindings in xfconf channel %s before nfua-alttab took Alt+Tab" % CHANNEL
    write_json(paths()["backup"], saved)
    for prop in now:
        xq("-p", prop, "-r")
    return saved["props"]


def restore_bindings():
    """Put xfwm4's bindings back exactly as saved (the switcher must not hold the keys then)."""
    props = (load_backup() or {}).get("props") or dict(FALLBACK)
    for prop, value in props.items():
        xq("-p", prop, "-n", "-t", "string", "-s", value)
    return props


def run_cli(*args):
    return subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True, timeout=60)


def status():
    r = run_cli("--status")
    try:
        return json.loads(r.stdout) if r.returncode == 0 else None
    except ValueError:
        return None


def install():
    fence()
    p = paths()
    os.makedirs(os.path.dirname(p["bin"]), exist_ok=True)
    link(p["bin"])
    os.chmod(SCRIPT, 0o755)
    print(migrate_config())
    if autostart_ours(p["old_autostart"]):
        os.remove(p["old_autostart"])
    os.makedirs(os.path.dirname(p["autostart"]), exist_ok=True)
    with open(p["autostart"], "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Task switcher (Alt+Tab)\n"
                "Comment=Switch between windows with Alt+Tab (starts its own user service)\n"
                "Exec=/usr/bin/python3 %s --start\nIcon=preferences-system\nNoDisplay=true\n"
                "StartupNotify=false\nOnlyShowIn=XFCE;\n" % SCRIPT)
    moved = switch_desktop_keys()
    if moved:
        print("Win+Ctrl desktop keys now run %s: %s" % (COMMAND, ", ".join(sorted(moved))))
    run_cli("--quit")
    saved = clear_bindings()
    print("xfwm4 bindings saved and cleared: %s" % ", ".join("%s=%s" % kv for kv in sorted(saved.items())))
    r = run_cli("--start")
    st = None
    for _ in range(40):                            # xfwm4 lets go of the keys a moment after xfconf changes
        st = status()
        if st and st.get("grab"):
            break
        time.sleep(0.25)
    if not (st and st.get("grab")):
        run_cli("--quit")
        restore_bindings()
        print("FAILED: the switcher could not take Alt+Tab (%s). xfwm4's bindings are back."
              % ((r.stderr or r.stdout).strip() or "no key grab"))
        return 1
    print("installed: Alt+Tab is the shell's task switcher (pid %s). Undo: install.py --undo" % st["pid"])
    return 0


def undo():
    fence()
    p = paths()
    run_cli("--quit")
    props = restore_bindings()
    for key in ("autostart", "old_autostart"):
        if p[key] and (key == "autostart" or autostart_ours(p[key])):
            try:
                os.remove(p[key])
            except OSError:
                pass
    for key in ("bin", "old_bin"):
        if p[key] and os.path.islink(p[key]) and ours(p[key]):
            os.remove(p[key])
    back = restore_desktop_keys()
    if back:
        print("Win+Ctrl desktop keys back to their old commands: %s" % ", ".join(sorted(back)))
    print(unmigrate_config())
    now = bound()
    ok = all(now.get(k) == v for k, v in props.items())
    print("xfwm4 bindings restored: %s" % ", ".join("%s=%s" % kv for kv in sorted(now.items())))
    print("undone: Alt+Tab is xfwm4's own switcher again" if ok else "WARNING: bindings differ from the saved ones")
    return 0 if ok else 1


def show_status():
    p = paths()
    st = status()
    running = bool(st and st.get("running"))
    print(json.dumps({"daemon": {"pid": st["pid"], "grab": st.get("grab")} if running else None,
                      "link": os.path.islink(p["bin"]),
                      "autostart": os.path.exists(p["autostart"]),
                      "old_autostart": bool(p["old_autostart"]) and os.path.exists(p["old_autostart"]),
                      "xfwm4_bound_now": bound(), "saved": (load_backup() or {}).get("props"),
                      "desktop_keys": {k: xq("-p", k)[1] for k in DESKTOP_KEYS if xq("-p", k)[0] == 0}}, indent=2))
    return 0


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package
    nfua-alttab. Not shipped: the backup folder of older installs, packaging/ and a worktree's .git
    file. install.py is shipped (the daemon's crash guard imports restore_bindings())."""
    from nfua_common import installer
    old = oldnames.old_name()
    extra = (old + ".py",) if old else ()
    st.code(extra_skip=("backup", "packaging"), skip_globs=installer.CODE_SKIP_GLOBS + (".git",) + extra)
    st.launcher(COMMAND, script="nfua_alttab.py")
    st.autostart(COMMAND, Name="Task switcher (Alt+Tab)",
                 Comment="Switch between windows with Alt+Tab (starts its own user service)",
                 Exec=COMMAND + " --start", Icon="preferences-system")
    return 0


if __name__ == "__main__":
    if "--system" in sys.argv[1:]:                 # the package layout; before every user-install step
        from nfua_common import installer
        sys.exit(installer.main_flags(sys.argv[1:], install, undo, system=system, app=COMMAND))
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--undo":
        sys.exit(undo())
    if arg == "--status":
        sys.exit(show_status())
    if arg in ("", "--install"):
        sys.exit(install())
    print(__doc__.strip())
    sys.exit(0 if arg in ("--help", "-h") else 2)
