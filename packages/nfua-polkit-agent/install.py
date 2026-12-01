#!/usr/bin/env python3
"""Install NFUA OS Polkit Authentication Agent (`nfua-polkit-agent`).

    install.py                       user-space install (~/.local/bin, autostart, icons)
    install.py --install             same as bare install.py
    install.py --undo                remove user-space files written by install.py
    install.py --status              print install state JSON
    install.py --system --destdir DIR
                                     contract K1 staged system layout under DIR
"""
import json
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_polkit_agent import wire  # noqa: E402,F401
from nfua_polkit_agent import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import automation, installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
SVG_PATH = os.path.join(HERE, "assets", "nfua-polkit-agent.svg")
AUTOSTART_COMMENT = "Native NFUA OS authentication agent (idle until authorization is requested)"
OLD_AGENT_NAME = "polkit-mate-authentication-agent-1"
# Hide mate-polkit inside NFUA sessions so two Polkit agents never race, while keeping
# mate-polkit installed for plain fallback sessions or if nfua-polkit-agent is removed.
OLD_AGENT_AUTOSTART = "/etc/xdg/xdg-nfua/autostart/%s.desktop" % OLD_AGENT_NAME
OLD_AGENT_HIDE = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=PolicyKit Authentication Agent\n"
    "Hidden=true\n"
    "OnlyShowIn=XFCE;\n"
)


def ins():
    return installer.Installer(
        APP,
        here=HERE,
        state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"),
    )


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icon_sources():
    """Render crisp PNG icons from our owned assets/nfua-polkit-agent.svg offscreen."""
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


def install():
    automation.refuse(APP + " install.py")
    i = ins()
    i.launcher(APP, argv())
    for z, (_kind, data) in icon_sources():
        i.icon_bytes(APP, z, data)
    i.autostart(
        APP,
        Name=DISPLAY_NAME,
        Comment=AUTOSTART_COMMENT,
        Exec="%s --daemon" % i.bin(APP),
        Icon=APP,
    )
    i.write(i.autostart_path(OLD_AGENT_NAME), OLD_AGENT_HIDE)
    i.finish()
    return True


def undo():
    automation.refuse(APP + " install.py")
    return ins().undo()


def status():
    rows = ins().status()
    print(json.dumps({"files": dict(rows), "installed": bool(rows) and all(st == "installed" for _p, st in rows)}, indent=1))
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


SYSTEM_SKIP = ("shots", "tests", "packaging", "build")
SYSTEM_SKIP_FILES = ("install.py", ".git")


def system(st):
    """Contract K1 staged system layout under st.destdir."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    for z, (_kind, data) in icon_sources():
        st.icon_bytes(APP, z, data)
    st.autostart(
        APP,
        Name=DISPLAY_NAME,
        Comment=AUTOSTART_COMMENT,
        Exec="%s --daemon" % APP,
        Icon=APP,
    )
    st.write(OLD_AGENT_AUTOSTART, OLD_AGENT_HIDE)
    return 0


if __name__ == "__main__":
    sys.exit(
        installer.main_flags(
            sys.argv[1:],
            install,
            undo,
            status,
            extra={"--install": install},
            system=system,
            app=APP,
        )
    )
