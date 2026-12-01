#!/usr/bin/env python3
"""Install Sticky Notes for this user (no root part): the launcher ~/.local/bin/nfua-sticky, the
menu entry ~/.local/share/applications/nfua-sticky.desktop (actions: New note, Notes list), its
icon (the slot sticky.app, drawn now) and the sign-in step ~/.config/autostart/nfua-sticky.desktop
(`nfua-sticky --restore`: reopens the notes that were open; starts nothing when none was open and
the tray entry is off). `install.py --status`, `install.py --undo` (exact: what was there before
comes back). The notes themselves are never touched by the installer.

`install.py --system --destdir DIR`: NFUA OS packaging (contract K1): the package's layout under DIR
and nothing else (code in /usr/lib/nfua/nfua-sticky, /usr/bin/nfua-sticky, the menu entry, the icons
drawn off screen, the sign-in step in the NFUA session's autostart folder); no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_sticky import wire  # noqa: E402,F401
from nfua_sticky import APP, DISPLAY_NAME, SHORT  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: PNG bytes} of the slot sticky.app, drawn off screen (the user install and the package)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_sticky.ui import app, look
    out = {}
    for z in SIZES:
        pm = app.slot_pixmap("sticky.app", z, look.NOTE_DARK["yellow"][0])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu(command):
    """(actions, keys) of the menu entry for COMMAND (the user's ~/.local/bin path or the package's command)."""
    acts = {"new-note": {"Name": "New note", "Exec": "%s --new" % command},
            "notes-list": {"Name": "Notes list", "Exec": "%s --notes" % command}}
    return acts, dict(Name=DISPLAY_NAME, GenericName="Quick notes", Comment="Small quick notes on the desktop",
                      Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                      Categories=["Utility", "Qt"], Keywords=["note", "notes", "sticky", "memo", "reminder", "jot"])


def signin(command):
    """The sign-in step's keys: reopen the notes that were open."""
    return dict(Name=DISPLAY_NAME, Exec="%s --restore" % command, Comment="Brings back the notes that were open")


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, data in icons().items():
        i.icon_bytes(APP, z, data)
    acts, keys = menu(i.bin(APP))
    i.desktop_entry(APP, actions=acts, **keys)
    i.autostart(APP, **signin(i.bin(APP)))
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
    """`install.py --system --destdir DIR`: the package's layout under DIR, nothing in a home folder. The
    sign-in step goes to the NFUA session's autostart folder (/etc/xdg/xdg-nfua/autostart)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(APP, script="run.py")
    acts, keys = menu(APP)
    st.desktop_entry(APP, actions=acts, **keys)
    for z, data in sorted(icons().items()):
        st.icon_bytes(APP, z, data)
    st.autostart(APP, **signin(APP))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
