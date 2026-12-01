"""The preview sheets of NFUA Cursors: every shape of both themes at 32, 48 and 96 px on a light
and a dark background, the hot spot marked on the 96 px picture (a small red corner just above
and left of it), and every frame of the animations (read from the built Xcursor files, so it
shows exactly what ships); and the busy cursors in every style side by side, every frame, and
their motion as an animated GIF and APNG (rendered from the sources at the build's accent).
Needs Pillow; without it the sheets are skipped.

    python3 tools/preview.py [BUILD-DIR]       (build.py calls it after a build)

The Unlicense: see LICENSE.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SHOW = (32, 48, 96)
BG = {"light": (255, 255, 255, 255), "dark": (30, 30, 30, 255)}
INK = {"light": (40, 40, 40, 255), "dark": (225, 225, 225, 255)}
PAGE = (236, 236, 236, 255)
TEXT = (20, 20, 20, 255)
MARK = (230, 20, 35, 255)
PAD, COLS = 12, 6


def _images(path):
    sys.path.insert(0, HERE)
    import build
    return build.read_xcursor(path)


def _pic(Image, img):
    nominal, w, h, xh, yh, delay, px = img
    return Image.frombytes("RGBA", (w, h), px, "raw", "BGRa"), (xh, yh)


def _font(ImageFont, size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                       # Pillow before 10.1: one small bitmap font
        return ImageFont.load_default()


def sheet(out, data, info):
    """Write <out>/preview/nfua-cursors-preview.png; returns its path (None without Pillow)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    small, big = _font(ImageFont, 13), _font(ImageFont, 20)
    strip = PAD + sum(s + PAD for s in SHOW)                  # width of one strip of sizes
    cell_w, strip_h = strip + PAD, max(SHOW) + 2 * PAD
    cell_h = 2 * strip_h + 26
    variants = [v for v in ("light", "dark") if v in info["themes"]]
    blocks = []
    for v in variants:
        tdir = os.path.join(out, info["themes"][v]["dir"], "cursors")
        names = list(info["themes"][v]["cursors"])
        blocks.append((v, tdir, names))
    anim = {v: [n for n in names if info["themes"][v]["cursors"][n]["frames"] > 1] for v, _t, names in blocks}
    frame_px, fgap = 48, 8
    rows = sum((len(n) + COLS - 1) // COLS for _v, _t, n in blocks)
    anim_rows = sum(len(a) * 2 for a in anim.values())
    nframes = max([info["themes"][v]["cursors"][n]["frames"] for v in anim for n in anim[v]] or [1])
    width = max(PAD + COLS * (cell_w + PAD), PAD + 150 + nframes * (frame_px + fgap) + PAD)
    height = (50 + len(blocks) * 40 + rows * (cell_h + PAD) + 40 * len(blocks)
              + anim_rows * (frame_px + 2 * fgap) + 30)
    page = Image.new("RGBA", (width, height), PAGE)
    dr = ImageDraw.Draw(page)
    dr.text((PAD, PAD), "NFUA Cursors - preview  (busy ring %s, sizes %s; red corner = hot spot)"
            % (info["accent"], ", ".join(map(str, info["sizes"]))), font=big, fill=TEXT)
    y = 50
    for v, tdir, names in blocks:
        dr.text((PAD, y), data["themes"][v]["name"], font=big, fill=TEXT)
        y += 34
        for i, name in enumerate(names):
            col, row = i % COLS, i // COLS
            x0 = PAD + col * (cell_w + PAD)
            y0 = y + row * (cell_h + PAD)
            imgs = {im[0]: im for im in reversed(_images(os.path.join(tdir, name)))}    # first frame of each size
            for bi, bg in enumerate(("light", "dark")):
                sy = y0 + bi * strip_h
                dr.rectangle([x0, sy, x0 + cell_w - 1, sy + strip_h - 1], fill=BG[bg])
                sx = x0 + PAD
                for s in SHOW:
                    if s not in imgs:
                        continue
                    pic, (hx, hy) = _pic(Image, imgs[s])
                    py = sy + (strip_h - s) // 2
                    page.alpha_composite(pic, (sx, py))
                    if s == max(SHOW):
                        ax, ay = sx + hx, py + hy
                        dr.line([(ax - 9, ay - 2), (ax - 3, ay - 2)], fill=MARK, width=1)
                        dr.line([(ax - 2, ay - 9), (ax - 2, ay - 3)], fill=MARK, width=1)
                    sx += s + PAD
            dr.text((x0 + 4, y0 + 2 * strip_h + 5), name, font=small, fill=TEXT)
        y += ((len(names) + COLS - 1) // COLS) * (cell_h + PAD) + 10
    dr.text((PAD, y), "Animation frames at %d px (every frame, in order)" % frame_px, font=big, fill=TEXT)
    y += 34
    for v, tdir, _names in blocks:
        for name in anim[v]:
            frames = [im for im in _images(os.path.join(tdir, name)) if im[0] == frame_px]
            for bg in ("light", "dark"):
                dr.rectangle([PAD, y, width - PAD, y + frame_px + 2 * fgap - 1], fill=BG[bg])
                dr.text((PAD + 6, y + fgap + 14), "%s %s" % ("dark" if v == "dark" else "light", name),
                        font=small, fill=INK[bg])
                fx = PAD + 150
                for im in frames:
                    pic, _hot = _pic(Image, im)
                    page.alpha_composite(pic, (fx, y + fgap))
                    fx += frame_px + fgap
                y += frame_px + 2 * fgap
    folder = os.path.join(out, "preview")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "nfua-cursors-preview.png")
    page.crop((0, 0, width, y + PAD)).convert("RGB").save(path, optimize=True)
    return path


# ---------------------------------------------------------------------------- busy cursors
def _render(Image, data, info, variant, source, size, frame, count):
    sys.path.insert(0, HERE)
    import build
    src = os.path.join(HERE, build.SOURCES, variant, source + ".svg")
    rgba, _pb = build.picture(src, size, build.outline_px(data, size), info["accent"], frame, count,
                              int(data.get("grid", 24)))
    return Image.frombytes("RGBA", (size, size), rgba)


def _busy_frames(Image, data, info, size):
    """{(style, variant, shape): [picture per frame]} for both styles, rendered from the sources."""
    sys.path.insert(0, HERE)
    import build
    out = {}
    for style in build.styles_of(data):
        for variant in ("light", "dark"):
            for shape in ("wait", "progress"):
                entry, source = build.entry_for(data, shape, style)
                count, _delay = build.frames_of(entry)
                out[(style, variant, shape)] = [_render(Image, data, info, variant, source, size, f, count)
                                                for f in range(count)]
    return out


def busy(out, data, info):
    """The busy cursors in both styles: a sheet (side by side at 96 px, every frame at 48 px) and
    the motion as an animated GIF and APNG (96 px, both themes on light and dark). Returns the
    paths (empty without Pillow)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return []
    sys.path.insert(0, HERE)
    import build
    small, big = _font(ImageFont, 13), _font(ImageFont, 20)
    styles = build.styles_of(data)
    default = info.get("busy_style") or data.get("busy_style")
    styles = [default] + [st for st in styles if st != default]
    big_frames = _busy_frames(Image, data, info, 96)
    small_frames = _busy_frames(Image, data, info, 48)
    count = max(len(v) for v in small_frames.values())
    delay = max(build.frames_of(build.entry_for(data, "wait", st)[0])[1] for st in styles)
    folder = os.path.join(out, "preview")
    os.makedirs(folder, exist_ok=True)

    # the sheet
    combos = [(v, sh) for v in ("light", "dark") for sh in ("wait", "progress")]
    cell = 96 + 2 * PAD
    width = max(PAD + 150 + count * (48 + 8) + PAD, PAD + len(styles) * (len(combos) * cell + 3 * PAD))
    rows = len(styles) * 2 * 2 * 2
    height = 60 + 30 + 2 * cell + 40 + rows * (48 + 16) + 40
    page = Image.new("RGBA", (width, height), PAGE)
    dr = ImageDraw.Draw(page)
    dr.text((PAD, PAD), "Busy cursors: %s (default) and %s, accent %s"
            % (styles[0], ", ".join(styles[1:]) or "-", info["accent"]), font=big, fill=TEXT)
    y = 50
    x = PAD
    for st in styles:
        dr.text((x, y), "%s%s at 96 px" % (st, " (default)" if st == default else ""), font=small, fill=TEXT)
        for bi, bg in enumerate(("light", "dark")):
            yy = y + 20 + bi * cell
            dr.rectangle([x, yy, x + len(combos) * cell - 1, yy + cell - 1], fill=BG[bg])
            for ci, (v, sh) in enumerate(combos):
                page.alpha_composite(big_frames[(st, v, sh)][0], (x + ci * cell + PAD, yy + PAD))
                if bi == 0:
                    dr.text((x + ci * cell + 4, yy + 2), "%s %s" % (v, sh), font=small, fill=INK["light"])
        x += len(combos) * cell + 3 * PAD
    y += 20 + 2 * cell + 16
    dr.text((PAD, y), "Every frame at 48 px (%d frames x %d ms, one turn)" % (count, delay), font=big, fill=TEXT)
    y += 30
    for st in styles:
        for v in ("light", "dark"):
            for sh in ("wait", "progress"):
                for bg in ("light", "dark"):
                    dr.rectangle([PAD, y, width - PAD, y + 48 + 16 - 1], fill=BG[bg])
                    dr.text((PAD + 6, y + 24), "%s: %s %s" % (st, v, sh), font=small, fill=INK[bg])
                    fx = PAD + 150
                    for pic in small_frames[(st, v, sh)]:
                        page.alpha_composite(pic, (fx, y + 8))
                        fx += 48 + 8
                    y += 48 + 16
    sheet_path = os.path.join(folder, "nfua-cursors-busy.png")
    page.crop((0, 0, width, y + PAD)).convert("RGB").save(sheet_path, optimize=True)

    # the motion: every style side by side, both themes on both backgrounds
    panel_w = len(combos) * cell
    aw = PAD + len(styles) * (panel_w + PAD)
    ah = 30 + 2 * cell + PAD
    frames = []
    for f in range(count):
        im = Image.new("RGBA", (aw, ah), PAGE)
        d2 = ImageDraw.Draw(im)
        x = PAD
        for st in styles:
            d2.text((x, 8), "%s%s" % (st, " (default)" if st == default else ""), font=small, fill=TEXT)
            for bi, bg in enumerate(("light", "dark")):
                yy = 30 + bi * cell
                d2.rectangle([x, yy, x + panel_w - 1, yy + cell - 1], fill=BG[bg])
                for ci, key in enumerate(combos):
                    seq = big_frames[(st,) + key]
                    im.alpha_composite(seq[f * len(seq) // count], (x + ci * cell + PAD, yy + PAD))
            x += panel_w + PAD
        frames.append(im.convert("RGB"))
    apng = os.path.join(folder, "nfua-cursors-busy-apng.png")
    frames[0].save(apng, save_all=True, append_images=frames[1:], duration=delay, loop=0)
    # GIF: one palette for all frames (no flicker), no dithering
    strip = Image.new("RGB", (aw, ah * len(frames)))
    for i, fr in enumerate(frames):
        strip.paste(fr, (0, i * ah))
    pal = strip.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    gif_frames = [fr.quantize(palette=pal, dither=Image.Dither.NONE) for fr in frames]
    gif = os.path.join(folder, "nfua-cursors-busy.gif")
    gif_frames[0].save(gif, save_all=True, append_images=gif_frames[1:], duration=delay, loop=0, optimize=False)
    return [sheet_path, gif, apng]


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "build"))
    with open(os.path.join(out, "build-info.json"), encoding="utf-8") as f:
        info = json.load(f)
    with open(os.path.join(HERE, "cursors.json"), encoding="utf-8") as f:
        data = json.load(f)
    print(sheet(out, data, info) or "Pillow is not installed: no sheet")
    for p in busy(out, data, info):
        print(p)
