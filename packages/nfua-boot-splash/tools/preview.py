#!/usr/bin/env python3
"""Pictures of the boot screen at common sizes (shots/preview-<W>x<H>.png), composited here with the
theme's own size rule (the script's block, run as tests/test_theme.py runs it) and Pillow's bilinear
scaling: close to what Plymouth draws, never run on a real console.

    python3 tools/preview.py [WxH ...]      default: 1366x768 1920x1080 1920x1200 3840x2160
"""
import os
import sys

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tests"))
import test_theme  # noqa: E402

THEME = test_theme.THEME        # the theme as install.py puts it together (a private folder of test_theme)


def render(w, h):
    size, source = test_theme.script_rule()
    s = size(h)
    logo = Image.open(os.path.join(THEME, "logo-%d.png" % source(s))).convert("RGBA")
    if logo.size != (s, s):
        logo = logo.resize((s, s), Image.BILINEAR)
    spin = Image.open(os.path.join(THEME, "throbber-0030.png")).convert("RGBA")
    img = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    cx, cy = w // 2, h // 2
    img.alpha_composite(logo, (int(cx - s / 2), int(cy - h * 5 / 100 - s / 2)))
    below = int(cy + h * 25 / 100)
    img.alpha_composite(spin, (int(cx - spin.width / 2), int(below - spin.height / 2)))
    return img.convert("RGB"), s


def main(argv):
    sizes = argv or ["1366x768", "1920x1080", "1920x1200", "3840x2160"]
    os.makedirs(os.path.join(REPO, "shots"), exist_ok=True)
    for spec in sizes:
        w, h = (int(x) for x in spec.split("x"))
        img, s = render(w, h)
        p = os.path.join(REPO, "shots", "preview-%dx%d.png" % (w, h))
        img.save(p, optimize=True)
        print("%s: logo %d px (%.1f %% of the height)" % (p, s, 100.0 * s / h))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
