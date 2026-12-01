#!/usr/bin/env python3
"""Install Clock for this user (no root part): the launcher ~/.local/bin/nfua-clock, the menu
entry ~/.local/share/applications/nfua-clock.desktop (actions: one per tab), its icon (the slot
clock.app, drawn now) and the sign-in step ~/.config/autostart/nfua-clock.desktop
(`nfua-clock --resume-saved`: starts the background holder only when a saved timer, focus round
or alarm needs it). `install.py --status`, `install.py --undo` (exact: what was there before
comes back).

`install.py --system --destdir DIR`: NFUA OS packaging (contract K1): the package's layout under DIR
and nothing else (code in /usr/lib/nfua/nfua-clock, /usr/bin/nfua-clock, the menu entry, the icons
drawn off screen, the sign-in step in the NFUA session's autostart folder); no home folder."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_clock import wire  # noqa: E402,F401
from nfua_clock import APP, DISPLAY_NAME, SHORT, TAB_TITLES, TABS  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"))


def argv():
    """The launcher finds the library the way the program does (nfua_clock.wire); only a library
    given by $NFUA_COMMON at install time is written into it."""
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icons():
    """{size: PNG bytes} of the slot clock.app, drawn off screen (the user install and the package)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_clock.ui import look, window
    look.use("light")
    out = {}
    for z in SIZES:
        pm = window.slot_pixmap("clock.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def menu(command):
    """(actions, keys) of the menu entry for COMMAND (the user's ~/.local/bin path or the package's command)."""
    acts = {t: {"Name": TAB_TITLES[t], "Exec": "%s --tab %s" % (command, t)} for t in TABS}
    return acts, dict(Name=DISPLAY_NAME, GenericName="Timers and stopwatch",
                      Comment="Timers, a stopwatch with laps, focus rounds and alarms",
                      Exec=command, Icon=APP, Terminal=False, StartupWMClass=APP,
                      Categories=["Utility", "Clock", "Qt"],
                      Keywords=["timer", "stopwatch", "clock", "alarm", "focus", "countdown", "lap"])


def signin(command):
    """The sign-in step's keys: the holder starts only when a saved timer, focus round or alarm needs it."""
    return dict(Name=DISPLAY_NAME, Exec="%s --resume-saved" % command,
                Comment="Brings back running timers and alarms after sign-in")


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
