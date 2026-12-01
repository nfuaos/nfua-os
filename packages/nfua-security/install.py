#!/usr/bin/env python3
"""Install Security for this user (no root part): the launcher ~/.local/bin/nfua-security, the
menu entry ~/.local/share/applications/nfua-security.desktop and its icon (the slot security.app:
the user's picture of each size copied as it is, else drawn now). `install.py --status`, `install.py --undo` (exact: what was there before comes back).
The Control Panel item and the Settings link belong to the Settings app (asked for through the
coordinator), not to this installer.

    install.py --system --destdir DIR
        NFUA OS packaging (contract K1): the package nfua-security under DIR and nothing else (code in
        /usr/lib/nfua/nfua-security, /usr/bin/nfua-security, the menu entry, the icon sizes); no
        home folder, nothing started."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_security import wire  # noqa: E402,F401
from nfua_security import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icon_sources():
    """[(size, ("file", path) | ("bytes", png))]: the user's picture of each size as it is, else the
    slot drawn now (offscreen). The same for the user install and the package."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_security.ui import app as appmod, look
    look.use("light")
    out = []
    for z in SIZES:
        r = appmod.manifest().resolve("security.app", z)
        if r.kind == "file" and r.path.endswith("_%d.png" % z):
            out.append((z, ("file", r.path)))       # the user's picture of that size, byte for byte
            continue
        pm = appmod.slot_pixmap("security.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out.append((z, ("bytes", widgets.png_bytes(pm, z))))
    del qa
    return out


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=DISPLAY_NAME, GenericName="Security overview",
                Comment="See whether this PC is protected and open the app that fixes each part",
                Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["System", "Security", "Qt"],
                Keywords=["security", "protection", "firewall", "updates", "encryption", "secure boot",
                          "antivirus", "virus", "backup", "restore", "firmware", "account", "password"])


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, (kind, data) in icon_sources():
        if kind == "file":
            i.icon_file(APP, z, data)
        else:
            i.icon_bytes(APP, z, data)
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    i.finish()
    return True


def undo():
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
    """The package's layout under st.destdir: no home folder, no migration, nothing started."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    for z, (kind, data) in icon_sources():
        if kind == "file":
            st.icon_file(APP, z, data)
        else:
            st.icon_bytes(APP, z, data)
    st.desktop_entry(APP, **menu_keys(APP))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
