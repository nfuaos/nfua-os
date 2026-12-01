#!/usr/bin/env python3
"""Install the "Notification Area Icons" window, and set up xfce4-panel's tray (the taskbar's undo path).

    install.py --files          launcher (start menu) and the command ~/.local/bin/nfua-tray
    install.py --remove-files   remove them
    install.py --undo-rename    restore the former launcher, command, and settings folder name
    (--files also migrates any legacy settings folder to ~/.config/nfua/tray once, renaming the
    old one <legacy>.migrated-<date>)
    install.py --panel          only for xfce4-panel (not needed with nfua-taskbar, which keeps its
                                own tray layout): every known app icon goes to the overflow and
                                hide-new-items is turned on, live through xfconf
    install.py --undo           put xfce4-panel's tray back as it was before --panel
    install.py --dry-run --panel   print what --panel would do
"""
# Packaging (NFUA OS M3, contract K1; kept out of the text above, which install.py with no argument prints):
#   install.py --system --destdir DIR   the package's files under DIR only (nothing below changes):
#       /usr/lib/nfua/nfua-tray/        the window (no tests, backup, xfce/ panel style, packaging, *.md,
#                                       install.py)
#       /usr/bin/nfua-tray              runs run.py
#       /usr/share/applications/nfua-tray.desktop   "Notification Area Icons" (Settings)
#   The settings folder is made by the window at its first start; nothing of a home folder is touched.

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# ------------------------------------------------------------------ packaging (install.py --system --destdir DIR)
APP = "nfua-tray"
ICON_DIR = os.path.join(HERE, "icons")
APP_SVG = os.path.join(ICON_DIR, "nfua-tray.svg")
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
# not shipped: tests, old backups, xfce4-panel's spacing style (only --panel uses it), the packaging
# folder, this user installer, a git worktree's .git file
STAGE_SKIP = ("backup", "xfce", "packaging", "shots", "./install.py", "./.git")   # shots: look-test pictures (git-ignored)


def _library():
    """The shared library for the staging step (the library's wire template order: $NFUA_COMMON, the
    nfua-common folder beside this one, else the installed one); no toolkit is imported."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(os.path.realpath(HERE)), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            return


def icon_paths():
    """Return [(size, path)] for the bundled multi-size transparent RGBA PNG icons."""
    out = []
    for z in SIZES:
        p = os.path.join(ICON_DIR, "%s-%d.png" % (APP, z))
        if not os.path.isfile(p):
            raise FileNotFoundError("Missing bundled icon asset: %s" % p)
        out.append((z, p))
    return out


def system(st):
    """The package's files under st.destdir (nfua_common.installer.Stage); the user install below is
    not touched."""
    st.code(extra_skip=STAGE_SKIP)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, Name="Notification Area Icons", GenericName="Select which icons appear on the taskbar",
                     Comment="Choose which tray icons show on the taskbar and which go to the overflow",
                     Exec=APP, Icon=APP, Categories="Settings;DesktopSettings;",
                     Keywords="tray;systray;notification area;icons;taskbar;overflow;", StartupWMClass=APP)
    for z, path in icon_paths():
        st.icon_file(APP, z, path)
    if os.path.isfile(APP_SVG):
        st.icon_file(APP, "scalable", APP_SVG)
    return 0


def _no_user_action():
    print("install.py: --system goes with --destdir DIR", file=sys.stderr)
    return 2


if __name__ == "__main__" and "--system" in sys.argv[1:]:
    # before the toolkit import and every user-install step
    _library()
    from nfua_common import installer
    sys.exit(installer.main_flags(sys.argv[1:], _no_user_action, _no_user_action, system=system, app=APP))

import traycore  # noqa: E402
from nfua_common import apps as _apps  # noqa: E402

HOME = os.path.expanduser("~")
DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
APPS = os.path.join(DATA_HOME, "applications")
HICOLOR = os.path.join(DATA_HOME, "icons", "hicolor")
BIN = os.path.join(HOME, ".local/bin")

LAUNCHER = """[Desktop Entry]
Type=Application
Name=Notification Area Icons
GenericName=Select which icons appear on the taskbar
Comment=Choose which tray icons show on the taskbar and which go to the overflow
Exec={bin}
Icon={icon}
Categories=Settings;DesktopSettings;
Keywords=tray;systray;notification area;icons;taskbar;overflow;
StartupWMClass=nfua-tray
"""


def _refuse_agent():
    _library()
    from nfua_common import automation
    automation.refuse("nfua-tray install.py")


def _write_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _install_hicolor():
    for z, path in icon_paths():
        with open(path, "rb") as f:
            _write_atomic(os.path.join(HICOLOR, "%dx%d" % (z, z), "apps", APP + ".png"), f.read())
    if os.path.isfile(APP_SVG):
        with open(APP_SVG, "rb") as f:
            _write_atomic(os.path.join(HICOLOR, "scalable", "apps", APP + ".svg"), f.read())


def _remove_hicolor():
    for z in SIZES + (96,):
        p = os.path.join(HICOLOR, "%dx%d" % (z, z), "apps", APP + ".png")
        if os.path.lexists(p):
            os.unlink(p)
    svg = os.path.join(HICOLOR, "scalable", "apps", APP + ".svg")
    if os.path.lexists(svg):
        os.unlink(svg)


# ------------------------------------------------------------------ files
# the names: nfua-tray; any former command/launcher/config names come from the transition table
# (nfua_common.apps) when present, so --undo-rename / --files keeps working during transition.
_OLD_NAME = traycore._OLD_NAMES[0] if traycore._OLD_NAMES else ""
NEW_CMD = os.path.join(BIN, "nfua-tray")
OLD_CMD = os.path.join(BIN, _OLD_NAME) if _OLD_NAME else ""
NEW_DESKTOP = os.path.join(APPS, "nfua-tray.desktop")
OLD_DESKTOP = os.path.join(APPS, _OLD_NAME + ".desktop") if _OLD_NAME else ""


def _link(path):
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    os.symlink(os.path.join(HERE, "run.py"), path)


def move_folder():
    """The settings folder: ~/.config/<old name> is copied to ~/.config/nfua/tray once (traycore,
    byte for byte), then renamed <old>.migrated-<date> (never deleted). No link stays under the
    old name: no program outside this folder reads it. --undo-rename puts it back."""
    r = traycore.migrate_folder()
    if r.get("done"):
        print("settings: %s -> %s" % (r["old"], r["new"]))
    old = traycore.OLD_CONF_DIR
    if old and os.path.isdir(old) and not os.path.islink(old) and traycore.migrated_ok():
        base = "%s.migrated-%s" % (old, time.strftime("%Y%m%d"))
        dest, n = base, 1
        while os.path.lexists(dest):
            n += 1
            dest = "%s-%d" % (base, n)
        os.rename(old, dest)
        print("settings: the old folder is now %s" % dest)


def folder_back():
    """--undo-rename: the newest <old>.migrated-<date> back under the old name, with today's files."""
    old = traycore.OLD_CONF_DIR
    if not old:
        return
    import glob
    moved = sorted(glob.glob(glob.escape(old) + ".migrated-*"), key=os.path.getmtime)
    if moved and not os.path.lexists(old):
        os.rename(moved[-1], old)
        print("settings: back in %s" % old)
    if os.path.isdir(old) and os.path.isdir(traycore.CONF_DIR) and not traycore._OWN_DIR:
        from nfua_common import paths
        for name in os.listdir(traycore.CONF_DIR):
            if name == paths.MARK:
                continue
            src, dst = os.path.join(traycore.CONF_DIR, name), os.path.join(old, name)
            if os.path.isdir(src) and not os.path.islink(src):
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst, follow_symlinks=False)


def install_files():
    _refuse_agent()
    move_folder()
    os.makedirs(APPS, exist_ok=True)
    os.makedirs(BIN, exist_ok=True)
    _link(NEW_CMD)
    _install_hicolor()
    with open(NEW_DESKTOP, "w") as f:
        f.write(LAUNCHER.format(bin=NEW_CMD, icon=APP))
    if OLD_DESKTOP and os.path.isfile(OLD_DESKTOP):
        os.unlink(OLD_DESKTOP)
    print("files installed: launcher nfua-tray.desktop, ~/.local/bin/nfua-tray")


def undo_rename():
    _refuse_agent()
    if not _OLD_NAME:
        return
    folder_back()
    os.makedirs(APPS, exist_ok=True)
    os.makedirs(BIN, exist_ok=True)
    _link(OLD_CMD)
    _remove_hicolor()
    with open(OLD_DESKTOP, "w") as f:
        f.write(LAUNCHER.format(bin=OLD_CMD, icon="preferences-desktop-notification"))
    for p in (NEW_DESKTOP, NEW_CMD):
        if os.path.islink(p) or os.path.isfile(p):
            os.unlink(p)
    print("names as before the rename: %s.desktop, ~/.local/bin/%s" % (_OLD_NAME, _OLD_NAME))


def remove_files():
    _refuse_agent()
    folder_back()
    _remove_hicolor()
    for p in (NEW_DESKTOP, NEW_CMD, OLD_DESKTOP, OLD_CMD):
        if p and (os.path.islink(p) or os.path.isfile(p)):
            os.unlink(p)
    print("files removed")


# ------------------------------------------------------------------ xfce4-panel
XFCE_STATE = os.path.join(traycore.CONF_DIR, "install-xfce.json")
XFCE_XML = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"),
                        "xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml")
XFCE_KEYS = {"hide-new-items": "b", "hidden-items": "as", "hidden-legacy-items": "as",
             "known-items": "as", "known-legacy-items": "as",
             "square-icons": "b", "single-row": "b", "icon-size": "i"}
# icons that stay on the taskbar: the Event Viewer watcher only shows up when something is wrong
XFCE_KEEP_SHOWN = ["legacy:watcher.py"] + [n + "-watcher" for n in _apps.names("nfua-eventviewer", "folder")] + ["watcher.py"]


def panel(dry=False):
    """Compact layout on xfce4-panel's own tray: every known app icon to the overflow, new icons
    hidden from now on.  Live (xfconf), no panel reload.  Old values saved for --undo."""
    import xfcetray
    st = xfcetray.state()
    base = f"/plugins/plugin-{st['tray']}"
    allp = xfcetray.get_all(base)
    saved = {"tray": st["tray"], "values": {k: allp.get(f"{base}/{k}") for k in XFCE_KEYS}}
    keep = [x for x in st["known"] if x in XFCE_KEEP_SHOWN]
    hidden = [x for x in st["known"] if x not in keep]
    print("XFCE tray plugin-%d: hide-new-items %s -> True" % (st["tray"], st["hideNew"]))
    print("  overflow:", ", ".join(hidden) or "-")
    print("  taskbar :", ", ".join(keep) or "-")
    if dry:
        return
    _refuse_agent()
    if os.path.exists(XFCE_STATE):
        raise SystemExit("already applied (install-xfce.json exists); run --undo first")
    os.makedirs(os.path.join(HERE, "backup"), exist_ok=True)
    b = os.path.join(HERE, "backup", "xfce4-panel.xml." + time.strftime("%Y%m%d-%H%M%S") + ".bak")
    shutil.copy2(XFCE_XML, b)
    saved["backup"] = b
    saved["time"] = int(time.time())
    os.makedirs(traycore.CONF_DIR, exist_ok=True)
    with open(XFCE_STATE, "w") as f:
        json.dump(saved, f, indent=1)
    xfcetray.write(st, hidden=hidden, hideNew=True)
    # Compact spacing: one row of 24 px icons, no square slots (square slots = panel height apart)
    xfcetray.set_prop(f"{base}/square-icons", False, "b")
    xfcetray.set_prop(f"{base}/single-row", True, "b")
    xfcetray.set_prop(f"{base}/icon-size", 24, "i")
    print("XFCE tray changed live; backup:", b)


def undo():
    _refuse_agent()
    import xfcetray
    if not os.path.exists(XFCE_STATE):
        print("nothing to undo on XFCE (install-xfce.json missing)")
        return
    with open(XFCE_STATE) as f:
        saved = json.load(f)
    base = f"/plugins/plugin-{saved['tray']}"
    for k, vt in XFCE_KEYS.items():
        v = saved["values"].get(k)
        if v is None or v == []:
            xfcetray.reset(f"{base}/{k}")
        else:
            xfcetray.set_prop(f"{base}/{k}", v, vt)
    os.rename(XFCE_STATE, XFCE_STATE + ".undone-" + time.strftime("%Y%m%d-%H%M%S"))
    print("XFCE tray restored (live)")


def main():
    a = sys.argv[1:]
    if "--undo" in a:
        undo()
    if "--files" in a:
        install_files()
    if "--remove-files" in a:
        remove_files()
    if "--undo-rename" in a:
        undo_rename()
    if "--panel" in a:
        panel(dry="--dry-run" in a)
    if not a:
        print(__doc__)


if __name__ == "__main__":
    main()
