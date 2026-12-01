"""Pixel and palette checks of the left pane's looks (2026-11-19 dark pane), on the pictures that
tools/leftpane_pics_inner.sh took (run by tests/sandbox.sh).
    python3 tests/leftpane_check.py PICTURE_FOLDER
Prints PASS / FAIL lines and the contrast numbers of the dark palette."""
import json, os, sys
from PIL import Image, ImageChops

D = sys.argv[1]
ok = bad = 0
BG, SEL, SELB, FOCUS, FIELD_BORDER, FIELD = (0x2b,) * 3, (0x20, 0x3e, 0x56), (0x0b, 0x65, 0xac), (0x26, 0x8c, 0xdd), (0x6b,) * 3, (0x1f,) * 3


def say(cond, name, info=''):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else ' %s' % (info,)), flush=True)


def lum(c):
    c = [x / 255 for x in c]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    a, b = sorted((lum(a), lum(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def hexrgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def pic(n):
    return Image.open(os.path.join(D, n + '.png')).convert('RGB')


def count(im, box, col):
    return dict((c, n) for n, c in im.crop(box).getcolors(1 << 24) or ()).get(col, 0)


def share(im, box, col):
    w, h = box[2] - box[0], box[3] - box[1]
    return count(im, box, col) / float(max(1, w * h))


def white_blocks(im, box, n=8, lo=224):
    """8x8 device-px blocks that are all near white: a white leftover (text strokes are thinner)."""
    g = im.crop(box).convert('L').point(lambda v: 255 if v >= lo else 0)
    w, h = g.size
    px = g.load()
    out = []
    for y in range(0, h - n, n // 2):
        for x in range(0, w - n, n // 2):
            if all(px[x + i, y + j] for i in range(n) for j in range(n)):
                out.append((box[0] + x, box[1] + y))
    return out


# --- the palette (tables of the menu, read through its --status-free helpers)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
st = json.load(open(os.path.join(D, 'dark-status.json')))
x, y, w, h = st['rect']
s = w / 407.0                                   # device px per logical px
pane = (round(x + 4 * s) + 2, round(y + 4 * s) + 2, round(x + (4 + 250) * s) - 2, round(y + (4 + 436) * s) - 2)
text_col = (pane[0] + round(34 * s), pane[1], pane[2] - round(20 * s), pane[3] - round(40 * s))   # right of the icons, above the search line
search = (pane[0], pane[3] - round(36 * s), pane[2], pane[3])
say(st.get('left_look') == 'dark' and st.get('theme') == 'dark', 'dark shell + follow: left_look dark', (st.get('left_look'), st.get('theme')))
pairs = {'text on pane': ('#ffffff', '#2b2b2b'), 'text on hover / selection': ('#ffffff', '#203e56'),
         'dim text on pane': ('#b9b9b9', '#2b2b2b'), 'dim text on selection': ('#b9b9b9', '#203e56'),
         'arrows on pane': ('#d6d6d6', '#2b2b2b'), 'arrows on selection': ('#d6d6d6', '#203e56'),
         'search text on field': ('#ffffff', '#1f1f1f'), 'search hint on field': ('#a9a9a9', '#1f1f1f'),
         'disabled menu text on pane': ('#9a9a9a', '#2b2b2b'), 'section headers on pane': ('#b9b9b9', '#2b2b2b')}
for name, (fg, bgc) in pairs.items():
    c = contrast(hexrgb(fg), hexrgb(bgc))
    say(c >= 4.5, 'dark palette: %s %.2f >= 4.5' % (name, c))

o = pic('dark-1-open')
n = (pane[2] - pane[0]) * (pane[3] - pane[1])
say(count(o, pane, BG) > n * 0.6, 'dark open: the pane is #2b2b2b', count(o, pane, BG) / n)
say(not white_blocks(o, text_col), 'dark open: no white leftovers', white_blocks(o, text_col)[:3])
say(count(o, search, FIELD_BORDER) > 300 and count(o, search, FOCUS) == 0, 'dark open: search box mid-grey border, no accent while empty',
    (count(o, search, FIELD_BORDER), count(o, search, FOCUS)))
say(count(o, search, FIELD) > 3000, 'dark open: search field darker than the pane', count(o, search, FIELD))
hv = pic('dark-2-hover')
say(count(hv, pane, SEL) > 2000 and count(hv, pane, SELB) > 300, 'dark hover: accent fill + accent border',
    (count(hv, pane, SEL), count(hv, pane, SELB)))
say(not white_blocks(hv, text_col), 'dark hover: no white leftovers')
rc = pic('dark-3-rightclick')
box = ImageChops.difference(hv, rc).getbbox()
if box:
    say(share(rc, box, BG) > 0.5, 'dark right-click menu: pane colour', box)
    say(not white_blocks(rc, box), 'dark right-click menu: no white leftovers')
else:
    say(False, 'dark right-click menu opened')
ap = pic('dark-4-allprograms-hover')
say(count(ap, pane, SEL) > 2000, 'dark All Programs: hovered category has the accent fill', count(ap, pane, SEL))
say(not white_blocks(ap, text_col), 'dark All Programs: no white leftovers', white_blocks(ap, text_col)[:3])
say(share(ap, (pane[2] + 4, pane[1], pane[2] + round(150 * s), pane[1] + round(30 * s)), BG) > 0.3, 'dark category flyout: pane colour')
se = pic('dark-5-search')
say(count(se, search, FOCUS) > 300, 'dark search typed: accent border', count(se, search, FOCUS))
say(not white_blocks(se, (text_col[0], text_col[1], pane[2], text_col[3])), 'dark search results + scrollbar: no white leftovers')
li = pic('light-1-open')
say(count(li, pane, (255, 255, 255)) > n * 0.5, 'light pinned: the pane stays white')
lv = {m: json.load(open(os.path.join(D, 'dark-live-%s.json' % m))) for m in ('light', 'dark')}
say(lv['light'].get('left_look') == 'light' and lv['dark'].get('left_look') == 'dark',
    'follow: the pane switches live with the shell mode', {k: v.get('left_look') for k, v in lv.items()})
say(lv['light']['pid'] == lv['dark']['pid'] == st['pid'], 'follow: same process (no restart)')
say(count(pic('dark-6-live-dark-open'), pane, BG) > n * 0.6, 'follow: dark again after light, pane #2b2b2b')
print(f'{ok} passed, {bad} failed')
sys.exit(1 if bad else 0)
