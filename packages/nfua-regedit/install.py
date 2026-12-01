#!/usr/bin/env python3
"""Install the Registry Editor.

    install.py            ~/.local/bin/nfua-regedit, nfua-regedit.desktop (System menu; keywords
                          regedit, registry), the icon in each hicolor size. No hotkey, no autostart.
                          No old names are created (rename wave 2c): an old command link or old
                          menu entry still there is left alone (the clean-up owns it). The old
                          settings and journal folders
                          are copied once to ~/.config/nfua/regedit and ~/.local/share/nfua/regedit,
                          and the old settings folder is then renamed to <old>.migrated-<date>
                          (never deleted).
    install.py --undo     puts back exactly what install.py changed (the old folder's name too)
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-regedit, /usr/bin/nfua-regedit, the menu
                          entry, the icons byte for byte); no migration, no home folder
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                  # noqa: E402  (finds the library)
from nfua_common import installer, paths    # noqa: E402

APP = wire.APP
NAME = "Registry Editor"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
OLD_CONFIG_NOTE = "old-config-renamed.json"     # in the new settings folder: what install.py renamed (for --undo)

# Old names are never created (wave 2c). An install of the wave-1 build recorded the old command
# link and the hidden old menu entry; those records stay in the install state, so `--undo` still
# puts back what was there before the rename. `--status` shows them as "old name (clean-up)".


def ins():
    """The install record lives in ~/.local/state/nfua/regedit: the settings folder is a copy of the
    old one, whose install-state.json is the OLD build's record (its icons; wave 2 clears them)."""
    return installer.Installer(APP, here=HERE, state_file=paths.state_dir(wire.FILES, "install-state.json"))


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot regedit.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def retire_old_config(now=None):
    """Once the old settings folder (~/.config/<old name>) was copied to the new one, rename it to
    <old>.migrated-<date> (never deleted), recorded in the new folder for --undo. A folder the new
    one was not copied from is left alone."""
    done = []
    src = paths.migrated_from(wire.FILES)
    for old in wire.old_names():
        p = os.path.join(paths.base("config"), old)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        if not src or os.path.realpath(src) != os.path.realpath(p):
            continue
        stamp = time.strftime("%Y%m%d", time.localtime(now))
        to, n = "%s.migrated-%s" % (p, stamp), 1
        while os.path.lexists(to):
            n += 1
            to = "%s.migrated-%s-%d" % (p, stamp, n)
        os.rename(p, to)
        done.append({"from": p, "to": to})
    if done:
        note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
        try:
            with open(note) as f:
                have = json.load(f)
        except (OSError, ValueError):
            have = []
        with open(note, "w") as f:
            json.dump(have + done, f, indent=1)
    return done


def restore_old_config():
    """--undo: the renamed old settings folder gets its old name back."""
    note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
    try:
        with open(note) as f:
            moves = json.load(f)
    except (OSError, ValueError):
        return []
    back = []
    for m in reversed(moves):
        if os.path.isdir(m["to"]) and not os.path.lexists(m["from"]):
            os.rename(m["to"], m["from"])
            back.append(m["from"])
    os.remove(note)
    return back


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="View and change the settings stores of this PC (xfconf, dconf, the shell apps' options)",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Settings;",
                Keywords="regedit;regedit.exe;registry;editor;xfconf;dconf;settings;",
                StartupWMClass=APP)


def install():
    wire.migrate()                       # before the state file makes the new folder
    retire_old_config()
    i = ins()
    exe = i.bin(APP)
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(exe))
    for s, path in icons().items():
        i.icon_file(APP, s, path)
    i.finish()
    return True


def undo():
    ok = ins().undo()
    restore_old_config()
    return ok


def old_paths():
    """Where an old-name command / menu entry would be (records of the wave-1 install only)."""
    i = ins()
    return {p for o in wire.old_names() for p in (i.bin(o), i.applications(o))}


def status():
    old = old_paths()
    files = {p: ("old name (clean-up)" if p in old else st) for p, st in ins().status()}
    print(json.dumps({"files": files}, indent=1))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir: no migration step, nothing in a home folder."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s, path in sorted(icons().items()):
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
