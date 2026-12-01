#!/usr/bin/env python3
"""Install System Check (`nfua-syscheck`): user launcher, .desktop entry, SVG-rendered icons,
and disabled-by-default systemd user timer. Supports `--status`, `--undo`, and `--system --destdir DIR` (K1)."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_syscheck import APP, CFG_APP, DISPLAY_NAME, watchdog  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
SVG_PATH = os.path.join(HERE, "assets", "nfua-syscheck.svg")


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icon_sources():
    """Render crisp PNG icons from our owned assets/nfua-syscheck.svg offscreen."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtGui import QPixmap
    from nfua_common.qt import svgpaint, widgets

    qa = widgets.offscreen_gui_app()
    with open(SVG_PATH, "rb") as f:
        svg_bytes = f.read()
    out = []
    for z in SIZES:
        img = svgpaint.render(svg_bytes, z)
        if img is None or img.isNull():
            pm = QPixmap(SVG_PATH)
            out.append((z, ("bytes", widgets.png_bytes(pm, z))))
        else:
            out.append((z, ("bytes", widgets.png_bytes(img, z))))
    del qa
    return out


def menu_keys(command):
    return dict(
        Name=DISPLAY_NAME,
        GenericName="System Diagnostics",
        Comment="On-demand system health diagnostics, hardware path latency audit, and safe watchdog",
        Exec=command,
        Icon=APP,
        Terminal=False,
        StartupWMClass=APP,
        Categories=["System", "Utility", "Qt"],
        Keywords=["doctor", "troubleshoot", "repair", "diagnostics", "health", "gpu", "audio", "network"],
    )


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, (_kind, data) in icon_sources():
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


SYSTEM_SKIP = ("shots", "tests", "packaging", "build")
SYSTEM_SKIP_FILES = ("install.py", ".git")


def system(st):
    """Contract K1 staged layout under st.destdir (units staged DISABLED by default)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    for z, (_kind, data) in icon_sources():
        st.icon_bytes(APP, z, data)
    st.desktop_entry(APP, **menu_keys(APP))
    st.user_unit(watchdog.SERVICE_UNIT, watchdog.service_unit_text("/usr/bin/%s --watchdog" % APP))
    st.user_unit(watchdog.TIMER_UNIT, watchdog.timer_unit_text(2))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
