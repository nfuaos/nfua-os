"""The picture being edited: pixels, undo/redo, loading and atomic saving.

Pixels stay exactly as loaded (formats are only widened losslessly: palette, grey and
24-bit pictures become 32-bit, 16-bit-per-channel pictures stay 64-bit).  Undo keeps
256-pixel tiles of what an edit touched (before and after); whole-picture operations
(crop, resize, rotate ...) keep the picture before and redo by running the operation again,
so the current picture never shares memory with the undo history (no hidden copies when
painting starts)."""

import ctypes
import errno
import math
import os
import re
import secrets
import stat
import struct
import zipfile
import zlib

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRect, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QImageReader, QImageWriter, QPainter

F = QImage.Format
TILE = 256
UNDO_BYTES = 2 * 1024 ** 3          # history budget; the newest step is always kept
MAX_SIDE = 32767                    # Qt's raster painter works in 16.16 fixed point: no side above 2^15 - 1
HARD_PIXELS = 16384 * 16384         # 256 megapixels = 1 GiB at 8 bit a channel, 2 GiB at 16 bit
MEM_SHARE = 8                       # one picture may use at most 1/8 of the RAM
MAX_SVG_BYTES = 16 * 1024 * 1024    # max uncompressed SVG XML payload
MAX_ZIP_BYTES = 256 * 1024 * 1024   # max archive / uncompressed size


def ram_bytes():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 8 << 30


def max_pixels(bytes_per_pixel=4, mem=None):
    """The largest pixel count a picture / resize may use: 1/MEM_SHARE of RAM at this depth,
    never above HARD_PIXELS (64 GB of RAM: 256 MP; 4 GB: 128 MP at 8 bit, 64 MP at 16 bit)."""
    mem = ram_bytes() if mem is None else mem
    return max(1, min(HARD_PIXELS, mem // (MEM_SHARE * max(1, int(bytes_per_pixel)))))


def _alloc_limit_mb():
    return max(256, min(2048, (max_pixels(4) * 8) // (1 << 20)))


QImageReader.setAllocationLimit(_alloc_limit_mb())

# format name -> (extensions, Qt writer name, label)
SAVE_FORMATS = {
    "png": ((".png",), b"png", "PNG"),
    "jpeg": ((".jpg", ".jpeg", ".jpe", ".jfif"), b"jpeg", "JPEG"),
    "webp": ((".webp",), b"webp", "WebP"),
    "bmp": ((".bmp", ".dib"), b"bmp", "BMP"),
    "tiff": ((".tif", ".tiff"), b"tiff", "TIFF"),
}
LOSSY = ("jpeg", "webp")
OPEN_EXT = (".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".webp", ".bmp", ".dib", ".gif", ".tif", ".tiff",
            ".avif", ".heic", ".heif", ".jxl", ".ico", ".tga", ".qoi", ".ppm", ".pgm", ".pbm", ".pcx", ".psd",
            ".xpm", ".jp2")


def format_for_path(path):
    ext = os.path.splitext(path)[1].lower()
    for name, (exts, _w, _l) in SAVE_FORMATS.items():
        if ext in exts:
            return name
    return None


# ------------------------------------------------------------------ pixel helpers
def normalize(img):
    """A paintable format holding exactly the same pixel values."""
    f = img.format()
    if f in (F.Format_RGB32, F.Format_ARGB32, F.Format_RGBX64, F.Format_RGBA64):
        return img
    if f in (F.Format_RGBA64_Premultiplied, F.Format_RGBA16FPx4, F.Format_RGBA32FPx4,
             F.Format_RGBA16FPx4_Premultiplied, F.Format_RGBA32FPx4_Premultiplied):
        return img.convertToFormat(F.Format_RGBA64)
    if f in (F.Format_Grayscale16, F.Format_RGBX16FPx4, F.Format_RGBX32FPx4, F.Format_BGR30, F.Format_RGB30,
             F.Format_A2BGR30_Premultiplied, F.Format_A2RGB30_Premultiplied):
        return img.convertToFormat(F.Format_RGBA64 if img.hasAlphaChannel() else F.Format_RGBX64)
    return img.convertToFormat(F.Format_ARGB32 if img.hasAlphaChannel() else F.Format_RGB32)


def blit(dst, x, y, src):
    """Copy `src` into `dst` at (x, y) byte for byte (same format, clipped).  Exact for
    every format, unlike QPainter, which goes through premultiplied colour."""
    if src.format() != dst.format():
        src = src.convertToFormat(dst.format())
    bpp = dst.depth() // 8
    sx, sy = max(0, -x), max(0, -y)
    dx, dy = max(0, x), max(0, y)
    w = min(src.width() - sx, dst.width() - dx)
    h = min(src.height() - sy, dst.height() - dy)
    if w <= 0 or h <= 0:
        return
    dbits = int(dst.bits())                   # detaches dst if shared
    sbits = int(src.constBits())
    ds, ss, n = dst.bytesPerLine(), src.bytesPerLine(), w * bpp
    move = ctypes.memmove
    d0 = dbits + dy * ds + dx * bpp
    s0 = sbits + sy * ss + sx * bpp
    if dx == 0 and sx == 0 and n == ds == ss:
        move(d0, s0, n * h)
        return
    for r in range(h):
        move(d0 + r * ds, s0 + r * ss, n)


def same_pixels(a, b):
    return a.size() == b.size() and a.format() == b.format() and a == b


def flatten_on(img, color):
    """Opaque copy: the picture over `color` (for JPEG / BMP)."""
    out = QImage(img.size(), F.Format_RGB32)
    out.fill(QColor(color))
    p = QPainter(out)
    p.drawImage(0, 0, img)
    p.end()
    return out


# ------------------------------------------------------------------ undo
class TileCommand:
    """Tiles before and after an edit."""

    def __init__(self, name, tiles):
        self.name = name
        self.tiles = tiles                    # [(x, y, before, after)]
        self.nbytes = sum(b.sizeInBytes() + a.sizeInBytes() for _x, _y, b, a in tiles)

    def bounds(self):
        r = QRect()
        for x, y, b, _a in self.tiles:
            r = r.united(QRect(x, y, b.width(), b.height()))
        return r

    def undo(self, doc):
        for x, y, before, _a in self.tiles:
            blit(doc.image, x, y, before)
        doc.notify(self.bounds())

    def redo(self, doc):
        for x, y, _b, after in self.tiles:
            blit(doc.image, x, y, after)
        doc.notify(self.bounds())


class ImageCommand:
    """A whole-picture operation: keeps the picture before; redo runs it again."""

    def __init__(self, name, before, fn, after_size, info=None):
        self.name = name
        self.before = before
        self.fn = fn
        self.after_size = after_size
        self.info = info or {}
        self.nbytes = before.sizeInBytes()

    def undo(self, doc):
        doc.set_image(self.before.copy(), self.info.get("undo_shift"))

    def redo(self, doc):
        doc.set_image(self.fn(self.before), self.info.get("redo_shift"))


class Edit:
    """Pixels changed in place.  touch(rect) before painting a region keeps its tiles;
    commit() turns them into one undo step."""

    def __init__(self, doc, name):
        self.doc = doc
        self.name = name
        self.tiles = {}
        self.dirty = QRect()

    def touch(self, rect):
        img = self.doc.image
        r = QRect(rect).intersected(img.rect())
        if r.isEmpty():
            return
        for ty in range(r.top() // TILE, r.bottom() // TILE + 1):
            for tx in range(r.left() // TILE, r.right() // TILE + 1):
                if (tx, ty) not in self.tiles:
                    tr = QRect(tx * TILE, ty * TILE, TILE, TILE).intersected(img.rect())
                    self.tiles[(tx, ty)] = img.copy(tr)
        self.dirty = self.dirty.united(r)

    def restore(self, rect):
        """Put the original pixels back inside rect (only touched tiles hold any change)."""
        img = self.doc.image
        r = QRect(rect).intersected(img.rect())
        if r.isEmpty():
            return
        for ty in range(r.top() // TILE, r.bottom() // TILE + 1):
            for tx in range(r.left() // TILE, r.right() // TILE + 1):
                before = self.tiles.get((tx, ty))
                if before is None:
                    continue
                tr = QRect(tx * TILE, ty * TILE, before.width(), before.height())
                part = tr.intersected(r)
                blit(img, part.x(), part.y(), before.copy(part.translated(-tr.x(), -tr.y())))

    def painter(self, rect=None):
        """QPainter on the picture, clipped to rect (which must have been touched)."""
        p = QPainter(self.doc.image)
        if rect is not None:
            p.setClipRect(rect)
        return p

    def cancel(self):
        img = self.doc.image
        for (tx, ty), before in self.tiles.items():
            blit(img, tx * TILE, ty * TILE, before)
        r = self.dirty
        self.tiles = {}
        self.dirty = QRect()
        if not r.isEmpty():
            self.doc.notify(r)

    def commit(self):
        img = self.doc.image
        out = []
        for (tx, ty), before in sorted(self.tiles.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            tr = QRect(tx * TILE, ty * TILE, before.width(), before.height())
            after = img.copy(tr)
            if not same_pixels(before, after):
                out.append((tr.x(), tr.y(), before, after))
        self.tiles = {}
        if out:
            self.doc.push(TileCommand(self.name, out))
            return True
        return False


# ------------------------------------------------------------------ document
class Document(QObject):
    changed = pyqtSignal(QRect)            # pixels changed inside this rect
    reshaped = pyqtSignal(object)          # size/picture replaced; arg = (dx, dy) shift hint or None
    history = pyqtSignal()                 # undo state, modified flag

    def __init__(self, image=None, path=None, fmt=None, multi_image=False, quality=None):
        super().__init__()
        if image is None:
            image = QImage(1280, 720, F.Format_RGB32)
            image.fill(QColor("#ffffff"))
        self.image = normalize(image)
        self.path = path
        self.fmt = fmt                     # format name of the file on disk
        self.quality = quality             # JPEG / WebP quality used last (100 = lossless WebP)
        self.multi_image = bool(multi_image)
        self.undo_stack = []
        self.index = 0                     # commands [0:index] are applied
        self.saved_index = 0
        self.saved_lost = False            # the saved state fell out of the history
        self.untouched = path is None      # a fresh blank canvas nobody drew on

    # -- state
    @property
    def modified(self):
        return self.saved_lost or self.index != self.saved_index

    def mark_saved(self):
        self.saved_index = self.index
        self.saved_lost = False
        self.history.emit()

    def notify(self, rect):
        self.changed.emit(QRect(rect))

    def set_image(self, img, shift=None):
        self.image = normalize(img)
        self.reshaped.emit(shift)

    # -- history
    def push(self, cmd):
        del self.undo_stack[self.index:]
        if self.saved_index > self.index:
            self.saved_lost = True
        self.undo_stack.append(cmd)
        self.index = len(self.undo_stack)
        self.untouched = False
        total = sum(c.nbytes for c in self.undo_stack)
        while total > UNDO_BYTES and len(self.undo_stack) > 1:
            old = self.undo_stack.pop(0)
            total -= old.nbytes
            self.index -= 1
            self.saved_index -= 1
            if self.saved_index < 0:
                self.saved_lost = True
        self.history.emit()

    def can_undo(self):
        return self.index > 0

    def can_redo(self):
        return self.index < len(self.undo_stack)

    def undo_name(self):
        return self.undo_stack[self.index - 1].name if self.can_undo() else ""

    def redo_name(self):
        return self.undo_stack[self.index].name if self.can_redo() else ""

    def undo(self):
        if not self.can_undo():
            return False
        self.index -= 1
        self.undo_stack[self.index].undo(self)
        self.history.emit()
        return True

    def redo(self):
        if not self.can_redo():
            return False
        self.undo_stack[self.index].redo(self)
        self.index += 1
        self.history.emit()
        return True

    def begin(self, name):
        return Edit(self, name)

    def apply(self, name, fn, info=None):
        """Whole-picture operation fn(QImage) -> QImage as one undo step."""
        before = self.image
        after = fn(before)
        if after is None or same_pixels(before, after):
            return False
        cmd = ImageCommand(name, before, fn, after.size(), info)
        self.image = normalize(after)
        self.push(cmd)
        self.reshaped.emit((info or {}).get("redo_shift"))
        return True

    def history_bytes(self):
        return sum(c.nbytes for c in self.undo_stack)


# ------------------------------------------------------------------ files
class LoadError(Exception):
    pass


def _load_fail(label, reason):
    raise LoadError(f"Paint cannot read this file.\n\n{label}\n{reason}")


def check_dimensions(w, h, bpp=4, label="picture", limit=None):
    """Reject zero/negative, > MAX_SIDE, or > max_pixels(bpp) before allocating pixel buffers."""
    if w <= 0 or h <= 0:
        _load_fail(label, "Invalid picture dimensions.")
    if w > MAX_SIDE or h > MAX_SIDE:
        _load_fail(label, f"The picture is too wide or tall ({w:,} × {h:,} px, max {MAX_SIDE:,} px a side).".replace(",", " "))
    lim = max_pixels(bpp) if limit is None else limit
    if w * h > lim:
        _load_fail(label, f"The picture is too large ({w:,} × {h:,} px, max {lim / 1e6:.0f} megapixels).".replace(",", " "))


def check_image_bounds(img, label="picture"):
    if img is None or img.isNull():
        _load_fail(label, "The picture is empty or unreadable.")
    bpp = max(4, img.depth() // 8)
    check_dimensions(img.width(), img.height(), bpp=bpp, label=label)


def _svg_len_px(val):
    if not val:
        return None
    s = val.strip().lower()
    if not s or s.endswith("%"):
        return None
    m = re.match(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-z]*)$", s)
    if not m:
        return None
    num = float(m.group(1))
    scale = {"": 1.0, "px": 1.0, "pt": 96.0 / 72.0, "pc": 16.0, "in": 96.0,
             "cm": 96.0 / 2.54, "mm": 96.0 / 25.4}.get(m.group(2))
    if scale is None or not math.isfinite(num):
        return None
    return num * scale


def _inspect_svg_text(raw, label):
    if b"<!entity" in raw.lower():
        _load_fail(label, "Unsafe XML entity declaration.")
    m = re.search(rb"<svg\b([^>]{0,8192})", raw[:32768], re.IGNORECASE | re.DOTALL)
    if not m:
        return
    attrs = m.group(1).decode("utf-8", "replace")
    wm = re.search(r'\bwidth\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
    hm = re.search(r'\bheight\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
    w = _svg_len_px(wm.group(1)) if wm else None
    h = _svg_len_px(hm.group(1)) if hm else None
    if w is not None and (w <= 0 or w > MAX_SIDE):
        _load_fail(label, f"Picture dimensions exceed limit ({int(w)} px wide).")
    if h is not None and (h <= 0 or h > MAX_SIDE):
        _load_fail(label, f"Picture dimensions exceed limit ({int(h)} px high).")
    if w is not None and h is not None:
        check_dimensions(int(math.ceil(w)), int(math.ceil(h)), label=label)
    elif w is None or h is None:
        vm = re.search(r'\bviewBox\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        if vm:
            parts = re.split(r"[\s,]+", vm.group(1).strip())
            if len(parts) == 4:
                try:
                    vw, vh = float(parts[2]), float(parts[3])
                    if math.isfinite(vw) and math.isfinite(vh) and vw > 0 and vh > 0:
                        check_dimensions(int(math.ceil(vw)), int(math.ceil(vh)), label=label)
                except ValueError:
                    pass


def _inspect_png_ihdr(buf, label):
    if len(buf) < 29 or buf[12:16] != b"IHDR" or struct.unpack_from(">I", buf, 8)[0] != 13:
        _load_fail(label, "Truncated or invalid PNG header.")
    w, h = struct.unpack_from(">II", buf, 16)
    bit_depth = buf[24]
    check_dimensions(w, h, bpp=8 if bit_depth == 16 else 4, label=label)


def _inspect_jpeg(path, head, label):
    if len(head) < 4:
        _load_fail(label, "Truncated JPEG header.")
    pos, buf, loaded_more = 2, head, False
    while True:
        while pos + 2 <= len(buf):
            if buf[pos] != 0xFF:
                return
            marker = buf[pos + 1]
            if marker == 0xFF:
                pos += 1
                continue
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                pos += 2
                continue
            if marker in (0xD9, 0xDA):
                return
            if pos + 4 > len(buf):
                break
            seg_len = struct.unpack_from(">H", buf, pos + 2)[0]
            if seg_len < 2:
                _load_fail(label, "Invalid JPEG marker length.")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if pos + 9 > len(buf):
                    break
                if seg_len < 8:
                    _load_fail(label, "Truncated JPEG frame header.")
                h, w = struct.unpack_from(">HH", buf, pos + 5)
                if w == 0:
                    _load_fail(label, "Invalid JPEG width.")
                if h > 0:
                    check_dimensions(w, h, label=label)
                elif w > MAX_SIDE:
                    _load_fail(label, f"Picture dimensions exceed limit ({w:,} px wide).".replace(",", " "))
                return
            pos += 2 + seg_len
        if loaded_more:
            return
        loaded_more = True
        with open(path, "rb") as f:
            buf = f.read(4 * 1024 * 1024)
        if pos >= len(buf):
            return


def _inspect_tiff(path, head, st_size, label):
    if len(head) < 8:
        _load_fail(label, "Truncated TIFF header.")
    bo = "<" if head[:2] == b"II" else ">"
    magic = struct.unpack_from(bo + "H", head, 2)[0]
    if magic == 43:
        if len(head) < 16:
            _load_fail(label, "Truncated BigTIFF header.")
        return
    if magic != 42:
        _load_fail(label, "Invalid TIFF header.")
    ifd_off = struct.unpack_from(bo + "I", head, 4)[0]
    if ifd_off < 8 or ifd_off + 2 > st_size:
        return
    if ifd_off + 4096 <= len(head):
        buf, base = head, 0
    else:
        with open(path, "rb") as f:
            f.seek(ifd_off)
            buf = f.read(65536)
        base = ifd_off
    pos = ifd_off - base
    if pos + 2 > len(buf):
        return
    n = struct.unpack_from(bo + "H", buf, pos)[0]
    if n > 2000 or pos + 2 + n * 12 > len(buf):
        return
    w = h = bps = 0
    for i in range(n):
        ep = pos + 2 + i * 12
        tag, typ, count = struct.unpack_from(bo + "HHI", buf, ep)
        if count != 1 or typ not in (3, 4):
            continue
        val = struct.unpack_from(bo + ("H" if typ == 3 else "I"), buf, ep + 8)[0]
        if tag == 256:
            w = val
        elif tag == 257:
            h = val
        elif tag == 258:
            bps = val
    if w > 0 and h > 0:
        check_dimensions(w, h, bpp=8 if bps == 16 else 4, label=label)


def inspect_image_header(path):
    """Pre-decode header & container validation before QImageReader / Pillow buffer allocation."""
    label = os.path.basename(path)
    try:
        st = os.stat(path)
    except FileNotFoundError:
        _load_fail(label, "The file does not exist.")
    except OSError as e:
        _load_fail(label, e.strerror or str(e))
    if not stat.S_ISREG(st.st_mode):
        _load_fail(label, "Not a regular file.")
    if st.st_size == 0:
        _load_fail(label, "The file is empty.")
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except OSError as e:
        _load_fail(label, e.strerror or str(e))
    if not head:
        _load_fail(label, "The file is empty.")

    if head[:8] == b"\x89PNG\r\n\x1a\n":
        _inspect_png_ihdr(head, label)
        return
    if head[:2] == b"\xff\xd8":
        _inspect_jpeg(path, head, label)
        return
    if head[:2] == b"BM":
        if len(head) < 26:
            _load_fail(label, "Truncated BMP header.")
        dib = struct.unpack_from("<I", head, 14)[0]
        if dib == 12:
            w, h = struct.unpack_from("<HH", head, 18)
        elif dib >= 40:
            w, h_raw = struct.unpack_from("<ii", head, 18)
            if w <= 0 or h_raw == 0:
                _load_fail(label, "Invalid BMP dimensions.")
            h = abs(h_raw)
        else:
            _load_fail(label, "Invalid BMP header.")
        check_dimensions(w, h, label=label)
        return
    if head[:6] in (b"GIF87a", b"GIF89a"):
        if len(head) < 13:
            _load_fail(label, "Truncated GIF header.")
        w, h = struct.unpack_from("<HH", head, 6)
        check_dimensions(w, h, label=label)
        return
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        if len(head) < 20:
            _load_fail(label, "Truncated WebP header.")
        chunk = head[12:16]
        if chunk == b"VP8 ":
            if len(head) < 30:
                _load_fail(label, "Truncated WebP VP8 header.")
            if head[23:26] == b"\x9d\x01\x2a":
                w = struct.unpack_from("<H", head, 26)[0] & 0x3FFF
                h = struct.unpack_from("<H", head, 28)[0] & 0x3FFF
                check_dimensions(w, h, label=label)
        elif chunk == b"VP8L":
            if len(head) < 25 or head[20] != 0x2F:
                _load_fail(label, "Truncated WebP VP8L header.")
            bits = struct.unpack_from("<I", head, 21)[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            check_dimensions(w, h, label=label)
        elif chunk == b"VP8X":
            if len(head) < 30:
                _load_fail(label, "Truncated WebP VP8X header.")
            w = int.from_bytes(head[24:27], "little") + 1
            h = int.from_bytes(head[27:30], "little") + 1
            check_dimensions(w, h, label=label)
        return
    if head[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
        _inspect_tiff(path, head, st.st_size, label)
        return
    if head[:4] == b"8BPS":
        if len(head) < 26:
            _load_fail(label, "Truncated PSD header.")
        ver = struct.unpack_from(">H", head, 4)[0]
        if ver not in (1, 2):
            _load_fail(label, "Invalid PSD version.")
        h, w = struct.unpack_from(">II", head, 14)
        depth = struct.unpack_from(">H", head, 22)[0]
        check_dimensions(w, h, bpp=8 if depth == 16 else 4, label=label)
        return
    if head[:4] == b"qoif":
        if len(head) < 14:
            _load_fail(label, "Truncated QOI header.")
        w, h = struct.unpack_from(">II", head, 4)
        check_dimensions(w, h, label=label)
        return
    if len(head) >= 3 and head[:2] in (b"P1", b"P2", b"P3", b"P4", b"P5", b"P6") and head[2:3] in b" \t\r\n#":
        tokens, pos, n = [], 2, min(len(head), 4096)
        while pos < n and len(tokens) < 2:
            if head[pos:pos + 1] == b"#":
                nl = head.find(b"\n", pos)
                pos = nl + 1 if nl >= 0 else n
            elif head[pos:pos + 1] in b" \t\r\n":
                pos += 1
            else:
                end = pos
                while end < n and head[end:end + 1] not in b" \t\r\n#":
                    end += 1
                tokens.append(head[pos:end])
                pos = end
        if len(tokens) == 2:
            try:
                check_dimensions(int(tokens[0]), int(tokens[1]), label=label)
            except ValueError:
                pass
        return
    if head[:4] in (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"):
        if len(head) < 6:
            _load_fail(label, "Truncated icon header.")
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        count = struct.unpack_from("<H", head, 4)[0]
        if ext != "tga" and (count >= 1 or ext in ("ico", "cur")):
            if count == 0 or count > 512:
                _load_fail(label, "Invalid icon directory count.")
            for i in range(min(count, 64)):
                ep = 6 + i * 16
                if ep + 16 > len(head):
                    break
                off = struct.unpack_from("<I", head, ep + 12)[0]
                if off + 29 <= st.st_size:
                    if off + 29 <= len(head):
                        sub = head[off:off + 29]
                    else:
                        with open(path, "rb") as f:
                            f.seek(off)
                            sub = f.read(29)
                    if sub[:8] == b"\x89PNG\r\n\x1a\n":
                        _inspect_png_ihdr(sub, label)
            return
        if len(head) >= 18 and head[16] in (8, 15, 16, 24, 32):
            w, h = struct.unpack_from("<HH", head, 12)
            if w > 0 and h > 0:
                check_dimensions(w, h, label=label)
        return
    if head[:2] == b"\x1f\x8b":
        if st.st_size > MAX_ZIP_BYTES:
            _load_fail(label, "Compressed file exceeds size limit.")
        dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        sample, total = bytearray(), 0
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    part = dec.decompress(chunk, MAX_SVG_BYTES + 1 - total)
                    total += len(part)
                    if len(sample) < 65536:
                        sample.extend(part[:65536 - len(sample)])
                    if total > MAX_SVG_BYTES or dec.unconsumed_tail:
                        _load_fail(label, "Compressed SVG exceeds uncompressed size limit.")
                tail = dec.flush(MAX_SVG_BYTES + 1 - total)
                total += len(tail)
                if len(sample) < 65536:
                    sample.extend(tail[:65536 - len(sample)])
                if total > MAX_SVG_BYTES:
                    _load_fail(label, "Compressed SVG exceeds uncompressed size limit.")
        except zlib.error as e:
            _load_fail(label, str(e))
        _inspect_svg_text(bytes(sample), label)
        return
    stripped = head[:4096].lstrip().lower()
    if (stripped.startswith(b"<svg") or stripped.startswith(b"<?xml") or
            stripped.startswith(b"<!doctype svg") or
            (stripped.startswith(b"<!--") and b"<svg" in head[:16384].lower())):
        if st.st_size > MAX_SVG_BYTES:
            _load_fail(label, "SVG file exceeds size limit.")
        _inspect_svg_text(head, label)
        return
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        if st.st_size > MAX_ZIP_BYTES:
            _load_fail(label, "Archive exceeds size limit.")
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > 5000:
                    _load_fail(label, "Archive has too many entries.")
                if sum(max(0, zi.file_size) for zi in infos) > MAX_ZIP_BYTES:
                    _load_fail(label, "Archive uncompressed size exceeds limit.")
                names = set(zf.namelist())
                if not ("mergedimage.png" in names or "maindoc.xml" in names or "mimetype" in names):
                    _load_fail(label, "Unsupported archive file.")
                if "mergedimage.png" in names:
                    with zf.open("mergedimage.png", "r") as mf:
                        png_head = mf.read(64)
                    if png_head[:8] == b"\x89PNG\r\n\x1a\n":
                        _inspect_png_ihdr(png_head, label)
        except LoadError:
            raise
        except Exception as e:
            _load_fail(label, str(e))


def _probe_webp(path):
    """Inspect RIFF chunks of a WebP file: returns (is_lossless, is_animated)."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WEBP":
                return False, False
            animated = False
            for _ in range(64):
                ch = f.read(8)
                if len(ch) < 8:
                    break
                cid, clen = struct.unpack("<4sI", ch)
                if cid == b"VP8X" and clen >= 1:
                    flags = f.read(1)
                    if flags and (flags[0] & 0x02):
                        animated = True
                    skip = clen - 1 + (clen & 1)
                    if skip > 0:
                        f.seek(skip, os.SEEK_CUR)
                    continue
                if cid in (b"ANIM", b"ANMF"):
                    return False, True
                if cid == b"VP8L":
                    return not animated, animated
                if cid == b"VP8 ":
                    return False, animated
                if clen > 256 * 1024 * 1024:
                    break
                f.seek(clen + (clen & 1), os.SEEK_CUR)
    except OSError:
        pass
    return False, False


def webp_is_lossless(path):
    """True when `path` is a non-animated lossless (VP8L) WebP file."""
    return _probe_webp(path)[0]


def load_image_info(path):
    """(QImage, format name, info dict) for a file; EXIF orientation applied, first frame / page."""
    QImageReader.setAllocationLimit(_alloc_limit_mb())
    inspect_image_header(path)
    label = os.path.basename(path)
    r = QImageReader(path)
    r.setAutoTransform(True)
    r.setDecideFormatFromContent(True)
    fmt = bytes(r.format()).decode("ascii", "replace").lower()
    multi = r.imageCount() > 1 or r.supportsAnimation()
    s = r.size()
    if s.isValid() and (s.width() > 0 or s.height() > 0):
        check_dimensions(s.width(), s.height(), label=label)
    img = r.read()
    if img.isNull():
        reason = r.errorString() or "unknown error"
        if not os.path.exists(path):
            reason = "The file does not exist."
        _load_fail(label, reason)
    check_image_bounds(img, label=label)
    fmt = fmt or bytes(r.format()).decode("ascii", "replace").lower()
    if fmt in ("jpg",):
        fmt = "jpeg"
    if fmt in ("tif",):
        fmt = "tiff"
    if fmt == "tiff" and img.hasAlphaChannel() and img.depth() == 32:
        exact = _tiff_straight(path, img.size())
        if exact is not None:
            img = exact
    quality = None
    if fmt == "webp":
        lossless, anim = _probe_webp(path)
        if anim:
            multi = True
        elif lossless and not multi:
            quality = 100
    return normalize(img), fmt, {"multi_image": bool(multi), "quality": quality}


def load_image(path):
    """(QImage, format name) for a file; EXIF orientation applied, first frame / page."""
    img, fmt, _info = load_image_info(path)
    return img, fmt


def load_document(path):
    """Open `path` into a Document, preserving multi-image and lossless WebP metadata."""
    img, fmt, info = load_image_info(path)
    return Document(img, os.path.abspath(path), fmt,
                    multi_image=info["multi_image"], quality=info["quality"])


def _tiff_straight(path, size):
    """Qt's TIFF reader premultiplies straight alpha (rounding colours); read 8-bit RGBA
    TIFFs with Pillow instead so semi-transparent pixels stay exact."""
    if size.width() > MAX_SIDE or size.height() > MAX_SIDE or size.width() * size.height() > max_pixels(4):
        return None
    try:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = max_pixels(4) // 2
        with Image.open(path) as pim:
            if pim.mode != "RGBA" or pim.size != (size.width(), size.height()):
                return None
            pim = ImageOps.exif_transpose(pim)
            if pim.size != (size.width(), size.height()):
                return None
            data = pim.tobytes("raw", "BGRA")
        return QImage(data, size.width(), size.height(), size.width() * 4, F.Format_ARGB32).copy()
    except Exception:
        return None


def encode(img, fmt, quality=None):
    """Encoded bytes of the picture in `fmt` (png, jpeg, webp, bmp, tiff)."""
    if fmt == "jpeg" and img.hasAlphaChannel():
        img = flatten_on(img, "#ffffff")
    if fmt == "bmp" and img.depth() == 64:
        img = img.convertToFormat(F.Format_ARGB32 if img.hasAlphaChannel() else F.Format_RGB32)
    if fmt in ("jpeg", "webp") and img.depth() == 64:
        img = img.convertToFormat(F.Format_ARGB32 if img.hasAlphaChannel() else F.Format_RGB32)
    if fmt == "tiff" and img.hasAlphaChannel() and img.depth() == 32:
        data = _tiff_unassociated(img)
        if data is not None:
            return data
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    w = QImageWriter(buf, SAVE_FORMATS[fmt][1])
    if fmt in LOSSY:
        w.setQuality(int(quality if quality is not None else (95 if fmt == "jpeg" else 90)))
    elif fmt == "png":
        w.setQuality(60)                   # zlib level 3: much faster than 6, files ~5 % bigger
    if fmt == "jpeg":
        w.setOptimizedWrite(True)
        w.setProgressiveScanWrite(False)
    if not w.write(img):
        raise OSError(errno.EIO, f"Could not encode the picture as {SAVE_FORMATS[fmt][2]}: {w.errorString()}")
    buf.close()
    return bytes(ba)


def _tiff_unassociated(img):
    """TIFF with straight (unassociated) alpha through Pillow: exact pixels.  Qt's TIFF
    writer premultiplies, which rounds semi-transparent colours."""
    try:
        import io
        from PIL import Image
    except ImportError:
        return None
    img = img.convertToFormat(F.Format_ARGB32)
    b = img.constBits()
    b.setsize(img.sizeInBytes())
    pim = Image.frombuffer("RGBA", (img.width(), img.height()), bytes(b), "raw", "BGRA", img.bytesPerLine(), 1)
    out = io.BytesIO()
    pim.save(out, "TIFF", compression="tiff_lzw")
    return out.getvalue()


def atomic_write(path, data):
    """Write `data` to `path` without ever leaving a half-written file: a temporary file
    in the same folder, fsync, then rename over the target.  The old file stays intact if
    anything fails.  Symlinks are written through; mode is kept."""
    real = os.path.realpath(path)
    folder = os.path.dirname(real) or "."
    tmp = os.path.join(folder, f".{secrets.token_hex(6)}.paint-tmp")
    mode = None
    try:
        st = os.stat(real)
        mode = st.st_mode & 0o7777
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o666)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        if mode is not None:
            os.fchmod(fd, mode)
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp, real)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return real


def save_image(img, path, fmt, quality=None):
    data = encode(img, fmt, quality)
    atomic_write(path, data)
    return len(data)
