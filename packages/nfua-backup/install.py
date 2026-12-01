#!/usr/bin/env python3
"""Install Backup and Restore for this user (no root part): the launcher ~/.local/bin/nfua-backup,
the menu entry ~/.local/share/applications/nfua-backup.desktop and its icon (the slot backup.app,
drawn now). The schedule's timer is NOT installed here: the user switches it on in the window.
`install.py --status`, `install.py --undo` (exact: what was there before comes back; a timer the
user switched on is switched off and removed first).

    install.py --system --destdir DIR
        NFUA OS packaging (contract K1): the package nfua-backup under DIR and nothing else (code in
        /usr/lib/nfua/nfua-backup, /usr/bin/nfua-backup, the menu entry, the icon sizes drawn off
        screen); no timer (the user switches the schedule on in the window), no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_backup import wire  # noqa: E402,F401
from nfua_backup import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: png bytes}: the slot backup.app drawn now (offscreen), for the user install and the package."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_backup.ui import app as appmod, look
    look.use("light")
    out = {}
    for z in SIZES:
        pm = appmod.slot_pixmap("backup.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=DISPLAY_NAME, GenericName="Backup",
                Comment="Back up files and settings to a drive or folder, restore them by date",
                Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["System", "Archiving", "Qt"],
                Keywords=["backup", "restore", "history", "versions", "snapshot", "copy", "drive", "usb"])


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, data in icons().items():
        i.icon_bytes(APP, z, data)
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    i.finish()
    return True


def undo():
    from nfua_backup import safety, schedule
    if schedule.installed() and not safety.gate():
        schedule.sync({"schedule": "off"})
    return ins().undo()


def status():
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir: static user units (disabled), no home folder, nothing started."""
    from nfua_backup import schedule
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    for z, data in sorted(icons().items()):
        st.icon_bytes(APP, z, data)
    st.desktop_entry(APP, **menu_keys(APP))
    svc_text, tmr_text = schedule.static_texts()
    st.user_unit(APP + ".service", svc_text)
    st.user_unit(APP + ".timer", tmr_text)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
