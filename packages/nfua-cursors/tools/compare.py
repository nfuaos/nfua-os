#!/usr/bin/env python3
"""Before / after sheet for a shape change: the shape from an earlier commit next to the shape
in artwork/ now, rendered by today's build at 32, 48 and 64 px on light and dark, and zoomed (24 px
x8, 32 px x6, 48 px x4, 64 px x3; nearest pixels, so every pixel shows).

    python3 tools/compare.py REV [SHAPE ...] [--out FILE] [--sizes 24,32,...] [--zoom N]
                             [--zoom-sizes 48,64] [--no-zoom]
    python3 tools/compare.py 45e99d9 default progress-grid

Default shape: default; default file: build/preview/nfua-cursors-compare.png. --sizes: the real
pixel sizes (default 32,48,64); --zoom N: one zoom factor for every --zoom-sizes picture
(default: 24 px x8, 32 px x6, 48 px x4, 64 px x3); --no-zoom: real pixels only. Needs Pillow and
git. The Unlicense: see LICENSE.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import build  # noqa: E402

SHOW = (32, 48, 64)
ZOOM = ((24, 8), (32, 6), (48, 4), (64, 3))
BG = {"light": (255, 255, 255, 255), "dark": (30, 30, 30, 255)}
PAGE, TEXT, PAD = (236, 236, 236, 255), (20, 20, 20, 255), 12


def zoom(Image, im, z):
    """Nearest-pixel enlargement (written out: this machine's Pillow resize is not to be trusted)."""
    w, h = im.size
    raw = im.tobytes()
    rows = []
    for y in range(h):
        row = b"".join(raw[(y * w + x) * 4:(y * w + x) * 4 + 4] * z for x in range(w))
        rows.append(row * z)
    return Image.frombytes("RGBA", (w * z, h * z), b"".join(rows))


def render(Image, data, accent, path, size):
    rgba, _pb = build.picture(path, size, build.outline_px(data, size), accent, 0, 1, int(data.get("grid", 24)))
    return Image.frombytes("RGBA", (size, size), rgba)


def main(argv):
    from PIL import Image, ImageDraw, ImageFont
    argv = list(argv)
    opts = {}
    for key in ("--out", "--sizes", "--zoom", "--zoom-sizes"):
        if key in argv:
            i = argv.index(key)
            opts[key] = argv[i + 1]
            del argv[i:i + 2]
    nozoom = "--no-zoom" in argv
    args = [a for a in argv if not a.startswith("--")]
    out = opts.get("--out") or os.path.join(HERE, "build", "preview", "nfua-cursors-compare.png")
    show = tuple(int(v) for v in opts["--sizes"].split(",")) if "--sizes" in opts else SHOW
    if "--zoom" in opts or "--zoom-sizes" in opts:
        zs = tuple(int(v) for v in opts.get("--zoom-sizes", "24,32,48,64").split(","))
        zf = int(opts.get("--zoom", "4"))
        zooms = tuple((s, zf) for s in zs)
    else:
        zooms = ZOOM
    if nozoom:
        zooms = ()
    if not args:
        print(__doc__.strip().splitlines()[3], file=sys.stderr)
        return 2
    rev, shapes = args[0], args[1:] or ["default"]
    data = build.load_data()
    accent = data["accent"]
    try:
        font, big = ImageFont.load_default(size=13), ImageFont.load_default(size=18)
    except TypeError:
        font = big = ImageFont.load_default()
    tmp = tempfile.mkdtemp(prefix="nfua-cursors-compare-")
    rows = []                                   # (title, [(label, picture, background)])
    try:
        for shape in shapes:
            for variant in ("light", "dark"):
                rel = "artwork/%s/%s.svg" % (variant, shape)
                old = os.path.join(tmp, "%s-%s.svg" % (variant, shape))
                r = subprocess.run(["git", "-C", HERE, "show", "%s:%s" % (rev, rel)], capture_output=True)
                if r.returncode != 0:           # a commit before 2026-11-27 keeps its sources in src/
                    r = subprocess.run(["git", "-C", HERE, "show", "%s:src/%s/%s.svg" % (rev, variant, shape)],
                                       capture_output=True)
                if r.returncode != 0:
                    print("compare: %s has no %s" % (rev, rel), file=sys.stderr)
                    return 1
                with open(old, "wb") as f:
                    f.write(r.stdout)
                new = os.path.join(HERE, rel)
                for bg in ("light", "dark"):
                    cells = []
                    for s in show:
                        cells.append(("before %d" % s, render(Image, data, accent, old, s), bg))
                        cells.append(("after %d" % s, render(Image, data, accent, new, s), bg))
                    rows.append(("%s, %s theme on %s" % (shape, variant, bg), cells))
                cells = []
                for s, z in zooms:
                    for label, path in (("before", old), ("after", new)):
                        cells.append(("%s %d px x%d" % (label, s, z), zoom(Image, render(Image, data, accent, path, s), z),
                                      "mid"))
                if cells:
                    rows.append(("%s, %s theme, zoomed" % (shape, variant), cells))
    finally:
        for n in os.listdir(tmp):
            os.unlink(os.path.join(tmp, n))
        os.rmdir(tmp)
    width = max(PAD + sum(max(c[1].size[0], 64) + PAD for c in cells) for _t, cells in rows) + PAD
    height = 44 + sum(30 + max(c[1].size[1] for c in cells) + 2 * PAD + 18 for _t, cells in rows)
    page = Image.new("RGBA", (width, height), PAGE)
    dr = ImageDraw.Draw(page)
    dr.text((PAD, PAD), "Before (%s) and after (artwork/ now)" % rev, font=big, fill=TEXT)
    y = 44
    for title, cells in rows:
        dr.text((PAD, y), title, font=font, fill=TEXT)
        y += 22
        hgt = max(c[1].size[1] for c in cells) + 2 * PAD
        x = PAD
        for label, pic, bg in cells:
            fill = (128, 128, 128, 255) if bg == "mid" else BG[bg]
            cw = max(pic.size[0], 64)
            dr.rectangle([x - 4, y, x + cw + 3, y + hgt - 1], fill=fill)
            page.alpha_composite(pic, (x, y + PAD))
            dr.text((x, y + hgt + 2), label, font=font, fill=TEXT)
            x += cw + PAD
        y += hgt + 26
    os.makedirs(os.path.dirname(out), exist_ok=True)
    page.crop((0, 0, width, y)).convert("RGB").save(out, optimize=True)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
