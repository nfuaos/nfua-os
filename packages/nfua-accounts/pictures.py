"""Account pictures (Qt GUI types, no window): a chosen image becomes a square 448 x 448 PNG
(standard account picture size), under AccountsService's 1 MB limit, in the app's cache folder.
The last pictures used and the shipped NFUA OS default / gallery avatars are offered."""

import os
import time

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QImage, QImageReader, QPainter

HERE = os.path.dirname(os.path.realpath(__file__))
SIZE = 448
LIMIT = 1048576           # AccountsService refuses icons over 1 MB
DEFAULT_SIZES = (48, 64, 96, 128, 192, 256, 512)
GALLERY_NAMES = ("dragon", "fox", "hooded", "phantom", "pilot", "ronin", "wolf")


def _backgrounds_avatars(*sub):
    out = []
    try:
        from nfua_common import apps
        bg = apps.folder("nfua-backgrounds")
        if bg:
            out.append(os.path.join(bg, "avatars", *sub))
    except Exception:                                                   # noqa: BLE001
        pass
    sib = os.path.join(os.path.dirname(HERE), "nfua-backgrounds", "avatars", *sub)
    if sib not in out:
        out.append(sib)
    return tuple(out)


DEFAULT_AVATAR_DIRS = (
    "/usr/share/nfua/avatars",
    "/usr/share/pixmaps",
) + _backgrounds_avatars("default")

GALLERY_AVATAR_DIRS = (
    "/usr/share/nfua/avatars/gallery",
) + _backgrounds_avatars("gallery")


class PictureError(Exception):
    pass


def default_avatar_candidates(size=None, dirs=None):
    """Existing default user avatar PNG paths in priority order (sized match first, then unsized)."""
    roots = DEFAULT_AVATAR_DIRS if dirs is None else dirs
    names = []
    if size is not None:
        try:
            target = int(size)
        except (TypeError, ValueError):
            target = 0
        if target > 0:
            if target in DEFAULT_SIZES:
                names.append("nfua-default-avatar-%d.png" % target)
            names.extend("nfua-default-avatar-%d.png" % z for z in DEFAULT_SIZES if z > target)
            names.extend("nfua-default-avatar-%d.png" % z for z in reversed(DEFAULT_SIZES) if z < target)
    names.append("nfua-default-avatar.png")
    out = []
    for d in roots:
        if not d or not os.path.isdir(d):
            continue
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p) and p not in out:
                out.append(p)
    return out


def default_avatar(size=None, dirs=None):
    """First existing shipped/dev default user avatar PNG path, or None."""
    hits = default_avatar_candidates(size=size, dirs=dirs)
    return hits[0] if hits else None


def _gallery_label(filename):
    stem = os.path.splitext(filename)[0]
    if stem.startswith("nfua-avatar-"):
        stem = stem[len("nfua-avatar-"):]
    return stem.replace("-", " ").replace("_", " ").strip().title() or filename


def gallery(dirs=None):
    """[(path, label), ...] for the shipped/dev NFUA OS gallery avatars, canonical order first."""
    roots = GALLERY_AVATAR_DIRS if dirs is None else dirs
    found = {}
    for d in roots:
        if not d or not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not (n.startswith("nfua-avatar-") and n.endswith(".png")):
                continue
            p = os.path.join(d, n)
            if os.path.isfile(p) and n not in found:
                found[n] = p
    order = {("nfua-avatar-%s.png" % name): i for i, name in enumerate(GALLERY_NAMES)}
    ordered = sorted(found.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0]))
    return [(p, _gallery_label(n)) for n, p in ordered]


def cache_dir():
    import wire
    d = wire.cache_dir()
    os.makedirs(d, exist_ok=True)
    return d


def recent_dir():
    import wire
    d = wire.config_dir("recent")
    os.makedirs(d, exist_ok=True)
    return d


def prepare(src, name="picture"):
    """Square-crop (centre), scale to 448 px, save as PNG; returns the new file's path."""
    r = QImageReader(src)
    r.setAutoTransform(True)
    im = r.read()
    if im.isNull():
        raise PictureError("This file isn't a picture that can be used (%s)." % (r.errorString() or "unknown format"))
    side = min(im.width(), im.height())
    crop = im.copy((im.width() - side) // 2, (im.height() - side) // 2, side, side)
    out = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.drawImage(QRectF(0, 0, SIZE, SIZE), crop)
    p.end()
    dst = os.path.join(cache_dir(), "%s-%s.png" % (name, time.strftime("%Y%m%d-%H%M%S")))
    for quality in (-1, 50, 0):
        if not out.save(dst, "PNG", quality):
            raise PictureError("The picture could not be saved to %s." % dst)
        if os.path.getsize(dst) <= LIMIT:
            break
    else:
        small = out.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        small.save(dst, "PNG")
    if os.path.getsize(dst) > LIMIT:
        raise PictureError("The picture is still over 1 MB after scaling.")
    remember(dst)
    return dst


def remember(path, keep=3):
    """Keep a copy among the last three recent pictures."""
    d = recent_dir()
    import shutil
    dst = os.path.join(d, os.path.basename(path))
    if os.path.abspath(path) != os.path.abspath(dst):
        shutil.copyfile(path, dst)
    files = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".png")), key=os.path.getmtime,
                   reverse=True)
    for old in files[keep:]:
        try:
            os.remove(old)
        except OSError:
            pass


def recent():
    d = recent_dir()
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".png")), key=os.path.getmtime,
                  reverse=True)[:3]
