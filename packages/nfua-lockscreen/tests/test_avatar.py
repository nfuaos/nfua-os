#!/usr/bin/env python3
"""Offscreen regression tests for the default tactical avatar and LockView render sanity."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

TMP = offscreen.setup(app="nfua-lockscreen", model="B")

from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "ui"))
import lockui  # noqa: E402
from lockscreen import settings as S  # noqa: E402

t = Checks("nfua-lockscreen avatar")
app = QApplication(sys.argv[:1])


def _sample_region(img, x0, y0, x1, y1):
    out = []
    for y in range(max(0, y0), min(img.height(), y1)):
        for x in range(max(0, x0), min(img.width(), x1)):
            out.append(img.pixelColor(x, y))
    return out


def default_avatar_tests():
    saved = lockui.DEFAULT_AVATAR_PATHS
    lockui.DEFAULT_AVATAR_PATHS = ()
    try:
        corrupt = os.path.join(TMP, "corrupt.face")
        with open(corrupt, "wb") as f:
            f.write(b"not-an-image")
        for label, path in (("empty", ""), ("missing", os.path.join(TMP, "no-such.face")), ("corrupt", corrupt)):
            for size in (48, 96, 192, 384):
                img = lockui.user_picture(path, size)
                t.eq((img.width(), img.height()), (size, size), "%s avatar %dpx dimensions" % (label, size))
                non_transparent = 0
                colors = set()
                step = max(1, size // 48)
                for y in range(0, size, step):
                    for x in range(0, size, step):
                        c = img.pixelColor(x, y)
                        if c.alpha() > 0:
                            non_transparent += 1
                        colors.add((c.red() >> 3, c.green() >> 3, c.blue() >> 3, c.alpha() >> 4))
                sampled = ((size + step - 1) // step) ** 2
                t.ok(non_transparent > sampled * 0.45,
                     "%s avatar %dpx non-blank (%d/%d)" % (label, size, non_transparent, sampled))
                t.ok(len(colors) >= 10,
                     "%s avatar %dpx has rich pixel variation (%d buckets)" % (label, size, len(colors)))
                for cx, cy in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
                    t.eq(img.pixelColor(cx, cy).alpha(), 0,
                         "%s avatar %dpx chamfer corner (%d,%d) transparent" % (label, size, cx, cy))
                edge = max(2, round(size * 0.08))
                for mx, my in ((size // 2, edge), (size // 2, size - 1 - edge),
                               (edge, size // 2), (size - 1 - edge, size // 2)):
                    t.ok(img.pixelColor(mx, my).alpha() >= 200,
                         "%s avatar %dpx mid-edge (%d,%d) opaque" % (label, size, mx, my))

                rim = _sample_region(img, size // 2 - max(1, size // 16), 0,
                                     size // 2 + max(1, size // 16) + 1, max(3, round(size * 0.14)))
                t.ok(any(c.alpha() > 0 and c.blue() > c.red() + 20 for c in rim),
                     "%s avatar %dpx rim has metallic/cyan accent pixels" % (label, size))

                visor = _sample_region(img, round(size * 0.42), round(size * 0.37),
                                       round(size * 0.58), round(size * 0.46))
                t.ok(any(c.blue() >= 170 and c.blue() > c.red() + 35 for c in visor),
                     "%s avatar %dpx tactical visor shows bright cyan core" % (label, size))

                helm = _sample_region(img, round(size * 0.46), round(size * 0.25),
                                      round(size * 0.54), round(size * 0.31))
                t.ok(any(c.red() > 170 and c.green() > 180 and c.blue() > 190 for c in helm),
                     "%s avatar %dpx helm silhouette contrast present" % (label, size))

                backdrop = img.pixelColor(round(size * 0.22), round(size * 0.25))
                t.ok(backdrop.red() < 75 and backdrop.green() < 90 and backdrop.blue() < 110,
                     "%s avatar %dpx dark tactical backdrop" % (label, size), backdrop.name())
    finally:
        lockui.DEFAULT_AVATAR_PATHS = saved


def shipped_avatar_fallback_tests():
    t.eq(lockui.DEFAULT_AVATAR_PATHS,
         ("/usr/share/nfua/avatars/nfua-default-avatar.png",
          "/usr/share/pixmaps/nfua-default-avatar.png",
          os.path.join(os.path.dirname(ROOT), "nfua-backgrounds", "avatars", "default", "nfua-default-avatar.png"),
          os.path.join(os.path.dirname(os.path.dirname(ROOT)), "nfua-backgrounds", "avatars", "default",
                       "nfua-default-avatar.png")),
         "DEFAULT_AVATAR_PATHS order matches M-144 spec")
    absent = os.path.join(TMP, "absent-default.png")
    bad = os.path.join(TMP, "bad-default.png")
    with open(bad, "wb") as f:
        f.write(b"not-a-png")
    shipped_green = os.path.join(TMP, "shipped-green.png")
    src_g = QImage(128, 128, QImage.Format.Format_ARGB32)
    src_g.fill(QColor("#20b050"))
    t.ok(src_g.save(shipped_green), "shipped green fallback fixture saved")
    shipped_blue = os.path.join(TMP, "shipped-blue.png")
    src_b = QImage(128, 128, QImage.Format.Format_ARGB32)
    src_b.fill(QColor("#1860d0"))
    t.ok(src_b.save(shipped_blue), "shipped blue fallback fixture saved")

    saved = lockui.DEFAULT_AVATAR_PATHS
    try:
        lockui.DEFAULT_AVATAR_PATHS = (absent, bad, shipped_green)
        for label, path in (("empty", ""), ("missing", os.path.join(TMP, "missing.face")), ("corrupt", bad)):
            img = lockui.user_picture(path, 192)
            c = img.pixelColor(96, 96)
            t.ok(c.green() > 150 and c.red() < 60,
                 "%s path falls back to shipped M-144 PNG (%s)" % (label, c.name()))
            t.eq(img.pixelColor(0, 0).alpha(), 0, "%s fallback keeps round corner transparency" % label)

        lockui.DEFAULT_AVATAR_PATHS = (shipped_blue, shipped_green)
        c_first = lockui.user_picture("", 96).pixelColor(48, 48)
        t.ok(c_first.blue() > 170 and c_first.green() < 120,
             "earlier shipped fallback candidate takes precedence (%s)" % c_first.name())

        custom = os.path.join(TMP, "custom-over-shipped.png")
        src_c = QImage(128, 128, QImage.Format.Format_ARGB32)
        src_c.fill(QColor("#e05520"))
        t.ok(src_c.save(custom), "custom avatar fixture saved")
        c_custom = lockui.user_picture(custom, 96).pixelColor(48, 48)
        t.ok(c_custom.red() > 200 and c_custom.green() < 110,
             "explicit user picture overrides shipped fallback (%s)" % c_custom.name())
    finally:
        lockui.DEFAULT_AVATAR_PATHS = saved


def custom_avatar_tests():
    custom = os.path.join(TMP, "custom.png")
    src = QImage(128, 128, QImage.Format.Format_ARGB32)
    src.fill(QColor("#e05520"))
    t.ok(src.save(custom), "custom avatar fixture saved")
    img = lockui.user_picture(custom, 192)
    center = img.pixelColor(96, 96)
    t.ok(center.red() > 200 and center.green() < 110 and center.blue() < 60,
         "custom avatar keeps user photo", center.name())
    t.eq(img.pixelColor(0, 0).alpha(), 0, "custom avatar keeps round corner transparency")


def hardened_avatar_tests():
    saved = lockui.DEFAULT_AVATAR_PATHS
    lockui.DEFAULT_AVATAR_PATHS = ()
    try:
        src = QImage(96, 96, QImage.Format.Format_ARGB32)
        src.fill(QColor("#22aa44"))
        valid_png = os.path.join(TMP, "valid.png")
        valid_jpg = os.path.join(TMP, "valid.jpg")
        extless_jpg = os.path.join(TMP, ".face_jpg")
        t.ok(src.save(valid_png, "PNG"), "valid PNG fixture saved")
        t.ok(src.save(valid_jpg, "JPEG"), "valid JPEG fixture saved")
        t.ok(src.save(extless_jpg, "JPEG"), "extensionless JPEG fixture saved")
        for label, p in (("png", valid_png), ("jpeg", valid_jpg), ("extensionless jpeg", extless_jpg)):
            loaded = lockui._load_face_image(p)
            t.ok(not loaded.isNull(), "accepts valid %s avatar" % label)

        eps_raw = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 100\nshowpage\n"
        svg_raw = b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="red"/></svg>'
        bad_cases = [
            ("eps", os.path.join(TMP, "bad.eps"), eps_raw),
            ("eps disguised as .png", os.path.join(TMP, "disguised_eps.png"), eps_raw),
            ("svg", os.path.join(TMP, "bad.svg"), svg_raw),
            ("svg disguised as .png", os.path.join(TMP, "disguised_svg.png"), svg_raw),
            ("empty file", os.path.join(TMP, "empty.png"), b""),
        ]
        for label, p, data in bad_cases:
            with open(p, "wb") as f:
                f.write(data)
            t.ok(lockui._load_face_image(p).isNull(), "rejects %s avatar" % label)

        bmp_path = os.path.join(TMP, "bad.bmp")
        bmp_as_png = os.path.join(TMP, "disguised_bmp.png")
        t.ok(src.save(bmp_path, "BMP") and src.save(bmp_as_png, "BMP"), "BMP fixtures saved")
        t.ok(lockui._load_face_image(bmp_path).isNull(), "rejects BMP avatar")
        t.ok(lockui._load_face_image(bmp_as_png).isNull(), "rejects BMP disguised as .png")

        huge_bytes = os.path.join(TMP, "huge_bytes.png")
        t.ok(src.save(huge_bytes, "PNG"), "base PNG for size limit test saved")
        os.truncate(huge_bytes, lockui.AVATAR_MAX_BYTES + 1)
        t.ok(lockui._load_face_image(huge_bytes).isNull(), "rejects oversized >4 MiB avatar file")

        fifo_path = os.path.join(TMP, "avatar.fifo")
        os.mkfifo(fifo_path)
        t.ok(lockui._load_face_image(fifo_path).isNull(), "rejects non-regular FIFO path without blocking")

        huge_dim = os.path.join(TMP, "huge_dim.png")
        hi = QImage(lockui.AVATAR_MAX_DIM + 1, 8, QImage.Format.Format_RGB32)
        hi.fill(QColor("#112233"))
        t.ok(hi.save(huge_dim, "PNG"), "oversized-dimension PNG fixture saved")
        t.ok(lockui._load_face_image(huge_dim).isNull(), "rejects >%dpx avatar dimension" % lockui.AVATAR_MAX_DIM)

        scale_src = os.path.join(TMP, "scale_down.png")
        mid = QImage(2400, 1200, QImage.Format.Format_RGB32)
        mid.fill(QColor("#336699"))
        t.ok(mid.save(scale_src, "PNG"), "2400x1200 PNG fixture saved")
        scaled = lockui._load_face_image(scale_src)
        t.ok(not scaled.isNull() and scaled.width() == 2048 and scaled.height() == 1024,
             "scales >2048px avatar down cleanly (%dx%d)" % (scaled.width(), scaled.height()))

        # Rejected user avatar falls back to tactical default (no crash, valid image)
        fallback_img = lockui.user_picture(os.path.join(TMP, "disguised_eps.png"), 96)
        t.eq((fallback_img.width(), fallback_img.height()), (96, 96), "rejected EPS-as-PNG falls back to default")
        t.eq(fallback_img.pixelColor(0, 0).alpha(), 0, "fallback keeps octagon corner transparency")
    finally:
        lockui.DEFAULT_AVATAR_PATHS = saved


def offscreen_view_render_tests():
    for scale, signin_pic in ((1.0, True), (2.0, False)):
        cfg = dict(S.DEFAULTS, background="blue", signin_picture=signin_pic, user_picture="",
                   show_power=True, show_network=False, show_switch_user=True)
        w, h = round(800 * scale), round(600 * scale)
        v = lockui.LockView(scale, cfg, software_cursor=False)
        v.resize(w, h)
        v.state = "signin"
        v.slide = 1.0
        canvas = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(QColor(0, 0, 0, 255))
        v.render(canvas)
        v.clock.stop()
        v.deleteLater()
        samples = {canvas.pixelColor(x, y).rgb()
                   for y in range(0, h, max(1, h // 24))
                   for x in range(0, w, max(1, w // 24))}
        t.ok(len(samples) >= 8, "offscreen LockView render (%gx, signin_pic=%s) non-blank (%d colors)"
             % (scale, signin_pic, len(samples)))


t.section(default_avatar_tests, "default_avatar_tests")
t.section(shipped_avatar_fallback_tests, "shipped_avatar_fallback_tests")
t.section(custom_avatar_tests, "custom_avatar_tests")
t.section(hardened_avatar_tests, "hardened_avatar_tests")
t.section(offscreen_view_render_tests, "offscreen_view_render_tests")
testing.qt_exit(t)
