#!/usr/bin/env python3
"""Install Device Manager. Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-devmgr, nfua-devmgr.desktop (in the System
                            menu), the icon (slot devmgr.app) in each hicolor size. No hotkey, no
                            autostart, not resident. The old command and menu entry are not created
                            any more (rebrand phase 4; an old one still there is left alone); the old
                            settings and data folders are copied once to ~/.config/nfua/devmgr and
                            ~/.local/share/nfua/devmgr, then renamed <old>.migrated-<date> (never
                            deleted; --undo gives them their names back). Icons an install from before
                            the rename put there under the old name are removed.
    install.py --helper     the system part for Enable / Disable device, with sudo (asks for your password
                            if sudo needs one): the root helper (a root-owned copy of service/devservice.py),
                            its D-Bus and polkit files, /var/lib/nfua-devmgr. Run it again after an update
                            (--status says when the installed helper is older than this folder's copy).
                            When this account's earlier --helper installed the helper under its old names,
                            the old state and rules move to the new names (helper --migrate) and the old
                            helper, its D-Bus and polkit files are removed (the new ones answer to both
                            bus names); the old state folder stays.
    install.py --undo       removes exactly what install.py put there; with the helper installed it first
                            enables every device Device Manager disabled and removes the udev rules file
                            (a copy of the helper's state goes to ~/.local/share/nfua/devmgr/removed-state-*).
    install.py --root-rename [--undo]
                            run as root (sudo -n python3 install.py --root-rename): the helper installed
                            under its old names moves to the new names in one step; --undo puts the old
                            state back exactly (rootrename.py has the list)
    install.py --retire-old-names [--undo] [--dry-run]
                            run as root (sudo -n python3 install.py --retire-old-names; --dry-run needs no
                            root): the helper's old bus name is retired (audit H-02): its bus
                            activation, bus policy and polkit files still there are removed, the helper and
                            its files are reinstalled from this folder (the helper owns only the new name),
                            the system bus reloads; a copy of every file it removes or replaces is kept in
                            /var/backups/nfua-devmgr-retire-old-names, and --undo puts them back
                            (retirenames.py has the details)
    install.py --status     what is installed
    --dry-run               with --helper or --undo: says what it would do; changes nothing
    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package nfua-devmgr's layout under DIR and
                            nothing else (see system() below); on a computer where the package's helper is
                            installed (/usr/libexec/nfua/nfua-devmgr-helper) --helper refuses (dpkg owns it)

Other programs open it with `nfua-devmgr` (found through nfua_common.apps.command) or
`nfua-devmgr --device <sysfs path or name>`. Root never runs code from the user's home.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import automation, installer, paths          # noqa: E402

sys.path.insert(0, os.path.join(HERE, "service"))
import devservice as ds                    # noqa: E402  (names only; nothing here runs as root)

APP = wire.APP
NAME = "Device Manager"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
FAKE_ROOT = os.environ.get("NFUA_DEVMGR_INSTALL_ROOT", "")     # tests: a throwaway tree, no sudo
HELPER = ds.LOCAL_HELPER                                      # the user install's copy (this PC)
HELPER_DIR = os.path.dirname(HELPER)
ROOT_FILES = (  # (destination, source in the repo, mode)
    (HELPER, "service/devservice.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.DevMgr1.service", "system/io.github.nfuaos.DevMgr1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.DevMgr1.conf", "system/io.github.nfuaos.DevMgr1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.devmgr.policy", "system/io.github.nfuaos.devmgr.policy", 0o644),
)
COMMON_STUB = b"# NFUA helper bundle\n"
COMMON_FILES = (  # minimal stdlib-only nfua_common.automation bundle for dev --helper (never --system --destdir)
    (HELPER_DIR + "/nfua_common/__init__.py", None, 0o644),
    (HELPER_DIR + "/nfua_common/automation.py", "nfua_common/automation.py", 0o644),
    (HELPER_DIR + "/nfua_common/data/automation.txt", "nfua_common/data/automation.txt", 0o644),
)


def helper_files():
    """System files managed by `install.py --helper` (never used by `--system`, where python3-nfua-common is packaged)."""
    return list(ROOT_FILES) + list(COMMON_FILES)


def _source_bytes(src):
    if src is None:
        return COMMON_STUB
    if src.startswith("nfua_common/"):
        with open(os.path.join(wire.library_dir(), src), "rb") as f:
            return f.read()
    with open(os.path.join(HERE, src), "rb") as f:
        return f.read()


STATE_DIR = ds.STATE_DIR
RULES = ds.RULES
# under the old names (phase 4 of the rename drops these): removed by --helper / --undo only when
# THIS account's manifest says its install.py --helper put them there
OLD_HELPER = ds.OLD_HELPER
OLD_STATE_DIR = ds.OLD_STATE_DIR
OLD_RULES = ds.OLD_RULES
# the only root files --helper / --undo may ever remove (audit H2): the manifest in the user's home is
# user-writable, so its paths are never handed to `sudo rm` as they are, only checked against this list
OLD_BUS_FILES = (("/usr/share/dbus-1/system-services/%s.service" % ds.OLD_BUS_NAME,
                  "/etc/dbus-1/system.d/%s.conf" % ds.OLD_BUS_NAME,
                  "/usr/share/polkit-1/actions/%s.devmgr.policy" % ds.OLD_PREFIX)
                 if ds.OLD_PREFIX else ())
REMOVABLE = frozenset(p for p in [d for d, _s, _m in helper_files()] + [OLD_HELPER, RULES, OLD_RULES] + list(OLD_BUS_FILES) if p)
REMOVABLE_DIRS = frozenset(
    d for d in (HELPER_DIR + "/nfua_common/data", HELPER_DIR + "/nfua_common", HELPER_DIR,
                os.path.dirname(OLD_HELPER) if OLD_HELPER else "") if d)
REMOVABLE_TREES = frozenset(d for d in (STATE_DIR, OLD_STATE_DIR) if d)


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_path():
    return paths.data_dir(wire.FILES, "install-root.json")


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def in_harness():
    """A test harness (nfua_hidden / nfua_noscreen, or an install test's fenced HOME). The harness
    strips agent variables, so this check must stand on its own (2026-11-16: a test's --undo
    removed the user's real helper with sudo because only agent variables were checked)."""
    if any(os.environ.get(k) for k in ("NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE",
                                       "NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS")):
        return True
    return not real_home()


def real_home():
    """True when HOME is this account's own home (a test's throwaway HOME is not)."""
    import pwd
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return False
    return os.path.realpath(os.environ.get("HOME") or "/nonexistent") == own


AGENT_ENV_BPREFIXES = tuple(p.encode() for p in automation.prefixes())


def agent_ancestor_problem(proc="/proc", pid=None, max_depth=128):
    """Walk /proc/<pid>/environ from parent up to pid 1 before invoking sudo.
    Unreadable parents owned by another uid (e.g. root-owned lightdm) are skipped when euid != 0;
    invalid pid/ppid <= 0, cycles, depth >= max_depth, or own-uid unreadable parents fail closed."""
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r (failing closed)" % (pid,)
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= max_depth:
            return "parent chain loops or exceeds %d levels (failing closed)" % max_depth
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                keys = [e.split(b"=", 1)[0] for e in f.read().split(b"\0") if e]
            hit = next((k.decode(errors="replace") for k in keys if k.startswith(AGENT_ENV_BPREFIXES)), None)
            if hit:
                try:
                    with open(os.path.join(base, "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, hit)
        except OSError as e:
            if uid == 0:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
            try:
                st_uid = os.stat(base).st_uid
            except OSError:
                return "cannot inspect parent %d (%s): refusing (failing closed)" % (pid, e.strerror or e)
            if st_uid == uid:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
        try:
            with open(os.path.join(base, "stat"), "rb") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (OSError, ValueError, IndexError) as e:
            return "cannot read parent of pid %d (%s): refusing (failing closed)" % (
                pid, getattr(e, "strerror", None) or type(e).__name__)
        if ppid <= 0:
            return "invalid parent pid %d for pid %d (failing closed)" % (ppid, pid)
        pid = ppid
    return None


def agent_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    if automation.in_environ():
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (automation.label(), automation.label()))
    if in_harness():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_DEVMGR_INSTALL_ROOT)")
    why = agent_ancestor_problem()
    if why:
        return ("install.py: started from an %s (%s): run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (automation.label(), why, automation.label()))
    return None


class RealRootRefused(Exception):
    pass


def real_root_guard():
    """The last gate before any sudo: never from an automation session or a test harness."""
    if FAKE_ROOT:
        return
    why = agent_refusal(frozenset())
    if why:
        raise RealRootRefused(why)


def root_run(argv, dry):
    print("  %s%s" % ("would run: " if dry else "", " ".join(argv)))
    if dry:
        return 0
    real_root_guard()
    return subprocess.run(list(argv) if FAKE_ROOT else ["sudo"] + list(argv)).returncode


def root_remove(dest, dry, kind="file"):
    """Remove one root path, only when it is on the hardcoded list for its kind (file: rm -f, dir: rmdir
    of an empty folder, tree: rm -rf of a state folder); `--` ends the options. A path from the
    manifest that is not on the list is left alone (reported), never passed to sudo."""
    allowed = {"file": REMOVABLE, "dir": REMOVABLE_DIRS, "tree": REMOVABLE_TREES}[kind]
    if dest not in allowed:
        print("  left alone (not a Device Manager root path): %r" % (dest,), file=sys.stderr)
        return 1
    cmd = {"file": ["rm", "-f"], "dir": ["rmdir"], "tree": ["rm", "-rf"]}[kind]
    return root_run(cmd + ["--", R(dest)], dry)


def root_write(dest, data, mode, dry):
    path = R(dest)
    print("  %s%s (%o)" % ("would write " if dry else "", dest, mode))
    if dry:
        return True
    real_root_guard()
    if FAKE_ROOT:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, mode)
        return True
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
        tmp = f.name
    try:
        rc = subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, path]).returncode
    finally:
        os.unlink(tmp)
    return rc == 0


def icons():
    """PNG bytes per size, drawn by the app's own code off screen (never on :0)."""
    from nfua_common.qt import widgets
    _qa = widgets.offscreen_gui_app(APP + "-install")
    import icons as ic
    out = {s: widgets.png_bytes(ic.image("devmgr", s), s) for s in SIZES}
    del _qa
    return out


def menu_keys(command):
    """The menu entry's keys (the user install and the package): COMMAND = what it runs."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="View the hardware of this computer, enable or disable devices",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Settings;HardwareSettings;",
                Keywords="device;manager;hardware;driver;disable;enable;",
                StartupWMClass=APP)


def install(opts=frozenset()):
    if "--dry-run" in opts:
        print("install.py: the user part would be installed (launcher, menu entry, icons)")
        return True
    wire.migrate()                       # before the state file makes the new folders
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, data in icons().items():
        i.icon_bytes(APP, s, data)
    forget_moved_old(i)                  # old command / menu entry: never created (phase 4 wave 2c)
    for old in wire.old_names():         # icons an install from before the rename left
        for s in SIZES:
            drop_old_file(i, i.icon_path(old, s))
    i.finish()
    for kind, to in sorted(wire.retire().items()):
        if to:
            print("old %s folder renamed %s" % (kind, to))
    return True


def old_paths(i):
    """The old command and menu entry (the names before the rename). Rebrand phase 4 wave 2c: never
    created any more; the coordinator moved them out. Read only here."""
    return {p for old in wire.old_names() for p in (i.bin(old), i.applications(old))}


def forget_moved_old(i):
    """Records of the old command / menu entry that an earlier install made where nothing was before:
    once those files are gone (moved out by the clean-up), there is nothing to put back, so the record
    goes (--status then has nothing missing to report). An old file still there is left alone, and so
    is a record whose undo would put a real earlier file back."""
    for path in sorted(old_paths(i)):
        rec = i.state["files"].get(path)
        if rec and not os.path.lexists(path) and rec.get("before", {}).get("kind") == "absent":
            del i.state["files"][path]
            i._save()


def drop_old_file(i, path):
    """Remove a file an earlier install wrote under the old name, only while it is still exactly what
    that install wrote and nothing was there before it (else it is left alone)."""
    rec = i.state["files"].get(path)
    if not rec or rec.get("before", {}).get("kind") != "absent" or not os.path.lexists(path):
        return
    if not i._is_ours(path, rec):        # changed since: left alone (undo reports it)
        return
    os.unlink(path)
    del i.state["files"][path]
    i._save()
    if "/icons/" in path:
        i.touched_icons = True
    print("removed", path)


def helper(opts=frozenset()):
    why = agent_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 2
    if os.path.lexists(R(ds.PACKAGED_HELPER)):     # plan 3.3: the package owns the helper (dpkg), never a second copy
        print("install.py --helper: the Device Manager package already has its root helper (%s): nothing to "
              "install; the package manager updates it" % ds.PACKAGED_HELPER, file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    if not dry:
        wire.migrate()                   # the old manifest (if any) comes along with the data folder
    before = read_manifest() or {}
    print("System part for Enable / Disable device (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    for dest, src, mode in helper_files():
        data = _source_bytes(src)
        if not root_write(dest, data, mode, dry):
            print("install.py --helper: could not write %s" % dest, file=sys.stderr)
            return 1
        man["files"][dest] = sha(data)
    if FAKE_ROOT and not dry:
        os.makedirs(R(STATE_DIR), exist_ok=True)
    elif root_run(["install", "-d", "-o", "root", "-g", "root", "-m", "755", R(STATE_DIR)], dry) != 0:
        return 1
    # the old state and rules under the new names (copy; the old state folder stays)
    if FAKE_ROOT and not dry:
        print("  migrate: %s" % devices().migrate())
    elif root_run(["/usr/bin/python3", "-I", "-B", HELPER, "--migrate"], dry) != 0:
        print("install.py --helper: moving the old state failed; the old helper is left in place", file=sys.stderr)
        return 1
    new = {d for d, _s, _m in helper_files()}
    for dest in sorted(set(before.get("files", {})) - new):    # the old helper and its files
        if dest not in REMOVABLE:
            root_remove(dest, dry)       # reports it; nothing is removed
        elif os.path.lexists(R(dest)) or dry:
            root_remove(dest, dry)
    if OLD_HELPER and os.path.isdir(os.path.dirname(R(OLD_HELPER))) \
            and not os.listdir(os.path.dirname(R(OLD_HELPER))) and OLD_HELPER in before.get("files", {}):
        root_remove(os.path.dirname(OLD_HELPER), dry, "dir")
    if OLD_STATE_DIR and before.get("files") and set(before["files"]) - new:
        man["old_state_dir"] = OLD_STATE_DIR          # --undo removes it too (this account's earlier install)
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
        if not FAKE_ROOT:
            subprocess.run(["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus", "ReloadConfig"], capture_output=True)
    print("Done%s. Device Manager can now enable and disable devices (your password is asked each time)."
          % (" (dry run: nothing changed)" if dry else ""))
    return True


def devices():
    """The helper's own code on the fake root (tests): never the real machine."""
    return ds.Devices(ds.Paths(FAKE_ROOT), unmounter="unused (enable / migrate only)")


def read_manifest():
    """This account's --helper manifest, plus the files a root rename (--root-rename) made, so the
    user part's --undo removes those too."""
    try:
        with open(manifest_path()) as f:
            man = json.load(f)
    except (OSError, ValueError):
        man = None
    try:
        with open(R("/var/backups/nfua-devmgr-root-rename/manifest.json")) as f:
            rr = json.load(f)
    except (OSError, ValueError):
        rr = None          # also when not readable (the folder is root-only): the old manifest lists the old files
    if rr:
        man = man or {"files": {}, "time": rr.get("time")}
        for d, h in list(rr.get("created", {}).items()) + list(rr.get("compat", {}).items()):
            man["files"].setdefault(d, h)
        if rr.get("state_renamed"):
            man["old_state_dir"] = OLD_STATE_DIR
    return man


def installed_helper(man):
    """The helper file to run as root for --enable-all: the new one, else (an install from before
    the rename that this account made) the old one."""
    for h in (HELPER, OLD_HELPER):
        if h and h in (man or {}).get("files", {}) and os.path.exists(R(h)):
            return h
    return None


def helper_undo(opts, dry):
    man = read_manifest()
    if not man:
        return True
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    listed = {}
    for d in (d for d in (STATE_DIR, OLD_STATE_DIR) if d):
        try:
            listed = json.load(open(os.path.join(R(d), "disabled.json"))).get("disabled", {})
            break
        except (OSError, ValueError):
            continue
    if listed:
        print("  enabling the %d device(s) Device Manager disabled: %s" % (len(listed), ", ".join(
            e.get("name") or d for d, e in sorted(listed.items()))))
        h = installed_helper(man)
        if FAKE_ROOT and not dry:
            devices().enable_all()
        elif h is None or root_run(["/usr/bin/python3", "-I", "-B", h, "--enable-all"], dry) != 0:
            print("install.py --undo: enabling failed; nothing removed", file=sys.stderr)
            return 1
    dirs = [STATE_DIR] + ([OLD_STATE_DIR] if OLD_STATE_DIR and (man.get("old_state_dir") or OLD_HELPER in man.get("files", {})) else [])
    for d in dirs:
        if os.path.isdir(R(d)) and not dry:
            keep = paths.data_dir(wire.FILES, "removed-state-%s-%s" % (os.path.basename(d), time.strftime("%Y%m%d-%H%M%S")))
            shutil.copytree(R(d), keep)
            print("  a copy of %s is in %s" % (d, keep))
    for dest in sorted(set(man.get("files", {})) | {p for p in (RULES, OLD_RULES) if p}):
        if dest not in REMOVABLE:
            root_remove(dest, dry)       # reports it; nothing is removed
        elif os.path.lexists(R(dest)) or dry:
            root_remove(dest, dry)
    if HELPER in man.get("files", {}):
        for folder in (HELPER_DIR + "/nfua_common/data", HELPER_DIR + "/nfua_common", HELPER_DIR):
            if os.path.isdir(R(folder)) and not os.listdir(R(folder)):
                root_remove(folder, dry, "dir")
    if OLD_HELPER and OLD_HELPER in man.get("files", {}):
        folder = os.path.dirname(OLD_HELPER)
        if os.path.isdir(R(folder)) and not os.listdir(R(folder)):
            root_remove(folder, dry, "dir")
    for d in dirs:
        if os.path.isdir(R(d)) or dry:
            root_remove(d, dry, "tree")
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    return True


def undo(opts=frozenset()):
    dry = "--dry-run" in opts
    if not dry:
        wire.migrate()                   # an install from before the rename: its manifest comes along
    if not read_manifest() and (os.path.exists(R(HELPER)) or (OLD_HELPER and os.path.exists(R(OLD_HELPER)))):
        print("install.py --undo: the root helper is installed, but not by this account's install.py --helper "
              "(no manifest in %s); it is left alone" % manifest_path())
    if read_manifest():                      # only what THIS home's install.py --helper put there
        why = agent_refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        r = helper_undo(opts, dry)
        if r is not True:
            return r
    if dry:
        print("install.py --undo: the user part would be removed")
        return True
    r = ins().undo()
    for kind, back in sorted(wire.unretire().items()):
        if back:
            print("old %s folder back at %s" % (kind, back))
    return r


def status(opts=frozenset()):
    man = read_manifest()
    h = {}
    for dest, src, _m in helper_files():
        try:
            with open(R(dest), "rb") as f:
                inst = sha(f.read())
        except OSError:
            inst = None
        repo = sha(_source_bytes(src))
        h[dest] = "missing" if inst is None else ("current" if inst == repo else "older: run install.py --helper")
    import retirenames
    old = [d for d in (OLD_HELPER, OLD_RULES) + retirenames.OLD_BUS_FILES if d and os.path.exists(R(d))]
    i = ins()
    oldp = old_paths(i)
    files = {p: ("moved out (old name)" if p in oldp and st == "missing" else st) for p, st in i.status()}
    print(json.dumps({"files": files, "helper": h, "helper_installed_by": bool(man),
                      "old_names_present": old, "old_names_retired": bool(retirenames.read_manifest()),
                      "rules": os.path.exists(R(RULES))}, indent=1))
    return True


# ---------------------------------------------------------------- the package (NFUA OS M3, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# copy, no sudo, no udev or bus reload). The code goes to /usr/lib/nfua/nfua-devmgr (Devices and Printers and
# System Information import its hw.py there). The root helper (plan 3.3) is service/devservice.py byte for
# byte as /usr/libexec/nfua/nfua-devmgr-helper (mode 755: #!/usr/bin/python3 -I; the bus runs it with
# `python3 -I -B`), bus-activated from /usr/share/dbus-1/system-services with its policy in /usr/share/dbus-1/system.d
# and the polkit actions in /usr/share/polkit-1/actions (the repo's XML with a package comment). State
# /var/lib/nfua-devmgr and the udev rules file are made by the helper at the first disable, never staged.
# Repo-only parts stay out: the user install's root files (system/, with /usr/local paths), the root rename /
# retire steps of this PC's old names, the icon tool.
PKG_HELPER = os.path.basename(ds.PACKAGED_HELPER)
POLKIT_ID = ds.ACTION_READ.rsplit(".", 1)[0]       # io.github.nfuaos.devmgr
SYSTEM_SKIP = ("shots", "packaging", "system", "tools", "./install.py", "./rootrename.py", "./retirenames.py",
               "./LICENSE", "./.git")              # .git: a worktree's pointer file
PKG_COMMENTS = {
    "conf": ("<!-- nfua-devmgr: the root helper that enables / disables devices for Device Manager. Anyone may\n"
             "     call it; polkit decides (io.github.nfuaos.devmgr.read / .change). Installed by the nfua-devmgr\n"
             "     package. -->"),
    "policy": "<!-- nfua-devmgr (Device Manager). Installed by the nfua-devmgr package. -->",
}


def package_xml(path, kind):
    """The repo's XML file with its first comment (which names the user installer) replaced by the package's."""
    import re
    with open(path, encoding="utf-8") as f:
        text = f.read()
    new, n = re.subn(r"<!--.*?-->", lambda _m: PKG_COMMENTS[kind], text, count=1, flags=re.S)
    if n != 1:
        raise SystemExit("install.py --system: %s has no comment to replace" % path)
    return new


def system(st):
    st.code(extra_skip=SYSTEM_SKIP)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s, data in sorted(icons().items()):
        st.icon_bytes(APP, s, data)
    if st.helper_path(PKG_HELPER) != ds.PACKAGED_HELPER:
        raise SystemExit("install.py --system: the library puts helpers in %s, the helper expects %s"
                         % (st.helper_path(PKG_HELPER), ds.PACKAGED_HELPER))
    st.helper(PKG_HELPER, source=os.path.join(HERE, "service", "devservice.py"), mode=0o755)
    st.dbus_system_service(ds.BUS_NAME, "/usr/bin/python3 -I -B " + st.helper_path(PKG_HELPER))
    st.dbus_policy(ds.BUS_NAME, text=package_xml(os.path.join(HERE, "system", ds.BUS_NAME + ".conf"), "conf"))
    st.polkit(POLKIT_ID, text=package_xml(os.path.join(HERE, "system", POLKIT_ID + ".policy"), "policy"))
    return 0


if __name__ == "__main__":
    # rootrename / retirenames (and --status, which reads retirenames) do `import install`: make that THIS
    # file, not the library's own install.py, which wire.py's library folder (ahead on sys.path) would
    # otherwise give them
    sys.modules["install"] = sys.modules["__main__"]
    if "--root-rename" in sys.argv[1:]:                 # root step, run as root (rebrand phase 4 wave 3)
        import rootrename
        sys.exit(rootrename.main(sys.argv[1:]))
    if "--retire-old-names" in sys.argv[1:]:            # root step, run as root (audit H-02)
        import retirenames
        sys.exit(retirenames.main(sys.argv[1:]))
    try:
        rc = installer.main_flags(sys.argv[1:], install, undo, status, extra={"--helper": helper},
                                  options=("--dry-run",), system=system, app=APP)
    except RealRootRefused as e:
        print(e, file=sys.stderr)
        rc = 2
    sys.exit(rc)
