#!/usr/bin/env python3
"""Install the Fonts folder and the Font Viewer.

    install.py            ~/.local/bin/nfua-fontmgr, nfua-fontmgr.desktop ("Fonts", in the
                          Settings menu), nfua-fontview.desktop ("Font Viewer", hidden from menus,
                          MimeType = font files), the icon in each hicolor size. No hotkey, no
                          autostart, not resident. It does NOT change which program opens font
                          files (~/.config/mimeapps.list is the coordinator's).
                          Old names (phase 4 wave 2c): no old command link and no old menu entry is
                          made or rewritten any more; one a previous version made is left alone
                          (the coordinator removes those) and `--status` shows it as "old name".
    install.py --undo     removes exactly what install.py put there (and restores the old files,
                          old-name links of an earlier version included)
    install.py --status   what is installed
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-fontmgr, /usr/bin/nfua-fontmgr, both menu
                          entries, the icons byte for byte); no home folder, no mimeapps
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                # noqa: E402,F401  (finds the library)
from nfua_common import installer          # noqa: E402

APP = "nfua-fontmgr"
VIEWER = "nfua-fontview"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
MIME = ("font/ttf;font/otf;font/collection;font/woff;font/woff2;font/sfnt;application/x-font-ttf;"
        "application/x-font-otf;application/x-font-ttc;application/vnd.ms-opentype;"
        "application/font-woff;application/x-font-woff;")


def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot fontmgr.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def old_name(path):
    """True for a file of an earlier version under an old name (no nfua- prefix)."""
    return not os.path.basename(path).startswith("nfua-")


def menu_keys(command):
    """(Fonts entry, Font Viewer entry) keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    main_keys = dict(Name="Fonts", GenericName="Fonts",
                     Comment="Preview, delete, or show and hide the fonts installed on your computer",
                     Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                     Categories="Settings;DesktopSettings;",
                     Keywords="fonts;font;typeface;fontview;install font;hide font;",
                     StartupWMClass=APP)
    view_keys = dict(Name="Font Viewer", GenericName="Font Viewer",
                     Comment="Show a font file: its name, version and samples at 12 to 72 points",
                     Exec=command + " --view %f", Icon=APP, Terminal=False, StartupNotify=False,
                     NoDisplay=True, MimeType=MIME, Categories="Utility;",
                     Keywords="fontview;font viewer;", StartupWMClass=APP)
    return main_keys, view_keys


def install():
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    main_keys, view_keys = menu_keys(ins.bin(APP))
    ins.desktop_entry(APP, **main_keys)
    ins.desktop_entry(VIEWER, **view_keys)
    for s, path in icons().items():
        ins.icon_file(APP, s, path)
    ins.finish()
    return True


def undo():
    return installer.Installer(APP, here=HERE).undo()


def status():
    ins = installer.Installer(APP, here=HERE)
    files = {}
    for path, state in ins.status():
        if old_name(path):
            state = "old name (%s; not made any more)" % ("moved out" if state == "missing" else "left alone")
        files[path] = state
    print(json.dumps({"files": files}, indent=1))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir: nothing in a home folder; which program opens font files
    (mimeapps) is nfua-session's, the viewer entry only says it can (MimeType=)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    main_keys, view_keys = menu_keys(APP)
    st.desktop_entry(APP, **main_keys)
    st.desktop_entry(VIEWER, **view_keys)
    for s, path in sorted(icons().items()):
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
