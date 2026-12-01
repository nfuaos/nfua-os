#!/usr/bin/env python3
"""Install NFUA Terminal (`nfua-terminal`): user launcher, .desktop entry, SVG-rendered icons.
Supports `--status`, `--undo`, and `--system --destdir DIR` (contract K1)."""
import os
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_terminal import wire  # noqa: E402,F401
from nfua_terminal import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
SVG_PATH = os.path.join(HERE, "assets", "nfua-terminal.svg")


def ins():
    return installer.Installer(
        APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json")
    )


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icon_sources():
    """Render crisp PNG icons from owned assets/nfua-terminal.svg via GdkPixbuf (no display needed)."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    out = []
    for z in SIZES:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(SVG_PATH, z, z, True)
        ok, data = pb.save_to_bufferv("png", [], [])
        if not ok:
            raise RuntimeError("failed to encode PNG icon at size %d" % z)
        out.append((z, bytes(data)))
    return out


def menu_keys(command):
    return dict(
        Name=DISPLAY_NAME,
        GenericName="Terminal Emulator",
        Comment="Use the command line with Standard Linux or Easy / Notepad mode",
        Exec=command,
        Icon=APP,
        Terminal=False,
        StartupNotify=True,
        StartupWMClass=APP,
        Categories=["System", "TerminalEmulator"],
        Keywords=["terminal", "shell", "console", "command", "bash", "cli"],
    )


def install():
    i = ins()
    i.launcher(APP, argv())
    for z, data in icon_sources():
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
HELPER_PATH = "/usr/share/xfce4/helpers/%s.desktop" % APP
HELPER = (
    "[Desktop Entry]\n"
    "Version=1.0\n"
    "Icon=%s\n"
    "Type=X-XFCE-Helper\n"
    "Name=%s\n"
    "StartupNotify=true\n"
    "X-XFCE-Binaries=%s;\n"
    "X-XFCE-Category=TerminalEmulator\n"
    "X-XFCE-Commands=/usr/bin/%s\n"
    "X-XFCE-CommandsWithParameter=/usr/bin/%s -e \"%%s\"\n"
) % (APP, DISPLAY_NAME, APP, APP, APP)


def normalise_modes(st):
    """Executable exactly when the file starts with #!."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """Contract K1 staged layout under st.destdir."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(APP, script="run.py")
    for z, data in icon_sources():
        st.icon_bytes(APP, z, data)
    st.desktop_entry(APP, **menu_keys(APP))
    st.write(HELPER_PATH, HELPER)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
