"""The carried NFUA pictures Settings draws itself (Qt): the logo of the classic System window and the
administrator shield (classic System links, Sign-in options).

    logo_pixmap(px, dpr)     the logo (variant LOGO) at px logical pixels: the exact carried file for the device size
                             (54 / 108 / 162 px), else the 540 master scaled smoothly ONCE (cached), never per paint
    shield_pixmap(px, dpr)   the user's shield p0: the exact carried file for the device size (16 ... 256),
                             else the nearest larger one scaled once
Files: assets/logo/nfua-<variant>-<size>.png, assets/shield/nfua-shield_<size>.png (SOURCE.txt in each folder);
slots settings.logo and settings.admin-shield (switch the shield to the library's symbol.admin-shield when it is live).
"""
import os
import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPixmap

HERE = os.path.dirname(os.path.realpath(__file__))
LOGO_DIR = os.path.join(HERE, "assets", "logo")
SHIELD_DIR = os.path.join(HERE, "assets", "shield")
LOGO = "cyan-yellow-gold"                       # the logo's variant (one name: "cyan", "cyan-yellow-old" … are a file swap)
LOGO_INK = {"cyan": "#38bdf8", "cyan-yellow-gold": "#38bdf8", "cyan-yellow-old": "#38bdf8"}   # the wordmark's colour per variant
_cache = {}


def _sizes(folder, rx):
    out = {}
    for n in os.listdir(folder):
        m = rx.match(n)
        if m:
            out[int(m.group(1))] = os.path.join(folder, n)
    return out


def _pick(files, dev, master=False):
    """The exact file for DEV device px; else the master (the largest; master=True) or the nearest larger one."""
    if dev in files:
        return files[dev], False
    if master:
        return files[max(files)], True
    bigger = [z for z in files if z >= dev]
    return files[min(bigger) if bigger else max(files)], True


def _pixmap(kind, files, px, dpr, master=False):
    dev = max(1, int(round(px * dpr)))
    key = (kind, dev)
    if key not in _cache:
        path, scale = _pick(files, dev, master)
        img = QImage(path)
        if scale:
            img = img.scaled(dev, dev, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        _cache[key] = QPixmap.fromImage(img)
    pm = QPixmap(_cache[key])
    pm.setDevicePixelRatio(dpr)
    return pm


def logo_files(variant=None):
    v = variant or LOGO
    return _sizes(LOGO_DIR, re.compile(r"^nfua-%s-(\d+)\.png$" % re.escape(v)))


def logo_pixmap(px, dpr, variant=None):
    return _pixmap(("logo", variant or LOGO), logo_files(variant), px, dpr, master=True)


def shield_files():
    return _sizes(SHIELD_DIR, re.compile(r"^nfua-shield_(\d+)\.png$"))


def shield_pixmap(px, dpr):
    return _pixmap("shield", shield_files(), px, dpr)
