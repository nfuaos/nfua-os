"""The app's own icon (slot taskmgr.app in assets/slots.json): the user's icon set "Apps & Admin Tools",
picture app-taskmgr, carried in icons/app/ as the set's exact PNG per size (a size the set lacks was
rendered once from its SVG; icons/app/SOURCE.txt lists every file with its sha256 and origin).
install.py copies these bytes into hicolor; the window icon, the taskbar button and the app's own
pictures of itself load them. Nothing is redrawn or resampled at install."""
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER = os.path.join(HERE, "icons", "app")
NAME = "app-taskmgr"
SLOT = "taskmgr.app"
SOURCE = "Apps & Admin Tools/png-full/" + NAME
_RX = re.compile(r"^%s_(\d+)\.png$" % re.escape(NAME))


def files():
    """{size: path} of the carried PNGs, smallest first."""
    out = {}
    for n in os.listdir(FOLDER):
        m = _RX.match(n)
        if m:
            out[int(m.group(1))] = os.path.join(FOLDER, n)
    return dict(sorted(out.items()))


def path(size):
    """The PNG for SIZE px: the exact one, else the nearest larger, else the largest."""
    have = files()
    if size in have:
        return have[size]
    bigger = [z for z in have if z >= size]
    return have[min(bigger)] if bigger else have[max(have)]


def svg():
    return os.path.join(FOLDER, NAME + ".svg")


def install(ins, theme_name, sizes, scalable=False):
    """Every size of SIZES into hicolor as THEME_NAME through a nfua_common.installer.Installer,
    byte for byte (each size must be carried); SCALABLE also puts the set's SVG in scalable/apps."""
    have = files()
    for z in sizes:
        ins.icon_file(theme_name, z, have[z])
    if scalable:
        ins.icon_file(theme_name, "scalable", svg())
    return list(sizes)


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


def qicon():
    """QIcon holding every carried size (Qt picks the exact one for each size it draws)."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QIcon
    ic = QIcon()
    for z, p in files().items():
        ic.addFile(p, QSize(z, z))
    return ic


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


def refresh_cache():
    """gtk-update-icon-cache for the user's hicolor folder, when it keeps a cache."""
    import subprocess
    if os.path.isfile(os.path.join(_hicolor(), "icon-theme.cache")):
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", "-q", _hicolor()], check=False)


def _main(argv):
    """appicon.py --install|--undo THEME_NAME SIZE[@2]...   (the icon step of a shell installer)"""
    import sys
    if len(argv) < 3 or argv[0] not in ("--install", "--undo"):
        sys.exit(_main.__doc__)
    (install_files if argv[0] == "--install" else remove_files)(argv[1], argv[2:])
    refresh_cache()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
