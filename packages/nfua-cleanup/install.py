#!/usr/bin/env python3
"""Install Disk Cleanup. Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-cleanup, nfua-cleanup.desktop (System menu), the icon.
                            No hotkey, no autostart, not resident.
    install.py --helper     the system part for "Clean up system files", with sudo: the root helper (root-owned
                            copies of service/cleanup_helper.py and nfua_cleanup/{guard,base,system}.py in
                            /usr/local/libexec/nfua-cleanup), its D-Bus and polkit files. Run it again after an
                            update (--status says when the installed copy is older than this folder's).
    install.py --undo       removes exactly what install.py put there (the helper's changes.log is kept as a copy
                            in ~/.local/share/nfua-cleanup/removed-state-*)
    install.py --status     what is installed
    --dry-run               with --helper or --undo: says what it would do; changes nothing
    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else (see
                            system() below); --helper refuses on a computer where the package's helper is
                            installed (/usr/libexec/nfua/nfua-cleanup), --undo leaves it alone

Root never runs code from the user's home. Tests: NFUA_CLEANUP_INSTALL_ROOT=<folder> installs the system part
into that folder without sudo; inside a test harness or with a HOME that is not your own, the real system is
never changed.
"""

import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _find_lib():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    base = os.path.dirname(HERE)
    cand = os.path.join(base, "nfua-common")
    if _has_lib(cand):
        return cand
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(base, n)
        if not n.endswith("-dev") and _has_lib(d):
            return d
    return ""


_lib = _find_lib()
if _lib:
    sys.path.insert(1, _lib)
from nfua_common import installer          # noqa: E402

APP = "nfua-cleanup"
NAME = "Disk Cleanup"
SIZES = (16, 24, 32, 48, 64, 128, 256)
FAKE_ROOT = os.environ.get("NFUA_CLEANUP_INSTALL_ROOT", "")
LIBEXEC = "/usr/local/libexec/nfua-cleanup"
HELPER_DATA = LIBEXEC + "/automation.txt"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (LIBEXEC + "/nfua-cleanup-helper", "service/cleanup_helper.py", 0o755),
    (LIBEXEC + "/nfua_cleanup/__init__.py", "nfua_cleanup/__init__.py", 0o644),
    (LIBEXEC + "/nfua_cleanup/guard.py", "nfua_cleanup/guard.py", 0o644),
    (LIBEXEC + "/nfua_cleanup/base.py", "nfua_cleanup/base.py", 0o644),
    (LIBEXEC + "/nfua_cleanup/system.py", "nfua_cleanup/system.py", 0o644),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Cleanup1.service", "system/io.github.nfuaos.Cleanup1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Cleanup1.conf", "system/io.github.nfuaos.Cleanup1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.cleanup.policy", "system/io.github.nfuaos.cleanup.policy", 0o644),
)
STATE_DIR = "/var/lib/nfua-cleanup"


def helper_items():
    """[(dest, source_path, mode)] for dev --helper installs (bundles automation.txt next to the helper)."""
    from nfua_common import automation
    return list(ROOT_FILES) + [(HELPER_DATA, automation.DATA_FILE, 0o644)]


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_path():
    return os.path.join(installer.data_home(), APP, "install-root.json")


def real_home():
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return False
    return os.path.realpath(os.environ.get("HOME") or "/nonexistent") == own


def in_harness():
    """A test harness, or a HOME that is not this account's own. Stands on its own: the harnesses strip
    agent-session variables, so the automation check alone would not catch a test."""
    if any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE",
                                       "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")):
        return True
    return not real_home()


def automation_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    from nfua_common import automation
    if automation.in_environ(os.environ):
        lab = automation.label()
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, lab))
    if in_harness():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_CLEANUP_INSTALL_ROOT)")
    return None


class RealRootRefused(Exception):
    pass


def real_root_guard():
    """The last gate before any sudo."""
    if FAKE_ROOT:
        return
    why = automation_refusal(frozenset())
    if why:
        raise RealRootRefused(why)


def root_run(argv, dry):
    print("  %s%s" % ("would run: " if dry else "", " ".join(argv)))
    if dry:
        return 0
    real_root_guard()
    return subprocess.run(list(argv) if FAKE_ROOT else ["sudo"] + list(argv)).returncode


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


def library_dir():
    import nfua_common
    return os.environ.get("NFUA_COMMON") or os.path.dirname(os.path.dirname(os.path.abspath(nfua_common.__file__)))


def icons():
    """PNG bytes per size of the cleanup.app slot, drawn off screen (never on :0)."""
    from nfua_common import assets
    from nfua_common.qt import widgets
    from nfua_common.qt import assets as qassets
    from PyQt6.QtGui import QIcon
    _qa = widgets.offscreen_gui_app(APP + "-install")
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))
    out = {}
    for s in SIZES:
        pm = qassets.pixmap(m.resolve("cleanup.app", s), s, colour="accent")
        if not pm.isNull():
            out[s] = widgets.png_bytes(QIcon(pm), s)
    del _qa
    return out


def install(opts=frozenset()):
    if "--dry-run" in opts:
        print("install.py: the user part would be installed (launcher, menu entry, icons)")
        return True
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/env", "NFUA_COMMON=" + library_dir(), "/usr/bin/python3", os.path.join(HERE, "run.py")])
    entry_and_icons(ins, ins.bin(APP))
    ins.finish()
    return True


def entry_and_icons(ins, command):
    """The menu entry and the icon sizes through INS (the user's Installer or the package's Stage: both have
    desktop_entry / icon_bytes); COMMAND = what the entry runs (~/.local/bin/nfua-cleanup, or nfua-cleanup)."""
    ins.desktop_entry(APP, Name=NAME, GenericName=NAME,
                      Comment="Free space on a drive by deleting files you do not need",
                      Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Utility;", Keywords="disk;cleanup;clean;space;free;cache;trash;temporary;journal;",
                      StartupWMClass=APP)
    for s, data in icons().items():
        ins.icon_bytes(APP, s, data)


def helper(opts=frozenset()):
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 2
    pkg = packaged_helpers()
    if pkg:                                          # plan 3.3: the package owns the helper (dpkg), never a second copy
        print("install.py --helper: the Disk Cleanup package already has its root helper (%s): nothing to install; "
              "the package manager updates it" % ", ".join(pkg), file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    print("System part for Clean up system files (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    for dest, src, mode in helper_items():
        with open(os.path.join(HERE, src), "rb") as f:
            data = f.read()
        if not root_write(dest, data, mode, dry):
            print("install.py --helper: could not write %s" % dest, file=sys.stderr)
            return 1
        man["files"][dest] = sha(data)
    if FAKE_ROOT and not dry:
        os.makedirs(R(STATE_DIR), exist_ok=True)
    elif root_run(["install", "-d", "-o", "root", "-g", "root", "-m", "755", R(STATE_DIR)], dry) != 0:
        return 1
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
        if not FAKE_ROOT:
            subprocess.run(["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus", "ReloadConfig"], capture_output=True)
    print("Done%s. Disk Cleanup can now clean up system files (your password is asked first)."
          % (" (dry run: nothing changed)" if dry else ""))
    return True


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def helper_undo(dry):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    if os.path.isdir(R(STATE_DIR)) and not dry:
        keep = os.path.join(installer.data_home(), APP, "removed-state-%s" % time.strftime("%Y%m%d-%H%M%S"))
        shutil.copytree(R(STATE_DIR), keep)
        print("  a copy of %s is in %s" % (STATE_DIR, keep))
    for dest, _s, _m in helper_items():
        if os.path.exists(R(dest)) or dry:
            root_run(["rm", "-f", R(dest)], dry)
    root_run(["rm", "-rf", R(LIBEXEC)], dry)                  # its own folder (incl. any __pycache__)
    root_run(["rm", "-rf", R(STATE_DIR)], dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    return True


def _disable_sense_timer():
    from nfua_cleanup import base, gate, sense
    ctx = base.Ctx.for_user()
    svc, tmr = sense.timer_paths(ctx)
    if (os.path.lexists(svc) or os.path.lexists(tmr)) and not gate.refusal(ctx.env):
        sense.sync_timer(ctx, False)


def undo(opts=frozenset()):
    dry = "--dry-run" in opts
    if packaged_helpers():                           # dpkg owns the helper and /var/lib/nfua-cleanup: left alone
        print("install.py --undo: the Disk Cleanup package has the root helper (%s): the system part is left alone "
              "(the package manager removes it)" % ", ".join(packaged_helpers()))
        if dry:
            print("install.py --undo: the user part would be removed")
            return True
        _disable_sense_timer()
        return installer.Installer(APP, here=HERE).undo()
    if not read_manifest() and os.path.exists(R(ROOT_FILES[0][0])):
        print("install.py --undo: the root helper is installed, but not by this account's install.py --helper "
              "(no manifest in %s); it is left alone" % manifest_path())
    if read_manifest():
        why = automation_refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        helper_undo(dry)
    if dry:
        print("install.py --undo: the user part would be removed")
        return True
    _disable_sense_timer()
    return installer.Installer(APP, here=HERE).undo()


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no sudo, no
# bus reload). The code goes to /usr/lib/nfua/nfua-cleanup, /usr/bin/nfua-cleanup, the menu entry and the icon sizes
# (drawn as the user install draws them: entry_and_icons). The root helper is the same set of files the user
# install copies to /usr/local/libexec/nfua-cleanup, byte for byte, in its own folder /usr/libexec/nfua/nfua-cleanup
# (the helper imports its nfua_cleanup/ modules from its own folder), bus-activated from
# /usr/share/dbus-1/system-services, its bus policy in /usr/share/dbus-1/system.d (not the admin's /etc/dbus-1),
# the polkit action in /usr/share/polkit-1/actions; /var/lib/nfua-cleanup is made by the helper at its first log
# line. Nothing is enabled or started.
PKG_LIBEXEC = "/usr/libexec/nfua/nfua-cleanup"
BUS = "io.github.nfuaos.Cleanup1"
POLKIT_ID = "io.github.nfuaos.cleanup"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system", "service")   # the root files and the helper (staged below)
SYSTEM_SKIP_FILES = ("install.py", ".git")                 # the installer; a worktree's link file


def packaged_helpers(root=None):
    """The packaged helper present under ROOT (default the fake root or /): dpkg owns it."""
    base = root if root is not None else (FAKE_ROOT or "")
    p = PKG_LIBEXEC + "/nfua-cleanup-helper"
    return [p] if os.path.exists(base + p) else []


def helper_files():
    """[(name under /usr/libexec/nfua, repo source, mode)] of the helper: the user install's LIBEXEC files."""
    out = []
    for dest, src, mode in ROOT_FILES:
        if dest.startswith(LIBEXEC + "/"):
            out.append(("nfua-cleanup/" + dest[len(LIBEXEC) + 1:], src, mode))
    return out


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entry_and_icons(st, APP)
    for name, src, _mode in helper_files():
        with open(os.path.join(HERE, src), "rb") as f:
            data = f.read()
        # the bus starts the helper through /usr/bin/python3 (its Exec line), so the file needs no exec bit, and a
        # file without a #! line must not carry one (lintian); the bytes are the user install's
        st.helper(name, text=data, mode=0o755 if data[:2] == b"#!" else 0o644)
    st.dbus_system_service(BUS, "/usr/bin/python3 -I -B " + st.helper_path("nfua-cleanup/nfua-cleanup-helper"))
    st.dbus_policy(BUS, source=os.path.join(HERE, "system", BUS + ".conf"))
    st.polkit(POLKIT_ID, source=os.path.join(HERE, "system", POLKIT_ID + ".policy"))
    return 0


def status(opts=frozenset()):
    ins = installer.Installer(APP, here=HERE)
    h = {}
    for dest, src, _m in helper_items():
        try:
            with open(R(dest), "rb") as f:
                inst = sha(f.read())
        except OSError:
            inst = None
        with open(os.path.join(HERE, src), "rb") as f:
            repo = sha(f.read())
        h[dest] = "missing" if inst is None else ("current" if inst == repo else "older: run install.py --helper")
    print(json.dumps({"files": dict(ins.status()), "helper": h, "helper_installed_by": bool(read_manifest())},
                     indent=1))
    return True


if __name__ == "__main__":
    try:
        rc = installer.main_flags(sys.argv[1:], install, undo, status, extra={"--helper": helper},
                                  options=("--dry-run",), system=system, app=APP)
    except RealRootRefused as e:
        print(e, file=sys.stderr)
        rc = 2
    sys.exit(rc)
