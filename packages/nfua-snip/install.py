#!/usr/bin/env python3
"""Snip's icon and menu entry (user space only).

    install.py            the app icon (theme name `snip`, the user's set picture carried in
                          icons/app) in each hicolor size, byte for byte, and the menu entry
                          net.local.snip.desktop naming it (before: the generic applets-screenshooter)
    install.py --undo     puts back exactly what install.py changed (the earlier menu entry too)
    install.py --status   what is installed

Not done here (unchanged, see README "How it runs"): the command link ~/.local/bin/snip, the two
autostart entries (snip --daemon, snip-print-watch) and the Print / Win+Shift+S bindings.

    install.py --system --destdir DIR
                          the package layout for the distro (nfua_common Stage, contract K1; package
                          nfua-snip), nothing else: snip.py + appicon.py + the carried icons in
                          DIR/usr/lib/nfua/nfua-snip, the Print watcher built there from
                          snip-print-watch.c with the packaged command baked in, the command
                          DIR/usr/bin/nfua-snip, the menu entry nfua-snip.desktop, the icon nfua-snip in
                          each hicolor size and the NFUA session's two login entries
                          DIR/etc/xdg/xdg-nfua/autostart/snip-daemon.desktop and snip-print-watch.desktop
                          (the names NFUA Startup knows). Win+Shift+S is a [[hotkey]] row of
                          packaging/package.toml; Print needs no shortcut (the watcher). No home folder.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _library():
    """The shared library: $NFUA_COMMON, else the sibling project folder holding nfua_common."""
    if os.environ.get("NFUA_COMMON"):
        return os.environ["NFUA_COMMON"]
    parent = os.path.dirname(HERE)
    for name in sorted(os.listdir(parent)):
        d = os.path.join(parent, name)
        if not name.endswith("-dev") and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            return d
    return parent


sys.path.insert(0, HERE)
sys.path.insert(0, _library())
from nfua_common import installer  # noqa: E402
import appicon  # noqa: E402

APP = "snip"
ENTRY = "net.local.snip"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


AUTOSTART = "snip-daemon"   # ~/.config/autostart/snip-daemon.desktop (the file name the user knows)


def ins():
    return installer.Installer(APP, here=HERE)


def install():
    i = ins()
    appicon.install(i, APP, SIZES)
    i.desktop_entry(ENTRY, Name="Snip",
                    Comment="Snip a rectangle or the full screen to ~/Desktop/Screenshots and the clipboard",
                    Exec=i.bin(APP), Icon=APP, Categories="Utility;", StartupNotify=False,
                    **{"X-KDE-GlobalAccel-CommandShortcut": True})
    # the resident daemon at login, as the user unit nfua-snip (snip --start-daemon); an entry the
    # user switched off (Hidden=true, NFUA Startup) stays off
    off = {}
    try:
        with open(i.autostart_path(AUTOSTART), encoding="utf-8") as f:
            for ln in f:
                k, _, v = ln.strip().partition("=")
                if k in ("Hidden", "X-GNOME-Autostart-enabled") and v:
                    off[k] = v
    except OSError:
        pass
    i.autostart(AUTOSTART, Name="Screenshot tool (Print, Win+Shift+S)",
                Comment="Keeps the screenshot tool loaded so Print shows the overlay at once",
                Exec=i.bin(APP) + " --start-daemon", Icon=APP, **off)
    i.finish()
    return True


def undo():
    return ins().undo()


def status():
    print(json.dumps({"files": dict(ins().status())}, indent=1))
    return True


PACKAGE = "nfua-snip"                     # the distro package and its command / icon / menu entry name
WATCH = "snip-print-watch"


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package
    nfua-snip. The tracked watcher binary of this folder is not shipped (the package builds its own)."""
    app = st.app_dir()
    st.code(extra_skip=("packaging",),
            skip_globs=installer.CODE_SKIP_GLOBS + (".git", WATCH, WATCH + ".c", "*.bak*"))
    st.cc(app + "/" + WATCH, [WATCH + ".c"], defines={"SNIP_COMMAND": "/usr/bin/" + PACKAGE},
          cflags=("-O2", "-Wall", "-Wno-format-truncation"), libs=("-lX11", "-lXi"))
    st.launcher(PACKAGE, script="snip.py")
    appicon.install(st, PACKAGE, SIZES)
    st.desktop_entry(PACKAGE, Name="Snip",
                     Comment="Snip a rectangle, a window or the full screen to the Screenshots folder and the clipboard",
                     Exec=PACKAGE, Icon=PACKAGE, Categories="Utility;", StartupNotify=False)
    st.autostart(AUTOSTART, Name="Screenshot tool (Print, Win+Shift+S)",
                 Comment="Keeps the screenshot tool loaded so Print shows the overlay at once",
                 Exec=PACKAGE + " --start-daemon", Icon=PACKAGE)
    st.autostart(WATCH, Name="Print key for the screenshot tool",
                 Comment="Starts the screenshot tool on Print, also while a program holds the keyboard",
                 Exec=app + "/" + WATCH, Icon=PACKAGE)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=PACKAGE))
