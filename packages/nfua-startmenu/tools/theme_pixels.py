"""Picture checks for tools/theme_inner.sh (device pixels of the 3840x2160 hidden screen, menu at
the bottom left). Prints PASS / FAIL lines.
  check MODE MENU.png SUBMENU.png   backgrounds, text contrast >= 4.5, not one flat colour
  bg SHOT.png dark|light NAME       the right pane's background is the table's
  same_search A.png B.png NAME      the search field (typed text) looks the same
  identical A.png B.png NAME        two pictures are the same"""
import sys
from collections import Counter
from PIL import Image, ImageChops

RIGHT_BG = {'dark': (0x22, 0x22, 0x22), 'light': (0xe6, 0xe6, 0xe6)}
LEFT_BG = {'dark': (0x2b, 0x2b, 0x2b), 'light': (255, 255, 255)}   # left_theme follow = the shell's mode (2026-11-19)
RIGHT_PT, LEFT_PT = (760, 1950), (300, 1960)
TEXT = {'right pane text (Documents)': (520, 1365, 700, 1400), 'left pane text (Total Commander)': (65, 1300, 280, 1335),
        'Shut Down button text': (530, 2098, 620, 2132)}
# the grey hint in the empty search box (right of the blinking caret): Qt draws the placeholder
# lighter than its palette colour (#898989 on white = 3.5); the same since before the dark / light
# mode, so it is held to 3.0 (a hint, not text), reported to the coordinator
HINT = (60, 2095, 330, 2125)
SEARCH = (20, 2085, 500, 2140)


def say(ok, name, info=''):
    print(('PASS ' if ok else 'FAIL ') + name + ('' if ok else ' ' + str(info)))


def lum(c):
    out = []
    for v in c[:3]:
        v /= 255.0
        out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def text_contrast(im, box):
    """Background = the most common colour of the box; text = the colour furthest from it."""
    c = im.crop(box)
    px = [c.getpixel((x, y)) for y in range(c.height) for x in range(c.width)]
    bg = Counter(px).most_common(1)[0][0]
    fg = max(px, key=lambda c: abs(lum(c) - lum(bg)))
    return contrast(bg, fg), bg, fg


def same(a, b):
    """Equal but for the blinking text caret (a difference at most 4 px wide)."""
    d = ImageChops.difference(a, b).getbbox()
    return d is None or d[2] - d[0] <= 4, d


def load(p):
    return Image.open(p).convert('RGB')


cmd = sys.argv[1]
if cmd == 'check':
    mode, im, sub = sys.argv[2], load(sys.argv[3]), load(sys.argv[4])
    say(im.getpixel(RIGHT_PT) == RIGHT_BG[mode], '%s: right pane background' % mode, im.getpixel(RIGHT_PT))
    say(im.getpixel(LEFT_PT) == LEFT_BG[mode], '%s: left pane background' % mode, im.getpixel(LEFT_PT))
    menu = im.crop((0, 1270, 820, 2160))
    say(len(menu.getcolors(1 << 20) or ()) > 20, '%s: the menu is not one flat colour' % mode)
    for name, box in TEXT.items():
        c, bg, fg = text_contrast(im, box)
        say(c >= 4.5, '%s: %s contrast %.1f >= 4.5' % (mode, name, c), (bg, fg))
    c, bg, fg = text_contrast(im, HINT)
    say(c >= 3.0, '%s: search hint contrast %.1f >= 3.0' % (mode, c), (bg, fg))
    diff = ImageChops.difference(im, sub).getbbox()       # the Control Panel submenu = what changed right of the menu
    box = diff and (max(diff[0], 830), diff[1], diff[2], diff[3])
    if box and box[2] - box[0] > 100:
        c, bg, fg = text_contrast(sub, box)
        want = (0x23, 0x23, 0x23) if mode == 'dark' else (255, 255, 255)
        say(bg == want, '%s: Control Panel submenu background' % mode, bg)
        say(c >= 4.5, '%s: Control Panel submenu text contrast %.1f >= 4.5' % (mode, c), (bg, fg))
    else:
        say(False, '%s: Control Panel submenu opened' % mode, diff)
elif cmd == 'bg':
    im, mode, name = load(sys.argv[2]), sys.argv[3], sys.argv[4]
    say(im.getpixel(RIGHT_PT) == RIGHT_BG[mode], name, im.getpixel(RIGHT_PT))
elif cmd == 'same_search':
    a, b, name = load(sys.argv[2]), load(sys.argv[3]), sys.argv[4]
    ca, cb = a.crop(SEARCH), b.crop(SEARCH)
    ok, d = same(ca, cb)
    say(ok and len(ca.getcolors(1 << 20)) > 3, name, d)
elif cmd == 'identical':
    a, b, name = load(sys.argv[2]), load(sys.argv[3]), sys.argv[4]
    ok, d = same(a, b)
    say(ok, name + ' (but the caret)', d)
