#!/usr/bin/env python3
"""Stage the NFUA OS wallpapers and user avatars as the package nfua-backgrounds (contract K1).

    python3 install.py --system --destdir DIR
        1. converts every artwork/*.png (the 3840x2160 RGB sources) into a JPEG and stages it as
           DIR/usr/share/backgrounds/nfua/<name>.jpg (mode 644). The encoding is fixed: quality 96,
           no chroma subsampling (4:4:4), optimised Huffman tables, baseline, no EXIF / ICC / comment,
           so two stages from the same sources give the same bytes.
        2. stages the default user avatar PNGs from avatars/default/ into
           DIR/usr/share/nfua/avatars/<name>.png, the default avatar into
           DIR/usr/share/pixmaps/nfua-default-avatar.png, and the gallery portrait PNGs from
           avatars/gallery/ into DIR/usr/share/nfua/avatars/gallery/<name>.png (mode 644).
        Writes nothing outside DIR and nothing in a home folder.

There is no user install: the wallpapers and avatars reach a desktop only through the package (a
plain `install.py`, `--undo` or `--status` prints the usage line and exits 2). Which picture is
the default for the desktop, the sign-in screen and the lock screen is the job of those packages.
Needs python3-pil at stage time. The Unlicense (code) / CC0 1.0 (art): see LICENSE.
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-backgrounds"
ARTWORK = os.path.join(HERE, "artwork")
AVATARS_DEFAULT = os.path.join(HERE, "avatars", "default")
AVATARS_GALLERY = os.path.join(HERE, "avatars", "gallery")
TARGET = "/usr/share/backgrounds/nfua"
AVATAR_TARGET = "/usr/share/nfua/avatars"
AVATAR_GALLERY_TARGET = "/usr/share/nfua/avatars/gallery"
PIXMAP_TARGET = "/usr/share/pixmaps/nfua-default-avatar.png"
SIZE = (3840, 2160)
DEFAULT_AVATAR_NAME = "nfua-default-avatar"
DEFAULT_AVATAR_SIZE = (512, 512)
GALLERY_AVATAR_SIZE = (256, 256)
JPEG = {"quality": 96, "subsampling": 0, "optimize": True, "progressive": False}
USAGE = "usage: install.py --system --destdir DIR   (the package stage; there is no user install)"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """$NFUA_COMMON; the parent folder's nfua-common; else a sibling folder that holds
    nfua_common (not a -dev worktree)."""
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    base = os.path.dirname(HERE)
    if _has_lib(os.path.join(base, "nfua-common")):
        return os.path.join(base, "nfua-common")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        if not n.endswith("-dev") and _has_lib(os.path.join(base, n)):
            return os.path.join(base, n)
    return None


def sources(folder=ARTWORK):
    """The source pictures, sorted by name: [(name without .png, path)]."""
    names = sorted(n for n in os.listdir(folder) if n.endswith(".png") and not n.startswith("."))
    return [(n[:-len(".png")], os.path.join(folder, n)) for n in names]


def jpeg_bytes(path, size=SIZE):
    """The packaged JPEG of the source picture PATH (refused unless it is SIZE and RGB)."""
    from PIL import Image
    with Image.open(path) as im:
        if im.size != tuple(size) or im.mode != "RGB":
            raise SystemExit("install.py --system: %s is %dx%d %s, a source must be %dx%d RGB"
                             % (os.path.basename(path), im.size[0], im.size[1], im.mode, size[0], size[1]))
        buf = io.BytesIO()
        im.save(buf, "JPEG", **JPEG)
    return buf.getvalue()


def png_bytes(path, size):
    """Read raw PNG bytes from PATH after verifying format, size, RGB/RGBA mode, and integrity."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(path) as im:
            if im.format != "PNG" or im.size != tuple(size) or im.mode not in ("RGB", "RGBA"):
                raise SystemExit("install.py --system: %s is %s %dx%d %s, an avatar must be PNG %dx%d RGB/RGBA"
                                 % (os.path.basename(path), im.format, im.size[0], im.size[1], im.mode, size[0], size[1]))
            im.verify()
    except (OSError, ValueError, EOFError, UnidentifiedImageError) as e:
        raise SystemExit("install.py --system: %s is corrupt or unreadable (%s)"
                         % (os.path.basename(path), e))
    with open(path, "rb") as f:
        return f.read()


def _default_avatar_size(name):
    if name == DEFAULT_AVATAR_NAME:
        return DEFAULT_AVATAR_SIZE
    prefix = DEFAULT_AVATAR_NAME + "-"
    if name.startswith(prefix) and name[len(prefix):].isdigit():
        px = int(name[len(prefix):])
        return (px, px)
    raise SystemExit("install.py --system: unexpected default avatar name %s" % name)


def _stage_avatars(st):
    defaults = sources(AVATARS_DEFAULT)
    if not defaults:
        raise SystemExit("install.py --system: no avatars/default/*.png sources")
    gallery = sources(AVATARS_GALLERY)
    if not gallery:
        raise SystemExit("install.py --system: no avatars/gallery/*.png sources")
    total = 0
    default_main = None
    for name, path in defaults:
        data = png_bytes(path, _default_avatar_size(name))
        st.write("%s/%s.png" % (AVATAR_TARGET, name), data, 0o644)
        total += len(data)
        if name == DEFAULT_AVATAR_NAME:
            default_main = data
    if default_main is None:
        raise SystemExit("install.py --system: missing %s.png in avatars/default/" % DEFAULT_AVATAR_NAME)
    st.write(PIXMAP_TARGET, default_main, 0o644)
    total += len(default_main)
    for name, path in gallery:
        data = png_bytes(path, GALLERY_AVATAR_SIZE)
        st.write("%s/%s.png" % (AVATAR_GALLERY_TARGET, name), data, 0o644)
        total += len(data)
    return len(defaults) + len(gallery), total


def system(st):
    """install.py --system --destdir DIR (see the module text)."""
    found = sources()
    if not found:
        raise SystemExit("install.py --system: no artwork/*.png sources")
    total = 0
    for name, path in found:
        data = jpeg_bytes(path)
        st.write("%s/%s.jpg" % (TARGET, name), data, 0o644)
        total += len(data)
    avatar_count, avatar_bytes = _stage_avatars(st)
    print("staged %d wallpapers (%d bytes) under %s%s and %d avatars (%d bytes) under %s%s"
          % (len(found), total, st.destdir, TARGET, avatar_count, avatar_bytes, st.destdir, AVATAR_TARGET))
    return 0


def main(argv):
    if "--system" not in argv:
        print(USAGE, file=sys.stderr)
        return 2
    lib = library_dir()
    if lib and lib not in sys.path:
        sys.path.insert(0, lib)
    try:
        from nfua_common import installer
    except ImportError:
        print("install.py: the shared library nfua_common was not found (set NFUA_COMMON)", file=sys.stderr)
        return 2

    def no_user_install(*_a):
        print(USAGE, file=sys.stderr)
        return 2
    return installer.main_flags(argv, no_user_install, no_user_install, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
