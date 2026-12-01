#!/usr/bin/env python3
"""Install Welcome for this user (no root part): the launcher ~/.local/bin/nfua-welcome, the menu
entry ~/.local/share/applications/nfua-welcome.desktop and its icon (slot welcome.app), and the
autostart entry ~/.config/autostart/nfua-welcome.desktop that runs `nfua-welcome --first-sign-in`
(exits at once once this user was welcomed).

On a desktop that is already set up (any other folder in ~/.config/nfua) the marker is written
now, so installing Welcome never pops it up there. `install.py --status`, `install.py --undo`
(exact; the marker is the user's own state and stays: `nfua-welcome --reset` removes it).

Packaging (the distro): `install.py --system --destdir DIR` stages the package under DIR only: the
code in /usr/lib/nfua/nfua-welcome, /usr/bin/nfua-welcome, the menu entry, its icon (drawn from the
slot as above) and the NFUA session's autostart entry `nfua-welcome --first-sign-in`. No marker
step: on an installed system every new account sees Welcome once; the live session never does."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_welcome import wire  # noqa: E402,F401
from nfua_welcome import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


ENTRY = dict(Name=DISPLAY_NAME, GenericName="First setup",
             Comment="Set up the keyboard, the look and optional components",
             Icon=APP, Terminal=False, StartupWMClass=APP, Categories=["System", "Settings", "Qt"],
             Keywords=["welcome", "setup", "first", "keyboard", "layout", "theme", "accent", "components"])


def icons():
    """{size: PNG bytes} of the app icon, drawn from its slot (welcome.app) as the window does."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_welcome.ui import app as appmod, look
    look.use("light")
    out = {}
    for z in SIZES:
        pm = appmod.slot_pixmap("welcome.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def system(st):
    """The package's files under st.destdir only (contract K1). Drawing the icon starts an offscreen
    Qt, so its caches go to the stage's scratch folder, never to a home folder."""
    scratch = st.scratch("home")
    os.environ.update(HOME=scratch, XDG_CACHE_HOME=os.path.join(scratch, ".cache"),
                      XDG_CONFIG_HOME=os.path.join(scratch, ".config"),
                      XDG_DATA_HOME=os.path.join(scratch, ".local", "share"),
                      XDG_RUNTIME_DIR=st.scratch("runtime"))
    os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o700)
    st.code(extra_skip=("shots", "packaging"), skip_globs=installer.CODE_SKIP_GLOBS + ("install.py", ".git"))
    st.launcher(APP)
    st.desktop_entry(APP, Exec=APP, **ENTRY)
    drawn = icons()
    if sorted(drawn) != sorted(SIZES):
        raise SystemExit("nfua-welcome install --system: the icon could not be drawn at %s"
                         % sorted(set(SIZES) - set(drawn)))
    for z in SIZES:
        st.icon_bytes(APP, z, drawn[z])
    st.autostart(APP, Type="Application", Name="%s (first sign-in)" % DISPLAY_NAME, Exec="%s --first-sign-in" % APP)
    return 0


def install():
    from nfua_welcome import marker
    have = marker.existing_setup()
    i = ins()
    i.launcher(APP, argv())
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_welcome.ui import app as appmod, look
    look.use("light")
    for z in SIZES:
        pm = appmod.slot_pixmap("welcome.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            i.icon_bytes(APP, z, widgets.png_bytes(pm, z))
    del qa
    i.desktop_entry(APP, Name=DISPLAY_NAME, GenericName="First setup",
                    Comment="Set up the keyboard, the look and optional components",
                    Exec=i.bin(APP), Icon=APP, Terminal=False, StartupWMClass=APP,
                    Categories=["System", "Settings", "Qt"],
                    Keywords=["welcome", "setup", "first", "keyboard", "layout", "theme", "accent", "components"])
    i.autostart(APP, Type="Application", Name="%s (first sign-in)" % DISPLAY_NAME,
                Exec="%s --first-sign-in" % i.bin(APP))
    if have and not marker.exists():
        marker.write("installed", {"existing": have[:8]})
        print("this desktop is already set up (%d NFUA settings folders): Welcome will not pop up; "
              "`nfua-welcome --reset` shows it at the next sign-in" % len(have))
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
    from nfua_welcome import marker
    m = marker.read()
    print("marker     %s" % (m["how"] if m else "none (Welcome shows at the next sign-in)"))
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
