#!/usr/bin/env python3
"""Install Task Scheduler.

    install.py            ~/.local/bin/nfua-tasksched, nfua-tasksched.desktop (System menu), the
                          icon (slot tasksched.app) in each hicolor size. No hotkey, no autostart,
                          not resident. No old name is created (wave 2c): an old command link or
                          hidden old menu entry still there is left alone (the clean-up owns its
                          removal; --undo still puts back what was there before the rename); the
                          old settings and data folders are copied once to
                          ~/.config/nfua/tasksched and ~/.local/share/nfua/tasksched.
    install.py --undo     puts back exactly what install.py changed
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-tasksched, /usr/bin/nfua-tasksched, the menu
                          entry, the icons of icons/app byte for byte); no folder copy, no home folder

Other programs open it with `nfua-tasksched` (through nfua_common.apps) or
`nfua-tasksched --select <task>`; `taskschd.msc` is only an alias of the Run box.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import installer, paths  # noqa: E402

APP = wire.APP
NAME = "Task Scheduler"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot tasksched.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="Schedule tasks: your timers, the system's timers, cron jobs and log-on programs",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Settings;",
                Keywords="task;scheduler;schedule;timer;cron;",
                StartupWMClass=APP)


def install():
    wire.migrate()                       # before the state file makes the new folder
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, path in icons().items():
        i.icon_file(APP, s, path)
    for path in old_paths(i):            # nothing under an old name is created (wave 2c)
        forget_if_gone(i, path)          # an old link / alias the clean-up already moved away
    i.finish()
    return True


def old_paths(i):
    """The old command and old menu id (names only the clean-up removes, never created here)."""
    return {p for old in wire.old_names() for p in (i.bin(old), i.applications(old))}


def forget_if_gone(i, path):
    """An old-name file an earlier install made that is gone now (the clean-up moved it away)
    and was absent before that install: its record is dropped, so --status does not call it
    missing. One still there is left alone (record kept: --undo puts back what was there before)."""
    rec = i.state["files"].get(path)
    if rec is not None and not os.path.lexists(path) and rec.get("before", {}).get("kind") == "absent":
        del i.state["files"][path]
        i._save()


def undo():
    return ins().undo()


def status():
    i = ins()
    old = old_paths(i)                   # a gone old name is no problem (the clean-up moved it)
    print(json.dumps({"files": {p: st for p, st in i.status() if not (p in old and st == "missing")}},
                     indent=1))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging", "tools")   # tools/: this PC's nightly health run (not installed)
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir: no folder copy, nothing in a home folder. icons/app stays in
    the code folder too (the window loads its pictures from there)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s, path in icons().items():
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
