#!/usr/bin/env python3
"""Install NFUA Overlay for this user (no root part): builds the resident helper
(build/nfua-overlay-x), the launcher ~/.local/bin/nfua-overlay, the menu entry
~/.local/share/applications/nfua-overlay.desktop (actions: Settings, Benchmarks), its icon (slot
overlay.app) and the sign-in step ~/.config/autostart/nfua-overlay.desktop (`nfua-overlay --key-helper`:
the hotkeys over games, the status dot and toasts; it also turns the instant replay on when that
option is set). The hotkeys are raw key events read by the helper, not desktop shortcuts, so
nothing is added to the keyboard settings. `install.py --status`, `install.py --undo` (exact),
`install.py --system --destdir DIR` (contract K1 system staging)."""
import os
import shlex
import subprocess
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_overlay import APP, DISPLAY_NAME, SHORT  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
HELPER_SOURCES = ["src/overlayx.c"]
HELPER_CFLAGS = ("-O2", "-Wall", "-Wextra")
HELPER_LIBS = ("-lX11", "-lXi", "-lXext", "-lXrandr", "-lXft", "-lfontconfig")
SYSTEM_SKIP = ("build", "src", "probes", "shots", "./install.py")


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def build():
    r = subprocess.run(["bash", os.path.join(HERE, "build.sh")], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout + r.stderr, file=sys.stderr)
        return False
    return True


def _render_app_icons():
    """Render overlay.app hicolor PNGs offscreen without writing to HOME."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_overlay.ui import icons, look
    look.use("light")
    out = []
    for z in SIZES:
        pm = icons.slot_pixmap("overlay.app", z, look.C["accent"])
        if pm is not None and not pm.isNull():
            out.append((z, widgets.png_bytes(pm, z)))
    del qa
    return out


def _desktop_meta(cmd):
    acts = {"settings": {"Name": "Settings", "Exec": "%s --settings" % cmd},
            "benchmarks": {"Name": "Benchmarks", "Exec": "%s --benchmarks" % cmd}}
    return dict(actions=acts, Name=DISPLAY_NAME, GenericName="Game recording and overlay",
                Comment="Instant replay, recording, FPS counter and benchmark runs over games",
                Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP,
                Categories=["AudioVideo", "Recorder", "Game", "Qt"],
                Keywords=["replay", "record", "clip", "capture", "fps", "benchmark", "overlay", "game", "screen"])


def install():
    if not build():
        print("%s: the helper did not build (needs the X11 / XInput / Xft development files)" % APP, file=sys.stderr)
        return False
    i = ins()
    i.launcher(APP, argv())
    for z, data in _render_app_icons():
        i.icon_bytes(APP, z, data)
    i.desktop_entry(APP, **_desktop_meta(i.bin(APP)))
    i.autostart(APP, Name=DISPLAY_NAME, Exec="%s --key-helper" % i.bin(APP),
                Comment="Hotkeys over games and the status dot of the overlay")
    i.finish()
    return True


def undo():
    from nfua_overlay import stats
    try:
        stats.remove_block()            # the overlay's lines in MangoHud.conf (the rest of the file stays)
    except OSError:
        pass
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
    xft = subprocess.run(["pkg-config", "--cflags", "xft"], capture_output=True, text=True, env=st.build_env())
    if xft.returncode != 0:
        st._refuse("pkg-config --cflags xft failed: %s" % (xft.stderr.strip() or "exit %d" % xft.returncode))
    st.cc(st.app_dir() + "/nfua-overlay-x", HELPER_SOURCES,
          cflags=HELPER_CFLAGS + tuple(shlex.split(xft.stdout)), libs=HELPER_LIBS)
    st.launcher(APP)
    for z, data in _render_app_icons():
        st.icon_bytes(APP, z, data)
    st.desktop_entry(APP, **_desktop_meta(APP))
    st.autostart(APP, Name=DISPLAY_NAME, Exec="%s --key-helper" % APP,
                 Comment="Hotkeys over games and the status dot of the overlay")
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
