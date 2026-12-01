#!/usr/bin/python3
"""Detail crops at 1:1: the top-left corner of a view at each scale, the corner sized in LOGICAL
pixels (same content at every scale), placed side by side.   detail.py SHOTS VIEW OUT [lw lh [lx ly]]"""
import sys
from PIL import Image, ImageDraw
shots, v, out = sys.argv[1:4]
lw, lh = (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (420, 120)
lx, ly = (int(sys.argv[6]), int(sys.argv[7])) if len(sys.argv) > 7 else (0, 0)
tiles = []
for pct in ("100", "150", "200", "250"):
    s = int(pct) / 100
    try:
        im = Image.open("%s/%s/%s.png" % (shots, pct, v)).convert("RGB")
    except OSError:
        continue
    box = (round(lx * s), round(ly * s), min(im.width, round((lx + lw) * s)), min(im.height, round((ly + lh) * s)))
    tiles.append((pct, im.crop(box)))
W = sum(t.width for _, t in tiles) + 20 * (len(tiles) + 1)
H = max(t.height for _, t in tiles) + 40
sheet = Image.new("RGB", (W, H), (128, 128, 128))
d = ImageDraw.Draw(sheet)
x = 20
for pct, t in tiles:
    d.text((x, 8), pct + " %", fill=(255, 255, 255))
    sheet.paste(t, (x, 30))
    x += t.width + 20
sheet.save(out)
