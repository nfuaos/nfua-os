#!/usr/bin/env python3
# not run: measure.py: manual measuring tool for a title-bar screenshot
"""measure.py shot.png FRAME_X FRAME_Y FRAME_W [active|inactive] — print where things sit in a title bar."""
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert('RGB'); fx, fy, fw = map(int, sys.argv[2:5])
bg = (0, 0, 0) if (sys.argv[5:] or ['active'])[0] == 'active' else (0x2a,) * 3
def segs(x0, x1):
    cols = [x for x in range(x0, x1) if any(im.getpixel((fx + x, fy + y)) != bg for y in range(60))]
    out = []; s = p = None
    for x in cols:
        if s is None: s = x
        elif x != p + 1: out.append((s, p)); s = x
        p = x
    if s is not None: out.append((s, p))
    return out
def rows(x0, x1):
    r = [y for y in range(60) if any(im.getpixel((fx + x, fy + y)) != bg for x in range(x0, x1))]
    return (r[0], r[-1]) if r else None
left = segs(0, 400)
print('left segments', left[:4], 'icon rows', rows(left[0][0], left[0][1] + 1) if left else None,
      'text rows', rows(left[1][0], left[-1][1] + 1) if len(left) > 1 else None)
print('right segments (from frame right edge, 0 = last column)', [(fw - 1 - b, fw - 1 - a) for a, b in segs(fw - 280, fw)][::-1])
print('row below title', im.getpixel((fx, fy + 60)), im.getpixel((fx + 1, fy + 60)), im.getpixel((fx + fw - 1, fy + 60)), im.getpixel((fx + fw - 2, fy + 60)))
