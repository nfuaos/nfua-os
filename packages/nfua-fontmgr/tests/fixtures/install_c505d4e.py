#!/usr/bin/env python3
"""Install the Fonts folder and the Font Viewer.

    install.py            ~/.local/bin/nfua-fontmgr, nfua-fontmgr.desktop ("Fonts", in the
                          Settings menu), nfua-fontview.desktop ("Font Viewer", hidden from menus,
                          MimeType = font files), the icon in each hicolor size. No hotkey, no
                          autostart, not resident. It does NOT change which program opens font
                          files (~/.config/mimeapps.list is the coordinator's).
                          During the move to the new names (until phase 4 of the rename):
                          the OLD command (`nfua_common.apps`) becomes a link to the new one, and
                          an old menu entry that starts the old command is replaced: the Fonts
                          entry by a hidden one (no double in the menu), the Font Viewer entry by
                          a copy of the new one (the font-file default that names it keeps
                          working). Undo puts all of them back as they were.
    install.py --undo     removes exactly what install.py put there (and restores the old files)
    install.py --status   what is installed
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


def old_commands():
    """The app's old command names (nfua_common.apps; [] when the table is not there)."""
    from nfua_common import apps
    return apps.names(APP, "command")[1:]


def old_entries(ins, olds):
    """[(path, is_viewer)] of the menu entries in ~/.local/share/applications that start an old
    command (found by their Exec line, so no old file name is written here)."""
    bins = {ins.bin(o) for o in olds} | set(olds)
    d = os.path.dirname(ins.applications(APP))
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        p = os.path.join(d, n)
        if not n.endswith(".desktop") or os.path.islink(p) or p in (ins.applications(APP), ins.applications(VIEWER)):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        execs = [line[5:].split() for line in text.splitlines() if line.startswith("Exec=")]
        if any(e and e[0] in bins for e in execs):
            out.append((p, any("--view" in e for e in execs)))
    return out


def install():
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    main_keys = dict(Name="Fonts", GenericName="Fonts",
                     Comment="Preview, delete, or show and hide the fonts installed on your computer",
                     Exec=ins.bin(APP), Icon=APP, Terminal=False, StartupNotify=False,
                     Categories="Settings;DesktopSettings;",
                     Keywords="fonts;font;typeface;fontview;install font;hide font;",
                     StartupWMClass=APP)
    view_keys = dict(Name="Font Viewer", GenericName="Font Viewer",
                     Comment="Show a font file: its name, version and samples at 12 to 72 points",
                     Exec=ins.bin(APP) + " --view %f", Icon=APP, Terminal=False, StartupNotify=False,
                     NoDisplay=True, MimeType=MIME, Categories="Utility;",
                     Keywords="fontview;font viewer;", StartupWMClass=APP)
    ins.desktop_entry(APP, **main_keys)
    ins.desktop_entry(VIEWER, **view_keys)
    for s, path in icons().items():
        ins.icon_file(APP, s, path)
    olds = old_commands()
    for path, viewer in old_entries(ins, olds):
        ins.touched_desktop = True
        ins.write(path, installer.desktop_text(**(view_keys if viewer else dict(main_keys, Hidden=True))))
    for old in olds:
        ins.link(ins.bin(old), ins.bin(APP))
    ins.finish()
    return True


def undo():
    return installer.Installer(APP, here=HERE).undo()


def status():
    ins = installer.Installer(APP, here=HERE)
    print(json.dumps({"files": dict(ins.status())}, indent=1))
    return True


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status))
