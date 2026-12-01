"""Which file in the Screenshots folder holds a picture item (Snip saves PNGs there but puts
only the picture on the clipboard, so the file is found by its pixels).

    find(store, item) -> path or ""      cached in item.file while the file still exists
"""

import os
import struct

from PyQt6.QtGui import QImage

import wire

SHOT_DIR = wire.env("SHOT_DIR") or os.path.expanduser("~/Desktop/Screenshots")
EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
MAX_DECODE = 12                 # candidates decoded at most per lookup


def _png_size(path):
    """(w, h) from a PNG header without decoding; None for anything else."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


def _same(a, b):
    if a.isNull() or b.isNull() or a.size() != b.size():
        return False
    fmt = QImage.Format.Format_ARGB32
    return a.convertToFormat(fmt) == b.convertToFormat(fmt)


def find(store, item):
    if item.kind != "image":
        return ""
    if item.file and os.path.isfile(item.file):
        return item.file
    try:
        names = [n for n in os.listdir(SHOT_DIR) if n.lower().endswith(EXTS)]
    except OSError:
        return ""
    cands = []
    for n in names:
        p = os.path.join(SHOT_DIR, n)
        try:
            mt = os.stat(p).st_mtime
        except OSError:
            continue
        size = _png_size(p)
        if size is not None and item.w and size != (item.w, item.h):
            continue                    # different size: can't be this picture
        cands.append((abs(mt - item.time), p))
    if not cands:
        return ""
    data = store.read_formats(item)
    raw = next((v for k, v in data.items() if k.startswith("image/")), b"")
    img = QImage.fromData(raw)
    if img.isNull():
        return ""
    for _, p in sorted(cands)[:MAX_DECODE]:      # nearest in time first
        if _same(img, QImage(p)):
            item.file = p
            store.dirty = True
            return p
    return ""
