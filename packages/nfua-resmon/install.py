#!/usr/bin/env python3
"""Install Resource Monitor for this user (no root part): the launcher ~/.local/bin/nfua-resmon,
the menu entry ~/.local/share/applications/nfua-resmon.desktop (actions: one per tab) and its
icon (the slot resmon.app, drawn now). `install.py --status`, `install.py --undo` (exact: what
was there before comes back).

`install.py --system --destdir DIR`: NFUA OS packaging (contract K1): the package's layout under DIR
and nothing else (code in /usr/lib/nfua/nfua-resmon, /usr/bin/nfua-resmon, the menu entry with its
tab actions, the icon drawn off screen); no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_resmon import wire  # noqa: E402,F401
from nfua_resmon import APP, DISPLAY_NAME, TAB_TITLES, TABS  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir("resmon"), "install-state.json"))


def argv():
    """The launcher finds the library the way the program does (nfua_resmon.wire); only a library
    given by $NFUA_COMMON at install time is written into it."""
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: PNG bytes} of the slot resmon.app, drawn now off screen (light look, accent colour)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_resmon.ui import app as appmod, look
    look.use("light")
    out = {}
    for z in SIZES:
        pm = appmod.slot_pixmap("resmon.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu_entry(command):
    """(actions, keys) of the menu entry for COMMAND (the user's ~/.local/bin path or the package's command)."""
    acts = {t: {"Name": TAB_TITLES[t], "Exec": "%s --tab %s" % (command, t)} for t in TABS[1:]}
    keys = dict(Name=DISPLAY_NAME, GenericName="Resource monitor",
                Comment="Processor, memory, disk and network use per process, live",
                Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["System", "Monitor", "Qt"],
                Keywords=["resource", "monitor", "cpu", "memory", "disk", "network", "process", "handles",
                          "ports", "performance"])
    return acts, keys


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, data in icons().items():
        i.icon_bytes(APP, z, data)
    acts, keys = menu_entry(i.bin(APP))
    i.desktop_entry(APP, actions=acts, **keys)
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
    """The package's layout under st.destdir: nothing in a home folder."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    for z, data in sorted(icons().items()):
        st.icon_bytes(APP, z, data)
    acts, keys = menu_entry(APP)
    st.desktop_entry(APP, actions=acts, **keys)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
