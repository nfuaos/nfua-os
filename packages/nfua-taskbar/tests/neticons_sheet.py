#!/usr/bin/env python3
"""Old against new network icon, from two runs of tests/neticons.py:

    python3 tests/neticons_sheet.py <old outdir> <new outdir> shots/network-icon-sheet.png

One row per state: the tray in place at 1x (old above new), then the network icon with the
volume icon beside it at 8x, nearest neighbour (old, new), and the measured ink boxes.
Not run by the test sweep: a picture tool, used by hand after tests/neticons.py.
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OLD, NEW, OUT = sys.argv[1:4]
Z, CW, CH, CY = 8, 128, 56, 18            # 8x crop: network + volume part, 56 px high from y 18
PAD, LABEL = 16, 22
BACK, INK, DIM = (40, 40, 40), (235, 235, 235), (160, 160, 160)


def big(im):
    w, h = im.size
    out = Image.new("RGB", (w * Z, h * Z))
    s, d = im.load(), out.load()
    for y in range(h * Z):
        for x in range(w * Z):
            d[x, y] = s[x // Z, y // Z]
    return out


def box(m):
    return "%dx%d, y %d-%d" % (m["w"], m["h"], m["y"], m["y"] + m["h"] - 1) if m else "none"


def main():
    old = json.load(open(os.path.join(OLD, "measure.json")))
    new = json.load(open(os.path.join(NEW, "measure.json")))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    strip_w = max(m["crop"][2] for m in old.values())
    row_h = LABEL + CH * Z + PAD
    width = PAD + strip_w + PAD + CW * Z + PAD + CW * Z + PAD
    sheet = Image.new("RGB", (width, LABEL + PAD + row_h * len(new)), BACK)
    d = ImageDraw.Draw(sheet)
    d.text((PAD, 6), "Network icon, old against new (hidden 3840x2160 screen, scale 2). Left: the tray in place at 1x. "
           "Right: network + volume at 8x, nearest neighbour: old, then new.", fill=INK, font=font)
    for i, name in enumerate(new):
        y = LABEL + PAD + i * row_h
        o, n = old[name], new[name]
        d.text((PAD, y), "%s   ink old %s  ->  new %s   (volume %s)" % (
            name, box(o["network"]), box(n["network"]), box(n["volume"])), fill=INK, font=font)
        x8 = PAD + strip_w + PAD
        for k, (folder, m) in enumerate(((OLD, o), (NEW, n))):
            im = Image.open(os.path.join(folder, name + ".png")).convert("RGB")
            ys = y + LABEL + 40 + k * (im.size[1] + 40)
            d.text((PAD, ys - 20), "old, 1x" if k == 0 else "new, 1x", fill=DIM, font=font)
            sheet.paste(im, (PAD, ys))
            crop = im.crop((m["network_x"], CY, m["network_x"] + CW, CY + CH))
            sheet.paste(big(crop), (x8 + k * (CW * Z + PAD), y + LABEL))
    os.makedirs(os.path.dirname(os.path.realpath(OUT)), exist_ok=True)
    sheet.save(OUT)
    print(OUT, sheet.size)


if __name__ == "__main__":
    main()
