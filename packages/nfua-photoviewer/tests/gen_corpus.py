#!/usr/bin/env python3
"""Build the test corpus: one file per format and variant, broken files and huge ones.

    gen_corpus.py [out_dir] [--force] [--no-huge] [--flip N]

Everything goes into a throwaway folder (default ~/.cache/nfua-photoviewer-test).  A
manifest (corpus/manifest.json) says what each file must show:
    expect   "ok" | "error" | "partial"
    size     [w, h] of the picture as displayed (after EXIF orientation)
    corners  colours expected near the four corners (TL, TR, BL, BR), when checkable
    frames   number of animation frames (animated files)
    pages    number of pages (multi-page files)
"""

import gzip
import io
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib

from PIL import Image, ImageDraw

ROOT = os.path.expanduser("~/.cache/nfua-photoviewer-test")
args = [a for a in sys.argv[1:] if not a.startswith("--")]
if args:
    ROOT = os.path.abspath(args[0])
FORCE = "--force" in sys.argv
HUGE = "--no-huge" not in sys.argv
FLIP = 2000
for a in sys.argv[1:]:
    if a.startswith("--flip="):
        FLIP = int(a.split("=", 1)[1])

C = os.path.join(ROOT, "corpus")
os.makedirs(C, exist_ok=True)
MANIFEST = {}

RED, GREEN, BLUE, WHITE = (230, 30, 30), (30, 200, 40), (30, 60, 230), (245, 245, 245)
QUAD = [RED, GREEN, BLUE, WHITE]          # TL, TR, BL, BR as displayed


def quad_image(w=300, h=200, mode="RGB"):
    """Four coloured quarters plus a dark diagonal mark, so orientation mistakes show."""
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w // 2 - 1, h // 2 - 1), fill=RED)
    d.rectangle((w // 2, 0, w - 1, h // 2 - 1), fill=GREEN)
    d.rectangle((0, h // 2, w // 2 - 1, h - 1), fill=BLUE)
    d.rectangle((w // 2, h // 2, w - 1, h - 1), fill=WHITE)
    d.line((w // 4, h // 4, w // 2 - 4, h // 2 - 4), fill=(20, 20, 20), width=max(2, w // 60))
    return im.convert(mode) if mode != "RGB" else im


def photo(w, h, seed=1, blobs=120):
    rnd = random.Random(seed)
    g = Image.linear_gradient("L").resize((w, h))
    r = Image.radial_gradient("L").resize((w, h))
    n = Image.effect_noise((max(1, w // 8), max(1, h // 8)), 50).resize((w, h), Image.BICUBIC)
    im = Image.merge("RGB", (g, r, n))
    d = ImageDraw.Draw(im)
    for _ in range(blobs):
        x, y, s = rnd.randrange(w), rnd.randrange(h), rnd.randrange(max(4, w // 60), max(8, w // 6))
        d.ellipse((x, y, x + s, y + s), fill=(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    return im


def want(name, expect="ok", size=None, corners=None, frames=None, pages=None, note=None, **extra):
    m = {"expect": expect}
    if size:
        m["size"] = list(size)
    if corners:
        m["corners"] = [list(c) for c in corners]
    if frames:
        m["frames"] = frames
    if pages:
        m["pages"] = pages
    if note:
        m["note"] = note
    m.update(extra)
    MANIFEST[name] = m


def path(name):
    return os.path.join(C, name)


def fresh(name):
    p = path(name)
    return FORCE or not os.path.exists(p)


def qt_save(img_pil, name, fmt, quality=-1):
    """Write with Qt's own writers (HEIC, AVIF, JXL, EXR, DDS, QOI ...)."""
    from PyQt6.QtGui import QImage, QImageWriter
    buf = io.BytesIO()
    img_pil.convert("RGBA").save(buf, "PNG")
    q = QImage.fromData(buf.getvalue())
    w = QImageWriter(path(name), fmt.encode())
    if quality >= 0:
        w.setQuality(quality)
    if not w.write(q):
        raise RuntimeError(f"{name}: {w.errorString()}")


def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


# ---------------------------------------------------------------- JPEG
def jpegs():
    base = quad_image()
    if fresh("jpeg_basic.jpg"):
        base.save(path("jpeg_basic.jpg"), quality=92)
    want("jpeg_basic.jpg", size=(300, 200), corners=QUAD)
    if fresh("jpeg_progressive.jpg"):
        base.save(path("jpeg_progressive.jpg"), quality=92, progressive=True)
    want("jpeg_progressive.jpg", size=(300, 200), corners=QUAD)
    if fresh("jpeg_gray.jpg"):
        base.convert("L").save(path("jpeg_gray.jpg"))
    want("jpeg_gray.jpg", size=(300, 200))
    if fresh("jpeg_cmyk.jpg"):
        cm = Image.new("CMYK", (300, 200))
        d = ImageDraw.Draw(cm)
        d.rectangle((0, 0, 149, 99), fill=(255, 0, 0, 0))       # cyan
        d.rectangle((150, 0, 299, 99), fill=(0, 255, 0, 0))     # magenta
        d.rectangle((0, 100, 149, 199), fill=(0, 0, 255, 0))    # yellow
        d.rectangle((150, 100, 299, 199), fill=(0, 0, 0, 255))  # black
        cm.save(path("jpeg_cmyk.jpg"), quality=95)
    want("jpeg_cmyk.jpg", size=(300, 200), corners=[(0, 255, 255), (255, 0, 255), (255, 255, 0), (0, 0, 0)],
         tolerance=90, note="CMYK cyan/magenta/yellow/black")
    # EXIF orientation 1..8: the stored pixels are turned so that the displayed picture is `base`
    inv = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
           4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90,
           7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}
    for o, t in inv.items():
        name = f"jpeg_exif_orient_{o}.jpg"
        if fresh(name):
            stored = base.transpose(t) if t is not None else base.copy()
            ex = Image.Exif()
            ex[0x0112] = o
            stored.save(path(name), quality=92, exif=ex.tobytes())
        want(name, size=(300, 200), corners=QUAD)
    # Adobe RGB and Display P3 photos must be converted to sRGB for the screen
    from PyQt6.QtGui import QColorSpace
    for cs, tag in ((QColorSpace.NamedColorSpace.AdobeRgb, "adobergb"), (QColorSpace.NamedColorSpace.DisplayP3, "p3")):
        name = f"jpeg_icc_{tag}.jpg"
        if fresh(name):
            icc = bytes(QColorSpace(cs).iccProfile())
            Image.new("RGB", (300, 200), (40, 160, 90)).save(path(name), quality=98, icc_profile=icc)
        want(name, size=(300, 200), icc=tag, note="colour converted to sRGB")
    if fresh("jpeg_exif_thumb_big.jpg"):
        # a big photo whose EXIF holds a small thumbnail (decoders must not show the thumbnail)
        ph = photo(2400, 1600, seed=3)
        th = io.BytesIO()
        ph.resize((160, 107)).save(th, "JPEG")
        ex = Image.Exif()
        ex[0x0112] = 1
        ph.save(path("jpeg_exif_thumb_big.jpg"), quality=90, exif=ex.tobytes())
    want("jpeg_exif_thumb_big.jpg", size=(2400, 1600))
    if fresh("jpeg_truncated.jpg"):
        b = io.BytesIO()
        photo(1600, 1200, seed=4).save(b, "JPEG", quality=90)
        data = b.getvalue()
        open(path("jpeg_truncated.jpg"), "wb").write(data[: int(len(data) * 0.55)])
    want("jpeg_truncated.jpg", expect="partial", size=(1600, 1200))
    if fresh("jpeg_corrupt_header.jpg"):
        b = io.BytesIO()
        photo(800, 600, seed=5).save(b, "JPEG", quality=90)
        data = bytearray(b.getvalue())
        # wreck the quantisation / huffman tables, keep the SOI marker
        for i in range(20, 600):
            data[i] = (data[i] * 7 + 13) & 0xFF
        open(path("jpeg_corrupt_header.jpg"), "wb").write(bytes(data))
    want("jpeg_corrupt_header.jpg", expect="error")
    if fresh("jpeg_arithmetic.jpg"):
        # arithmetic coding (rare, libjpeg-turbo decodes it); made with ffmpeg if it can, else skipped
        try:
            base.save(path("_tmp.ppm"))
            r = subprocess.run(["cjpeg", "-arithmetic", "-outfile", path("jpeg_arithmetic.jpg"), path("_tmp.ppm")],
                               capture_output=True)
            if r.returncode:
                raise OSError
        except OSError:
            pass
        finally:
            if os.path.exists(path("_tmp.ppm")):
                os.remove(path("_tmp.ppm"))
    if os.path.exists(path("jpeg_arithmetic.jpg")):
        want("jpeg_arithmetic.jpg", size=(300, 200), corners=QUAD)


# ---------------------------------------------------------------- PNG
def png_interlaced(name, im):
    """PNG with Adam7 interlacing (Pillow cannot write it)."""
    im = im.convert("RGB")
    w, h = im.size
    px = im.tobytes()
    passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    raw = bytearray()
    for x0, y0, dx, dy in passes:
        xs = list(range(x0, w, dx))
        if not xs:
            continue
        for y in range(y0, h, dy):
            raw.append(0)
            row = px[y * w * 3:(y + 1) * w * 3]
            for x in xs:
                raw += row[x * 3:x * 3 + 3]

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 1))
    out += chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    open(path(name), "wb").write(out)


def pngs():
    base = quad_image()
    if fresh("png_rgb.png"):
        base.save(path("png_rgb.png"))
    want("png_rgb.png", size=(300, 200), corners=QUAD)
    if fresh("png_rgba.png"):
        a = base.convert("RGBA")
        d = ImageDraw.Draw(a)
        d.ellipse((100, 50, 200, 150), fill=(0, 0, 0, 0))
        a.save(path("png_rgba.png"))
    want("png_rgba.png", size=(300, 200), corners=QUAD, alpha=True)
    if fresh("png_16bit.png"):
        row = struct.pack(">300H", *[x * 65535 // 299 for x in range(300)])
        Image.frombytes("I;16B", (300, 200), row * 200).save(path("png_16bit.png"))
    want("png_16bit.png", size=(300, 200))
    if fresh("png_gray.png"):
        base.convert("L").save(path("png_gray.png"))
    want("png_gray.png", size=(300, 200))
    if fresh("png_palette_trns.png"):
        p = base.convert("P", palette=Image.Palette.ADAPTIVE, colors=8)
        p.info["transparency"] = 0
        p.save(path("png_palette_trns.png"), transparency=0)
    want("png_palette_trns.png", size=(300, 200))
    if fresh("png_interlaced.png"):
        png_interlaced("png_interlaced.png", base)
    want("png_interlaced.png", size=(300, 200), corners=QUAD)
    if fresh("png_truncated.png"):
        b = io.BytesIO()
        photo(800, 600, seed=6).save(b, "PNG")
        data = b.getvalue()
        open(path("png_truncated.png"), "wb").write(data[: int(len(data) * 0.5)])
    want("png_truncated.png", expect="partial", size=(800, 600))
    if fresh("png_bad_crc.png"):
        b = io.BytesIO()
        base.save(b, "PNG")
        data = bytearray(b.getvalue())
        data[29] ^= 0xFF                     # IHDR CRC byte
        open(path("png_bad_crc.png"), "wb").write(bytes(data))
    want("png_bad_crc.png", expect="any", note="bad IHDR CRC: error or picture, never a crash")
    frames = []
    for i in range(12):
        f = Image.new("RGBA", (320, 240), (25, 25, 60, 255))
        d = ImageDraw.Draw(f)
        d.ellipse((10 + i * 22, 80, 70 + i * 22, 140), fill=(250, 200, 40, 255))
        frames.append(f)
    if fresh("apng_anim.png"):
        frames[0].save(path("apng_anim.png"), save_all=True, append_images=frames[1:], duration=70, loop=0)
    want("apng_anim.png", size=(320, 240), frames=12)


# ---------------------------------------------------------------- GIF / WebP / AVIF / JXL / HEIC
def anims():
    frames = []
    for i in range(20):
        f = Image.new("RGB", (400, 300), (20, 30, 50))
        d = ImageDraw.Draw(f)
        d.ellipse((10 + i * 17, 100, 90 + i * 17, 180), fill=(240, 80, 40))
        d.rectangle((0, 280, i * 20, 299), fill=(80, 220, 120))
        frames.append(f)
    if fresh("gif_static.gif"):
        quad_image().save(path("gif_static.gif"))
    want("gif_static.gif", size=(300, 200), corners=QUAD, tolerance=40)
    if fresh("gif_anim.gif"):
        frames[0].save(path("gif_anim.gif"), save_all=True, append_images=frames[1:], duration=50, loop=0)
    want("gif_anim.gif", size=(400, 300), frames=20)
    if fresh("gif_transparent.gif"):
        a = quad_image().convert("RGBA")
        ImageDraw.Draw(a).ellipse((100, 50, 200, 150), fill=(0, 0, 0, 0))
        a.save(path("gif_transparent.gif"), transparency=0)
    want("gif_transparent.gif", size=(300, 200))
    if fresh("gif_truncated.gif"):
        b = io.BytesIO()
        frames[0].save(b, "GIF", save_all=True, append_images=frames[1:], duration=50, loop=0)
        open(path("gif_truncated.gif"), "wb").write(b.getvalue()[: len(b.getvalue()) // 2])
    want("gif_truncated.gif", expect="any", size=(400, 300), note="frames up to the cut")
    if fresh("webp_lossy.webp"):
        quad_image().save(path("webp_lossy.webp"), quality=90)
    want("webp_lossy.webp", size=(300, 200), corners=QUAD)
    if fresh("webp_lossless_alpha.webp"):
        a = quad_image().convert("RGBA")
        ImageDraw.Draw(a).ellipse((100, 50, 200, 150), fill=(0, 0, 0, 0))
        a.save(path("webp_lossless_alpha.webp"), lossless=True)
    want("webp_lossless_alpha.webp", size=(300, 200), corners=QUAD, alpha=True)
    if fresh("webp_anim.webp"):
        frames[0].save(path("webp_anim.webp"), save_all=True, append_images=frames[1:], duration=50, loop=0)
    want("webp_anim.webp", size=(400, 300), frames=20)
    if fresh("avif_static.avif"):
        qt_save(quad_image(), "avif_static.avif", "avif", 90)
    want("avif_static.avif", size=(300, 200), corners=QUAD)
    if fresh("avif_anim.avif"):
        ffmpeg("-i", path("gif_anim.gif"), "-c:v", "libaom-av1", "-cpu-used", "8", "-crf", "30",
               "-pix_fmt", "yuv420p", "-f", "avif", path("avif_anim.avif"))
    want("avif_anim.avif", size=(400, 300), frames=20)
    if fresh("heic_static.heic"):
        qt_save(quad_image(), "heic_static.heic", "heic", 90)
    want("heic_static.heic", size=(300, 200), corners=QUAD)
    if fresh("jxl_static.jxl"):
        qt_save(quad_image(), "jxl_static.jxl", "jxl", 90)
    want("jxl_static.jxl", size=(300, 200), corners=QUAD)
    if fresh("jxl_anim.jxl"):
        ffmpeg("-i", path("gif_anim.gif"), "-c:v", "libjxl_anim", "-f", "image2pipe", path("jxl_anim.jxl"))
    want("jxl_anim.jxl", size=(400, 300), frames=20)


# ---------------------------------------------------------------- TIFF / BMP / ICO / TGA / misc
def classics():
    base = quad_image()
    if fresh("tiff_rgb.tif"):
        base.save(path("tiff_rgb.tif"))
    want("tiff_rgb.tif", size=(300, 200), corners=QUAD)
    if fresh("tiff_lzw.tiff"):
        base.save(path("tiff_lzw.tiff"), compression="tiff_lzw")
    want("tiff_lzw.tiff", size=(300, 200), corners=QUAD)
    if fresh("tiff_jpeg.tif"):
        base.save(path("tiff_jpeg.tif"), compression="jpeg")
    want("tiff_jpeg.tif", size=(300, 200), corners=QUAD)
    if fresh("tiff_multipage.tif"):
        pages = [quad_image(), photo(400, 300, seed=7), Image.new("RGB", (200, 200), (90, 30, 140))]
        pages[0].save(path("tiff_multipage.tif"), save_all=True, append_images=pages[1:], compression="tiff_lzw")
    want("tiff_multipage.tif", size=(300, 200), corners=QUAD, pages=3)
    if fresh("tiff_16bit.tif"):
        row = struct.pack("<300H", *[x * 65535 // 299 for x in range(300)])
        Image.frombytes("I;16", (300, 200), row * 200).save(path("tiff_16bit.tif"))
    want("tiff_16bit.tif", size=(300, 200))
    if fresh("tiff_cmyk.tif"):
        Image.new("CMYK", (300, 200), (255, 0, 0, 0)).save(path("tiff_cmyk.tif"))
    want("tiff_cmyk.tif", size=(300, 200), corners=[(0, 255, 255)] * 4, tolerance=90)
    if fresh("tiff_orient_6.tif"):
        base.transpose(Image.Transpose.ROTATE_90).save(path("tiff_orient_6.tif"), tiffinfo={274: 6})
    want("tiff_orient_6.tif", size=(300, 200), corners=QUAD)
    if fresh("bmp_24.bmp"):
        base.save(path("bmp_24.bmp"))
    want("bmp_24.bmp", size=(300, 200), corners=QUAD)
    if fresh("bmp_32.bmp"):
        base.convert("RGBA").save(path("bmp_32.bmp"))
    want("bmp_32.bmp", size=(300, 200), corners=QUAD)
    if fresh("bmp_8.bmp"):
        base.convert("P", palette=Image.Palette.ADAPTIVE, colors=16).save(path("bmp_8.bmp"))
    want("bmp_8.bmp", size=(300, 200), corners=QUAD, tolerance=40)
    if fresh("bmp_1bit.bmp"):
        base.convert("1").save(path("bmp_1bit.bmp"))
    want("bmp_1bit.bmp", size=(300, 200))
    if fresh("ico_multi.ico"):
        quad_image(256, 256).save(path("ico_multi.ico"), sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    want("ico_multi.ico", size=(256, 256), corners=QUAD, note="largest icon in the file")
    if fresh("tga_plain.tga"):
        base.save(path("tga_plain.tga"))
    want("tga_plain.tga", size=(300, 200), corners=QUAD)
    if fresh("tga_rle.tga"):
        base.convert("RGBA").save(path("tga_rle.tga"), compression="tga_rle")
    want("tga_rle.tga", size=(300, 200), corners=QUAD)
    if fresh("pcx.pcx"):
        base.save(path("pcx.pcx"))
    want("pcx.pcx", size=(300, 200), corners=QUAD)
    if fresh("ppm.ppm"):
        base.save(path("ppm.ppm"))
    want("ppm.ppm", size=(300, 200), corners=QUAD)
    if fresh("pgm.pgm"):
        base.convert("L").save(path("pgm.pgm"))
    want("pgm.pgm", size=(300, 200))
    if fresh("xbm.xbm"):
        base.convert("1").save(path("xbm.xbm"))
    want("xbm.xbm", size=(300, 200))
    if fresh("jp2.jp2"):
        base.save(path("jp2.jp2"))
    want("jp2.jp2", size=(300, 200), corners=QUAD)
    if fresh("dds.dds"):
        base.convert("RGBA").save(path("dds.dds"))
    want("dds.dds", size=(300, 200), corners=QUAD)
    for fmt, name in (("qoi", "qoi.qoi"), ("exr", "exr.exr"), ("sgi", "sgi.rgb"), ("xpm", "xpm.xpm"),
                      ("icns", "icns.icns")):
        if fresh(name):
            try:
                qt_save(quad_image(256, 256) if fmt == "icns" else base, name, fmt)
            except RuntimeError as e:
                print("skip", e)
                continue
        if os.path.exists(path(name)):
            sz = (256, 256) if fmt == "icns" else (300, 200)
            want(name, size=sz, corners=QUAD, tolerance=60 if fmt == "exr" else 30)
    if fresh("eps.eps"):
        base.save(path("eps.eps"))
    want("eps.eps", expect="any", note="needs ghostscript")


def svgs():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200">'
           '<rect x="0" y="0" width="150" height="100" fill="rgb(230,30,30)"/>'
           '<rect x="150" y="0" width="150" height="100" fill="rgb(30,200,40)"/>'
           '<rect x="0" y="100" width="150" height="100" fill="rgb(30,60,230)"/>'
           '<rect x="150" y="100" width="150" height="100" fill="rgb(245,245,245)"/>'
           '<circle cx="150" cy="100" r="40" fill="none" stroke="black" stroke-width="3"/></svg>')
    if fresh("svg.svg"):
        open(path("svg.svg"), "w").write(svg)
    want("svg.svg", size=(300, 200), corners=QUAD, vector=True)
    if fresh("svgz.svgz"):
        open(path("svgz.svgz"), "wb").write(gzip.compress(svg.encode()))
    want("svgz.svgz", size=(300, 200), corners=QUAD, vector=True)
    if fresh("svg_noviewbox.svg"):
        open(path("svg_noviewbox.svg"), "w").write(
            '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="50" cy="50" r="40" fill="orange"/></svg>')
    want("svg_noviewbox.svg", expect="ok", vector=True)
    if fresh("svg_broken.svg"):
        open(path("svg_broken.svg"), "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="10"><rect')
    want("svg_broken.svg", expect="error")


# ---------------------------------------------------------------- PSD, ORA
def psd(name, im, rle):
    im = im.convert("RGBA")
    w, h = im.size
    chans = im.split()
    out = bytearray(b"8BPS" + struct.pack(">H6xHIIHH", 1, 4, h, w, 8, 3))
    out += struct.pack(">I", 0)          # colour mode data
    out += struct.pack(">I", 0)          # image resources
    out += struct.pack(">I", 0)          # layer and mask info
    if not rle:
        out += struct.pack(">H", 0)
        for c in chans:
            out += c.tobytes()
    else:
        out += struct.pack(">H", 1)
        rows, counts = [], []
        for c in chans:
            data = c.tobytes()
            for y in range(h):
                row = data[y * w:(y + 1) * w]
                packed = bytearray()
                i = 0
                while i < w:               # PackBits: repeats and literal runs
                    j = i
                    while j < w and j - i < 128 and row[j] == row[i]:
                        j += 1
                    if j - i >= 3:
                        packed += bytes([(257 - (j - i)) & 0xFF, row[i]])
                        i = j
                        continue
                    j = i
                    while j < w and j - i < 128 and not (j + 2 < w and row[j] == row[j + 1] == row[j + 2]):
                        j += 1
                    packed += bytes([j - i - 1]) + row[i:j]
                    i = j
                counts.append(len(packed))
                rows.append(bytes(packed))
        out += b"".join(struct.pack(">H", n) for n in counts) + b"".join(rows)
    open(path(name), "wb").write(bytes(out))


def layered():
    base = quad_image()
    if fresh("psd_raw.psd"):
        psd("psd_raw.psd", base, rle=False)
    want("psd_raw.psd", size=(300, 200), corners=QUAD)
    if fresh("psd_rle.psd"):
        psd("psd_rle.psd", base, rle=True)
    want("psd_rle.psd", size=(300, 200), corners=QUAD)
    if fresh("ora.ora"):
        with zipfile.ZipFile(path("ora.ora"), "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster")
            b = io.BytesIO()
            base.save(b, "PNG")
            z.writestr("stack.xml", '<image w="300" h="200"><stack><layer src="data/l.png"/></stack></image>')
            z.writestr("data/l.png", b.getvalue())
            z.writestr("mergedimage.png", b.getvalue())
            tb = io.BytesIO()
            base.resize((150, 100)).save(tb, "PNG")
            z.writestr("Thumbnails/thumbnail.png", tb.getvalue())
    want("ora.ora", size=(300, 200), corners=QUAD)


# ---------------------------------------------------------------- camera RAW (synthetic DNG)
class TiffWriter:
    """Little-endian TIFF/DNG builder: enough for a synthetic camera RAW."""
    @staticmethod
    def val(typ, values):
        if typ == 2:
            b = values.encode() + b"\0"
            return len(b), b
        if typ in (5, 10):
            flat = [x for pair in values for x in pair]
            return len(values), struct.pack("<" + ("I" if typ == 5 else "i") * len(flat), *flat)
        if typ == 7:
            return len(values), bytes(values)
        fmt = {1: "B", 3: "H", 4: "I"}[typ]
        return len(values), struct.pack("<" + fmt * len(values), *values)


def make_dng(name, raw_rgb, preview=None, orientation=1, thumb=True):
    """raw_rgb: PIL RGB image to mosaic (RGGB, 12 bit).  preview: PIL image stored as JPEG."""
    W, H = raw_rgb.size
    rgb = raw_rgb.tobytes()
    lo = bytes(((v << 4) & 0xFF) for v in range(256))
    hi = bytes((v >> 4) for v in range(256))
    cfa = bytearray(W * H * 2)
    R, G, B = rgb[0::3], rgb[1::3], rgb[2::3]
    for y in range(H):
        a = y * W
        if y % 2 == 0:
            vals = bytearray(W)
            vals[0::2] = R[a:a + W:2]
            vals[1::2] = G[a + 1:a + W:2]
        else:
            vals = bytearray(W)
            vals[0::2] = G[a:a + W:2]
            vals[1::2] = B[a + 1:a + W:2]
        vals = bytes(vals)
        row = bytearray(W * 2)
        row[0::2] = vals.translate(lo)
        row[1::2] = vals.translate(hi)
        cfa[y * W * 2:(y + 1) * W * 2] = row
    jpg = None
    if preview is not None:
        b = io.BytesIO()
        preview.save(b, "JPEG", quality=90)
        jpg = b.getvalue()
    th = raw_rgb.resize((256, max(1, 256 * H // W))) if thumb else None

    # layout: header | data blobs | IFDs
    data = bytearray(b"II*\0" + b"\0\0\0\0")
    def add(blob):
        nonlocal data
        if len(data) % 2:
            data += b"\0"
        off = len(data)
        data += blob
        return off
    raw_off = add(bytes(cfa))
    jpg_off = add(jpg) if jpg else 0
    th_off = add(th.tobytes()) if th else 0

    def build_ifd(entries, start):
        """entries: [(tag, typ, values)].  Returns bytes placed at `start`."""
        entries = sorted(entries)
        n = len(entries)
        extra_off = start + 2 + n * 12 + 4
        head, extra = bytearray(struct.pack("<H", n)), bytearray()
        for tag, typ, values in entries:
            count, vb = TiffWriter.val(typ, values)
            if len(vb) <= 4:
                head += struct.pack("<HHI", tag, typ, count) + vb.ljust(4, b"\0")
            else:
                if (extra_off + len(extra)) % 2:
                    extra += b"\0"
                head += struct.pack("<HHII", tag, typ, count, extra_off + len(extra))
                extra += vb
        head += struct.pack("<I", 0)
        return bytes(head + extra)

    cm = [(32404, 10000), (-15371, 10000), (-4985, 10000), (-9692, 10000), (18760, 10000), (416, 10000),
          (556, 10000), (-2040, 10000), (10572, 10000)]     # XYZ->sRGB-ish, plausible matrix
    raw_ifd = [(254, 4, [0]), (256, 4, [W]), (257, 4, [H]), (258, 3, [16]), (259, 3, [1]), (262, 3, [32803]),
               (273, 4, [raw_off]), (277, 3, [1]), (278, 4, [H]), (279, 4, [len(cfa)]), (284, 3, [1]),
               (33421, 3, [2, 2]), (33422, 1, [0, 1, 1, 2]), (50714, 4, [0]), (50717, 4, [4095])]
    prev_ifd = None
    if jpg:
        pw, ph = preview.size
        prev_ifd = [(254, 4, [1]), (256, 4, [pw]), (257, 4, [ph]), (258, 3, [8, 8, 8]), (259, 3, [7]),
                    (262, 3, [6]), (273, 4, [jpg_off]), (277, 3, [3]), (278, 4, [ph]), (279, 4, [len(jpg)]),
                    (50970, 4, [2])]
    # place sub IFDs first (their offsets are needed by IFD0)
    if len(data) % 2:
        data += b"\0"
    raw_ifd_off = len(data)
    data += build_ifd(raw_ifd, raw_ifd_off)
    prev_ifd_off = 0
    if prev_ifd:
        if len(data) % 2:
            data += b"\0"
        prev_ifd_off = len(data)
        data += build_ifd(prev_ifd, prev_ifd_off)
    subs = [raw_ifd_off] + ([prev_ifd_off] if prev_ifd_off else [])
    ifd0 = [(271, 2, "Synthetic"), (272, 2, "DNG Test Camera"), (274, 3, [orientation]), (305, 2, "gen_corpus"),
            (330, 4, subs), (50706, 1, [1, 4, 0, 0]), (50707, 1, [1, 1, 0, 0]),
            (50708, 2, "Synthetic DNG Test Camera"), (50721, 10, cm), (50778, 3, [21]),
            (50728, 5, [(1, 1), (1, 1), (1, 1)])]
    if th:
        tw, thh = th.size
        ifd0 += [(254, 4, [1]), (256, 4, [tw]), (257, 4, [thh]), (258, 3, [8, 8, 8]), (259, 3, [1]),
                 (262, 3, [2]), (273, 4, [th_off]), (277, 3, [3]), (278, 4, [thh]), (279, 4, [tw * thh * 3]),
                 (284, 3, [1])]
    else:
        ifd0 += [(254, 4, [1]), (256, 4, [1]), (257, 4, [1])]
    if len(data) % 2:
        data += b"\0"
    ifd0_off = len(data)
    data += build_ifd(ifd0, ifd0_off)
    data[4:8] = struct.pack("<I", ifd0_off)
    open(path(name), "wb").write(bytes(data))


def raws():
    scene = quad_image(1200, 800)
    if fresh("raw_full_preview.dng"):
        make_dng("raw_full_preview.dng", scene, preview=scene)
    want("raw_full_preview.dng", size=(1200, 800), corners=QUAD, tolerance=70, note="full-size embedded JPEG")
    if fresh("raw_small_preview.dng"):
        make_dng("raw_small_preview.dng", scene, preview=scene.resize((300, 200)))
    want("raw_small_preview.dng", expect="ok", size=(1200, 800), tolerance=120, raw_decode=True,
         note="small preview: decoded by libraw")
    if fresh("raw_orient_6.dng"):
        # stored sideways, Orientation=6 turns it upright
        turned = scene.transpose(Image.Transpose.ROTATE_90)
        make_dng("raw_orient_6.dng", turned, preview=turned, orientation=6)
    want("raw_orient_6.dng", size=(1200, 800), corners=QUAD, tolerance=70)
    if fresh("raw_truncated.dng"):
        data = open(path("raw_full_preview.dng"), "rb").read()
        open(path("raw_truncated.dng"), "wb").write(data[:4000])
    want("raw_truncated.dng", expect="error")


# ---------------------------------------------------------------- broken / misnamed
def broken():
    if fresh("empty.jpg"):
        open(path("empty.jpg"), "wb").close()
    want("empty.jpg", expect="error")
    if fresh("garbage.png"):
        open(path("garbage.png"), "wb").write(random.Random(9).randbytes(5000))
    want("garbage.png", expect="error")
    if fresh("text_named.jpg"):
        open(path("text_named.jpg"), "w").write("This is not a picture.\n" * 40)
    want("text_named.jpg", expect="error")
    if fresh("png_named_as.jpg"):
        quad_image().save(path("png_named_as.jpg"), "PNG")
    want("png_named_as.jpg", size=(300, 200), corners=QUAD, note="content decides the format")
    if fresh("jpeg_named_as.webp"):
        quad_image().save(path("jpeg_named_as.webp"), "JPEG", quality=92)
    want("jpeg_named_as.webp", size=(300, 200), corners=QUAD)
    if fresh("no_extension"):
        quad_image().save(path("no_extension"), "PNG")
    want("no_extension", size=(300, 200), corners=QUAD)
    if fresh("jpeg_gps.jpg"):
        from PIL.TiffImagePlugin import IFDRational as R
        ex = Image.Exif()
        ex[0x010F], ex[0x0110] = "TestMake", "TestMake X100"
        ex[0x8825] = {1: "N", 2: (R(50), R(27), R(0)), 3: "E", 4: (R(30), R(31), R(24)), 5: b"\x00", 6: R(179)}
        quad_image().save(path("jpeg_gps.jpg"), quality=92, exif=ex.tobytes())
    want("jpeg_gps.jpg", size=(300, 200), corners=QUAD, gps=[50.45, 30.5233])
    if fresh("png_exif.png"):
        ex = Image.Exif()
        ex[0x010F], ex[0x0110] = "PngMake", "PngModel"
        quad_image().save(path("png_exif.png"), exif=ex.tobytes())
    want("png_exif.png", size=(300, 200), corners=QUAD, camera="PngModel")
    if fresh("video_clip.mp4"):
        ffmpeg("-i", path("gif_anim.gif"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", "1", path("video_clip.mp4"))
    want("video_clip.mp4", size=(400, 300), video=True)
    if fresh("unicode фото 1.jpg"):
        quad_image().save(path("unicode фото 1.jpg"), quality=92)
    want("unicode фото 1.jpg", size=(300, 200), corners=QUAD)


# ---------------------------------------------------------------- huge
def huge():
    H = os.path.join(ROOT, "huge")
    os.makedirs(H, exist_ok=True)
    out = {}
    p = os.path.join(H, "huge_jpeg_12000x9000.jpg")
    if FORCE or not os.path.exists(p):
        photo(12000, 9000, seed=11, blobs=600).save(p, quality=88)
    out["huge_jpeg_12000x9000.jpg"] = {"expect": "ok", "size": [12000, 9000]}
    p = os.path.join(H, "huge_png_16000x10000.png")
    if FORCE or not os.path.exists(p):
        photo(16000, 10000, seed=12, blobs=800).save(p, compress_level=1)
    out["huge_png_16000x10000.png"] = {"expect": "ok", "size": [16000, 10000]}
    p = os.path.join(H, "huge_tiff_20000x14000.tif")
    if FORCE or not os.path.exists(p):
        photo(20000, 14000, seed=13, blobs=900).save(p, compression="tiff_lzw")
    out["huge_tiff_20000x14000.tif"] = {"expect": "ok", "size": [20000, 14000]}
    p = os.path.join(H, "bomb_png_60000x60000.png")
    if FORCE or not os.path.exists(p):
        # 3.6 gigapixels of grey in a few MB: must give a clean "too large" or a reduced picture
        w = h = 60000

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        with open(p, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)))
            co = zlib.compressobj(9)
            row = b"\0" + b"\x80" * w
            buf = bytearray()
            for y in range(h):
                buf += co.compress(row)
                if len(buf) > 1 << 20:
                    f.write(chunk(b"IDAT", bytes(buf)))
                    buf.clear()
            buf += co.flush()
            f.write(chunk(b"IDAT", bytes(buf)) + chunk(b"IEND", b""))
    out["bomb_png_60000x60000.png"] = {"expect": "any", "size": [60000, 60000],
                                       "note": "too large: clean message or reduced picture, no RAM blow-up"}
    json.dump(out, open(os.path.join(H, "manifest.json"), "w"), indent=1)


# ---------------------------------------------------------------- folders for sorting and flipping
def folders():
    S = os.path.join(ROOT, "sort")
    os.makedirs(S, exist_ok=True)
    names = ["img10.jpg", "img2.jpg", "img1.jpg", "Img3.png", "a picture.gif", "b.webp", "z.bmp",
             ".hidden.jpg", "notes.txt", "фото.jpg"]
    for i, n in enumerate(names):
        p = os.path.join(S, n)
        if not os.path.exists(p):
            if n.endswith(".txt"):
                open(p, "w").write("text")
            else:
                im = photo(200, 150, seed=100 + i, blobs=5)
                fmt = {"jpg": "JPEG", "png": "PNG", "gif": "GIF", "webp": "WEBP", "bmp": "BMP"}[n.rsplit(".", 1)[1]]
                im.save(p, fmt)
    os.makedirs(os.path.join(S, "subfolder.jpg"), exist_ok=True)     # a folder with an image name
    F = os.path.join(ROOT, "flip")
    os.makedirs(F, exist_ok=True)
    have = len([n for n in os.listdir(F) if n.endswith(".jpg")])
    if have < FLIP:
        bases = []
        for i in range(40):
            p = os.path.join(F, f"base_{i:02d}.jpg")
            if not os.path.exists(p):
                w, h = (4000, 3000) if i % 4 == 0 else (1920, 1080)
                photo(w, h, seed=200 + i, blobs=60).save(p, quality=88)
            bases.append(p)
        n = 40
        i = 0
        while n < FLIP:
            p = os.path.join(F, f"copy_{i:05d}.jpg")
            if not os.path.exists(p):
                os.link(bases[i % 40], p)
            n += 1
            i += 1


def main():
    steps = [jpegs, pngs, anims, classics, svgs, layered, raws, broken]
    for s in steps:
        print("...", s.__name__, flush=True)
        s()
    json.dump(MANIFEST, open(os.path.join(C, "manifest.json"), "w"), indent=1, ensure_ascii=False)
    print("...", "folders", flush=True)
    folders()
    if HUGE:
        print("...", "huge", flush=True)
        huge()
    print("corpus:", C, len(MANIFEST), "files")


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"      # never the real display
    os.environ.pop("DISPLAY", None)
    from PyQt6.QtGui import QGuiApplication
    _app = QGuiApplication([])
    main()
