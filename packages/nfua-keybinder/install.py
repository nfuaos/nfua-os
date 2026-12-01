#!/usr/bin/python3
"""Installs Key Binder for the user: the launcher ~/.local/bin/nfua-keybinder, the menu entry
nfua-keybinder.desktop and the icon (slot keybinder.app: the user's picture, copied byte for byte) in
the hicolor sizes. No hotkey (the user picks one), no autostart (the remap sign-in step is written by the program itself, only
when a remap exists), nothing as root. `install.py --undo` removes exactly what it wrote;
`--status` lists it. Uses nfua_common.installer (paths from XDG / HOME, fence for tests).

    install.py --system --destdir DIR
        NFUA OS packaging (contract K1): the package nfua-keybinder under DIR and nothing else (code in
        /usr/lib/nfua/nfua-keybinder, /usr/bin/nfua-keybinder, the menu entry, the icon sizes); no
        home folder, no hotkey, no autostart (the remap sign-in entry stays the program's own, per
        user, and names the command on PATH: /usr/bin/nfua-keybinder on the distro)."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_keybinder import APP, NAME  # noqa: E402
from nfua_common import installer  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
ICONS = os.path.join(HERE, "icons", "app")


def _ins():
    return installer.Installer(APP, here=HERE)


def icon_source(size):
    """The user's picture of SIZE (slot keybinder.app: Control Panel/cp-keyboard, icons/app)."""
    return os.path.join(ICONS, "png-full", "cp-keyboard_%d.png" % size)


def icons(ins):
    """The icon of the slot keybinder.app: the user's picked files, byte for byte (nothing drawn)."""
    missing = [z for z in SIZES if not os.path.isfile(icon_source(z))]
    if missing:
        raise SystemExit("%s: icon files missing for sizes %s in %s" % (APP, missing, ICONS))
    for z in SIZES:
        ins.icon_file(APP, z, icon_source(z))
    return len(SIZES)


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=NAME, GenericName="Keyboard bindings",
                Comment="See every key binding on a drawn keyboard and rebind any key",
                Exec=command, Icon=APP, Terminal=False, Categories="Settings;DesktopSettings;",
                Keywords="keyboard;shortcuts;hotkeys;keys;bindings;remap;", StartupWMClass=APP)


def install():
    ins = _ins()
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    ins.desktop_entry(APP, **menu_keys(ins.bin(APP)))
    n = icons(ins)
    ins.finish()
    print("%s installed: %s, menu entry, %d icon sizes" % (NAME, ins.bin(APP), n))
    return True


def undo():
    return _ins().undo()


def status():
    for path, st in _ins().status():
        print("%-9s %s" % (st, path))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging")
# the user installer; a worktree's link file; the repo's own `nfua-keybinder` link to run.py (the package's
# command is the /usr/bin wrapper)
SYSTEM_SKIP_FILES = ("install.py", ".git", APP)


def system(st):
    """The package's layout under st.destdir: no home folder, no hotkey, no autostart, nothing started."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    icons(st)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
