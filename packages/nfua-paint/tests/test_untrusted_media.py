#!/usr/bin/env python3
"""Malformed media, decompression-bomb, and clipboard/paste bounds tests for Paint."""

import gzip
import io
import os
import resource
import struct
import sys
import zipfile
import zlib

from PIL import Image
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QImage, QImageReader
from PyQt6.QtWidgets import QApplication

from common import SANDBOX, check, close, leave, pump, summary, window
import document as D
import ui


def _png_chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _minimal_png(w, h):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00", 1)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _forged_bmp(w, h):
    return b"BM" + struct.pack("<IHHI", 54, 0, 0, 54) + struct.pack("<IiiHHIIIIII", 40, w, h, 1, 24, 0, 0, 0, 0, 0, 0)


def _forged_gif(w, h):
    return b"GIF89a" + struct.pack("<HHBBB", w, h, 0x80, 0, 0) + b"\x00" * 6 + b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00;"


def _forged_jpeg(w, h):
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    sos = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x00"
    return b"\xff\xd8" + sof0 + sos + b"\xff\xd9"


def _forged_webp_vp8x(w, h):
    vp8x = b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + len(vp8x)) + b"WEBP" + vp8x


def _forged_tiff(w, h):
    ifd = struct.pack("<H", 2)
    ifd += struct.pack("<HHII", 256, 4, 1, w)
    ifd += struct.pack("<HHII", 257, 4, 1, h)
    ifd += struct.pack("<I", 0)
    return b"II*\x00" + struct.pack("<I", 8) + ifd


def _forged_psd(w, h):
    return b"8BPS" + struct.pack(">H", 1) + b"\x00" * 6 + struct.pack(">HIIHH", 3, h, w, 8, 3)


def _forged_ico_png(w, h):
    png = _minimal_png(w, h)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    return struct.pack("<HHH", 0, 1, 1) + entry + png


def _zip_bomb_bytes(uncompressed_mb=280):
    buf = io.BytesIO()
    payload = b"\x00" * (1024 * 1024)
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for i in range(uncompressed_mb):
            zf.writestr(f"pad_{i:03d}.bin", payload)
    return buf.getvalue()


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    box = os.path.join(SANDBOX, "untrusted")
    os.makedirs(box, exist_ok=True)

    check("allocation limit capped <= 2048 MB", QImageReader.allocationLimit() <= 2048,
          str(QImageReader.allocationLimit()))

    def write(name, data):
        p = os.path.join(box, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    # 1. Truncated headers & malformed files
    trunc_cases = {
        "trunc_empty.png": b"",
        "trunc_png_sig.png": b"\x89PNG\r\n\x1a\n",
        "trunc_png_ihdr.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01",
        "trunc_bmp.bmp": b"BM\x36\x00\x00\x00\x00\x00\x00\x00",
        "trunc_gif.gif": b"GIF89a\x10\x00",
        "trunc_webp.webp": b"RIFF\x10\x00\x00\x00WEBPVP8 ",
        "trunc_jpeg.jpg": b"\xff\xd8\xff\xe0",
        "trunc_tiff.tif": b"II*\x00",
        "trunc_psd.psd": b"8BPS\x00\x01\x00\x00\x00\x00\x00\x00",
        "trunc_qoi.qoi": b"qoif\x00\x00\x01\x00",
    }
    for name, data in trunc_cases.items():
        p = write(name, data)
        try:
            D.load_image(p)
            check(f"reject {name}", False, "loaded unexpectedly")
        except D.LoadError:
            check(f"reject {name}", True)

    # 2. Forged huge headers & decompression/XML/ZIP bombs
    bomb_cases = {
        "bomb_png_60000.png": _minimal_png(60000, 60000),
        "bomb_png_wide.png": _minimal_png(40000, 10),
        "bomb_bmp_100k.bmp": _forged_bmp(100000, 100000),
        "bomb_bmp_neg.bmp": _forged_bmp(1000, -100000),
        "bomb_gif_65535.gif": _forged_gif(65535, 65535),
        "bomb_jpeg_65535.jpg": _forged_jpeg(65535, 65535),
        "bomb_webp_100k.webp": _forged_webp_vp8x(100000, 100000),
        "bomb_tiff_60k.tif": _forged_tiff(60000, 60000),
        "bomb_psd_60k.psd": _forged_psd(60000, 60000),
        "bomb_pnm_100k.ppm": b"P6\n100000 100000\n255\n\x00\x00\x00",
        "bomb_ico_png.ico": _forged_ico_png(60000, 60000),
        "bomb_svg_dims.svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="1000000" height="1000000"><rect width="10" height="10"/></svg>',
        "bomb_svgz_gzip.svgz": gzip.compress(b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">' + b" " * (20 * 1024 * 1024) + b"</svg>", compresslevel=1),
        "bomb_svg_entity.svg": b'<!DOCTYPE svg [<!ENTITY x "AAAA">]><svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text>&x;</text></svg>',
        "bomb_zip_plain.png": _zip_bomb_bytes(280),
    }
    for name, data in bomb_cases.items():
        p = write(name, data)
        try:
            D.load_image(p)
            check(f"reject {name}", False, "loaded unexpectedly")
        except D.LoadError:
            check(f"reject {name}", True)

    # 3. Window open_path, clipboard, drop, and paste-enlarge limits
    asked = []
    orig_ask = ui.ask
    ui.ask = lambda parent, title, text, buttons=("OK",), **k: asked.append(text) or 0
    try:
        w = window()
        bomb_p = os.path.join(box, "bomb_png_60000.png")
        check("open_path rejects bomb cleanly", w.open_path(bomb_p, ask=False) is False and len(asked) == 1)
        asked.clear()

        # Oversized QImage rejected in paste_image and dropEvent
        huge_qimg = QImage(35000, 4, QImage.Format.Format_RGB32)
        huge_qimg.fill(Qt.GlobalColor.white)
        w.paste_image(huge_qimg)
        check("paste_image rejects > MAX_SIDE", len(asked) == 1 and w.doc.image.width() == 400, str(asked))
        asked.clear()

        md = QMimeData()
        md.setImageData(huge_qimg)
        ev = QDropEvent(QPointF(50, 50), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        w.dropEvent(ev)
        check("dropEvent rejects oversized imageData", len(asked) == 1 and w.doc.image.width() == 400)
        asked.clear()

        # Enlarge-canvas paste overflow: 30000x10 canvas + 10x30000 paste -> 30000x30000 = 900 MP > 256 MP
        wide = QImage(30000, 10, QImage.Format.Format_RGB32)
        wide.fill(Qt.GlobalColor.white)
        tall = QImage(10, 30000, QImage.Format.Format_RGB32)
        tall.fill(Qt.GlobalColor.black)
        w.set_document(D.Document(wide))
        w.doc.untouched = False
        w.paste_image(tall)
        check("paste_image blocks canvas enlargement above max_pixels",
              len(asked) == 1 and w.doc.image.size() == wide.size(), str(asked))
        asked.clear()

        # Clipboard file URL bomb rejection in clipboard_image()
        md_url = QMimeData()
        md_url.setUrls([QUrl.fromLocalFile(bomb_p)])
        QApplication.clipboard().setMimeData(md_url)
        pump(1)
        check("clipboard_image skips bomb file URL", w.clipboard_image() is None)

        close(w)
    finally:
        ui.ask = orig_ask

    # 4. Legitimate 4K and 8K photos must open cleanly
    p4k = Image.new("RGB", (3840, 2160), (20, 100, 220))
    for ext, fmt in (("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")):
        p = os.path.join(box, f"ok_4k.{ext}")
        p4k.save(p, fmt)
        im, _ = D.load_image(p)
        check(f"legit 4K {ext}", (im.width(), im.height()) == (3840, 2160))

    p8k = Image.new("RGB", (7680, 4320), (40, 170, 80))
    for ext, fmt, kw in (("png", "PNG", {"compress_level": 1}),
                         ("jpg", "JPEG", {"quality": 85}),
                         ("tif", "TIFF", {"compression": "tiff_lzw"})):
        p = os.path.join(box, f"ok_8k.{ext}")
        p8k.save(p, fmt, **kw)
        im, _ = D.load_image(p)
        check(f"legit 8K {ext}", (im.width(), im.height()) == (7680, 4320))

    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    check("rss bounded", rss_mb < 1500, f"{rss_mb} MB")
    return summary("untrusted media")


if __name__ == "__main__":
    leave(main())
