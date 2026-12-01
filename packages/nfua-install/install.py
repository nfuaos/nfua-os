#!/usr/bin/env python3
"""Install App Installer. Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-install, nfua-install.desktop (System menu), the icon.
                            No hotkey, no autostart, not resident.
    install.py --helper     the system part that installs, removes and updates packages, with sudo: the root helper (root-owned
                            copies of service/install_helper.py and nfua_install/{names,aptplan,debfile}.py in
                            /usr/local/libexec/nfua-install), its D-Bus and polkit files. Run it again after an
                            update (--status says when the installed copy is older than this folder's).
    install.py --default-opener   App Installer opens double-clicked .deb files and AppImages
                            (~/.config/mimeapps.list; the earlier choices are kept and put back by --undo)
    install.py --undo       removes exactly what install.py put there (the helper's changes.log is kept as a copy
                            in ~/.local/share/nfua-install/removed-state-*)
    install.py --status     what is installed
    --dry-run               with --helper or --undo: says what it would do; changes nothing
    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else (see
                            system() below; allowed as root: the package build); --helper refuses on a computer
                            where the package's helper is installed (/usr/libexec/nfua/nfua-install), --undo leaves
                            the package's system part alone

Run it as your own user, never under sudo: every mode refuses to run as root. --status compares the record of the
system part with what is installed; --undo removes nothing while that record is missing or stale.

Root never runs code from the user's home. Tests: NFUA_INSTALL_INSTALL_ROOT=<folder> installs the system part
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
import libpath   # noqa: E402,F401  (finds nfua_common)
from nfua_common import automation, installer          # noqa: E402
from nfua_install import opener            # noqa: E402

APP = "nfua-install"
NAME = "App Installer"
SIZES = (16, 24, 32, 48, 64, 128, 256)
FAKE_ROOT = os.environ.get("NFUA_INSTALL_INSTALL_ROOT", "")
LIBEXEC = "/usr/local/libexec/nfua-install"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (LIBEXEC + "/nfua-install-helper", "service/install_helper.py", 0o755),
    (LIBEXEC + "/nfua_install/__init__.py", "nfua_install/__init__.py", 0o644),
    (LIBEXEC + "/nfua_install/names.py", "nfua_install/names.py", 0o644),
    (LIBEXEC + "/nfua_install/aptplan.py", "nfua_install/aptplan.py", 0o644),
    (LIBEXEC + "/nfua_install/debfile.py", "nfua_install/debfile.py", 0o644),
    (LIBEXEC + "/nfua_install/aptread.py", "nfua_install/aptread.py", 0o644),
    (LIBEXEC + "/nfua_install/autocfg.py", "nfua_install/autocfg.py", 0o644),
    (LIBEXEC + "/nfua_install/rollback.py", "nfua_install/rollback.py", 0o644),
    (LIBEXEC + "/nfua_install/locales.py", "nfua_install/locales.py", 0o644),
    ("/etc/systemd/system/nfua-update.timer", "system/nfua-update.timer", 0o644),
    ("/etc/systemd/system/nfua-update.service", "system/nfua-update.service", 0o644),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Install1.service", "system/io.github.nfuaos.Install1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Install1.conf", "system/io.github.nfuaos.Install1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.install.policy", "system/io.github.nfuaos.install.policy", 0o644),
)
STATE_DIR = "/var/lib/nfua-install"
AUTO_FILES = ("/etc/systemd/system/nfua-update.timer.d", "/etc/nfua-install")   # written by the helper
COMMON_STUB = b"# NFUA helper bundle\n"
COMMON_FILES = (
    (LIBEXEC + "/nfua_common/__init__.py", None, 0o644),
    (LIBEXEC + "/nfua_common/automation.py", "nfua_common/automation.py", 0o644),
    (LIBEXEC + "/nfua_common/data/automation.txt", "nfua_common/data/automation.txt", 0o644),
)


def helper_files():
    """System files managed by `install.py --helper` (never used by `--system`, where python3-nfua-common is packaged)."""
    return ROOT_FILES + COMMON_FILES


def read_helper_source(src):
    if src is None:
        return COMMON_STUB
    if src.startswith("nfua_common/"):
        lib = library_dir()
        with open(os.path.join(lib, src), "rb") as f:
            return f.read()
    with open(os.path.join(HERE, src), "rb") as f:
        return f.read()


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
    automation markers, so the automation check alone would not catch a test."""
    if any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE",
                                       "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")):
        return True
    return not real_home()


def automation_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    if automation.in_environ():
        lab = automation.label()
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, lab))
    if in_harness():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_INSTALL_INSTALL_ROOT)")
    return None


class RealRootRefused(Exception):
    pass


def root_refusal():
    """Every mode refuses to run as root (sudo, pkexec, a root shell). install.py runs as the user and asks sudo
    itself for each system file; its record of the system part lives in the user's home. Under sudo it read and
    wrote root's home instead (/root/.local/share/nfua-install, Batch 1 2026-11-26), so the user's own record
    went stale and a later --undo / --status as the user could not tell what is installed."""
    if os.geteuid() != 0:
        return None
    return ("install.py: do not run this under sudo or as root. Run it as your own user in a terminal:\n"
            "    python3 %s --helper\n"
            "It keeps its record of the system part in your home and asks for the sudo password itself for each "
            "system file. Nothing was changed." % os.path.join(HERE, "install.py"))


def record_check(man=None):
    """Compare the record of the system part (this account's install-root.json) with what is installed now.
    Returns {"state": "none" | "matches" | "missing" | "stale", ...}; only reports, never guesses:
      none     no record and no system part installed
      matches  every recorded file is installed with the recorded content, and no other system file of ours
      missing  system files are installed, but this account has no record of them
      stale    the record and the installed files differ (changed, gone or not recorded): someone wrote the
               system part without updating this record (e.g. install.py --helper run under sudo)."""
    man = read_manifest() if man is None else man
    rec = (man or {}).get("files") or {}
    installed = {}
    for dest, _src, _mode in helper_files():
        try:
            with open(R(dest), "rb") as f:
                installed[dest] = sha(f.read())
        except OSError:
            pass
    out = {"record": manifest_path(), "time": (man or {}).get("time")}
    if not man:
        out["state"] = "missing" if installed else "none"
        out["installed"] = sorted(installed)
        return out
    changed = sorted(d for d, h in rec.items() if d in installed and installed[d] != h)
    gone = sorted(d for d in rec if d not in installed)
    unrecorded = sorted(d for d in installed if d not in rec)
    out.update(changed=changed, gone=gone, unrecorded=unrecorded,
               state="stale" if (changed or gone or unrecorded) else "matches")
    return out


def record_problem(chk):
    """The words for a missing / stale record (None when the record can be used)."""
    if chk["state"] == "missing":
        return ("the system part is installed (%d files), but this account has no record of it (%s)" %
                (len(chk["installed"]), chk["record"]))
    if chk["state"] == "stale":
        parts = []
        for key, words in (("changed", "changed since the record"), ("gone", "recorded but not installed"),
                           ("unrecorded", "installed but not recorded")):
            if chk[key]:
                parts.append("%s: %s" % (words, ", ".join(chk[key])))
        return "the record %s (%s) does not match what is installed: %s" % (chk["record"], chk["time"],
                                                                             "; ".join(parts))
    return None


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
    """PNG bytes per size of the install.app slot, drawn off screen (never on :0)."""
    from nfua_common import assets
    from nfua_common.qt import widgets
    from nfua_common.qt import assets as qassets
    from PyQt6.QtGui import QIcon
    _qa = widgets.offscreen_gui_app(APP + "-install")
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))
    out = {}
    for s in SIZES:
        r = m.resolve("install.app", s)
        if r.kind == "file" and r.path and r.path.endswith("_%d.png" % s):
            with open(r.path, "rb") as f:                 # the user's picture at exactly this size: 1:1
                out[s] = f.read()
            continue
        pm = qassets.pixmap(r, s, colour="accent")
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
    try:
        from nfua_install import makerauto
        makerauto.sync()                                  # makers' update checks follow automatic updates
    except Exception as e:
        print("install.py: makers' update timer not synced: %s" % e)
    return True


def entry_and_icons(ins, command):
    """The menu entry and the icon sizes through INS (the user's Installer or the package's Stage: both have
    desktop_entry / icon_bytes); COMMAND = what the entry runs (~/.local/bin/nfua-install, or nfua-install)."""
    ins.desktop_entry(APP, Name=NAME, GenericName=NAME,
                      Comment="Find, install and update programs; nothing is updated until you click",
                      Exec=command + " %f", Icon=APP, MimeType=";".join(opener.TYPES) + ";", Terminal=False, StartupNotify=False,
                      Categories="System;PackageManager;Settings;",
                      Keywords="install;update;updates;upgrade;software;apps;store;package;deb;catalog;",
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
        print("install.py --helper: the App Installer package already has its root helper (%s): nothing to install; "
              "the package manager updates it" % ", ".join(pkg), file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    print("System part for installing and updating packages (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    for dest, src, mode in helper_files():
        data = read_helper_source(src)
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
    systemd_reload(dry)                       # the timer unit is new or changed; it is NOT enabled here
    print("Done%s. App Installer can now install, remove and update packages (your password is asked first)."
          % (" (dry run: nothing changed)" if dry else ""))
    return True


def systemd_reload(dry):
    """systemctl daemon-reload (sudo); in a fake root it is only printed: the real systemctl is never run."""
    if FAKE_ROOT:
        print("  (fake root: systemctl daemon-reload not run)")
        return 0
    return root_run(["systemctl", "daemon-reload"], dry)


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def helper_undo(dry):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    if os.path.isdir(R(STATE_DIR)) and not dry:
        keep = base = os.path.join(installer.data_home(), APP, "removed-state-%s" % time.strftime("%Y%m%d-%H%M%S"))
        n = 1
        while os.path.exists(keep):                       # two undos in one second keep both copies
            n += 1
            keep = "%s-%d" % (base, n)
        shutil.copytree(R(STATE_DIR), keep, ignore=lambda d, n: [x for x in n if x in ("rollback", "staging",
                                                                                     "job.lock")])
        print("  a copy of %s (logs, automatic runs; not the kept .debs) is in %s" % (STATE_DIR, keep))
    if FAKE_ROOT:
        print("  (fake root: systemctl disable --now nfua-update.timer not run)")
    elif os.path.exists(R("/etc/systemd/system/nfua-update.timer")) or dry:
        root_run(["systemctl", "disable", "--now", "nfua-update.timer"], dry)
    for d in AUTO_FILES:
        if os.path.exists(R(d)) or dry:
            root_run(["rm", "-rf", R(d)], dry)
    for dest, _s, _m in helper_files():
        if os.path.exists(R(dest)) or dry:
            root_run(["rm", "-f", R(dest)], dry)
    root_run(["rm", "-rf", R(LIBEXEC)], dry)                  # its own folder (incl. any __pycache__)
    root_run(["rm", "-rf", R(STATE_DIR)], dry)
    systemd_reload(dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    return True


def opener_state():
    return os.path.join(installer.data_home(), APP, "default-opener.json")


def default_opener(opts=frozenset()):
    """App Installer opens .deb files and AppImages (~/.config/mimeapps.list); the previous choices are kept."""
    if "--dry-run" in opts:
        print("install.py --default-opener: would make App Installer the program for %s" % ", ".join(opener.TYPES))
        return True
    st = opener_state()
    if not os.path.exists(st):
        before = opener.current()
        os.makedirs(os.path.dirname(st), exist_ok=True)
        with open(st, "w") as f:
            json.dump({"before": before, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=1)
    opener.make_default()
    print("App Installer now opens package files (.deb) and AppImages (%s). install.py --undo puts the earlier "
          "choices back." % opener.path())
    return True


def opener_undo():
    st = opener_state()
    try:
        with open(st) as f:
            before = json.load(f)["before"]
    except (OSError, ValueError, KeyError):
        return
    back = opener.restore(before)
    print("file types given back: %s" % (", ".join(sorted(back)) or "none (changed since)"))
    os.unlink(st)


def undo(opts=frozenset()):
    dry = "--dry-run" in opts
    if packaged_helpers():                           # dpkg owns the system part (helper, timer, state): left alone
        print("install.py --undo: the App Installer package has the system part (%s): left alone (the package "
              "manager removes it)" % ", ".join(packaged_helpers()))
        if dry:
            print("install.py --undo: the user part would be removed")
            return True
        opener_undo()
        return installer.Installer(APP, here=HERE).undo()
    problem = record_problem(record_check())
    if problem:
        # Report, never guess: nothing (system part or user part) is removed while the record is missing or stale.
        print("install.py --undo: NOT done, nothing %s: %s.\nRun `python3 %s --helper` as your own user first "
              "(it rewrites the system part from this folder and records it), then --undo again; "
              "--status shows the record and the installed files." %
              ("would be removed" if dry else "was removed", problem, os.path.join(HERE, "install.py")),
              file=sys.stderr)
        return 1
    if read_manifest():
        why = automation_refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        helper_undo(dry)
    if dry:
        print("install.py --undo: the user part would be removed")
        return True
    opener_undo()
    return installer.Installer(APP, here=HERE).undo()


# ---------------------------------------------------------------- the package (NFUA OS, contract K1; plan 3.3)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no sudo, no
# systemctl, no bus reload, no makers' timer, no mimeapps: nfua-session owns the default opener). The code goes to
# /usr/lib/nfua/nfua-install (catalog/, icons/ and tools/ included: the window reads them, Components & Extras runs
# tools/vkcapture-build.sh), /usr/bin/nfua-install, the menu entry (with the .deb / AppImage types) and the icon
# sizes (entry_and_icons, as the user install). The system part is the user install's --helper set in the
# package's places: the helper folder /usr/libexec/nfua/nfua-install (nfua-install-helper and its stdlib
# nfua_install/ modules, byte for byte), nfua-update.timer / .service in /usr/lib/systemd/system (ExecStart = the
# packaged helper) SHIPPED DISABLED: only the helper's SetAuto enables the timer after the user's password, as on
# this PC (updates are manual, README 4.1); bus activation in /usr/share/dbus-1/system-services, the bus policy in
# /usr/share/dbus-1/system.d (not the admin's /etc/dbus-1), the polkit actions; /var/lib/nfua-install and
# /etc/nfua-install are made by the helper.
PKG_LIBEXEC = "/usr/libexec/nfua/nfua-install"
BUS = "io.github.nfuaos.Install1"
POLKIT_ID = "io.github.nfuaos.install"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system", "service")   # the root files and the helper (staged below)
SYSTEM_SKIP_FILES = ("install.py", ".git")                 # the installer; a worktree's link file


def packaged_helpers(root=None):
    """The package's helper present under ROOT (default the fake root or /): dpkg owns it."""
    base = root if root is not None else (FAKE_ROOT or "")
    p = PKG_LIBEXEC + "/nfua-install-helper"
    return [p] if os.path.exists(base + p) else []


def packaged_unit(src):
    """A unit of system/ for the package: this PC's helper folder replaced by the package's (a unit that runs the
    helper must name it, so the rewrite is never a no-op), the install.py remark by the package's."""
    with open(os.path.join(HERE, src), encoding="utf-8") as f:
        text = f.read()
    if "nfua-install-helper" in text and LIBEXEC not in text:
        raise SystemExit("install.py --system: %s runs the helper but does not name %s" % (src, LIBEXEC))
    text = text.replace(LIBEXEC, PKG_LIBEXEC).replace("Shipped DISABLED by install.py --helper;",
                                                      "Shipped DISABLED by the nfua-install package;")
    if "/usr/local" in text:
        raise SystemExit("install.py --system: %s still names /usr/local" % src)
    return text


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entry_and_icons(st, APP)
    for dest, src, _mode in ROOT_FILES:
        if dest.startswith(LIBEXEC + "/"):
            with open(os.path.join(HERE, src), "rb") as f:
                data = f.read()
            # the bus and the timer start the helper through /usr/bin/python3 (no exec bit needed); a file without
            # a #! line must not carry one (lintian); the bytes are the user install's
            st.helper("nfua-install/" + dest[len(LIBEXEC) + 1:], text=data, mode=0o755 if data[:2] == b"#!" else 0o644)
        elif dest.startswith("/etc/systemd/system/"):
            st.system_unit(os.path.basename(dest), text=packaged_unit(src))
    st.dbus_system_service(BUS, "/usr/bin/python3 -I -B " + st.helper_path("nfua-install/nfua-install-helper"))
    st.dbus_policy(BUS, source=os.path.join(HERE, "system", BUS + ".conf"))
    st.polkit(POLKIT_ID, source=os.path.join(HERE, "system", POLKIT_ID + ".policy"))
    return 0


def status(opts=frozenset()):
    ins = installer.Installer(APP, here=HERE)
    h = {}
    for dest, src, _m in helper_files():
        try:
            with open(R(dest), "rb") as f:
                inst = sha(f.read())
        except OSError:
            inst = None
        repo = sha(read_helper_source(src))
        h[dest] = "missing" if inst is None else ("current" if inst == repo else "older: run install.py --helper")
    chk = record_check()
    out = {"files": dict(ins.status()), "helper": h, "helper_installed_by": chk["state"] in ("matches", "stale"),
           "record": chk, "default_opener": opener.is_default()}
    problem = record_problem(chk)
    if problem:
        out["note"] = problem + "; run install.py --helper as your own user (never under sudo) to record it again"
    print(json.dumps(out, indent=1))
    return True


if __name__ == "__main__":
    if "--system" in sys.argv[1:]:      # packaging (the build may run as root in its own namespace): before every guard
        sys.exit(installer.main_flags(sys.argv[1:], None, None, system=system, app=APP))
    if root_refusal():
        print(root_refusal(), file=sys.stderr)
        sys.exit(2)
    try:
        rc = installer.main_flags(sys.argv[1:], install, undo, status, extra={"--helper": helper,
                                                                                    "--default-opener": default_opener},
                                  options=("--dry-run",))
    except RealRootRefused as e:
        print(e, file=sys.stderr)
        rc = 2
    sys.exit(rc)
