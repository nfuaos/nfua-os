#!/usr/bin/env python3
"""Install Phone Link for this user (no root part):
  ~/.local/bin/nfua-phonelink                         the launcher
  ~/.local/share/applications/nfua-phonelink.desktop  the menu entry (window)
  ~/.config/autostart/nfua-phonelink-daemon.desktop   at sign-in: `nfua-phonelink --start` (the
                                                      daemon as the user unit nfua-phonelink)
  the icon (slot phonelink.app, drawn now)
`install.py --status`, `install.py --undo` (exact: what was there before comes back).
`install.py --system --destdir DIR`: stage the NFUA OS package layout under DIR (contract K1).
Nothing is started here; the coordinator starts the daemon after installing."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_phonelink import wire  # noqa: E402,F401
from nfua_phonelink import APP, COMMAND, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
SYSTEM_SKIP = ("shots", "build", "./install.py")


def ins():
    return installer.Installer(COMMAND, here=HERE,
                               state_file=os.path.join(paths.config_dir(APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def _render_app_icons():
    """Render phonelink.app hicolor PNG bytes offscreen without writing to HOME."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_phonelink.ui import look, window
    look.use("light")
    out = []
    for z in SIZES:
        pm = window.slot_pixmap("phonelink.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out.append((z, widgets.png_bytes(pm, z)))
    del qa
    return out


def _desktop_meta(cmd):
    return dict(
        Name=DISPLAY_NAME,
        GenericName="Phone link",
        Comment="Your phone's notifications, files, links and clipboard on this PC",
        Exec=cmd,
        Icon=COMMAND,
        Terminal=False,
        StartupWMClass=COMMAND,
        Categories=["Network", "Utility", "Qt"],
        Keywords=["phone", "tablet", "notifications", "files", "clipboard", "find my phone",
                  "pair", "share"],
    )


def _autostart_meta(cmd):
    return dict(
        Name=DISPLAY_NAME,
        Comment="Phone Link in the background",
        Exec=cmd + " --start",
        Icon=COMMAND,
    )


def install():
    i = ins()
    i.launcher(COMMAND, argv())
    for z, data in _render_app_icons():
        i.icon_bytes(COMMAND, z, data)
    i.desktop_entry(COMMAND, **_desktop_meta(i.bin(COMMAND)))
    i.autostart(COMMAND + "-daemon", **_autostart_meta(i.bin(COMMAND)))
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


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1):
    stage the distro package layout under DIR only (nothing in HOME or real root)."""
    st.code(extra_skip=SYSTEM_SKIP)
    st.launcher(COMMAND, script="run.py")
    for z, data in _render_app_icons():
        st.icon_bytes(COMMAND, z, data)
    st.desktop_entry(COMMAND, **_desktop_meta(COMMAND))
    st.autostart(COMMAND + "-daemon", **_autostart_meta(COMMAND))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=COMMAND))
