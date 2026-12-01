"""The app icon of Network Settings (slot `network.app`): multi-size RGBA PNGs in `assets/icons/`.

    icon_paths()                   {size: path} of the bundled multi-size PNGs
    pixmap(size, accent=None, ratio=1.0)
                                   QPixmap for SIZE logical pixels (QApplication needed)
    icon(accent=None)              QIcon holding every bundled size (16-512)
    png_files(accent=None)         {size: PNG bytes} for the hicolor files install.py writes
    sync(force=False)              no-op for static multi-size icons (refused in automation sessions
                                   or outside a throwaway test home inside $W)
    follow(on_sync=None)           reports sync() once to ON_SYNC; returns a stop callback

Never writes from an automation session, never inside a test harness unless HOME is the test's own
throwaway home inside $W (the tests' stand-in for a user's home)."""
import json
import os

from nfua_common import automation, paths

from . import APP, ID

SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(ROOT, "assets", "icons")
ICON_PREFIX = "nfua-network-center"
DARK_BG, LIGHT_BG = "#1c1c1c", "#ffffff"


def icon_paths():
    """{size: path} of the bundled multi-size PNG icons, verifying every size is present."""
    out = {}
    for z in SIZES:
        p = os.path.join(ICON_DIR, "%s-%d.png" % (ICON_PREFIX, z))
        if not os.path.isfile(p):
            raise FileNotFoundError("Missing bundled icon asset: %s" % p)
        out[z] = p
    return out


def icon_path(size):
    """Path of the bundled PNG for SIZE pixels (exact size, else nearest larger, else largest)."""
    have = icon_paths()
    if size in have:
        return have[size]
    bigger = [z for z in SIZES if z >= size]
    return have[min(bigger)] if bigger else have[SIZES[-1]]


def pixmap(size, accent=None, ratio=1.0):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage, QPixmap
    dev = max(1, int(round(size * ratio)))
    img = QImage(icon_path(dev))
    if not img.isNull() and (img.width() != dev or img.height() != dev):
        img = img.scaled(dev, dev, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(accent=None):
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QIcon
    ic = QIcon()
    for z, p in icon_paths().items():
        ic.addFile(p, QSize(z, z))
    return ic


def png_files(accent=None):
    out = {}
    for z, p in icon_paths().items():
        with open(p, "rb") as f:
            out[z] = f.read()
    return out


def stamp_path():
    return paths.config_dir(ID, "app-icon.json")


def read_stamp():
    try:
        with open(stamp_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def forget_stamp():
    try:
        os.remove(stamp_path())
    except OSError:
        pass


def refused(env=None):
    """Why this process must not rewrite the installed icons (None = it may)."""
    from . import gate
    e = os.environ if env is None else env
    if gate.in_harness(e):                  # a test: only its own throwaway home, whoever started the run
        w, home = e.get("W", ""), e.get("HOME", "")
        if not (len(w) > 4 and home and (os.path.realpath(home) + os.sep).startswith(os.path.realpath(w) + os.sep)):
            return "inside a test harness only a test's own home (inside $W) is written"
        return None
    if gate.automation_session(env, parents=env is None):
        return "an %s never changes the installed icons" % automation.label()
    return None


def installer():
    from nfua_common import installer as inst
    return inst.Installer(APP, here=ROOT,
                          state_file=os.path.join(paths.config_dir(ID), "install-state.json"))


def installed_icons(i=None):
    """The hicolor files install.py wrote (from its record), {size: path}."""
    i = i or installer()
    out = {}
    for z in SIZES:
        path = i.icon_path(APP, z, "png")
        if path in i.state.get("files", {}):
            out[z] = path
    return out


def sync(force=False):
    """{"changed": 0, "why": ...}: static multi-size icons do not vary with theme accent."""
    why = refused()
    if why:
        return {"changed": 0, "why": why}
    if not installed_icons():
        return {"changed": 0, "why": "not installed"}
    return {"changed": 0, "why": "static multi-size icon"}


def follow(on_sync=None):
    """Report static-icon status once to ON_SYNC; returns a no-op stop callback."""
    if on_sync:
        try:
            r = sync()
        except Exception as e:
            r = {"changed": 0, "why": "error: %s" % e}
        on_sync(r)
    return lambda: None
