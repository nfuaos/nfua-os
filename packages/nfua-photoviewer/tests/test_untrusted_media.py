#!/usr/bin/env python3
"""Malformed media and decompression-bomb regression suite for Photo Viewer.

Verifies pre-decode header validation, pixel/dimension caps, bounded SVGZ/ZIP
decompression, and smooth handling of legitimate 4K/8K images with RLIMIT_CORE=1.
"""

import gzip
import io
import os
import resource
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
sys.path.insert(0, os.path.dirname(HERE))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)

from PyQt6.QtCore import qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication
from PIL import Image

import decode as D
import panels
import wire  # noqa: F401
from nfua_common import testing

BOX = (3840, 2160)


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


def _zip_bomb_bytes(uncompressed_mb=300):
    buf = io.BytesIO()
    payload = b"\x00" * (1024 * 1024)
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for i in range(uncompressed_mb):
            zf.writestr(f"pad_{i:03d}.bin", payload)
    return buf.getvalue()


def _ora_bomb_bytes(w, h):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "image/openraster")
        zf.writestr("mergedimage.png", _minimal_png(w, h))
    return buf.getvalue()


def run_checks():
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    fails = []
    passed = 0

    def check(cond, name, msg=""):
        nonlocal passed
        if cond:
            passed += 1
        else:
            fails.append(f"{name}: {msg}")

    with tempfile.TemporaryDirectory(dir=_isolate.BOX) as td:
        def write(name, data):
            p = os.path.join(td, name)
            with open(p, "wb") as f:
                f.write(data)
            return p

        # 1. Truncated headers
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
            pic = D.decode(p, BOX, full=True)
            check(not pic.ok and pic.error is not None, name, f"expected error, got ok={pic.ok}")
            check(D.decode_full(p, 0, pic) is None, f"{name}:full", "decode_full should return None")
            check(panels.make_thumb(p) is None, f"{name}:thumb", "make_thumb should return None")

        # 2. Forged huge-dimension headers & decompression/XML/ZIP bombs
        bomb_cases = {
            "bomb_png_60000.png": (_minimal_png(60000, 60000), "large"),
            "bomb_png_wide.png": (_minimal_png(200000, 2), "large"),
            "bomb_bmp_100k.bmp": (_forged_bmp(100000, 100000), "large"),
            "bomb_bmp_neg.bmp": (_forged_bmp(1000, -100000), "large"),
            "bomb_gif_65535.gif": (_forged_gif(65535, 65535), "large"),
            "bomb_jpeg_65535.jpg": (_forged_jpeg(65535, 65535), "large"),
            "bomb_webp_100k.webp": (_forged_webp_vp8x(100000, 100000), "large"),
            "bomb_tiff_60k.tif": (_forged_tiff(60000, 60000), "large"),
            "bomb_psd_60k.psd": (_forged_psd(60000, 60000), "large"),
            "bomb_pnm_100k.ppm": (b"P6\n100000 100000\n255\n\x00\x00\x00", "large"),
            "bomb_ico_png.ico": (_forged_ico_png(60000, 60000), "large"),
            "bomb_svg_dims.svg": (b'<svg xmlns="http://www.w3.org/2000/svg" width="1000000" height="1000000"><rect width="10" height="10"/></svg>', "large"),
            "bomb_svg_viewbox.svg": (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100000 100000"><rect width="10" height="10"/></svg>', "large"),
            "bomb_svgz_gzip.svgz": (gzip.compress(b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">' + b" " * (20 * 1024 * 1024) + b"</svg>", compresslevel=1), "large"),
            "bomb_svg_entity.svg": (b'<!DOCTYPE svg [<!ENTITY x "AAAA">]><svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text>&x;</text></svg>', "damaged"),
            "bomb_zip_plain.png": (_zip_bomb_bytes(280), "large"),
            "bomb_ora_merged.ora": (_ora_bomb_bytes(60000, 60000), "large"),
        }
        for name, (data, want_kind) in bomb_cases.items():
            p = write(name, data)
            pic = D.decode(p, BOX, full=True)
            check(not pic.ok and pic.error is not None and pic.error.kind == want_kind,
                  name, f"got ok={pic.ok} err={pic.error and pic.error.kind}:{pic.error and pic.error.detail}")
            check(D.decode_full(p, 0, pic) is None, f"{name}:full", "decode_full should return None")
            check(panels.make_thumb(p) is None, f"{name}:thumb", "make_thumb should return None")
            # FrameSource must also reject cleanly without allocating
            for via in ("qt", "pillow"):
                src = D.FrameSource(p, "", via, BOX)
                got_err = False
                try:
                    res = src.next()
                    got_err = (res is None)
                except D.DecodeError:
                    got_err = True
                finally:
                    src.close()
                check(got_err, f"{name}:frame:{via}", "FrameSource did not reject bomb")

        # 3. Legitimate 4K & 8K photos must keep working smoothly
        p4k_img = Image.new("RGB", (3840, 2160), (40, 120, 200))
        for ext, fmt in (("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")):
            p = os.path.join(td, f"legit_4k.{ext}")
            p4k_img.save(p, fmt)
            pic = D.decode(p, BOX, full=True)
            check(pic.ok and (pic.width, pic.height) == (3840, 2160), f"legit_4k.{ext}",
                  f"ok={pic.ok} size={(pic.width, pic.height)} err={pic.error}")

        p8k_img = Image.new("RGB", (7680, 4320), (30, 180, 90))
        for ext, fmt, kw in (("png", "PNG", {"compress_level": 1}),
                             ("jpg", "JPEG", {"quality": 85}),
                             ("tif", "TIFF", {"compression": "tiff_lzw"})):
            p = os.path.join(td, f"legit_8k.{ext}")
            p8k_img.save(p, fmt, **kw)
            pic = D.decode(p, BOX, full=True)
            check(pic.ok and (pic.width, pic.height) == (7680, 4320), f"legit_8k.{ext}",
                  f"ok={pic.ok} size={(pic.width, pic.height)} err={pic.error}")

        svg_ok = write("legit.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"><rect width="1920" height="1080" fill="navy"/></svg>')
        pic = D.decode(svg_ok, BOX, full=False)
        check(pic.ok and pic.vector and (pic.width, pic.height) == (1920, 1080), "legit.svg",
              f"ok={pic.ok} size={(pic.width, pic.height)} err={pic.error}")

        svgz_ok = write("legit.svgz", gzip.compress(b'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"><rect width="1920" height="1080" fill="teal"/></svg>'))
        pic = D.decode(svgz_ok, BOX, full=False)
        check(pic.ok and pic.vector and (pic.width, pic.height) == (1920, 1080), "legit.svgz",
              f"ok={pic.ok} size={(pic.width, pic.height)} err={pic.error}")

    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    rss_delta = rss_after - rss_before
    check(rss_delta < 600, "rss_bounded", f"RSS grew by {rss_delta} MB ({rss_before} -> {rss_after} MB)")
    return passed, fails


if __name__ == "__main__":
    app = QGuiApplication([])
    qInstallMessageHandler(D.qt_message)
    passed, fails = run_checks()
    print(f"untrusted media: {passed} passed, {len(fails)} failed")
    for f in fails:
        print("  FAIL", f)
    testing.qt_exit(1 if fails else 0)
