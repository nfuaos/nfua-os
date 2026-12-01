"""The app's own icon (slot settings.app in assets/slots.json): the user's icon set "Apps & Admin Tools",
picture app-settings (the main launcher nfua-settings); the System and Mouse launchers carry the user's "Control Panel"
pictures cp-system and cp-mouse the same way (files(name), qicon(name), install(..., name=)), carried in icons/app/ as the set's exact PNG per size (a size the set lacks was
rendered once from its SVG; icons/app/SOURCE.txt lists every file with its sha256 and origin).
install.py copies these bytes into hicolor; the window icon, the taskbar button and the app's own
pictures of itself load them. Nothing is redrawn or resampled at install."""
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER = os.path.join(HERE, "icons", "app")
NAME = "app-settings"
SLOT = "settings.app"
SOURCE = "Apps & Admin Tools/png-full/" + NAME
LAUNCHER_SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)   # what install.py puts in hicolor for each launcher
SYSTEM, MOUSE = "cp-system-03-carbon", "cp-mouse"                  # the System and Mouse launchers' pictures (the user's "Control Panel" set)


def files(name=NAME):
    """{size: path} of the carried PNGs of NAME, smallest first."""
    rx = re.compile(r"^%s_(\d+)\.png$" % re.escape(name))
    out = {}
    for n in os.listdir(FOLDER):
        m = rx.match(n)
        if m:
            out[int(m.group(1))] = os.path.join(FOLDER, n)
    return dict(sorted(out.items()))


def path(size, name=NAME):
    """The PNG for SIZE px: the exact one, else the nearest larger, else the largest."""
    have = files(name)
    if size in have:
        return have[size]
    bigger = [z for z in have if z >= size]
    return have[min(bigger)] if bigger else have[max(have)]


def svg(name=NAME):
    return os.path.join(FOLDER, name + ".svg")


def install(ins, theme_name, sizes, scalable=False, name=NAME):
    """Every carried size of SIZES into hicolor as THEME_NAME through a nfua_common.installer.Installer,
    byte for byte; SCALABLE also puts the set's SVG in scalable/apps."""
    have = files(name)
    done = [z for z in sizes if z in have]          # a size the user's set lacks is left out (hicolor picks the
    for z in done:                                  # nearest one), never rendered or resampled here
        ins.icon_file(theme_name, z, have[z])
    if scalable:
        ins.icon_file(theme_name, "scalable", svg(name))
    return done


def image(size):
    """QImage of SIZE px (Qt): the exact file, else the nearest larger one scaled down."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage
    img = QImage(path(size))
    if not img.isNull() and img.width() != size:
        img = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return img


def pixmap(size, ratio=1.0):
    """QPixmap of SIZE logical px at device pixel RATIO (Qt), from the exact file when there is one."""
    from PyQt6.QtGui import QPixmap
    dev = max(1, int(round(size * ratio)))
    pm = QPixmap.fromImage(image(dev))
    pm.setDevicePixelRatio(ratio)
    return pm


def icon_from_files(paths):
    """A QIcon of these PNGs, each added as its own pixmap. Qt 6.10's xcb backend writes a window's _NET_WM_ICON
    from such an icon in every size up to 128 px; an icon made with addFile(path, QSize) reached X as 32 x 32 only
    (the taskbar then stretched it: blurry at 200 %, user 2026-11-20)."""
    from PyQt6.QtGui import QIcon, QPixmap
    ic = QIcon()
    for p in paths:
        pm = QPixmap(p)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


def qicon(name=NAME):
    """QIcon holding every carried size of NAME (Qt picks the exact one for each size it draws)."""
    return icon_from_files([p for _z, p in sorted(files(name).items())])


# ---------------------------------------------------------------- for a shell installer (install.sh)
def _hicolor():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "icons", "hicolor")


def _spec(spec):
    """"48" -> (folder 48x48, 48 px); "48@2" -> (folder 48x48@2, 96 px: the 2x pixels)."""
    z, _, k = str(spec).partition("@")
    z, k = int(z), int(k or 1)
    return "%dx%d%s" % (z, z, "@%d" % k if k > 1 else ""), z * k


def install_files(theme_name, specs):
    """Copy the carried PNGs into the user's hicolor folder as THEME_NAME, byte for byte."""
    import shutil
    have = files()
    for spec in specs:
        folder, px = _spec(spec)
        d = os.path.join(_hicolor(), folder, "apps")
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, ".%s.png.tmp" % theme_name)
        shutil.copyfile(have[px], tmp)
        os.replace(tmp, os.path.join(d, theme_name + ".png"))


def remove_files(theme_name, specs):
    for spec in specs:
        p = os.path.join(_hicolor(), _spec(spec)[0], "apps", theme_name + ".png")
        if os.path.lexists(p):
            os.unlink(p)


def _main(argv):
    """appicon.py --install|--undo THEME_NAME SIZE[@2]...   (the icon step of a shell installer)"""
    import subprocess
    import sys
    if len(argv) < 3 or argv[0] not in ("--install", "--undo"):
        sys.exit(_main.__doc__)
    (install_files if argv[0] == "--install" else remove_files)(argv[1], argv[2:])
    if os.path.isfile(os.path.join(_hicolor(), "index.theme")) or os.path.isfile(os.path.join(_hicolor(), "icon-theme.cache")):
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", "-q", _hicolor()], check=False)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
