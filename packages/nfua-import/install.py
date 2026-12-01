#!/usr/bin/env python3
"""Install Import photos and videos for this user (no root part): the launcher
~/.local/bin/nfua-import, the menu entry ~/.local/share/applications/nfua-import.desktop (also
offered for camera folders, x-content/image-dcf) and its icon (the slot import.app, drawn now).
`install.py --status`, `install.py --undo` (exact: what was there before comes back).

`install.py --system --destdir DIR`: NFUA OS packaging (contract K1): the package's layout under DIR
and nothing else (code in /usr/lib/nfua/nfua-import, /usr/bin/nfua-import, the menu entry, the icons
drawn off screen); no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_import import wire  # noqa: E402,F401
from nfua_import import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: PNG bytes} of the slot import.app, drawn off screen (the user install and the package)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_import.ui import app as appmod, look
    look.use("light")
    out = {}
    for z in SIZES:
        pm = appmod.slot_pixmap("import.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=DISPLAY_NAME, GenericName="Photo import",
                Comment="Copy new photos and videos from a phone, camera or memory card into Pictures and Videos",
                Exec=command + " %u", Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["Graphics", "Photography", "Qt"], MimeType=["x-content/image-dcf"],
                Keywords=["import", "photos", "pictures", "videos", "phone", "iphone", "android", "camera",
                          "memory card", "mtp"])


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


# ---- the package (NFUA OS M3; contract K1) -------------------------------------------------------
SYSTEM_SKIP = ("shots", "tests", "packaging", "dev")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def normalise_modes(st):
    """Executable exactly when the file starts with #! (lintian: no exec bit without one, none missing)."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR, nothing in a home folder."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(APP, script="run.py")
    # NFUA OS (M3 W-DEFAULTS): no menu entry of its own; Welcome's extras step and Settings open it, and
    # camera folders still offer it (MimeType). The user install keeps its visible System menu entry.
    st.desktop_entry(APP, NoDisplay=True, **menu_keys(APP))
    for z, data in sorted(icons().items()):
        st.icon_bytes(APP, z, data)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
