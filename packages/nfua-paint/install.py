#!/usr/bin/env python3
"""Install Paint: the command `nfua-paint` (no old-name links or menu aliases are created any more;
an old link that is still there is left alone), icon, start-menu launcher, and an "Open with" entry for
pictures.  Paint never becomes the default viewer (Photo Viewer stays): no mimeapps.list default
is written, and any picture type that would end up with Paint as its only/implicit default is
reported.

    python3 install.py          install
    python3 install.py --undo   put back exactly what install.py changed
    python3 install.py --status what is installed
    python3 install.py --system --destdir DIR
                                NFUA OS packaging (contract K1): the package's layout under DIR and
                                nothing else (code in /usr/lib/nfua/nfua-paint with the pixel helper
                                built there, /usr/bin/nfua-paint, the menu entry, the icons byte for
                                byte); no home folder, no default-program line"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common import installer  # noqa: E402

APP = "nfua-paint"
SIZES = (16, 24, 32, 48, 64, 128, 256)
MIME = ["image/png", "image/jpeg", "image/webp", "image/bmp", "image/gif", "image/tiff", "image/avif",
        "image/heif", "image/heic", "image/jxl", "image/vnd.microsoft.icon", "image/x-tga",
        "image/x-portable-pixmap", "image/x-portable-graymap", "image/x-portable-bitmap",
        "image/x-xpixmap", "image/jp2", "image/qoi"]
# left out on purpose: image/x-pcx, image/x-icon and image/x-qoi (no other default;
# Paint would become it).  install() checks that no default changed.


def defaults():
    out = {}
    for m in MIME:
        try:
            out[m] = subprocess.run(["xdg-mime", "query", "default", m], capture_output=True, text=True,
                                    timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            out[m] = "?"
    return out


def icons():
    """{size: PNG file} of the slot `paint.app`: the user's set picture carried in icons/app."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def menu(exe):
    """The menu entry's keys (with its action) for EXE: the user's ~/.local/bin path or the package's command."""
    return dict(Name="Paint", GenericName="Picture editor",
                Comment="Crop, mark up and edit pictures and screenshots",
                Exec="%s %%f" % exe, TryExec=exe, Icon=APP, Terminal=False, StartupNotify=True,
                StartupWMClass=APP, Categories="Graphics;2DGraphics;RasterGraphics;",
                Keywords="paint;draw;crop;screenshot;edit;image;", MimeType=MIME,
                actions={"Clipboard": {"Name": "New from clipboard", "Exec": "%s --clipboard" % exe}})


def install():
    before = defaults()
    ins = installer.Installer(APP, here=HERE)
    os.chmod(os.path.join(HERE, "paint.py"), 0o755)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "paint.py")])
    ins.desktop_entry(APP, **menu(ins.bin(APP)))
    for s, path in icons().items():              # byte for byte, no redraw
        ins.icon_file(APP, s, path)
    ins.finish()
    after = defaults()
    changed = {m: (before[m], after[m]) for m in MIME if before[m] != after[m]}
    print("installed: nfua-paint command, icon, start menu "
          "(Graphics), Open with for pictures")
    if changed:
        print("WARNING: default apps changed:", changed)
    else:
        print(f"default apps unchanged for all {len(MIME)} picture types")
    return True


def undo():
    return installer.Installer(APP, here=HERE).undo()


def status():
    ins = installer.Installer(APP, here=HERE)
    for path, state in ins.status():
        print(state, path)
    return 0


# ---- the package (NFUA OS M3; contract K1) -------------------------------------------------------
SYSTEM_SKIP = ("shots", "tests", "packaging", "build")
# the user installer, a worktree's link file, the pixel helper (built below) and its source (the
# packaged copy is never rebuilt: fastops.stale())
SYSTEM_SKIP_FILES = ("install.py", ".git", "_fastops.so", "_fastops.so.*", "fastops.c")
FASTOPS_FLAGS = ("-O2", "-shared", "-fPIC", "-s")   # fastops.py's own build flags, stripped


def normalise_modes(st):
    """Executable exactly when the file starts with #! (lintian: no exec bit without one, none missing)."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR, nothing in a home folder and no
    default-program line (Photo Viewer stays the default; nfua-session owns the defaults). The pixel
    helper is compiled here from fastops.c (architecture amd64), never at the first start."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.cc(os.path.join(st.app_dir(), "_fastops.so"), ["fastops.c"], cflags=FASTOPS_FLAGS, mode=0o644)
    st.launcher(APP, script="paint.py")
    st.desktop_entry(APP, **menu(APP))
    for s, path in icons().items():
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
