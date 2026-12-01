#!/usr/bin/env python3
"""Install Disk Management.

    install.py            ~/.local/bin/nfua-diskmgmt, nfua-diskmgmt.desktop (System menu), the
                          icon (slot diskmgmt.app) in each hicolor size. No hotkey, no autostart,
                          not resident. No old-name command or menu alias is created (wave
                          2c); the old settings folder is copied once to ~/.config/nfua/diskmgmt. `diskmgmt.msc` is only a Run-box alias.
                          Also ~/.local/bin/nfua-usbwriter + nfua-usbwriter.desktop (USB Image
                          Writer: `nfua-usbwriter [IMAGE] [--to DISK]` = run.py --write-image),
                          with Disk Management's icon (no icon slot of its own yet).
                          Phase 4: the old settings folder (~/.config/<old name>), once copied,
                          is renamed to <old>.migrated-<date> (never deleted).
    install.py --undo     puts back exactly what install.py changed (the old folder's name too)
    install.py --status   what is installed
    install.py --helper   the ROOT part (sudo; run it yourself): the NTFS helper, see install_helper.py
                          (also --helper-undo, --helper-status); refused on a computer where the package's
                          helper is installed (the package manager owns it)
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                          (see system() below)
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import installer, paths  # noqa: E402

APP = wire.APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
NAME = "Disk Management"
WRITER = "nfua-usbwriter"


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot diskmgmt.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


OLD_CONFIG_NOTE = "old-config-renamed.json"     # in the new folder: what install.py renamed (for --undo)


def retire_old_config(now=None):
    """Phase 4: once the old settings folder (~/.config/<old name>) was copied to the new one, rename
    it to <old>.migrated-<date> (never deleted). Recorded in the new folder for --undo."""
    import time
    from nfua_common import config
    done = []
    src = paths.migrated_from(wire.FILES)
    for old in wire.old_names():
        p = os.path.join(config.config_home(), old)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        if not src or os.path.realpath(src) != os.path.realpath(p):
            continue                                  # never copied from here: leave it alone
        to = "%s.migrated-%s" % (p, time.strftime("%Y%m%d", time.localtime(now)))
        n = 1
        while os.path.lexists(to):
            n += 1
            to = "%s.migrated-%s-%d" % (p, time.strftime("%Y%m%d", time.localtime(now)), n)
        os.rename(p, to)
        done.append({"from": p, "to": to})
    if done:
        note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
        try:
            have = json.load(open(note))
        except (OSError, ValueError):
            have = []
        with open(note, "w") as f:
            json.dump(have + done, f, indent=1)
    return done


def restore_old_config():
    """--undo: the renamed old settings folder gets its old name back."""
    note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
    try:
        moves = json.load(open(note))
    except (OSError, ValueError):
        return []
    back = []
    for m in reversed(moves):
        if os.path.isdir(m["to"]) and not os.path.lexists(m["from"]):
            os.rename(m["to"], m["from"])
            back.append(m["from"])
    os.remove(note)
    return back


def install():
    wire.migrate()                       # before the state file makes the new folder
    retire_old_config()
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    entries_and_icons(i, i.bin(APP), i.bin(WRITER),
                      before_writer=lambda: i.launcher(WRITER, ["/usr/bin/python3", os.path.join(HERE, "run.py"),
                                                                "--write-image"]))
    # Phase 4 wave 2c: no old-name command link or hidden .desktop alias is created any more (an
    # old one still there is left alone: the coordinator owns its removal).
    i.finish()
    return True


def entries_and_icons(i, command, writer, before_writer=None):
    """The two menu entries and the icon through I (the user's Installer or the package's Stage; both have
    desktop_entry / icon_file); COMMAND / WRITER = what the entries run (~/.local/bin/... or the packaged
    command names). BEFORE_WRITER: the user install writes the writer's launcher there (its state file keeps
    the files in the order they were written, so the order stays as it was)."""
    i.desktop_entry(APP, Name=NAME, GenericName=NAME,
                    Comment="View and change disks and volumes",
                    Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                    Categories="System;Settings;HardwareSettings;",
                    Keywords="disk;management;partition;volume;drive;mount;format;diskmgmt;",
                    StartupWMClass=APP)
    if before_writer:
        before_writer()
    i.desktop_entry(WRITER, Name="USB Image Writer", GenericName="USB Image Writer",
                    Comment="Write an ISO or disk image to a USB drive and check it",
                    Exec=writer + " %f", Icon=APP, Terminal=False, StartupNotify=False,
                    Categories="System;Utility;",
                    Keywords="usb;iso;image;write;burn;bootable;flash;stick;img;",
                    StartupWMClass=WRITER)
    for s, path in icons().items():
        i.icon_file(APP, s, path)


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# move, no sudo). The root helper goes to /usr/libexec/nfua under the name it has today (paths.helper_path gives
# the same name in both layouts), bus-activated from /usr/share/dbus-1/system-services, its bus policy in
# /usr/share/dbus-1/system.d and its polkit actions in /usr/share/polkit-1/actions (plan 3.3); its state folder
# /var/lib/nfua-diskmgmt is made by the helper at run time. Nothing is read from this computer's disks.
PKG_BUS = "io.github.nfuaos.DiskMgmt1"
PKG_POLKIT = "io.github.nfuaos.diskmgmt"
PKG_HELPER = "nfua-diskmgmt-service"
PKG_HELPER_DIR = "/usr/libexec/nfua"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system")
# repo-only files: the two installers (the package manager installs the package; install_helper.py's root files
# are the user install's copies) and a worktree's link file
SYSTEM_SKIP_FILES = ("install.py", "install_helper.py", ".git")


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.launcher(WRITER, argv=["/usr/bin/python3", os.path.join(st.app_dir(), "run.py"), "--write-image"])
    entries_and_icons(st, APP, WRITER)
    st.helper(PKG_HELPER, source=os.path.join(HERE, "service", "dmservice.py"))
    st.dbus_system_service(PKG_BUS, "/usr/bin/python3 -I -B " + st.helper_path(PKG_HELPER))
    st.dbus_policy(PKG_BUS, source=os.path.join(HERE, "system", PKG_BUS + ".conf"))
    st.polkit(PKG_POLKIT, source=os.path.join(HERE, "system", PKG_POLKIT + ".policy"))
    return 0


def undo():
    ok = ins().undo()
    restore_old_config()
    return ok


def _old_name(path):
    base = os.path.basename(path)
    return any(base == o or base.startswith(o + ".") for o in wire.old_names())


def status():
    """What is installed. An old-name file from an earlier install that is gone now was moved out by
    the rebrand clean-up (wave 2b): listed as "retired", not as missing."""
    files = {}
    for path, st in ins().status():
        files[path] = "retired" if st == "missing" and _old_name(path) else st
    print(json.dumps({"files": files}, indent=1))
    return True


def _helper(*args):
    import install_helper
    return lambda: install_helper.main(list(args))


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status,
                                  extra={"--helper": _helper(), "--helper-undo": _helper("--undo"),
                                         "--helper-status": _helper("--status")}, system=system, app=APP))
