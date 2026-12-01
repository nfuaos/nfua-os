"""The app's own icon (slot autorunstuner.app in assets/slots.json): the user's icon set "Apps & Admin Tools",
picture app-startup (assigned 2026-11-20), carried in icons/app/ as the set's exact PNG per size (11 sizes
16-256 + SVG; icons/app/SOURCE.txt lists every file with its sha256 and origin). install.sh copies these
bytes into hicolor; the window icon, the menu entry and the app's own pictures of itself load them.
Nothing is redrawn or resampled at install.

The taskbar button uses the set's No Margins picture instead (slot autorunstuner.app.taskbar), carried in
icons/app-taskbar/ for the taskbar, which draws it from its own copy (icons/apps/autorunstuner in the taskbar's folder)."""
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER = os.path.join(HERE, "icons", "app")
TASKBAR_FOLDER = os.path.join(HERE, "icons", "app-taskbar")
NAME = "app-startup"
SLOT = "autorunstuner.app"
SOURCE = "Apps & Admin Tools/png-full/" + NAME
TASKBAR_SLOT = "autorunstuner.app.taskbar"
TASKBAR_SOURCE = "Apps & Admin Tools/No Margins/png-full/" + NAME
_RX = re.compile(r"^%s_(\d+)\.png$" % re.escape(NAME))


def files(folder=FOLDER):
    """{size: path} of the carried PNGs (the normal set; FOLDER=TASKBAR_FOLDER: the No Margins set), smallest first."""
    out = {}
    for n in os.listdir(folder):
        m = _RX.match(n)
        if m:
            out[int(m.group(1))] = os.path.join(folder, n)
    return dict(sorted(out.items()))


def path(size):
    """The PNG for SIZE px: the exact one, else the nearest larger, else the largest."""
    have = files()
    if size in have:
        return have[size]
    bigger = [z for z in have if z >= size]
    return have[min(bigger)] if bigger else have[max(have)]


def svg(folder=FOLDER):
    return os.path.join(folder, NAME + ".svg")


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
