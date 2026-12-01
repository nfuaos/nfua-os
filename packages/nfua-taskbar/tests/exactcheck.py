#!/usr/bin/env python3
# exactcheck.py shot.png bg_r,bg_g,bg_b icon.png [icon.png...]
# Not run by the test sweep: a manual probe for looking at one screenshot (the suite checks 1:1
# drawing itself, in tests/drive.py).
# Is each icon drawn 1:1 (no resampling) somewhere in the shot? Composites the icon over the panel
# background, finds candidate spots via probe pixels, then compares every pixel (PIL only).
import sys
from PIL import Image, ImageChops
shot = Image.open(sys.argv[1]).convert("RGB"); W, H = shot.size; px = shot.load()
bg = tuple(int(v) for v in sys.argv[2].split(","))
for path in sys.argv[3:]:
    icon = Image.open(path).convert("RGBA")
    ref = Image.new("RGB", icon.size, bg); ref.paste(icon, (0, 0), icon)
    w, h = ref.size; rp = ref.load(); ia = icon.load()
    probes = [(x, y) for y in range(0, h, max(1, h // 6)) for x in range(0, w, max(1, w // 6)) if ia[x, y][3] == 255][:12]
    best = (999, None)
    for y in range(0, H - h + 1):
        for x in range(0, W - w + 1):
            if all(max(abs(a - b) for a, b in zip(px[x + u, y + v], rp[u, v])) <= 8 for u, v in probes):
                d = max(e[1] for e in ImageChops.difference(shot.crop((x, y, x + w, y + h)), ref).getextrema())
                if d < best[0]: best = (d, (x, y))
    print(f"{'EXACT    ' if best[0] <= 2 else 'RESAMPLED' if best[1] else 'NOT FOUND'} maxdiff={best[0]:3d} at {best[1]}  {path}")
