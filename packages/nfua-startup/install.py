#!/usr/bin/env python3
"""NFUA Startup's package layout (the user install of a development PC is install.sh, unchanged).

    install.py --system --destdir DIR
        the package layout for the distro (nfua_common Stage, contract K1), nothing else:
          DIR/usr/lib/nfua/nfua-startup/                 the code (no tests, docs, installers, packaging)
          DIR/usr/bin/nfua-startup                        wrapper: exec python3 .../run.py
          DIR/usr/share/applications/nfua-startup.desktop the menu entry (the keys install.sh writes)
          DIR/usr/share/icons/hicolor/<z>x<z>/apps/nfua-startup.png   the set picture, byte for byte
          DIR/etc/xdg/xdg-nfua/autostart/nfua-startup-check.desktop   the login check
                                                          (`nfua-startup --check`), OnlyShowIn=XFCE;
        No home folder, no xfconf, nothing started. The old-name alias (autorunstuner) is a
        development PC's compatibility name and is not shipped.

Any other use prints this text and exits 2 (nothing is changed): the user install is install.sh.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-startup"
SIZES = (16, 24, 32, 48, 64, 96, 128, 192, 256)        # as install.sh (the set has no 22)
SYSTEM_SKIP = ("tests", "packaging", "shots", "icons/app-taskbar")   # the last: the taskbar's reference copy
SYSTEM_SKIP_FILES = ("install.py", "install.sh", ".git")   # the installers; a worktree's link file


def menu_keys(command):
    """The menu entry's keys (install.sh writes the same lines, with its own Exec)."""
    return dict(Name="NFUA Startup", GenericName="Startup items",
                Comment="Switch the custom things that start at login on and off",
                Exec=command, Icon=APP, Terminal=False, Categories="System;Settings;",
                Keywords="autostart;startup;login;daemon;", StartupWMClass=APP)


def check_keys(command):
    """The login check's autostart keys (install.sh's nfua-startup-check.desktop, with its own Exec)."""
    return dict(Name="NFUA Startup login check",
                Comment="Re-applies the choices saved in NFUA Startup if a project switched an item back; "
                        "records start costs",
                Exec=command + " --check", NoDisplay=True, Terminal=False)


def _library():
    """nfua_common: $NFUA_COMMON, the library repo next to this one (wire.py's order), or installed."""
    sys.path.insert(0, HERE)
    import wire  # noqa: F401


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package nfua-startup."""
    from nfua_common import installer
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for z in SIZES:
        st.icon_file(APP, z, os.path.join(HERE, "icons", "app", "app-startup_%d.png" % z))
    st.autostart(APP + "-check", **check_keys(APP))
    return 0


def no_user_install(*_):
    print(__doc__.strip(), file=sys.stderr)
    return 2


def main(argv):
    if "--system" not in argv:
        return no_user_install()
    _library()
    from nfua_common import installer
    return installer.main_flags(argv, no_user_install, no_user_install, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
