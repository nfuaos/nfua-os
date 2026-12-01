#!/usr/bin/env python3
"""Install Notepad for this user (user space only, no root part): the launcher
~/.local/bin/nfua-notepad, the menu entry ~/.local/share/applications/nfua-notepad.desktop with
its icons (slot notepad.app: the user's "Apps & Admin Tools" picture, carried in icons/app, copied
byte for byte). Legacy command links and desktop files left by earlier builds are untouched.

    install.py            install / update
    install.py --status   what is installed
    install.py --undo     exact undo: what was there before comes back
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-notepad, /usr/bin/nfua-notepad, the menu
                          entry, the icons byte for byte); no home folder
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
import appicon  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

APP = "nfua-notepad"
MIME = ("application/x-zerosize;text/plain;text/x-log;text/markdown;text/x-readme;text/x-nfo;"
        "application/x-wine-extension-ini;text/csv;text/tab-separated-values;application/json;application/xml;"
        "text/xml;application/x-yaml;application/toml;text/x-python;text/x-python3;application/x-shellscript;"
        "text/x-csrc;text/x-chdr;text/x-c++src;text/x-c++hdr;text/x-makefile;text/css;text/javascript;"
        "application/javascript;text/x-patch;text/x-diff;text/x-changelog;text/x-copying;text/x-install;"
        "text/x-authors;application/x-desktop;application/x-subrip;text/x-cmake;text/x-java;text/rust;text/x-go;"
        "application/x-php;text/x-sql;application/sql;text/x-tex;application/x-trash;text/x-systemd-unit;")
SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir("notepad"), "install-state.json"))


def install():
    i = ins()
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "notepad.py")])
    appicon.install(i, APP, SIZES)             # the user's set picture (slot notepad.app), byte for byte
    actions, keys = menu(i.bin(APP))
    i.desktop_entry(APP, actions=actions, **keys)
    i.finish()
    return True


def menu(exe):
    """(actions, keys) of the menu entry for EXE (the user's ~/.local/bin path or the package's command)."""
    return {"new-window": {"Name": "New Window", "Exec": exe}}, dict(
        Name="Notepad", GenericName="Text Editor", Comment="Opens any text file without changing it",
        Exec=exe + " %F", Icon=APP, Terminal=False, StartupNotify=True, StartupWMClass=APP,
        Categories=["Utility", "TextEditor"], Keywords=["text", "editor", "notepad", "txt"], MimeType=MIME)


def undo():
    return ins().undo()


def status():
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


# ---- the package (NFUA OS M3; contract K1) -------------------------------------------------------
SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def normalise_modes(st):
    """Executable exactly when the file starts with #! (lintian: no exec bit without one, none missing)."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR, nothing in a home folder (the
    default-program lines are nfua-session's nfua-mimeapps.list)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(APP, script="notepad.py")
    actions, keys = menu(APP)
    st.desktop_entry(APP, actions=actions, **keys)
    have = appicon.files()
    for z in SIZES:
        st.icon_file(APP, z, have[z])
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
