"""Install Computer Management.

    install.py            ~/.local/bin/nfua-compmgmt, nfua-compmgmt.desktop (keyword
                          compmgmt.msc), the icon in each hicolor size. No hotkey, no autostart,
                          not resident. No old-name command or menu entry is made (phase 4 wave
                          2c); one that is still there is left alone (its removal is the
                          coordinator's). The old settings folder is copied once to
                          ~/.config/nfua/compmgmt and then renamed to `<old>.migrated-<date>`
                          (never deleted).
    install.py --undo     removes exactly what install.py put there, puts back what it replaced
                          (an earlier install's record may put the old command back: that is the
                          undo) and renames the old settings folder back
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package nfua-compmgmt's layout under DIR
                          and nothing else (see system() below)

Other programs open it with `nfua-compmgmt [snap-in]` (found through nfua_common.apps.command;
Run box: compmgmt.msc, Win+X "Computer Management", This PC > Manage, Start menu Administrative
Tools, Search, Control Panel > Administrative Tools)."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                    # noqa: E402  (finds the library)
from nfua_common import installer, paths       # noqa: E402

APP = wire.APP
NAME = "Computer Management"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
STATE = "install.json"          # not the old install-state.json, which the settings copy brings along

# Old names this installer still makes: none since wave 2c (2026-11-21).
KEPT_OLD = {}


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, STATE))


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot compmgmt.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def retire_old_settings(i, today=None):
    """Rename every old settings folder (now copied to the new place) to `<old>.migrated-<date>`;
    recorded in the install state so --undo can put it back."""
    if not os.path.isdir(paths.config_dir(wire.FILES)):
        return []
    base = paths.base("config")
    done = []
    for old in wire.old_names():
        p = os.path.join(base, old)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        to = "%s.migrated-%s" % (p, today or time.strftime("%Y%m%d"))
        n = 1
        while os.path.lexists(to):
            n += 1
            to = "%s.migrated-%s-%d" % (p, today or time.strftime("%Y%m%d"), n)
        os.rename(p, to)
        i.state.setdefault("renamed", []).append([p, to])
        i.say("renamed", p, "->", to)
        done.append(to)
    i._save()
    return done


def menu_keys(command):
    """The menu entry's keys (the user install and the package): COMMAND = what it runs."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="Task Scheduler, Event Viewer, Shared Folders, Local Users and Groups, Performance, "
                        "Device Manager, Disk Management and Services in one window",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Settings;",
                Keywords="computer;management;compmgmt;compmgmt.msc;manage;mmc;administrative;tools;users;groups;"
                         "lusrmgr;lusrmgr.msc;",
                StartupWMClass=APP)


def install():
    m = wire.migrate()                   # before the state file makes the new folder
    if m.get("done"):                    # the copy brought the old installer's record along: not ours
        stale = paths.config_dir(wire.FILES, "install-state.json")
        if os.path.isfile(stale):
            os.rename(stale, stale + ".old-install")
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, path in icons().items():
        i.icon_file(APP, s, path)
    retire_old_settings(i)
    i.finish()
    return True


def undo():
    i = ins()
    renamed = list(i.state.get("renamed", []))
    ok = i.undo()
    left = []
    for old, to in reversed(renamed):
        if os.path.lexists(old):
            print("%s install: %s exists again: %s left as it is" % (APP, old, to), file=sys.stderr)
            left.append([old, to])
        elif os.path.isdir(to):
            os.rename(to, old)
            i.say("restored", old)
    if left:                             # keep the record so a later --undo can still try
        i.state["renamed"] = left
        i._save()
    return ok and not left


def is_old_name(path):
    """A file named after an old name (an earlier install's command link / hidden menu entry)."""
    base = os.path.basename(path)
    return any(base == old or base == old + ".desktop" for old in wire.old_names())


def status():
    """Our files; an earlier install's old-name record is listed apart, never as a problem (the
    coordinator removes those files; --undo still uses the record)."""
    i = ins()
    files, old = {}, {}
    for path, state in i.status():
        (old if is_old_name(path) else files)[path] = state
    print(json.dumps({"files": files, "old_names_earlier_install": old, "renamed": i.state.get("renamed", []),
                      "kept_old": KEPT_OLD}, indent=1))
    return True


# ---------------------------------------------------------------- the package (NFUA OS M3, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no
# settings copy or rename). The code goes to /usr/lib/nfua/nfua-compmgmt; the hosted apps are found as
# packages next to it (/usr/lib/nfua/<app>, nfua_common.apps.folder / apps.command), each one optional
# (Recommends): a missing one shows its node as not installed. The design spike stays in the repo.
SYSTEM_SKIP = ("shots", "packaging", "spike", "./install.py", "./LICENSE", "./.git")   # .git: a worktree's pointer file


def system(st):
    st.code(extra_skip=SYSTEM_SKIP)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s, path in icons().items():                   # the carried pictures, byte for byte
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
