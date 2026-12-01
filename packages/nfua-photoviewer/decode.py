"""Decoding pictures, off the GUI thread.

Readers, in this order:
  1. Qt's image plugins (Qt + KDE kimageformats): JPEG, PNG, GIF, WebP, AVIF, HEIC, JXL, TIFF,
     BMP, ICO, SVG, TGA, PSD, EXR, JP2, QOI, camera RAW (libraw) and more.
  2. Pillow, for what Qt cannot read or gets wrong: animated PNG, truncated files, and its
     own rare formats.
  3. ffmpeg (and ImageMagick when installed) as the last resort.

Every picture is shown in sRGB (ICC profiles, CMYK, linear EXR are converted), upright
(EXIF / container orientation) and as RGB32 / ARGB32_Premultiplied, the formats the
raster painter draws fastest.  A picture comes back as a `Picture`: a preview scaled to
the window (what is drawn when the picture fits the window) and, when asked for, the
full-size image for zooming.
"""

import heapq
import io
import itertools
import math
import os
import re
import shutil
import stat as statmod
import struct
import subprocess
import sys
import threading
import zipfile
import zlib

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColorSpace, QImage, QImageIOHandler, QImageReader, QTransform

import folder
import meta

MB = 1 << 20
FULL_LIMIT = 2560 * MB          # the largest picture decoded at full size (bytes as RGB32)
REGION_JPEG = 1024 * MB         # JPEGs above this are shown from decoded pieces instead
BIG = 256 * MB                  # decodes above this run one at a time
MAX_SIDE = 32768                # hard per-axis pixel cap (allows 4K/8K/16K/20K, blocks forged bombs)
MAX_PIXELS = FULL_LIMIT // 4    # hard total pixel cap (~671 MP)
MAX_SVG_BYTES = 16 * MB         # max uncompressed SVG XML payload
MAX_ZIP_BYTES = 256 * MB        # max total uncompressed bytes inside ZIP-based image containers
MAX_EXTERNAL_BYTES = 128 * MB   # max stdout PNG bytes accepted from external fallback decoders
_big_lock = threading.Semaphore(1)
_pil_lock = threading.Lock()

F = QImage.Format
T = QImageIOHandler.Transformation
SRGB = QColorSpace(QColorSpace.NamedColorSpace.SRgb)

VECTOR = {"svg", "svgz"}
NO_UPSCALE_BLUR = {"ico", "cur", "icns", "xbm", "xpm", "wbmp", "pbm"}
MAGICK = shutil.which("magick") or shutil.which("convert")
FFMPEG = shutil.which("ffmpeg")


class DecodeError(Exception):
    """A picture that cannot be shown.  `kind`: damaged | format | large | missing"""

    def __init__(self, kind, detail=""):
        super().__init__(detail or kind)
        self.kind, self.detail = kind, detail


# ---------------------------------------------------------------- Qt warnings per thread
_tls = threading.local()


def qt_message(mode, context, message):
    """Qt message handler: messages of a decode are collected for that decode (they tell
    whether a file was cut short); everything else goes to stderr."""
    sink = getattr(_tls, "sink", None)
    if sink is not None:
        sink.append(message)
        return
    if "QNativeSocketEngine" in message and "wildcard call disconnects" in message:
        return
    try:
        sys.stderr.write(message + "\n")
    except Exception:
        pass


class QtGate:
    """Keeps the GUI thread's own Qt image work (tinted SVG glyphs) apart from the decode
    threads' readers.  Qt's image-plugin lock plus the GIL can deadlock when a worker that
    holds the plugin lock warns (the message handler needs the GIL) while the GUI thread
    holds the GIL and waits for that lock.  Workers share the gate; the GUI takes it
    exclusively and only when no worker is inside Qt (otherwise it draws the fallback and
    retries), and a GUI thread inside the gate keeps every worker out (they wait on a
    Condition, which releases the GIL)."""

    def __init__(self):
        self.cv = threading.Condition()
        self.workers = 0
        self.gui = False
        self.want = False                         # the GUI is waiting: no new worker gets in

    def __enter__(self):                          # worker side (shared)
        with self.cv:
            while self.gui or self.want:
                self.cv.wait()
            self.workers += 1
        return self

    def __exit__(self, *a):
        with self.cv:
            self.workers -= 1
            if self.workers == 0:
                self.cv.notify_all()

    def try_gui(self, wait=0.03):
        """GUI thread: True when it may touch Qt's image readers now (call gui_done() after);
        waits up to `wait` s for the workers inside Qt to finish (new ones are held back)."""
        with self.cv:
            self.want = True
            try:
                ok = self.cv.wait_for(lambda: not self.workers, wait)
            finally:
                self.want = False
            if not ok:
                self.cv.notify_all()
                return False
            self.gui = True
            return True

    def gui_done(self):
        with self.cv:
            self.gui = False
            self.cv.notify_all()


GATE = QtGate()


class _Collect:
    def __enter__(self):
        self.prev = getattr(_tls, "sink", None)
        _tls.sink = self.msgs = []
        return self.msgs

    def __exit__(self, *a):
        _tls.sink = self.prev


_PARTIAL_WORDS = ("premature end", "truncated", "unexpected end", "not enough image data",
                  "incomplete", "read error", "end of file")


def looks_partial(msgs):
    low = " ".join(msgs).lower()
    return any(w in low for w in _PARTIAL_WORDS)


# ---------------------------------------------------------------- the result
class Picture:
    """One decoded picture (or the reason it could not be decoded)."""

    def __init__(self, path, stamp=None):
        self.path = path
        self.stamp = stamp                 # (mtime_ns, size) when decoded
        self.fmt = ""                      # reader format: jpeg, png, raw ...
        self.error = None                  # DecodeError
        self.partial = False               # only part of the file could be read
        self.width = self.height = 0       # full size as displayed (after orientation)
        self.preview = None                # QImage scaled to fit `box` (or the full image)
        self.box = (0, 0)                  # the box the preview was made for
        self.full = None                   # full-size QImage (when decoded)
        self.mips = []                     # full halved again and again (for zooming out)
        self.alpha = False                 # has transparent pixels
        self.frames = 1                    # >1: animation
        self.pages = 1                     # >1: several pages (TIFF ...)
        self.page = 0
        self.vector = False                # SVG: rendered again for every zoom
        self.region_mode = False           # too big: zoomed views are decoded piece by piece
        self.interim = False               # preview is a stand-in (RAW's small embedded preview)
        self.via = ""                      # which reader made it
        self.orientation = 1               # applied by us (RAW, Pillow), for region maps
        self.depth = ""                    # e.g. "8-bit", "16-bit"
        self.color = ""                    # colour space name
        self.view_turns = 0                # extra quarter turns shown but not saved
        self.prefetch = False              # decoded ahead for a neighbour
        self.video = False                 # a video clip: the picture is its poster frame
        self.duration = 0.0                # video length in seconds

    @property
    def ok(self):
        return self.error is None and self.preview is not None and not self.preview.isNull()

    def nbytes(self):
        n = self.preview.sizeInBytes() if self.preview is not None else 0
        if self.full is not None and self.full is not self.preview:
            n += self.full.sizeInBytes()
        for m in self.mips:
            n += m.sizeInBytes()
        return n

    def drop_full(self):
        if self.full is not None and self.full is not self.preview:
            self.full = None
        self.mips = []

    def full_ready(self):
        return self.full is not None or (self.preview is not None and self.preview.width() >= self.width
                                         and self.preview.height() >= self.height)


def file_stamp(path):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size)


def fit_size(w, h, bw, bh, upscale=False):
    """Size of a w x h picture fitted into bw x bh (never enlarged unless asked)."""
    if w <= 0 or h <= 0 or bw <= 0 or bh <= 0:
        return max(1, w), max(1, h)
    s = min(bw / w, bh / h)
    if s >= 1 and not upscale:
        return w, h
    return max(1, round(w * s)), max(1, round(h * s))


# ---------------------------------------------------------------- image normalising
def _alpha_used(img):
    """True when an ARGB image really has a pixel that is not opaque."""
    if not img.hasAlphaChannel():
        return False
    if img.format() not in (F.Format_ARGB32, F.Format_ARGB32_Premultiplied):
        img = img.convertToFormat(F.Format_ARGB32)
    ptr = img.constBits()
    ptr.setsize(img.sizeInBytes())
    mv = memoryview(ptr)
    bpl, w = img.bytesPerLine(), img.width()
    if bpl == w * 4:
        a = bytes(mv[3::4])
        return bool(a.translate(None, b"\xff"))
    for y in range(img.height()):
        row = bytes(mv[y * bpl + 3:y * bpl + w * 4:4])
        if row.translate(None, b"\xff"):
            return True
    return False


def describe_format(img):
    f = img.format()
    if f in (F.Format_Grayscale16, F.Format_RGBA64, F.Format_RGBX64, F.Format_RGBA64_Premultiplied):
        return "16-bit"
    if f in (F.Format_RGBA16FPx4, F.Format_RGBX16FPx4, F.Format_RGBA16FPx4_Premultiplied):
        return "16-bit float"
    if f in (F.Format_RGBA32FPx4, F.Format_RGBX32FPx4, F.Format_RGBA32FPx4_Premultiplied):
        return "32-bit float"
    if f in (F.Format_Mono, F.Format_MonoLSB):
        return "1-bit"
    if f == F.Format_Indexed8:
        return "8-bit palette"
    if f == F.Format_CMYK8888:
        return "CMYK"
    if f == F.Format_Grayscale8:
        return "8-bit grey"
    return "8-bit"


def to_screen(img, alpha=None):
    """sRGB, RGB32 or ARGB32_Premultiplied.  Returns (image, has_alpha)."""
    if img.isNull():
        return img, False
    cs = img.colorSpace()
    if alpha is None:
        alpha = img.hasAlphaChannel() and _alpha_used(img)
    target = F.Format_ARGB32_Premultiplied if alpha else F.Format_RGB32
    if cs.isValid() and cs != SRGB:
        try:
            if img.format() in (F.Format_Indexed8, F.Format_Mono, F.Format_MonoLSB):
                img = img.convertToFormat(F.Format_ARGB32 if alpha else F.Format_RGB32)
            out = img.convertedToColorSpace(SRGB, target)
            if not out.isNull():
                out.setColorSpace(SRGB)
                return out, alpha
        except Exception:
            pass
    if img.format() != target:
        out = img.convertToFormat(target)
        if not out.isNull():
            img = out
    return img, alpha


def smooth_scaled(img, w, h):
    """High quality reduction (area averaging); big reductions go in halving steps."""
    if img.width() == w and img.height() == h:
        return img
    # Qt's smooth scaler averages areas when shrinking; halving huge pictures first
    # keeps its cost down without visible difference
    while img.width() >= w * 4 and img.height() >= h * 4:
        img = img.scaled(img.width() // 2, img.height() // 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


_ORIENT_T = {2: QTransform(-1, 0, 0, 1, 0, 0), 3: QTransform(-1, 0, 0, -1, 0, 0), 4: QTransform(1, 0, 0, -1, 0, 0),
             5: QTransform(0, 1, 1, 0, 0, 0), 6: QTransform(0, 1, -1, 0, 0, 0), 7: QTransform(0, -1, -1, 0, 0, 0),
             8: QTransform(0, -1, 1, 0, 0, 0)}


def oriented(img, orientation):
    """Apply an EXIF orientation to an image (QTransform maps x' = m11 x + m21 y)."""
    t = _ORIENT_T.get(orientation)
    if t is None or img.isNull():
        return img
    return img.transformed(t)


def turned(img, quarter_turns):
    q = quarter_turns % 4
    if not q or img is None or img.isNull():
        return img
    return img.transformed(QTransform().rotate(90 * q))


# ---------------------------------------------------------------- readers & pre-decode limits
def _ensure_alloc_limit():
    limit_mb = FULL_LIMIT // MB
    if QImageReader.allocationLimit() != limit_mb:
        QImageReader.setAllocationLimit(limit_mb)


def _check_dims(w, h, bpp=4, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    """Reject zero/negative, over-side, or over-pixel dimensions before allocating buffers."""
    if w <= 0 or h <= 0:
        raise DecodeError("damaged", "Invalid picture dimensions.")
    if w > max_side or h > max_side or w * h > max_pixels or w * h * bpp > FULL_LIMIT:
        raise DecodeError("large", f"{w:,} × {h:,} pixels".replace(",", " "))


def _svg_len_px(val):
    """Parse an SVG length attribute into pixels; returns None for percentages or invalid values."""
    if not val:
        return None
    s = val.strip().lower()
    if not s or s.endswith("%"):
        return None
    m = re.match(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-z]*)$", s)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    scale = {"": 1.0, "px": 1.0, "pt": 96.0 / 72.0, "pc": 16.0, "in": 96.0,
             "cm": 96.0 / 2.54, "mm": 96.0 / 25.4}.get(unit)
    if scale is None or not math.isfinite(num):
        return None
    return num * scale


def _inspect_svg_text(raw, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    if b"<!entity" in raw.lower():
        raise DecodeError("damaged", "Unsafe XML entity declaration in SVG.")
    low = raw[:16384].lstrip()
    if b"<svg" not in low.lower():
        return
    m = re.search(rb"<svg\b([^>]{0,8192})", raw[:32768], re.IGNORECASE | re.DOTALL)
    if not m:
        return
    attrs = m.group(1).decode("utf-8", "replace")
    wm = re.search(r'\bwidth\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
    hm = re.search(r'\bheight\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
    w = _svg_len_px(wm.group(1)) if wm else None
    h = _svg_len_px(hm.group(1)) if hm else None
    if w is not None and (w <= 0 or w > max_side):
        raise DecodeError("large" if w > max_side else "damaged", f"{int(w)} px wide")
    if h is not None and (h <= 0 or h > max_side):
        raise DecodeError("large" if h > max_side else "damaged", f"{int(h)} px high")
    if w is not None and h is not None and w * h > max_pixels:
        raise DecodeError("large", f"{int(w):,} × {int(h):,} pixels".replace(",", " "))
    if w is None or h is None:
        vm = re.search(r'\bviewBox\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        if vm:
            parts = re.split(r"[\s,]+", vm.group(1).strip())
            if len(parts) == 4:
                try:
                    vw, vh = float(parts[2]), float(parts[3])
                    if math.isfinite(vw) and math.isfinite(vh):
                        if vw > max_side or vh > max_side or (vw > 0 and vh > 0 and vw * vh > max_pixels):
                            raise DecodeError("large", f"{int(vw):,} × {int(vh):,} pixels".replace(",", " "))
                except ValueError:
                    pass


def _inspect_png_ihdr(buf, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    if len(buf) < 29 or buf[12:16] != b"IHDR" or struct.unpack_from(">I", buf, 8)[0] != 13:
        raise DecodeError("damaged", "Truncated or invalid PNG header.")
    w, h = struct.unpack_from(">II", buf, 16)
    bit_depth = buf[24]
    bpp = 8 if bit_depth == 16 else 4
    _check_dims(w, h, bpp=bpp, max_side=max_side, max_pixels=max_pixels)


def _inspect_jpeg(path, head, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    pos = 2
    buf = head
    if len(buf) < 4:
        raise DecodeError("damaged", "Truncated JPEG header.")
    # Walk markers; if large APP segments push SOF beyond initial head, read bounded up to 4 MB.
    limit_read = 4 * MB
    loaded_more = False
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
                raise DecodeError("damaged", "Invalid JPEG marker length.")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if pos + 9 > len(buf):
                    break
                if seg_len < 8:
                    raise DecodeError("damaged", "Truncated JPEG frame header.")
                h, w = struct.unpack_from(">HH", buf, pos + 5)
                if w == 0:
                    raise DecodeError("damaged", "Invalid JPEG width.")
                if h > 0:
                    _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
                elif w > max_side:
                    raise DecodeError("large", f"{w:,} px wide".replace(",", " "))
                return
            pos += 2 + seg_len
        if loaded_more:
            return
        loaded_more = True
        with open(path, "rb") as f:
            buf = f.read(limit_read)
        if pos >= len(buf):
            return


def _inspect_tiff(path, head, st_size, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    if len(head) < 8:
        raise DecodeError("damaged", "Truncated TIFF header.")
    bo = "<" if head[:2] == b"II" else ">"
    magic = struct.unpack_from(bo + "H", head, 2)[0]
    if magic == 43:
        # BigTIFF: check first IFD width/length if accessible
        if len(head) < 16:
            raise DecodeError("damaged", "Truncated BigTIFF header.")
        return
    if magic != 42:
        raise DecodeError("damaged", "Invalid TIFF header.")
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
    w = h = bps = spp = 0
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
        elif tag == 277:
            spp = val
    if w > 0 and h > 0:
        bpp = 8 if bps == 16 else 4
        _check_dims(w, h, bpp=bpp, max_side=max_side, max_pixels=max_pixels)


def inspect_media_header(path, st_size=None, head=None, max_side=MAX_SIDE, max_pixels=MAX_PIXELS):
    """Pre-decode header & container validation before any Qt/Pillow/ffmpeg buffer allocation."""
    if st_size is None:
        st = os.stat(path)
        st_size = st.st_size
    if st_size == 0:
        raise DecodeError("damaged", "The file is empty.")
    if head is None:
        head = _read_head(path, 65536)
    if not head:
        raise DecodeError("damaged", "The file is empty.")

    ext = folder.ext_of(os.path.basename(path))

    # PNG / APNG
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        _inspect_png_ihdr(head, max_side=max_side, max_pixels=max_pixels)
        return head

    # JPEG
    if head[:2] == b"\xff\xd8":
        _inspect_jpeg(path, head, max_side=max_side, max_pixels=max_pixels)
        return head

    # BMP
    if head[:2] == b"BM":
        if len(head) < 26:
            raise DecodeError("damaged", "Truncated BMP header.")
        dib = struct.unpack_from("<I", head, 14)[0]
        if dib == 12:
            w, h = struct.unpack_from("<HH", head, 18)
        elif dib >= 40:
            w, h_raw = struct.unpack_from("<ii", head, 18)
            if w <= 0 or h_raw == 0:
                raise DecodeError("damaged", "Invalid BMP dimensions.")
            h = abs(h_raw)
        else:
            raise DecodeError("damaged", "Invalid BMP header.")
        _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        return head

    # GIF
    if head[:6] in (b"GIF87a", b"GIF89a"):
        if len(head) < 13:
            raise DecodeError("damaged", "Truncated GIF header.")
        w, h = struct.unpack_from("<HH", head, 6)
        _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        return head

    # WebP
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        if len(head) < 20:
            raise DecodeError("damaged", "Truncated WebP header.")
        chunk = head[12:16]
        if chunk == b"VP8 ":
            if len(head) < 30:
                raise DecodeError("damaged", "Truncated WebP VP8 header.")
            if head[23:26] == b"\x9d\x01\x2a":
                w = struct.unpack_from("<H", head, 26)[0] & 0x3FFF
                h = struct.unpack_from("<H", head, 28)[0] & 0x3FFF
                _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        elif chunk == b"VP8L":
            if len(head) < 25 or head[20] != 0x2F:
                raise DecodeError("damaged", "Truncated WebP VP8L header.")
            bits = struct.unpack_from("<I", head, 21)[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        elif chunk == b"VP8X":
            if len(head) < 30:
                raise DecodeError("damaged", "Truncated WebP VP8X header.")
            w = int.from_bytes(head[24:27], "little") + 1
            h = int.from_bytes(head[27:30], "little") + 1
            _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        return head

    # TIFF (skip RAW extensions where IFD0 may be a thumbnail)
    if head[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+") and ext not in folder.RAW_EXT:
        _inspect_tiff(path, head, st_size, max_side=max_side, max_pixels=max_pixels)
        return head

    # PSD / PSB
    if head[:4] == b"8BPS":
        if len(head) < 26:
            raise DecodeError("damaged", "Truncated PSD header.")
        ver = struct.unpack_from(">H", head, 4)[0]
        if ver not in (1, 2):
            raise DecodeError("damaged", "Invalid PSD version.")
        h, w = struct.unpack_from(">II", head, 14)
        depth = struct.unpack_from(">H", head, 22)[0]
        _check_dims(w, h, bpp=8 if depth == 16 else 4, max_side=max_side, max_pixels=max_pixels)
        return head

    # QOI
    if head[:4] == b"qoif":
        if len(head) < 14:
            raise DecodeError("damaged", "Truncated QOI header.")
        w, h = struct.unpack_from(">II", head, 4)
        _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        return head

    # PNM (P1..P6)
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
                w, h = int(tokens[0]), int(tokens[1])
                _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
            except ValueError:
                pass
        return head

    # ICO / CUR (note: uncompressed true-color TGA also starts with 00 00 02 00, with bytes 4:6 == 00 00)
    if head[:4] in (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"):
        if len(head) < 6:
            raise DecodeError("damaged", "Truncated icon header.")
        count = struct.unpack_from("<H", head, 4)[0]
        if ext != "tga" and (count >= 1 or ext in ("ico", "cur")):
            if count == 0 or count > 512:
                raise DecodeError("damaged" if count == 0 else "large", "Invalid icon directory count.")
            for i in range(min(count, 64)):
                ep = 6 + i * 16
                if ep + 16 > len(head):
                    break
                off = struct.unpack_from("<I", head, ep + 12)[0]
                if off + 29 <= st_size:
                    if off + 29 <= len(head):
                        sub = head[off:off + 29]
                    else:
                        with open(path, "rb") as f:
                            f.seek(off)
                            sub = f.read(29)
                    if sub[:8] == b"\x89PNG\r\n\x1a\n":
                        _inspect_png_ihdr(sub, max_side=max_side, max_pixels=max_pixels)
            return head
        if len(head) >= 18 and head[16] in (8, 15, 16, 24, 32):
            w, h = struct.unpack_from("<HH", head, 12)
            if w > 0 and h > 0:
                _check_dims(w, h, max_side=max_side, max_pixels=max_pixels)
        return head

    # Gzip-compressed SVGZ (bounded decompression prevents gzip bombs)
    if head[:2] == b"\x1f\x8b":
        if st_size > MAX_ZIP_BYTES:
            raise DecodeError("large", "Compressed SVG exceeds size limit.")
        dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
        sample = bytearray()
        total = 0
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
                        raise DecodeError("large", "Compressed SVG exceeds uncompressed size limit.")
                tail = dec.flush(MAX_SVG_BYTES + 1 - total)
                total += len(tail)
                if len(sample) < 65536:
                    sample.extend(tail[:65536 - len(sample)])
                if total > MAX_SVG_BYTES:
                    raise DecodeError("large", "Compressed SVG exceeds uncompressed size limit.")
        except zlib.error as e:
            raise DecodeError("damaged", str(e))
        _inspect_svg_text(bytes(sample), max_side=max_side, max_pixels=max_pixels)
        return head

    # Plain SVG / XML
    stripped = head[:4096].lstrip().lower()
    if (stripped.startswith(b"<svg") or stripped.startswith(b"<?xml") or
            stripped.startswith(b"<!doctype svg") or
            (stripped.startswith(b"<!--") and b"<svg" in head[:16384].lower())):
        if st_size > MAX_SVG_BYTES:
            raise DecodeError("large", "SVG file exceeds size limit.")
        _inspect_svg_text(head, max_side=max_side, max_pixels=max_pixels)
        return head

    # ZIP-based containers (ORA / KRA vs plain zip / zip bombs)
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        if st_size > MAX_ZIP_BYTES:
            raise DecodeError("large", "Archive exceeds size limit.")
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > 5000:
                    raise DecodeError("large", "Archive has too many entries.")
                total_uncomp = sum(max(0, zi.file_size) for zi in infos)
                if total_uncomp > MAX_ZIP_BYTES:
                    raise DecodeError("large", "Archive uncompressed size exceeds limit.")
                names = set(zf.namelist())
                is_layered = "mergedimage.png" in names or "maindoc.xml" in names or "mimetype" in names
                if not is_layered:
                    raise DecodeError("format", "Archive is not a supported image.")
                if "mergedimage.png" in names:
                    with zf.open("mergedimage.png", "r") as mf:
                        png_head = mf.read(64)
                    if png_head[:8] == b"\x89PNG\r\n\x1a\n":
                        _inspect_png_ihdr(png_head, max_side=max_side, max_pixels=max_pixels)
        except DecodeError:
            raise
        except Exception as e:
            raise DecodeError("damaged", str(e))
        return head

    return head


def _reader(path, fmt=None):
    _ensure_alloc_limit()
    r = QImageReader(path, fmt.encode()) if fmt else QImageReader(path)
    r.setAutoTransform(True)
    return r


def _swaps(r):
    try:
        return bool(r.transformation() & T.TransformationRotate90)
    except TypeError:
        return False


def is_apng(head):
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    a, i = head.find(b"acTL"), head.find(b"IDAT")
    return a > 0 and (i < 0 or a < i)


def _pil_open(path):
    import warnings
    warnings.filterwarnings("ignore", module=r"PIL\..*")
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS // 2
    return Image.open(path)


def pil_to_qimage(im):
    from PIL import ImageOps
    try:
        im = ImageOps.exif_transpose(im) or im
    except Exception:
        pass
    icc = im.info.get("icc_profile")
    mode = im.mode
    if mode == "CMYK" or mode == "YCbCr" or mode == "LAB":
        im = im.convert("RGB")
    elif mode not in ("RGB", "RGBA"):
        has_a = "A" in mode or "transparency" in im.info
        im = im.convert("RGBA" if has_a else "RGB")
    w, h = im.size
    if im.mode == "RGBA":
        data = im.tobytes("raw", "RGBA")
        q = QImage(data, w, h, w * 4, F.Format_RGBA8888).copy()
    else:
        data = im.tobytes("raw", "RGB")
        q = QImage(data, w, h, w * 3, F.Format_RGB888).copy()
    if icc and mode not in ("CMYK",):
        cs = QColorSpace.fromIccProfile(QByteArray(icc))
        if cs.isValid():
            q.setColorSpace(cs)
    return q


def decode_pillow(path, page=0):
    """(QImage, partial, frames, pages, fmt) through Pillow, or raises DecodeError."""
    try:
        from PIL import Image, ImageFile
    except ImportError:
        raise DecodeError("format")
    inspect_media_header(path)
    with _pil_lock:
        partial = False
        try:
            im = _pil_open(path)
        except Image.DecompressionBombError as e:
            raise DecodeError("large", str(e))
        except Exception as e:
            raise DecodeError("format", str(e))
        try:
            _check_dims(*im.size)
            try:
                frames = getattr(im, "n_frames", 1) or 1     # a broken layer table raises here
            except Exception as e:
                raise DecodeError("damaged", str(e))
            fmt = (im.format or "").lower()
            if page:
                im.seek(min(page, frames - 1))
                _check_dims(*im.size)
            try:
                im.load()
            except Image.DecompressionBombError as e:
                raise DecodeError("large", str(e))
            except Exception:
                ImageFile.LOAD_TRUNCATED_IMAGES = True
                try:
                    try:
                        im.close()                    # the failed attempt's file handle
                    except Exception:
                        pass
                    im = _pil_open(path)
                    _check_dims(*im.size)
                    if page:
                        im.seek(min(page, frames - 1))
                        _check_dims(*im.size)
                    im.load()
                    partial = True
                except DecodeError:
                    raise
                except Image.DecompressionBombError as e:
                    raise DecodeError("large", str(e))
                except Exception as e:
                    raise DecodeError("damaged", str(e))
                finally:
                    ImageFile.LOAD_TRUNCATED_IMAGES = False
            q = pil_to_qimage(im)
            animated = bool(getattr(im, "is_animated", False))
        finally:
            try:
                im.close()
            except Exception:
                pass
    return q, partial, (frames if animated else 1), (1 if animated else frames), fmt


def decode_external(path):
    """Last resort: ffmpeg (or ImageMagick) turns the file into a PNG."""
    inspect_media_header(path)
    cmds = []
    if MAGICK:
        cmds.append([MAGICK, path + "[0]", "png:-"] if MAGICK.endswith("convert")
                    else [MAGICK, path + "[0]", "png:-"])
    if FFMPEG:
        cmds.append([FFMPEG, "-v", "error", "-nostdin", "-i", path, "-frames:v", "1", "-an",
                     "-f", "image2pipe", "-c:v", "png", "-"])
    for cmd in cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and r.stdout[:8] == b"\x89PNG\r\n\x1a\n":
            if len(r.stdout) > MAX_EXTERNAL_BYTES:
                raise DecodeError("large", "Decoded image output exceeds limit.")
            _inspect_png_ihdr(r.stdout[:64])
            img = QImage.fromData(r.stdout, "PNG")
            if not img.isNull():
                _check_dims(img.width(), img.height())
                return img, os.path.basename(cmd[0])
    raise DecodeError("format")


# ---------------------------------------------------------------- main entry points
def _check_file(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise DecodeError("missing", "The file no longer exists.")
    except OSError as e:
        raise DecodeError("missing", e.strerror or str(e))
    if not statmod.S_ISREG(st.st_mode):
        raise DecodeError("format", "Not a regular file.")
    if st.st_size == 0:
        raise DecodeError("damaged", "The file is empty.")
    return (st.st_mtime_ns, st.st_size)


def _read_head(path, n=65536):
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except PermissionError as e:
        raise DecodeError("denied", e.strerror or str(e))
    except OSError as e:
        raise DecodeError("missing", e.strerror or str(e))


def decode(path, box, page=0, full=False, dpr=1.0, prefetch=False):
    """Decode `path` for a window whose picture area is box=(w, h) device pixels.

    full=True also keeps the full-size image (for zooming).  prefetch=True: a neighbour
    decoded ahead; huge pictures are left for when they are really shown (error kind
    "deferred").  Never raises: errors end up in Picture.error."""
    pic = Picture(path)
    pic.prefetch = prefetch
    try:
        pic.stamp = _check_file(path)
        with _Collect():                       # reader chatter about broken files stays quiet
            _decode(pic, box, page, full, dpr)
        if pic.preview is None or pic.preview.isNull():
            raise DecodeError("damaged")
    except DecodeError as e:
        pic.error = e
        pic.preview = pic.full = None
    except MemoryError:
        pic.error = DecodeError("large", "Not enough memory.")
        pic.preview = pic.full = None
    except Exception as e:                       # a reader bug on a strange file: still just "damaged"
        pic.error = DecodeError("damaged", f"{type(e).__name__}: {e}")
        pic.preview = pic.full = None
    pic.box = tuple(box)
    return pic


def _finish(pic, img, box, full, alpha=None):
    """From a decoded full-size image: the preview for `box`, and the full one when wanted."""
    pic.width, pic.height = img.width(), img.height()
    if not pic.depth:
        pic.depth = describe_format(img)
    cs = img.colorSpace()
    if not pic.color:
        pic.color = cs.description() if cs.isValid() else ""
    fw, fh = fit_size(img.width(), img.height(), *box)
    if (fw, fh) == (img.width(), img.height()):
        img, pic.alpha = to_screen(img, alpha)
        pic.preview = pic.full = img
        return
    big = img
    if big.format() not in (F.Format_RGB32, F.Format_ARGB32_Premultiplied, F.Format_ARGB32):
        conv = big.convertToFormat(F.Format_ARGB32 if big.hasAlphaChannel() else F.Format_RGB32)
        if not conv.isNull():
            conv.setColorSpace(big.colorSpace())
            big = conv
    small = smooth_scaled(big, fw, fh)
    small.setColorSpace(big.colorSpace())
    pic.preview, pic.alpha = to_screen(small, alpha)
    if full:
        pic.full, _ = to_screen(big, pic.alpha)


def _decode(pic, box, page, full, dpr):
    path = pic.path
    ext = folder.ext_of(os.path.basename(path))
    st_size = pic.stamp[1] if pic.stamp else None
    head = inspect_media_header(path, st_size=st_size)
    if ext in folder.VIDEO_EXT:
        return _decode_video(pic, box)
    if is_apng(head):
        return _decode_pillow(pic, box, page, full)
    if ext in folder.RAW_EXT and _has_raw_reader() and head[:4] not in (b"\x89PNG", b"GIF8") \
            and head[:3] != b"\xff\xd8\xff":
        try:
            return _decode_raw(pic, box, full)
        except DecodeError as e:
            if e.kind == "large":
                raise
    r = _reader(path)
    fmt = bytes(r.format()).decode()
    if not fmt:
        if r.error() == QImageReader.ImageReaderError.FileNotFoundError:
            raise DecodeError("missing", "The file cannot be read.")
        return _decode_fallback(pic, box, page, full, why="format")
    pic.fmt = fmt
    if fmt in VECTOR:
        return _decode_vector(pic, r, box, dpr)
    count = r.imageCount()
    animated = r.supportsAnimation() and (count > 1 or count <= 0) and fmt not in ("tiff", "tif")
    if fmt in ("ico", "cur", "icns") and count > 1:
        return _decode_icon(pic, path, fmt, box)
    if not animated and count > 1:
        pic.pages = count
        pic.page = max(0, min(page, count - 1))
        if pic.page:
            r.jumpToImage(pic.page)
    stored = r.size()
    swap = _swaps(r)
    sw, sh = stored.width(), stored.height()
    if sw > 0 and sh > 0:
        dw, dh = (sh, sw) if swap else (sw, sh)
        nbytes = sw * sh * 4
        if fmt == "jpeg":
            if sw > MAX_SIDE or sh > MAX_SIDE or sw * sh > MAX_PIXELS:
                raise DecodeError("large", f"{dw:,} × {dh:,} pixels".replace(",", " "))
            return _decode_jpeg(pic, r, box, full, (sw, sh), (dw, dh), swap, nbytes)
        if sw > MAX_SIDE or sh > MAX_SIDE or sw * sh > MAX_PIXELS or nbytes > FULL_LIMIT:
            raise DecodeError("large", f"{dw:,} × {dh:,} pixels".replace(",", " "))
        if nbytes > BIG and pic.prefetch:
            raise DecodeError("deferred")
    else:
        nbytes = 0
    with _Collect() as msgs:
        if nbytes > BIG:
            with _big_lock:
                img = r.read()
        else:
            img = r.read()
    if img.isNull():
        return _decode_fallback(pic, box, page, full, why="damaged", detail=r.errorString(), msgs=msgs)
    _check_dims(img.width(), img.height())
    pic.partial = looks_partial(msgs)
    if animated:
        pic.frames = count if count > 1 else 2
    pic.via = "qt"
    _finish(pic, img, box, full)


def _decode_jpeg(pic, r, box, full, stored, disp, swap, nbytes):
    sw, sh = stored
    dw, dh = disp
    if sw > MAX_SIDE or sh > MAX_SIDE or sw * sh > MAX_PIXELS:
        raise DecodeError("large", f"{dw:,} × {dh:,} pixels".replace(",", " "))
    fw, fh = fit_size(dw, dh, *box)
    region = nbytes > REGION_JPEG
    want_full = full and not region
    k = 1
    if not want_full:
        # libjpeg shrinks by 1/2, 1/4, 1/8 while decoding: pick the smallest that still
        # covers the preview, then finish with an area-averaging scale
        tw, th = (fh, fw) if swap else (fw, fh)
        for cand in (8, 4, 2):
            if math.ceil(sw / cand) >= tw and math.ceil(sh / cand) >= th:
                k = cand
                break
        if k > 1:
            r.setScaledSize(QSize(math.ceil(sw / k), math.ceil(sh / k)))
    if region and k == 1:
        raise DecodeError("large", f"{dw:,} × {dh:,} pixels".replace(",", " "))
    if k == 1 and nbytes > BIG and pic.prefetch:
        raise DecodeError("deferred")
    with _Collect() as msgs:
        if k == 1 and nbytes > BIG:
            with _big_lock:
                img = r.read()
        else:
            img = r.read()
    if img.isNull():
        return _decode_fallback(pic, box, 0, full, why="damaged", detail=r.errorString(), msgs=msgs)
    pic.partial = looks_partial(msgs)
    pic.via = "qt"
    pic.region_mode = region
    if k == 1:
        _finish(pic, img, box, full, alpha=False)
        return
    # scaled decode: the picture's real size is the stored one
    pic.depth = describe_format(img)
    cs = img.colorSpace()
    pic.color = cs.description() if cs.isValid() else ""
    small = smooth_scaled(img, fw, fh) if (img.width(), img.height()) != (fw, fh) else img
    small.setColorSpace(cs)
    pic.preview, pic.alpha = to_screen(small, False)
    pic.width, pic.height = dw, dh


def _decode_vector(pic, r, box, dpr):
    size = r.size()
    if not size.isValid() or size.isEmpty():
        size = QSize(512, 512)
    if size.width() > MAX_SIDE or size.height() > MAX_SIDE or size.width() * size.height() > MAX_PIXELS:
        raise DecodeError("large", f"{size.width():,} × {size.height():,} pixels".replace(",", " "))
    w, h = max(1, round(size.width() * dpr)), max(1, round(size.height() * dpr))
    _check_dims(w, h)
    pic.vector = True
    pic.width, pic.height = w, h
    fw, fh = fit_size(w, h, *box)
    r.setScaledSize(QSize(fw, fh))
    with _Collect() as msgs:
        img = r.read()
    if img.isNull():
        raise DecodeError("damaged", r.errorString())
    pic.via = "qt"
    pic.depth = "vector"
    pic.preview, pic.alpha = to_screen(img)
    pic.full = None


def render_vector(path, full_w, full_h, clip):
    """Part `clip` (QRect) of an SVG drawn at full_w x full_h device pixels."""
    if clip.isEmpty() or clip.width() > MAX_SIDE or clip.height() > MAX_SIDE or clip.width() * clip.height() > MAX_PIXELS:
        return QImage()
    r = _reader(path)
    r.setScaledSize(QSize(full_w, full_h))
    r.setScaledClipRect(clip)
    img = r.read()
    out, _ = to_screen(img, True)
    return out


def render_jpeg_region(path, disp_w, disp_h, scale, clip, orientation):
    """Part `clip` (QRect in displayed coordinates at `scale`) of a huge JPEG."""
    r = _reader(path)
    r.setAutoTransform(False)
    sw, sh = (disp_h, disp_w) if meta.swaps_axes(orientation) else (disp_w, disp_h)
    tw, th = max(1, round(sw * scale)), max(1, round(sh * scale))
    # the clip in stored coordinates
    W, H = (th, tw) if meta.swaps_axes(orientation) else (tw, th)        # displayed scaled size
    x, y, w, h = clip.x(), clip.y(), clip.width(), clip.height()
    m = meta._MATS.get(orientation, meta._MATS[1])
    # displayed point (X, Y) = M · stored (x, y) + offset;  invert on the rectangle corners
    corners = [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
    a, b, c, d = m
    det = a * d - b * c
    pts = []
    for X, Y in corners:
        X0 = X - (W if (a < 0 or b < 0) else 0)
        Y0 = Y - (H if (c < 0 or d < 0) else 0)
        pts.append(((d * X0 - b * Y0) / det, (-c * X0 + a * Y0) / det))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    srect = QRect(int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))
    srect = srect.intersected(QRect(0, 0, tw, th))
    if srect.isEmpty():
        return QImage()
    if (tw, th) != (sw, sh):
        r.setScaledSize(QSize(tw, th))
    r.setScaledClipRect(srect)
    with _big_lock:
        img = r.read()
    if img.isNull():
        return img
    img = oriented(img, orientation)
    out, _ = to_screen(img, False)
    return out


def _decode_icon(pic, path, fmt, box):
    """Icons hold several sizes: show the largest (and deepest)."""
    r = _reader(path, fmt)
    best, best_key = None, None
    n = r.imageCount()
    for i in range(min(n, 64)):
        if i and not r.jumpToImage(i):
            break
        s = r.size()
        if s.isValid() and (s.width() > MAX_SIDE or s.height() > MAX_SIDE or s.width() * s.height() > MAX_PIXELS):
            continue
        img = r.read()
        if img.isNull():
            continue
        if img.width() > MAX_SIDE or img.height() > MAX_SIDE or img.width() * img.height() > MAX_PIXELS:
            continue
        key = (img.width() * img.height(), img.depth())
        if best_key is None or key > best_key:
            best, best_key = img, key
    if best is None:
        raise DecodeError("damaged", r.errorString())
    pic.via = "qt"
    _finish(pic, best, box, True)


def _has_raw_reader():
    return b"raw" in [bytes(f) for f in QImageReader.supportedImageFormats()]


def _raw_size(path):
    """Size libraw will produce (already turned by the camera's orientation)."""
    _ensure_alloc_limit()
    r = QImageReader(path, b"raw")
    s = r.size()
    return (s.width(), s.height()) if s.isValid() else (0, 0)


def _thumb_upright(img, orientation, size):
    """libraw turns the RAW itself but not the embedded preview."""
    if orientation == 1 or img.isNull():
        return img
    if meta.swaps_axes(orientation) and size[0] and size[1] and \
            (img.width() > img.height()) == (size[0] > size[1]):
        return img                               # already standing the right way
    return oriented(img, orientation)


def _decode_raw(pic, box, full):
    path = pic.path
    orientation = meta.raw_orientation(path)
    disp = _raw_size(path)
    if disp[0] > 0 and disp[1] > 0:
        _check_dims(disp[0], disp[1])
    pic.fmt = "raw"
    pic.orientation = orientation
    # the camera's own JPEG preview first: instant, and what the camera showed
    r = QImageReader(path, b"raw")
    r.setQuality(0)
    with _Collect():
        thumb = r.read()
    if not thumb.isNull():
        _check_dims(thumb.width(), thumb.height())
        thumb = _thumb_upright(thumb, orientation, disp)
        long_t = max(thumb.width(), thumb.height())
        long_s = max(disp)
        if long_s == 0 or long_t >= 0.9 * long_s:
            pic.via = "raw preview"
            _finish(pic, thumb, box, True)
            return
        if long_t >= 320:
            # a small preview: show it now, the RAW itself is decoded next
            pic.via = "raw preview"
            pic.interim = True
            _finish(pic, thumb, box, False)
            pic.width, pic.height = disp
            pic.full = None
            return
    _decode_raw_full(pic, box, full, disp)


def _decode_raw_full(pic, box, full, disp):
    if pic.prefetch:
        raise DecodeError("deferred")               # libraw takes a second or more: only when shown
    r = QImageReader(pic.path, b"raw")
    fw, fh = fit_size(disp[0], disp[1], *box)
    half = not full and disp[0] and max(disp) // 2 >= max(fw, fh)
    if half:
        r.setQuality(5)                         # libraw half-size: 4x faster
    with _Collect() as msgs:
        with _big_lock:
            img = r.read()
    if img.isNull():
        raise DecodeError("damaged", r.errorString())
    pic.via = "libraw"
    pic.interim = False
    pic.partial = looks_partial(msgs)
    _finish(pic, img, box, full and not half)
    if half:
        pic.width, pic.height = disp
        pic.full = None
    pic.depth = "RAW"


def _decode_video(pic, box):
    """A video clip: its poster frame, shown like a picture with a play button."""
    img, dur = video_frame(pic.path)
    if img is None:
        raise DecodeError("format" if not FFMPEG else "damaged", "No picture could be taken from this video.")
    pic.video = True
    pic.duration = dur
    pic.fmt = "video"
    pic.via = "ffmpeg"
    pic.depth = "video"
    _finish(pic, img, box, True, alpha=False)


def _decode_pillow(pic, box, page, full):
    q, partial, frames, pages, fmt = decode_pillow(pic.path, page)
    pic.via = "pillow"
    pic.fmt = pic.fmt or fmt or "pillow"
    pic.partial = pic.partial or partial
    pic.frames, pic.pages, pic.page = frames, pages, min(page, max(0, pages - 1))
    _finish(pic, q, box, full)


def _decode_fallback(pic, box, page, full, why, detail="", msgs=()):
    try:
        return _decode_pillow(pic, box, page, full)
    except DecodeError as e:
        if e.kind == "large":
            raise
        pillow_err = e
    try:
        img, tool = decode_external(pic.path)
    except DecodeError:
        if why == "format" and pillow_err.kind == "damaged":
            raise pillow_err
        known = folder.ext_of(os.path.basename(pic.path)) in folder.ALL_EXT
        # a file named like a picture that nothing can read is damaged; an unknown kind
        # of file is a format we do not support
        raise DecodeError("damaged" if (pic.fmt or known or why != "format") else "format",
                          detail or pillow_err.detail)
    pic.via = tool
    pic.fmt = pic.fmt or tool
    _finish(pic, img, box, full)


def decode_full(path, page=0, pic=None):
    """The full-size image (screen-ready) of a still picture.  None when too large or broken."""
    try:
        return _decode_full(path, page, pic)
    except (DecodeError, OSError, MemoryError, ValueError, SyntaxError, EOFError):
        return None


def _decode_full(path, page=0, pic=None):
    inspect_media_header(path)
    if pic is not None and pic.fmt == "raw":
        disp = _raw_size(path)
        if disp[0] > MAX_SIDE or disp[1] > MAX_SIDE or disp[0] * disp[1] > MAX_PIXELS or disp[0] * disp[1] * 4 > FULL_LIMIT:
            return None
        tmp = Picture(path)
        _decode_raw_full(tmp, (disp[0] or 1, disp[1] or 1), True, disp)
        return tmp.full if tmp.full is not None else tmp.preview
    if pic is not None and pic.video:
        img, _ = video_frame(path)
        return to_screen(img, False)[0] if img is not None else None
    if pic is not None and pic.via == "pillow":
        q, *_ = decode_pillow(path, page)
        out, _ = to_screen(q, pic.alpha)
        return out
    with _Collect():
        r = _reader(path)
        if page:
            r.jumpToImage(page)
        s = r.size()
        fmt = bytes(r.format())
    if s.isValid() and (s.width() > MAX_SIDE or s.height() > MAX_SIDE or s.width() * s.height() > MAX_PIXELS
                        or s.width() * s.height() * 4 > (REGION_JPEG if fmt == b"jpeg" else FULL_LIMIT)):
        return None
    with _Collect():
        if s.isValid() and s.width() * s.height() * 4 > BIG:
            with _big_lock:
                img = r.read()
        else:
            img = r.read()
    if img.isNull():
        try:
            img, *_ = decode_pillow(path, page)
        except DecodeError:
            return None
    _check_dims(img.width(), img.height())
    out, _ = to_screen(img, pic.alpha if pic is not None else None)
    return out


def video_frame(path, size=None, at=None):
    """(QImage, duration seconds) of a video's poster frame (ffmpeg), or (None, 0)."""
    if not FFMPEG:
        return None, 0.0
    dur = 0.0
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=nw=1:nk=1", path], capture_output=True, text=True, timeout=15)
        dur = float(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    t = at if at is not None else (min(1.0, dur * 0.1) if dur else 0)
    vf = ["-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease"] if size else []
    cmd = [FFMPEG, "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", "-an"] + vf + \
        ["-f", "image2pipe", "-c:v", "ppm", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None, dur
    if r.returncode or not r.stdout:
        if t > 0:
            return video_frame(path, size, 0)
        return None, dur
    img = QImage.fromData(r.stdout, "PPM")
    return (img if not img.isNull() else None), dur



def make_mips(full, smallest):
    """full halved again and again, down to about `smallest` (w, h)."""
    out, img = [], full
    while img.width() // 2 >= smallest[0] * 0.75 and img.height() // 2 >= smallest[1] * 0.75 and img.width() > 64:
        img = img.scaled(img.width() // 2, img.height() // 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
        out.append(img)
        if len(out) > 12:
            break
    return out


# ---------------------------------------------------------------- animation frames
class FrameSource:
    """Frames of an animated picture, one after another (loops back to the first)."""

    def __init__(self, path, fmt, via, box):
        self.path, self.fmt, self.via, self.box = path, fmt, via, box
        self.r = None
        self.pil = None
        self.index = 0
        self.count = 0

    def _open(self):
        inspect_media_header(self.path)
        if self.via == "pillow":
            self.pil = _pil_open(self.path)
            _check_dims(*self.pil.size)
            self.count = getattr(self.pil, "n_frames", 1)
        else:
            self.r = _reader(self.path)
            s = self.r.size()
            if s.isValid() and (s.width() > MAX_SIDE or s.height() > MAX_SIDE or s.width() * s.height() > MAX_PIXELS):
                raise DecodeError("large", f"{s.width():,} × {s.height():,} pixels".replace(",", " "))
            self.count = self.r.imageCount()
        self.index = 0

    def next(self):
        """(QImage, delay_ms, last) or None when the file ends early or breaks."""
        if self.r is None and self.pil is None:
            self._open()
        if self.pil is not None:
            if self.index >= self.count:
                return None
            try:
                with _pil_lock:
                    self.pil.seek(self.index)
                    delay = int(self.pil.info.get("duration", 100) or 100)
                    img = pil_to_qimage(self.pil.convert("RGBA"))
            except Exception:
                return None
        else:
            with _Collect():
                img = self.r.read()
            if img.isNull():
                return None
            delay = self.r.nextImageDelay()
        self.index += 1
        if delay <= 10:
            delay = 100 if self.fmt == "gif" else max(delay, 20)
        fw, fh = fit_size(img.width(), img.height(), *self.box)
        if (fw, fh) != (img.width(), img.height()):
            img = smooth_scaled(img.convertToFormat(F.Format_ARGB32), fw, fh)
        img, _ = to_screen(img, img.hasAlphaChannel())
        last = (self.count > 0 and self.index >= self.count)
        return img, delay, last

    def close(self):
        if self.pil is not None:
            try:
                self.pil.close()
            except Exception:
                pass
        self.r = self.pil = None


# ---------------------------------------------------------------- worker threads
class Job:
    __slots__ = ("prio", "seq", "fn", "key", "cancelled", "started", "result", "error", "info")

    def __init__(self, prio, key, fn, **info):
        self.prio, self.key, self.fn, self.info = prio, key, fn, info
        self.cancelled = self.started = False
        self.result = self.error = None
        self.seq = 0

    def __lt__(self, other):
        return (self.prio, self.seq) < (other.prio, other.seq)


class Pool(QObject):
    """A few worker threads taking the most urgent job first."""
    done = pyqtSignal(object)

    def __init__(self, threads=3, parent=None):
        super().__init__(parent)
        self.heap = []
        self.cv = threading.Condition()
        self.seq = itertools.count()
        self.stopping = False
        self.busy = 0
        self.threads = []
        for i in range(threads):
            t = threading.Thread(target=self._run, name=f"decode-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def submit(self, job):
        job.seq = next(self.seq)
        with self.cv:
            heapq.heappush(self.heap, job)
            self.cv.notify()
        return job

    def pending(self):
        with self.cv:
            return len(self.heap) + self.busy

    def _run(self):
        while True:
            with self.cv:
                while not self.heap and not self.stopping:
                    self.cv.wait()
                if self.stopping:
                    return
                job = heapq.heappop(self.heap)
                if job.cancelled:
                    continue
                job.started = True
                self.busy += 1
            try:
                with GATE:
                    job.result = job.fn()
            except BaseException as e:            # a decoder bug must never kill the worker
                job.error = e
            finally:
                with self.cv:
                    self.busy -= 1
            try:
                self.done.emit(job)
            except RuntimeError:
                return

    def stop(self):
        with self.cv:
            self.stopping = True
            self.heap.clear()
            self.cv.notify_all()


def tune_malloc():
    """Big picture buffers straight from / back to the system: glibc otherwise raises its
    mmap threshold after the first freed picture and keeps later ones in its heaps."""
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-3, 1 << 20)          # M_MMAP_THRESHOLD = 1 MB (also stops the dynamic raise)
        libc.mallopt(-8, 4)                # M_ARENA_MAX: a few arenas for the decode threads
    except (OSError, AttributeError):
        pass


def warm_up():
    """Load the common image plugins once, so the first real picture opens fast."""
    for fmt, data in ((b"JPEG", None), (b"PNG", None)):
        img = QImage(8, 8, F.Format_RGB32)
        img.fill(0)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.ReadWrite)
        img.save(buf, fmt.decode())
        QImage.fromData(buf.data())
    QImageReader.supportedImageFormats()


def histogram(img):
    """Counts of the 256 levels of red, green, blue and brightness (from a reduced copy)."""
    if img is None or img.isNull():
        return None
    small = img
    if img.width() * img.height() > 70_000:                 # 256 x 256 samples are plenty for a graph
        small = img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
    small = small.convertToFormat(F.Format_RGB32)
    ptr = small.constBits()
    ptr.setsize(small.sizeInBytes())
    raw = bytes(ptr)
    bpl, w, h = small.bytesPerLine(), small.width(), small.height()
    if bpl != w * 4:
        raw = b"".join(raw[y * bpl:y * bpl + w * 4] for y in range(h))
    b, g, r = raw[0::4], raw[1::4], raw[2::4]
    grey = small.convertToFormat(F.Format_Grayscale8)
    gp = grey.constBits()
    gp.setsize(grey.sizeInBytes())
    graw = bytes(gp)
    gbpl = grey.bytesPerLine()
    if gbpl != w:
        graw = b"".join(graw[y * gbpl:y * gbpl + w] for y in range(h))
    from collections import Counter
    out = []
    for ch in (r, g, b, graw):
        c = Counter(ch)
        out.append([c.get(i, 0) for i in range(256)])
    return out
