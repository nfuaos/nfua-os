#!/usr/bin/env python3
"""Install System Information.

    install.py            ~/.local/bin/nfua-msinfo, nfua-msinfo.desktop (System menu), the icon
                          (slot msinfo.app) in each hicolor size. No hotkey, no autostart.
                          The old settings folder is copied once to ~/.config/nfua/msinfo. The
                          old command and menu entry are not created any more (rebrand phase 4); an
                          old one still there is left alone.
    install.py --undo     puts back exactly what install.py changed
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package nfua-msinfo's layout under DIR
                          and nothing else (see system() below)
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import installer, paths  # noqa: E402

APP = wire.APP
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)     # every size of the carried picture (no 22: the set has none)
NAME = "System Information"


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot msinfo.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def menu_keys(command):
    """The menu entry's keys (the user install and the package): COMMAND = what it runs."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="Hardware resources, components and software environment of this computer (read-only)",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Monitor;",
                Keywords="system;information;msinfo;hardware;bios;specs;",
                StartupWMClass=APP)


def install():
    wire.migrate()                       # before the state file makes the new folder
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, path in icons().items():
        i.icon_file(APP, s, path)
    forget_moved_old(i)                  # old command / menu entry: never created (phase 4 wave 2c)
    i.finish()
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


def undo():
    return ins().undo()


def status():
    i = ins()
    old = old_paths(i)
    print(json.dumps({"files": {p: ("moved out (old name)" if p in old and st == "missing" else st)
                                for p, st in i.status()}}, indent=1))
    return True


# ---------------------------------------------------------------- the package (NFUA OS M3, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no
# folder copy, no old names). The code goes to /usr/lib/nfua/nfua-msinfo; Device Manager's hw.py comes from
# the nfua-devmgr package (/usr/lib/nfua/nfua-devmgr, found through nfua_common.apps.folder). Settings stay
# per user and are made lazily at the first start (~/.config/nfua/msinfo).
SYSTEM_SKIP = ("shots", "packaging", "./install.py", "./LICENSE", "./.git")   # .git: a worktree's pointer file


def system(st):
    st.code(extra_skip=SYSTEM_SKIP)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s, path in icons().items():                   # the carried pictures, byte for byte
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
