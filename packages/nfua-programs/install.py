#!/usr/bin/env python3
"""Install Uninstall a program (nfua-programs).

    install.py            ~/.local/bin/nfua-programs, nfua-programs.desktop (keywords "Add or
                          remove programs", uninstall), the icon (slot programs.app) in each
                          hicolor size. No hotkey, no autostart, not resident.
                          Old names are never created (phase 4 wave 2c): an old command link or
                          hidden old menu entry still on disk is left alone (the coordinator
                          removes them). The old settings folder (with the user's own
                          protected.toml) and the old log folder are copied once to
                          ~/.config/nfua/programs and ~/.local/share/nfua/programs (read only).
    install.py --undo     puts back exactly what install.py changed (an earlier version's state
                          records for the old names included: that is the undo of the rename)
    install.py --status   what is installed; an old-name file an earlier version made that is
                          gone now shows as "retired", not "missing"
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-programs, /usr/bin/nfua-programs, the menu
                          entry, the icons of icons/); no folder copy, nothing in a home folder

Other programs open it through `nfua_common.apps.command("nfua-programs")`: plain to show the
list (Win+X "Apps and Features", the Settings Apps page, Disk Cleanup's "Clean up..." for
programs, the start menu's Control Panel; the Run box's appwiz.cpl alias), or with
`--select NAME`.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                    # noqa: E402  (puts nfua_common on the path)
from nfua_common import installer, paths       # noqa: E402

APP = wire.APP
NAME = wire.TITLE
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def icon_files():
    """PNG bytes per size: the user's picture of slot programs.app when one is assigned, else
    the files of icons/ (made by make_icons.py from appicon.py)."""
    out = {}
    for s in SIZES:
        with open(os.path.join(HERE, "icons", "%s-%d.png" % (APP, s)), "rb") as f:
            out[s] = f.read()
    try:
        from nfua_common import assets
        m = assets.load(os.path.join(HERE, "assets", "slots.json"))
        if m.resolve("programs.app", 32).kind == "none":
            return out
    except (OSError, ValueError, KeyError):
        return out
    from nfua_common.qt import widgets
    _qa = widgets.offscreen_gui_app(APP + "-install")
    import icons
    for s in SIZES:
        img = icons.slot_image("programs.app", s)
        if img is not None:
            out[s] = widgets.png_bytes(img, s)
    return out


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=NAME, GenericName="Uninstall or change a program",
                Comment="See what is installed on this computer and uninstall programs safely",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="System;Settings;PackageManager;",
                Keywords="Add or remove programs;installed;uninstall;remove;programs;features;apps;packages;",
                StartupWMClass=APP)


def install():
    wire.migrate()                       # before the state file makes the new folder
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, data in icon_files().items():
        i.icon_bytes(APP, s, data)
    i.finish()
    return True


def undo():
    return ins().undo()


def _old_name_path(path):
    base = os.path.basename(path)
    return any(base == old or base.startswith(old + ".") for old in wire.old_names())


def status():
    files = {}
    for path, state in ins().status():
        if state == "missing" and _old_name_path(path):
            state = "retired"            # moved out by the coordinator's cleanup: not a problem
        files[path] = state
    print(json.dumps({"files": files}, indent=1))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging", "icons")      # icons/: staged into hicolor below
SYSTEM_SKIP_FILES = ("install.py", "make_icons.py", ".git")  # the user installer, the icon maker, a worktree's link file


def system(st):
    """The package's layout under st.destdir: no folder copy, nothing in a home folder. The icons are
    the files of icons/ (the app's own current copies, plan Q4), never a user's slot choice."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for s in SIZES:
        st.icon_file(APP, s, os.path.join(HERE, "icons", "%s-%d.png" % (APP, s)))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
