#!/usr/bin/env python3
"""Install Restore points. Run it yourself in a terminal.
    install.py              your part: ~/.local/bin/nfua-restore, the System Restore menu entry, a hidden
                            "Create a restore point" entry for Search, the icon, and a sign-in check that
                            shows the result of a restore once (~/.config/autostart/nfua-restore-result.desktop;
                            it exits at once when there is nothing new). Not resident, no hotkey.
    install.py --helper     the system part, with sudo: the root helper (root-owned copies of
                            service/restore_helper.py and nfua_restore/{names,config,excludes,packages,engine,
                            boot,auto}.py in /usr/local/libexec/nfua-restore), its D-Bus and polkit files, the
                            boot step nfua-restore-boot.service (enabled; it only runs when you scheduled a
                            restore), the scheduled-point timer (shipped disabled; Configure switches it) and
                            apt's hook /etc/apt/apt.conf.d/80nfua-restore (does nothing while protection is off).
                            System protection itself stays OFF until you turn it on in Configure.
    install.py --grub-entry the boot menu entry "NFUA OS: restore points" (/etc/grub.d/45_nfua-restore, then
                            update-grub with sudo): it starts the restore point console instead of the desktop,
                            for when the desktop does not start. Needs --helper first. Your choice: not part of
                            --helper because it changes the boot menu.
    install.py --undo       removes exactly what install.py put there. The restore points themselves
                            (/var/lib/nfua-restore) are KEPT; add --purge to delete them too.
    install.py --status     what is installed
    --dry-run               with --helper or --undo: says what it would do; changes nothing
    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else (see
                            system() below; allowed as root: the package build); --helper and --grub-entry refuse
                            on a computer where the package's helper is installed (/usr/libexec/nfua/nfua-restore),
                            --undo leaves the package's system part alone
Run it as YOURSELF, never with sudo or as root (it refuses then; --status only reads): it asks sudo for its
own system part and keeps its record of what it installed in your ~/.local/share/nfua-restore/
install-root.json, which --undo needs. Root never runs code from the user's home. Tests: NFUA_RESTORE_INSTALL_ROOT=<folder> installs the system part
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

APP = "nfua-restore"
NAME = "System Restore"
SIZES = (16, 24, 32, 48, 64, 128, 256)
FAKE_ROOT = os.environ.get("NFUA_RESTORE_INSTALL_ROOT", "")
LIBEXEC = "/usr/local/libexec/nfua-restore"
MODULES = ("__init__", "names", "config", "excludes", "packages", "engine", "boot", "auto", "console")
ROOT_FILES = (  # (destination, source in the repo, mode)
    (LIBEXEC + "/nfua-restore-helper", "service/restore_helper.py", 0o755),
    (LIBEXEC + "/nfua-restore-apt-hook", "system/nfua-restore-apt-hook", 0o755),
) + tuple((LIBEXEC + "/nfua_restore/%s.py" % m, "nfua_restore/%s.py" % m, 0o644) for m in MODULES) + (
    ("/etc/systemd/system/nfua-restore-boot.service", "system/nfua-restore-boot.service", 0o644),
    ("/etc/systemd/system/nfua-restore-scheduled.service", "system/nfua-restore-scheduled.service", 0o644),
    ("/etc/systemd/system/nfua-restore-scheduled.timer", "system/nfua-restore-scheduled.timer", 0o644),
    ("/etc/systemd/system/nfua-restore-console.service", "system/nfua-restore-console.service", 0o644),
    ("/etc/systemd/system/nfua-restore-console.target", "system/nfua-restore-console.target", 0o644),
    ("/etc/apt/apt.conf.d/80nfua-restore", "system/80nfua-restore", 0o644),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Restore1.service", "system/io.github.nfuaos.Restore1.service",
     0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Restore1.conf", "system/io.github.nfuaos.Restore1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.restore.policy", "system/io.github.nfuaos.restore.policy", 0o644),
)
GRUB_ENTRY = ("/etc/grub.d/45_nfua-restore", "system/45_nfua-restore", 0o755)
STATE_DIR = "/var/lib/nfua-restore"
WRITTEN_BY_HELPER = ("/etc/systemd/system/nfua-restore-scheduled.timer.d", "/etc/nfua-restore")
HELPER_DATA = LIBEXEC + "/automation.txt"


def helper_items():
    """[(dest, source_path, mode)] for local --helper installs (includes automation.txt next to helper)."""
    return list(ROOT_FILES) + [(HELPER_DATA, automation.DATA_FILE, 0o644)]


def source_bytes(src):
    path = src if os.path.isabs(src) else os.path.join(HERE, src)
    with open(path, "rb") as f:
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
    """A test harness, or a HOME that is not this account's own (the harnesses strip automation markers, so
    the environment check alone would not catch a test)."""
    if any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE",
                                       "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")):
        return True
    return not real_home()


def automation_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    if automation.in_environ():
        return ("install.py: started from an automation session: run it yourself in a terminal "
                "(an automation session may only use --dry-run and --status)")
    if in_harness():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_RESTORE_INSTALL_ROOT)")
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
    if FAKE_ROOT:
        print("  (fake root: not run)")
        return 0
    return subprocess.run(["sudo"] + list(argv)).returncode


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


def root_remove(path, dry, tree=False):
    """Remove a path of the system part; in a fake root with Python (never the real one), else sudo."""
    print("  %s%s" % ("would remove " if dry else "remove ", path))
    if dry:
        return 0
    real_root_guard()
    if FAKE_ROOT:
        p = R(path)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        elif os.path.lexists(p):
            os.unlink(p)
        return 0
    return subprocess.run(["sudo", "rm", "-rf" if tree else "-f", "--one-file-system", path]).returncode


def library_dir():
    lib = libpath.library_dir()
    if lib:
        return lib
    try:
        import nfua_common
        return os.path.dirname(os.path.dirname(os.path.abspath(nfua_common.__file__)))
    except ImportError:
        return None


def icons():
    """PNG bytes per size of the restore.app slot, drawn off screen (never on :0)."""
    from nfua_common import assets
    from nfua_common.qt import widgets
    from nfua_common.qt import assets as qassets
    from PyQt6.QtGui import QIcon
    _qa = widgets.offscreen_gui_app(APP + "-install")
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))
    out = {}
    for s in SIZES:
        pm = qassets.pixmap(m.resolve("restore.app", s), s, colour="accent")
        if not pm.isNull():
            out[s] = widgets.png_bytes(QIcon(pm), s)
    del _qa
    return out


def install(opts=frozenset()):
    if "--dry-run" in opts:
        print("install.py: the user part would be installed (launcher, menu entries, icons, sign-in result check)")
        return True
    ins = installer.Installer(APP, here=HERE)
    lib = library_dir()
    argv = ["/usr/bin/env", "NFUA_COMMON=" + lib, "/usr/bin/python3", os.path.join(HERE, "run.py")] if lib \
        else ["/usr/bin/python3", os.path.join(HERE, "run.py")]
    ins.launcher(APP, argv)
    entries_and_icons(ins, ins.bin(APP))
    ins.finish()
    return True


def entries_and_icons(ins, command):
    """The two menu entries, the sign-in result check and the icon sizes through INS (the user's Installer or the
    package's Stage); COMMAND = what they run (~/.local/bin/nfua-restore, or nfua-restore)."""
    ins.desktop_entry(APP, Name=NAME, GenericName="Restore points",
                      Comment="Undo system changes by going back to an earlier restore point",
                      Exec=command + " --wizard", Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Settings;",
                      Keywords="rstrui;restore point;restore points;system restore;system protection;undo;rollback;"
                               "recovery;snapshot;",
                      StartupWMClass=APP)
    ins.desktop_entry(APP + "-create", Name="Create a restore point",
                      Comment="Save the current state of the system files so you can go back to it",
                      Exec=command + " --create-dialog", Icon=APP, Terminal=False, StartupNotify=False,
                      NoDisplay=True, Categories="System;Settings;",
                      Keywords="restore point;system protection;snapshot;backup;", StartupWMClass=APP)
    ins.autostart(APP + "-result", Name="Restore points: result after a restore",
                  Exec=command + " --after-sign-in")
    for s, data in icons().items():
        ins.icon_bytes(APP, s, data)


def packaged_refusal(flag):
    """Exit 2 with the reason where the package's helper is installed (plan 3.3: dpkg owns it), else None."""
    pkg = packaged_helpers()
    if not pkg:
        return None
    print("install.py %s: the Restore points package already has its system part (%s): nothing to install; the "
          "package manager updates it (its boot menu entry and apt hook come with the package)" % (flag, ", ".join(pkg)),
          file=sys.stderr)
    return 2


def helper(opts=frozenset()):
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 2
    refused = packaged_refusal("--helper")
    if refused:
        return refused
    dry = "--dry-run" in opts
    print("System part of Restore points (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    for dest, src, mode in helper_items():
        data = source_bytes(src)
        if not root_write(dest, data, mode, dry):
            print("install.py --helper: could not write %s" % dest, file=sys.stderr)
            return 1
        man["files"][dest] = sha(data)
    if FAKE_ROOT and not dry:
        os.makedirs(R(STATE_DIR), mode=0o755, exist_ok=True)
    elif root_run(["install", "-d", "-o", "root", "-g", "root", "-m", "755", STATE_DIR], dry) != 0:
        return 1
    snap_dir = STATE_DIR + "/snapshots"
    if not dry and os.path.isdir(R(snap_dir)):
        if FAKE_ROOT:
            os.chmod(R(snap_dir), 0o700)
            if os.geteuid() == 0:
                os.chown(R(snap_dir), 0, 0)
        elif os.geteuid() == 0:
            os.chown(snap_dir, 0, 0)
            os.chmod(snap_dir, 0o700)
        elif root_run(["chown", "0:0", snap_dir], dry) != 0 or root_run(["chmod", "0700", snap_dir], dry) != 0:
            return 1
    if not dry:
        old = read_manifest() or {}
        if old.get("grub_entry") and os.path.exists(R(GRUB_ENTRY[0])):
            man["grub_entry"] = old["grub_entry"]             # --helper again must not forget the boot entry
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
        if not FAKE_ROOT:
            subprocess.run(["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus", "ReloadConfig"], capture_output=True)
    root_run(["systemctl", "daemon-reload"], dry)
    root_run(["systemctl", "enable", "nfua-restore-boot.service"], dry)   # runs only when a restore is pending
    print("Done%s. System protection is OFF until you turn it on: Start menu > System Restore > Configure system "
          "protection, or System Properties > System Protection > Configure (or nfua-restore --configure enabled=on)."
          % (" (dry run: nothing changed)" if dry else ""))
    return True


def grub_entry(opts=frozenset()):
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 2
    refused = packaged_refusal("--grub-entry")
    if refused:
        return refused
    dry = "--dry-run" in opts
    man = read_manifest()
    if not dry and not (man and os.path.exists(R(ROOT_FILES[0][0]))):
        print("install.py --grub-entry: install the system part first (install.py --helper)", file=sys.stderr)
        return 1
    print("Boot menu entry \"NFUA OS: restore points\" (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    dest, src, mode = GRUB_ENTRY
    with open(os.path.join(HERE, src), "rb") as f:
        data = f.read()
    if not root_write(dest, data, mode, dry):
        return 1
    if root_run(["update-grub"], dry) != 0:
        print("install.py --grub-entry: update-grub failed; the old boot menu stays in place", file=sys.stderr)
        return 1
    if not dry:
        man["grub_entry"] = sha(data)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
    print("Done%s. The boot menu has the entry \"NFUA OS: restore points\"." % (" (dry run: nothing changed)" if dry
                                                                                 else ""))
    return True


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def helper_undo(dry, purge):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    root_run(["systemctl", "disable", "--now", "nfua-restore-scheduled.timer"], dry)
    root_run(["systemctl", "disable", "nfua-restore-boot.service"], dry)
    for d in WRITTEN_BY_HELPER:
        if os.path.exists(R(d)) or dry:
            root_remove(d, dry, tree=True)
    for dest, _s, _m in helper_items():
        if os.path.exists(R(dest)) or dry:
            root_remove(dest, dry)
    root_remove(LIBEXEC, dry, tree=True)                       # its own folder (incl. any __pycache__)
    if os.path.exists(R(GRUB_ENTRY[0])) or (dry and (read_manifest() or {}).get("grub_entry")):
        root_remove(GRUB_ENTRY[0], dry)
        root_run(["update-grub"], dry)
    if purge:
        print("  --purge: the restore points are deleted")
        root_remove(STATE_DIR, dry, tree=True)
    elif os.path.isdir(R(STATE_DIR)):
        print("  the restore points in %s are kept (install.py --undo --purge deletes them)" % STATE_DIR)
    root_run(["systemctl", "daemon-reload"], dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    return True


def undo(opts=frozenset()):
    dry = "--dry-run" in opts
    if packaged_helpers():                           # dpkg owns the system part and the points: left alone
        print("install.py --undo: the Restore points package has the system part (%s): left alone, the restore "
              "points too (the package manager removes the package)" % ", ".join(packaged_helpers()))
        if dry:
            print("install.py --undo: the user part would be removed")
            return True
        return installer.Installer(APP, here=HERE).undo()
    if not read_manifest() and os.path.exists(R(ROOT_FILES[0][0])):
        print("install.py --undo: the root helper is installed, but this account has no record of installing it "
              "(no %s); the system part is left alone. If it was installed with sudo (the record then went to "
              "/root/.local/share/nfua-restore), run `python3 %s --helper` once as yourself (it rewrites the same "
              "files and writes your record), then --undo again." % (manifest_path(), os.path.join(HERE, "install.py")))
    rec = record_state()
    if rec["state"] == "stale":
        print("install.py --undo: note: the root files differ from this account's record (%s); they are removed "
              "all the same: --undo removes every file of the system part by its fixed path" % rec["why"])
    if read_manifest():
        why = automation_refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        helper_undo(dry, "--purge" in opts)
    if dry:
        print("install.py --undo: the user part would be removed")
        return True
    return installer.Installer(APP, here=HERE).undo()


def record_state():
    """This account's record of the system part: missing, current (every recorded file is installed with the
    recorded content) or stale (installed files differ or are gone: reinstalled from elsewhere, e.g. under sudo,
    or removed by hand). Only presence matters to --undo; this is for the user's information."""
    man = read_manifest()
    out = {"path": manifest_path(), "state": "missing", "time": None, "why": ""}
    if not man:
        if os.path.exists(R(ROOT_FILES[0][0])):
            out["why"] = ("the system part is installed but not recorded for this account (installed with sudo? "
                          "run install.py --helper as yourself)")
        return out
    out["time"] = man.get("time")
    differ, gone = [], []
    for dest, digest in sorted((man.get("files") or {}).items()):
        try:
            with open(R(dest), "rb") as f:
                if sha(f.read()) != digest:
                    differ.append(dest)
        except OSError:
            gone.append(dest)
    if differ or gone:
        out["state"] = "stale"
        out["why"] = "; ".join(x for x in ("%d differ (%s)" % (len(differ), os.path.basename(differ[0])) if differ
                                           else "", "%d missing" % len(gone) if gone else "") if x)
    else:
        out["state"] = "current"
    return out


def status(opts=frozenset()):
    ins = installer.Installer(APP, here=HERE)
    h = {}
    for dest, src, _m in helper_items():
        try:
            with open(R(dest), "rb") as f:
                inst = sha(f.read())
        except OSError:
            inst = None
        repo = sha(source_bytes(src))
        h[dest] = "missing" if inst is None else ("current" if inst == repo else "older: run install.py --helper")
    try:
        with open(R(GRUB_ENTRY[0]), "rb") as f:
            g = "current" if sha(f.read()) == sha(open(os.path.join(HERE, GRUB_ENTRY[1]), "rb").read()) else "older"
    except OSError:
        g = "not installed (optional: install.py --grub-entry)"
    print(json.dumps({"files": dict(ins.status()), "helper": h, "grub_entry": g,
                      "helper_installed_by": bool(read_manifest()), "record": record_state(),
                      "points_kept_in": STATE_DIR if os.path.isdir(R(STATE_DIR)) else None}, indent=1))
    return True


# ---------------------------------------------------------------- the package (NFUA OS, contract K1; plan 3.3)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no sudo, no
# systemctl, no update-grub, no bus reload). The code goes to /usr/lib/nfua/nfua-restore, /usr/bin/nfua-restore, the
# two menu entries, the sign-in result check (NFUA session autostart) and the icon sizes (entries_and_icons, as the
# user install). The system part is the user install's --helper set in the package's places:
#   - the helper folder /usr/libexec/nfua/nfua-restore: nfua-restore-helper and its stdlib nfua_restore/ modules
#     byte for byte, and the apt hook script (its helper path is the package's);
#   - the units in /usr/lib/systemd/system (ExecStart = the package's helper), none enabled: the boot step is
#     enabled by the helper at the first scheduled restore (boot.ensure_boot_step), the scheduled-point timer by
#     Configure, as on this PC;
#   - conffiles: the apt hook /etc/apt/apt.conf.d/80nfua-restore (does nothing while protection is off) and the boot
#     menu entry /etc/grub.d/45_nfua-restore (its helper check is the package's; update-grub picks it up);
#   - bus activation in /usr/share/dbus-1/system-services, the bus policy in /usr/share/dbus-1/system.d (not the
#     admin's /etc/dbus-1), the polkit actions; /var/lib/nfua-restore and /etc/nfua-restore are made by the helper.
# Protection stays OFF until the user turns it on (no /etc/nfua-restore/restore.json in the package).
PKG_LIBEXEC = "/usr/libexec/nfua/nfua-restore"
BUS = "io.github.nfuaos.Restore1"
POLKIT_ID = "io.github.nfuaos.restore"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system", "service")   # the root files and the helper (staged below)
SYSTEM_SKIP_FILES = ("install.py", ".git")                 # the installer; a worktree's link file
PKG_UNIT_NOTE = "Shipped by the nfua-restore package (not enabled)."


def packaged_helpers(root=None):
    """The package's helper present under ROOT (default the fake root or /): dpkg owns it."""
    base = root if root is not None else (FAKE_ROOT or "")
    p = PKG_LIBEXEC + "/nfua-restore-helper"
    return [p] if os.path.exists(base + p) else []


UNIT_SUFFIXES = (".service", ".target", ".timer")
REMARKS = ("Installed by nfua-restore's install.py --helper, removed by its undo.",
           "Installed by nfua-restore's install.py --grub-entry, removed by its undo.",
           "Installed by nfua-restore's install.py --helper.")


def packaged_text(src):
    """A root file of system/ for the package: this PC's helper folder replaced by the package's (a file that runs
    the helper must name it: refused otherwise, so the rewrite is never a no-op) and the install.py remark by the
    package's."""
    with open(os.path.join(HERE, src), encoding="utf-8") as f:
        text = f.read()
    runs_helper = "nfua-restore-helper" in text or "nfua-restore-apt-hook" in text
    if runs_helper and LIBEXEC not in text:
        raise SystemExit("install.py --system: %s runs the helper but does not name %s" % (src, LIBEXEC))
    text = text.replace(LIBEXEC, PKG_LIBEXEC)
    note = PKG_UNIT_NOTE if src.endswith(UNIT_SUFFIXES) else "Shipped by the nfua-restore package."
    for old in REMARKS:
        text = text.replace(old, note)
    if "/usr/local" in text:
        raise SystemExit("install.py --system: %s still names /usr/local" % src)
    return text


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entries_and_icons(st, APP)
    for dest, src, mode in ROOT_FILES:
        if dest.startswith(LIBEXEC + "/"):
            name = "nfua-restore/" + dest[len(LIBEXEC) + 1:]
            if src.startswith("system/"):            # the apt hook script names the helper
                st.helper(name, text=packaged_text(src), mode=mode)
            else:
                st.helper(name, source=os.path.join(HERE, src), mode=mode)
        elif dest.startswith("/etc/systemd/system/"):
            st.system_unit(os.path.basename(dest), text=packaged_text(src))
        elif dest == "/etc/apt/apt.conf.d/80nfua-restore":
            st.write(dest, packaged_text(src))
    st.write(GRUB_ENTRY[0], packaged_text(GRUB_ENTRY[1]), GRUB_ENTRY[2])
    st.dbus_system_service(BUS, "/usr/bin/python3 -I -B " + st.helper_path("nfua-restore/nfua-restore-helper"))
    st.dbus_policy(BUS, source=os.path.join(HERE, "system", BUS + ".conf"))
    st.polkit(POLKIT_ID, source=os.path.join(HERE, "system", POLKIT_ID + ".policy"))
    return 0


def root_refusal(argv, euid=None):
    """Why this run must not go on as root, or None. Under sudo the record of what --helper installed would go
    to root's home (/root/.local/share/nfua-restore), where the user's own --undo and --status never find it,
    and the user part would land in /root. Only --status (read only) runs as root."""
    euid = os.geteuid() if euid is None else euid
    if euid != 0 or "--status" in argv:
        return None
    return ("install.py: do not run it with sudo or as root. Run it as yourself:\n"
            "    python3 %s %s\n"
            "It asks sudo for its own system part and keeps its record of what it installed in YOUR\n"
            "~/.local/share/nfua-restore/install-root.json (as root that record would go to /root, where your\n"
            "later --undo and --status cannot find it)." % (os.path.join(HERE, "install.py"), " ".join(argv)))


def main(argv, euid=None):
    if "--system" in argv:              # packaging (the build may run as root in its own namespace): before every guard
        return installer.main_flags(argv, None, None, system=system, app=APP)
    why = root_refusal(argv, euid)
    if why:
        print(why, file=sys.stderr)
        return 2
    try:
        return installer.main_flags(argv, install, undo, status, extra={"--helper": helper, "--grub-entry": grub_entry},
                                    options=("--dry-run", "--purge"))
    except RealRootRefused as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
