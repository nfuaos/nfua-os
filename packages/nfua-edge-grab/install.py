#!/usr/bin/env python3
"""edge-grab's package layout (there is no user-space install: on a development PC the coordinator
links edge-grab-start and copies edge-grab.desktop by hand, README "Fixed unit name").

    install.py --system --destdir DIR
        the package layout for the distro (nfua_common Stage, contract K1), nothing else:
          DIR/usr/lib/nfua/nfua-edge-grab/edge-grab        built here from edge-grab.c (as build.sh does)
          DIR/usr/lib/nfua/nfua-edge-grab/edge-grab-start  the unit starter (fixed user unit nfua-edge-grab)
          DIR/usr/bin/nfua-edge-grab                       wrapper: `nfua-edge-grab --start|--restart|--stop|--status`
          DIR/etc/xdg/xdg-nfua/autostart/nfua-edge-grab.desktop   `nfua-edge-grab --start`, OnlyShowIn=XFCE;
        No home folder, no xfconf, nothing started. The tracked binary `edge-grab` of this folder is
        never shipped (the package builds its own).

Any other use prints this text and exits 2 (nothing is changed).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-edge-grab"
SOURCES = ["edge-grab.c"]                                   # + xwait.h (included)
CFLAGS = ("-O2", "-Wall", "-Wextra")
LIBS = ("-lX11", "-lXi", "-lXrandr", "-lXfixes")            # the same as build.sh


def _library():
    """nfua_common: $NFUA_COMMON, the library repo next to this one, or installed."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isdir(os.path.join(d, "nfua_common")):
            sys.path.insert(0, d)
            break


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package nfua-edge-grab."""
    app = st.app_dir()
    st.cc(app + "/edge-grab", SOURCES, cflags=CFLAGS, libs=LIBS)
    st.file(app + "/edge-grab-start", os.path.join(HERE, "edge-grab-start"), 0o755)
    st.file(app + "/LICENSE", os.path.join(HERE, "LICENSE"))
    st.launcher(APP, script="edge-grab-start")
    st.autostart(APP, Name="Window edge resize and snapping",
                 Comment="Resize zone outside window borders, vertical maximize and Snap Assist reports",
                 Exec=APP + " --start")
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
