#!/usr/bin/env python3
"""Makes the dark twins of the white glyph pictures, for the light look of the bar (Windows mode
"light"): icons/light/<same name>. Every pixel keeps its place and its alpha; white ink becomes
black. The network icons are SVGs tinted at paint time (net.icon_pixbuf); the
power pictures (icons/power) are the user's own coloured set and stay as they are.
Re-run after changing one of the white pictures."""
import os
from PIL import Image
HERE = os.path.dirname(os.path.realpath(__file__))
OUT = os.path.join(HERE, "icons", "light")
FILES = ("icons/chevron-up.png", "icons/chevron-down.png", "icons/chevron-left.png", "icons/chevron-right.png", "icons/close.png", "icons/dot.png", "icons/pager-down-16.png",
         "icons/pager-up-16.png", "icons/pin.png", "icons/unpin.png", "icons/check.png", "icons/grip.png", "icons/grip-h.png")


def main():
    os.makedirs(OUT, exist_ok=True)
    for rel in FILES:
        im = Image.open(os.path.join(HERE, rel)).convert("RGBA")
        px = im.load()
        for y in range(im.size[1]):
            for x in range(im.size[0]):
                r, g, b, a = px[x, y]
                px[x, y] = (255 - r, 255 - g, 255 - b, a)
        sub = os.path.dirname(os.path.relpath(os.path.join(HERE, rel), os.path.join(HERE, "icons")))
        sub = "" if sub.startswith("..") else sub
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
        im.save(os.path.join(OUT, sub, os.path.basename(rel)))


if __name__ == "__main__":
    main()
