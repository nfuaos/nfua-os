#!/usr/bin/env python3
"""Find a cursor the way X programs do: libXcursor's own search path (XCURSOR_PATH unset, so its
built-in one, e.g. ~/.icons:/usr/share/icons:/usr/share/pixmaps) and the theme by name.

    xcursor_lookup.py THEME NAME SIZE      -> one line of JSON

{"path": libXcursor's path, "dir": the path entry that holds THEME/cursors/NAME or null,
 "found": bool, "nimage", "width", "xhot", "yhot", "delay", "sha256" (of the first image's pixels)}

When no entry of the path holds the cursor, the loader is NOT called: libXcursor would then fall
back to the "default" theme (silently, with another theme's pictures), and this check must
neither be fooled by that nor open other themes. The Unlicense: see LICENSE.
"""
import ctypes
import ctypes.util
import hashlib
import json
import os
import sys


def main(argv):
    theme, name, size = argv[0], argv[1], int(argv[2])
    os.environ.pop("XCURSOR_PATH", None)
    lib = ctypes.CDLL(ctypes.util.find_library("Xcursor"))
    lib.XcursorLibraryPath.restype = ctypes.c_char_p
    path = lib.XcursorLibraryPath().decode()
    home = os.environ.get("HOME", "")
    hit = None
    for entry in path.split(":"):
        d = home + entry[1:] if entry.startswith("~") else entry
        if os.path.isfile(os.path.join(d, theme, "cursors", name)):
            hit = d
            break
    out = {"path": path, "dir": hit, "found": False}
    if hit:
        class Image(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint), ("size", ctypes.c_uint), ("width", ctypes.c_uint),
                        ("height", ctypes.c_uint), ("xhot", ctypes.c_uint), ("yhot", ctypes.c_uint),
                        ("delay", ctypes.c_uint), ("pixels", ctypes.c_void_p)]

        class Images(ctypes.Structure):
            _fields_ = [("nimage", ctypes.c_int), ("images", ctypes.POINTER(ctypes.POINTER(Image))),
                        ("name", ctypes.c_char_p)]
        lib.XcursorLibraryLoadImages.restype = ctypes.POINTER(Images)
        lib.XcursorLibraryLoadImages.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
        lib.XcursorImagesDestroy.argtypes = [ctypes.POINTER(Images)]
        p = lib.XcursorLibraryLoadImages(name.encode(), theme.encode(), size)
        if p:
            im = p.contents.images[0].contents
            px = ctypes.string_at(im.pixels, im.width * im.height * 4)
            out.update(found=True, nimage=p.contents.nimage, width=im.width, xhot=im.xhot, yhot=im.yhot,
                       delay=im.delay, sha256=hashlib.sha256(px).hexdigest())
            lib.XcursorImagesDestroy(p)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
