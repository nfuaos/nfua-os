#!/usr/bin/env python3
"""Installs the launcher only: ~/.local/bin/nfua-calc, nfua-calc.desktop and the icon in each
hicolor size (the user's "Apps & Admin Tools" picture, carried in icons/app). No hotkey, no pin,
no autostart, no default handler (by the brief).

Phase 4 (wave 2c): the old command name is no longer created. An old link that is still there is
left alone (the coordinator owns its removal); the old menu entry and the old icon files (this
app's own) are removed so the menu shows one Calculator.

    install.py            install (new names only)
    install.py --status   JSON: which files are there (an absent old link is not a problem)
    install.py --undo     removes the files this version installs (and a leftover old link to nfua-calc)
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-calc, /usr/bin/nfua-calc, the menu entry,
                          the icons byte for byte); the user install above is not changed by it"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the shared library)
from nfua_common import apps, installer  # noqa: E402

NAME = "nfua-calc"
HOME = os.path.expanduser("~")
BIN_DIR = os.path.join(HOME, ".local", "bin")
BIN = os.path.join(BIN_DIR, NAME)
APPS_DIR = os.path.join(HOME, ".local", "share", "applications")
DESKTOP = os.path.join(APPS_DIR, NAME + ".desktop")
ICONS = os.path.join(HOME, ".local", "share", "icons", "hicolor")
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


def old_names():
    """The command names before the rename (the shell's transition table)."""
    return apps.names(NAME, "command")[1:]


def icon_files(name=NAME):
    return [os.path.join(ICONS, "%dx%d" % (s, s), "apps", name + ".png") for s in SIZES]


def old_links():
    return [os.path.join(BIN_DIR, o) for o in old_names()]


def old_files():
    """The old menu entry and icons (this app's own files of the old name)."""
    out = []
    for o in old_names():
        out.append(os.path.join(APPS_DIR, o + ".desktop"))
        out += icon_files(o)
    return out


def refresh_caches():
    for cmd in (["gtk-update-icon-cache", "-f", "-t", ICONS],
                ["update-desktop-database", APPS_DIR]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def remove(paths):
    for p in paths:
        if os.path.lexists(p):
            os.unlink(p)
            print("removed", p)


def status():
    files = [BIN, DESKTOP] + icon_files()
    links = {p: os.readlink(p) for p in old_links() if os.path.islink(p)}   # leftovers only, informational
    return {"installed": all(os.path.exists(p) for p in files), "missing": [p for p in files if not os.path.exists(p)],
            "old_links": links, "old_files_left": [p for p in old_files() if os.path.lexists(p)]}


# ---- the package (NFUA OS M3; contract K1) -------------------------------------------------------
SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def menu_keys(command):
    """The package's menu entry: the same keys as the user install's file, Exec = the /usr/bin wrapper."""
    return dict(Name="Calculator", GenericName="Calculator",
                Comment="Calculator: Standard, Scientific, Programmer, Currency and unit Converter",
                Exec=command, Icon=NAME, Terminal=False, Categories="Utility;Calculator;", StartupWMClass=NAME,
                Keywords="calculator;calc;programmer;hex;converter;units;")


def normalise_modes(st):
    """Executable exactly when the file starts with #! (lintian: no exec bit without one, none missing)."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR, nothing in a home folder."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(NAME, script="run.py")
    st.desktop_entry(NAME, actions={"programmer": {"Name": "Programmer", "Exec": NAME + " --mode programmer"}},
                     **menu_keys(NAME))
    import appicon
    have = appicon.files()
    for s in SIZES:
        st.icon_file(NAME, s, have[s])
    return 0


def main():
    if "--system" in sys.argv[1:]:      # the package's staging: before every user-install step
        return installer.main_flags(sys.argv[1:], None, None, system=system, app=NAME)
    if "--status" in sys.argv:
        st = status()
        print(json.dumps(st, indent=1))
        return 0 if st["installed"] else 1
    if "--undo" in sys.argv:
        remove([BIN, DESKTOP] + icon_files()
               + [p for p in old_links() if os.path.islink(p) and os.readlink(p) == NAME])
        refresh_caches()
        return 0
    os.makedirs(BIN_DIR, exist_ok=True)
    os.makedirs(APPS_DIR, exist_ok=True)
    lib = os.environ.get("NFUA_COMMON")
    env = "NFUA_COMMON=%s " % lib if lib else ""
    with open(BIN, "w") as f:
        f.write('#!/bin/sh\nexec env %s/usr/bin/python3 "%s/run.py" "$@"\n' % (env, HERE))
    os.chmod(BIN, 0o755)
    remove(old_files())
    with open(DESKTOP, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Calculator\nGenericName=Calculator\n"
                "Comment=Calculator: Standard, Scientific, Programmer, Currency and unit Converter\n"
                "Exec=%s\nIcon=%s\nTerminal=false\nCategories=Utility;Calculator;\n"
                "StartupWMClass=%s\nKeywords=calculator;calc;programmer;hex;converter;units;\n"
                "Actions=programmer;\n\n[Desktop Action programmer]\nName=Programmer\n"
                "Exec=%s --mode programmer\n" % (NAME, NAME, NAME, NAME))
    # icon: the user's set picture carried in icons/app (slot calc.app), byte for byte
    import shutil
    import appicon
    have = appicon.files()
    for s, path in zip(SIZES, icon_files()):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(have[s], path)
    refresh_caches()
    print("installed", BIN, DESKTOP, *icon_files(), sep="\n  ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
