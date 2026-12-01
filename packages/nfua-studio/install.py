#!/usr/bin/env python3
"""Install NFUA Studio for this user (no root part): the launcher ~/.local/bin/nfua-studio, the
menu entry ~/.local/share/applications/nfua-studio.desktop and its icon (the slot studio.app,
drawn now). `install.py --status`, `install.py --undo` (exact: what was there before comes back).

    install.py --system --destdir DIR
        NFUA OS packaging (contract K1): the package's layout under DIR and nothing else: the code in
        /usr/lib/nfua/nfua-studio, /usr/bin/nfua-studio, the menu entry, the icon drawn off screen,
        and the fresh-user preset /etc/xdg/nfua/studio/default-preset.json (a conffile: the "NFUA
        default" preset = the look of a new account, the live session's look); no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_studio import wire  # noqa: E402,F401
from nfua_studio import APP, DISPLAY_NAME, SHORT  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: PNG bytes} of the slot studio.app, drawn off screen in the light look's accent."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    from nfua_common.qt import widgets
    from nfua_studio import userlayer
    qa = widgets.offscreen_gui_app()
    from nfua_studio.ui import look
    look.use("light")
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))
    out = {}
    for z in SIZES:
        pm = qassets.pixmap(userlayer.resolve(m, "studio.app", z), z, colour=look.C["accent"])
        if not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=DISPLAY_NAME, GenericName="Personalization",
                Comment="Every icon of the desktop in one place: see where it shows, choose your own",
                Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["Settings", "DesktopSettings", "Qt"],
                Keywords=["icon", "icons", "theme", "personalize", "personalization", "pack", "look"])


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, data in icons().items():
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
    """The package's layout under st.destdir: no home folder, nothing started."""
    import json
    from nfua_studio import presets
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP))
    for z, data in sorted(icons().items()):
        st.icon_bytes(APP, z, data)
    fresh = {"format": presets.FORMAT, "kind": presets.KIND, "name": presets.DEFAULT_NAME, "author": "NFUA OS",
             "parts": presets.fresh_parts()}
    st.system_defaults("default-preset.json", json.dumps(fresh, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
