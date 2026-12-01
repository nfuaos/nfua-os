#!/usr/bin/python3
"""Picture sheets for the scale pass: one PNG per view, the four scales side by side.

    sheet.py SHOTS_DIR OUT_DIR [--max-width 3600]
SHOTS_DIR holds <scale>/<view>.png (scale = 100, 150, 200, 250, device pixels as captured).
All four are shrunk by the SAME factor (so relative sizes stay true), labelled, on a grey ground.
A view missing at some scale gets a "missing" box (the app did not open or crashed there)."""
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

SCALES = ["100", "150", "200", "250"]
HERE = os.path.dirname(os.path.realpath(__file__))


def ui_family():
    """The shell's UI font family by role (nfua_common.fonts.family("ui")), "" when the library is missing."""
    for d in (None, os.environ.get("NFUA_COMMON"), os.path.join(HERE, "..", "..", "..", "nfua-common")):
        if d:
            sys.path.insert(0, d)
        try:
            from nfua_common import fonts
            return fonts.family("ui") or ""
        except Exception:
            continue
    return ""


def font_file(family):
    """The file fontconfig gives for FAMILY ("" when there is none)."""
    if not family:
        return ""
    try:
        return subprocess.run(["fc-match", "-f", "%{file}", family], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def font(px, family=None):
    for f in (font_file(ui_family() if family is None else family), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if f and os.path.exists(f):
            try:
                return ImageFont.truetype(f, px)
            except OSError:
                continue
    return ImageFont.load_default()


def main(argv):
    src, out = argv[1], argv[2]
    max_w = int(argv[argv.index("--max-width") + 1]) if "--max-width" in argv else 3600
    os.makedirs(out, exist_ok=True)
    views = sorted({os.path.splitext(f)[0] for s in SCALES if os.path.isdir(os.path.join(src, s))
                    for f in os.listdir(os.path.join(src, s)) if f.endswith(".png")})
    lab = font(28)
    made = []
    for v in views:
        imgs = {}
        for s in SCALES:
            p = os.path.join(src, s, v + ".png")
            if os.path.exists(p):
                imgs[s] = Image.open(p).convert("RGB")
        if not imgs:
            continue
        gap, head = 24, 48
        total = sum(i.width for i in imgs.values()) + gap * (len(SCALES) + 1) + 400 * (len(SCALES) - len(imgs))
        f = min(1.0, max_w / total)
        cells = []
        for s in SCALES:
            i = imgs.get(s)
            if i is None:
                cells.append((s, None, 400, 200))
            else:
                w, h = max(1, round(i.width * f)), max(1, round(i.height * f))
                cells.append((s, i.resize((w, h), Image.LANCZOS) if f < 1 else i, w, h))
        W = sum(c[2] for c in cells) + gap * (len(cells) + 1)
        H = max(c[3] for c in cells) + head + gap
        sheet = Image.new("RGB", (W, H), (128, 128, 128))
        d = ImageDraw.Draw(sheet)
        x = gap
        for s, im, w, h in cells:
            src_size = "%dx%d" % imgs[s].size if s in imgs else "missing"
            d.text((x, 8), "%s %%  (%s px)" % (s, src_size), fill=(255, 255, 255), font=lab)
            if im is None:
                d.rectangle([x, head, x + w, head + h], outline=(255, 64, 64), width=4)
                d.text((x + 20, head + 80), "missing", fill=(255, 64, 64), font=lab)
            else:
                sheet.paste(im, (x, head))
            x += w + gap
        d.text((W - 260, 8), "zoom %.2f" % f, fill=(230, 230, 230), font=lab)
        p = os.path.join(out, v + ".png")
        sheet.save(p)
        made.append(p)
    print("%d sheets in %s" % (len(made), out))


if __name__ == "__main__":
    main(sys.argv)
