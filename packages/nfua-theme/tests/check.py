#!/usr/bin/env python3
"""Pixel checks of the built theme on the private test display (run through tests/run.sh).

Compares the live xfwm4 frame with the reference snips of the wanted look and checks every button state.
The reference snips are not part of the repository (audit H-12: they show another OS's window frame);
they are read from $NFUA_FRAMES_REF, default <home>/Claude/private-archive/nfua-frames/ref (the real
home from the password database: tests/env.sh points HOME at a throwaway folder). Without them the
three reference checks print NOT TESTED (neither ok nor FAIL) and every other check still runs.
    check.py OUTDIR      the checks (needs the private test display of tests/run.sh)
    check.py --refs      only say where the reference snips are read from, or NOT TESTED (no display)
"""
import os, pwd, subprocess, sys, time
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REF_NAMES = ('active-2026-11-09.png', 'inactive-2026-11-09.png')


def ref_dir():
    return os.environ.get('NFUA_FRAMES_REF') or os.path.join(
        pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'private-archive', 'nfua-frames', 'ref')


def load_refs():
    """(active, inactive) reference snips as RGB images, or (None, reason) when they are not there."""
    d = ref_dir()
    missing = [n for n in REF_NAMES if not os.path.isfile(os.path.join(d, n))]
    if missing:
        return None, 'reference snips not found (%s in %s; set NFUA_FRAMES_REF)' % (', '.join(missing), d)
    return tuple(Image.open(os.path.join(d, n)).convert('RGB') for n in REF_NAMES), d


if sys.argv[1:] == ['--refs']:
    refs, why = load_refs()
    print(('reference snips: ' + why) if refs else ('NOT TESTED ' + why))
    sys.exit(0)

OUT = sys.argv[1]
assert os.environ['DISPLAY'].split('.')[0] != ':0', 'never on :0'
ok = bad = untested = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond: ok += 1
    else: bad += 1
    print(('ok   ' if cond else 'FAIL ') + name + (('  ' + str(detail)) if detail and not cond else ''))


def not_tested(name, why):
    """A check that needs something this machine does not have: counted apart, never as ok or FAIL."""
    global untested
    untested += 1
    print('NOT TESTED ' + name + '  (' + why + ')')


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout


def shot(name):
    p = os.path.join(OUT, name + '.png')
    subprocess.run([sys.executable, os.path.join(HERE, 'shot.py'), p], check=True)
    return Image.open(p).convert('RGB')


def frame_of(title):
    wid = sh('xdotool', 'search', '--name', '^' + title + '$').split()[-1]
    info = sh('xwininfo', '-id', wid)
    g = {k: int(v) for k, v in (l.strip().split(':') for l in info.splitlines()
         if l.strip().startswith(('Absolute upper-left', 'Width', 'Height')))}
    ext = sh('xprop', '-id', wid, '_NET_FRAME_EXTENTS').split('=')[1]
    l, r, t, b = [int(v) for v in ext.split(',')]
    x, y = g['Absolute upper-left X'] - l, g['Absolute upper-left Y'] - t
    return wid, (x, y, g['Width'] + l + r, g['Height'] + t + b), (l, r, t, b)


def same(a, b):
    return a.size == b.size and a.tobytes() == b.tobytes()


def diffcount(a, b):
    return sum(1 for k in range(0, len(a.tobytes()), 3) if a.tobytes()[k:k+3] != b.tobytes()[k:k+3]) if a.size == b.size else -1


def mouse(x, y):
    subprocess.run(['xdotool', 'mousemove', str(x), str(y)]); time.sleep(0.35)


B = 2                    # border, all four sides
LINE = (0x4c, 0x4e, 0x51)
REFS, REF_WHY = load_refs()
if REFS:
    REF_A, REF_I = REFS
    # reference button blocks, 276 x 60, ending on the frame's last column
    ref_act = REF_A.crop((3542 - 128, 420, 3542 + 148, 480))
    ref_ina = REF_I.crop((3261, 478, 3524, 538))      # that window was only 263 px wide
    print('reference snips: ' + REF_WHY)

wa, fa, ea = frame_of('Task Manager')
wi, fi, ei = frame_of('Second window')
mouse(10, 10)
im = shot('normal')
check('frame extents 2,2,62,2 (active)', ea == (2, 2, 62, 2), ea)
check('frame extents 2,2,62,2 (inactive)', ei == (2, 2, 62, 2), ei)

def block(im, f, bw=276):
    x, y, w, h = f
    return im.crop((x + w - B - bw, y + B, x + w - B, y + B + 60))      # inside the border

a, i = block(im, fa), block(im, fi, 263)
if REFS:
    check('active buttons = reference snip, all 276x60 px', same(a, ref_act), '%d px differ' % diffcount(a, ref_act))
    check('inactive buttons = reference snip, all 263x60 px', same(i, ref_ina), '%d px differ' % diffcount(i, ref_ina))
else:
    not_tested('active buttons = reference snip, all 276x60 px', REF_WHY)
    not_tested('inactive buttons = reference snip, all 263x60 px', REF_WHY)

for name, f, col in (('active', fa, (0, 0, 0)), ('inactive', fi, (0x2a,) * 3)):
    x, y, w, h = f
    px = im.getpixel
    check(name + ': title bar 60 px of %02x%02x%02x under the 2 px line, client starts at row 62' % col,
          all(px((x + 300, y + r)) == LINE for r in range(B)) and all(px((x + 300, y + r)) == col for r in range(B, 62))
          and px((x + 300, y + 62)) == (255, 255, 255))
    for side, pts in (('left', [(x + k, y + 200) for k in range(3)]), ('right', [(x + w - 1 - k, y + 200) for k in range(3)]),
                      ('bottom', [(x + 300, y + h - 1 - k) for k in range(3)])):
        check('%s: %s border 2 px #4c4e51' % (name, side), [px(p) for p in pts] == [LINE, LINE, (255, 255, 255)], [px(p) for p in pts])
    check(name + ': border runs over the buttons and round all four corners',
          all(px(p) == LINE for p in ((x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1), (x + 1, y + 1),
                                      (x + w - 2, y + 1), (x + w - 50, y), (x + w - 50, y + 1), (x + 20, y + 1))))
    check(name + ': nothing drawn outside the frame',
          all(px(p) != LINE for p in ((x - 1, y + 30), (x + w, y + 30), (x + 300, y - 1), (x + 300, y + h))))
    px0 = px
    px = lambda p: col if px0(p) == LINE else px0(p)
    cols = [c for c in range(B, 300) if any(px((x + c, y + r)) != col for r in range(B, 62))]
    icon = [c for c in cols if c < 50]
    text = [c for c in cols if c >= 50]
    check(name + ': icon inside the 32 px slot at 13', icon and 13 <= icon[0] and icon[-1] <= 44, icon[:1] + icon[-1:])
    check(name + ': title text starts at column 58', text and text[0] == 58, text[:1])
    # first letter complete (T of "Task Manager" / S of "Second window"): a T's bar must stick out
    # the same on both sides of its stem; a text start pushed under the icon slot cuts the left side
    if name == 'active':
        top = min(r for r in range(B, 62) if px((x + text[0], y + r)) != col)
        bar = [c for c in range(text[0], text[0] + 30) if px((x + c, y + top)) != col]
        bar = [c for c in bar if c - bar[0] == bar.index(c)]
        low = [c for c in range(text[0], text[0] + 30) if px((x + c, y + top + 12)) != col]
        low = [c for c in low if c - low[0] == low.index(c)]
        check('active: first title letter is not cut (T bar symmetric round its stem)',
              low and (low[0] - bar[0]) == (bar[-1] - low[-1]), (bar[:1] + bar[-1:], low[:1] + low[-1:]))

# button states on the active window
x, y, w, h = fa
centres = {'close': x + w - B - 46, 'maximize': x + w - B - 138, 'hide': x + w - B - 230}
exp = {'hide': ((0x1a,) * 3, (0x40,) * 3), 'maximize': ((0x1a,) * 3, (0x40,) * 3),
       'close': ((0xc4, 0x2b, 0x1c), (0xb9, 0x34, 0x27))}
for b, cx in centres.items():
    mouse(cx, y + 30)
    s = shot('hover-' + b)
    blk = s.crop((cx - 46, y + B, cx + 46, y + B + 60))
    cols = blk.getcolors(4096)
    bgc = max(cols)[1]
    check('%s hover background %02x%02x%02x' % ((b,) + exp[b][0]), bgc == exp[b][0], bgc)
    check('%s hover: whole 92x60 button filled, edge to edge' % b,
          all(blk.getpixel(p) == exp[b][0] for p in ((0, 0), (91, 0), (0, 59), (91, 59))))
    check('%s hover: glyph is white' % b, (255, 255, 255) in [c for n, c in cols])
    others = s.crop((x, y, x + w - 276, y + 60)).getcolors(4096)
    subprocess.run(['xdotool', 'mousedown', '1']); time.sleep(0.35)
    s = shot('pressed-' + b)
    bgc = max(s.crop((cx - 46, y + B, cx + 46, y + B + 60)).getcolors(4096))[1]
    check('%s pressed background %02x%02x%02x' % ((b,) + exp[b][1]), bgc == exp[b][1], bgc)
    mouse(x + 400, y + 300)                      # leave before releasing = no action
    subprocess.run(['xdotool', 'mouseup', '1']); time.sleep(0.2)
mouse(10, 10)
after = block(shot('after'), fa)
check('after hovering: back to the same pixels as before hovering', same(after, a), '%d px differ' % diffcount(after, a))
if REFS:
    check('after hovering: back to the reference pixels', same(after, ref_act))
else:
    not_tested('after hovering: back to the reference pixels', REF_WHY)

# hover on the inactive window (stays inactive: pointer only)
x2, y2, w2, h2 = fi
mouse(x2 + w2 - B - 46, y2 + 30)
s = shot('hover-inactive-close')
bgc = max(s.crop((x2 + w2 - B - 92, y2 + B, x2 + w2 - B, y2 + B + 60)).getcolors(4096))[1]
print('note: close hover on an inactive window ->', '%02x%02x%02x' % bgc)
mouse(10, 10)

# maximized: no borders, restore glyph
subprocess.run(['xdotool', 'windowactivate', wa]); time.sleep(0.3)
os.kill(int(os.environ['MAIN_WIN_PID']), 10)        # SIGUSR1: win.py maximizes itself
time.sleep(0.8)
wa, fm, em = frame_of('Task Manager')
s = shot('maximized')
check('maximized: extents 0,0,62,0', em == (0, 0, 62, 0), em)
x, y, w, h = fm
blk = s.crop((x + w - 184, y, x + w - 92, y + 62))
g = blk.crop((36, 20, 56, 40))
exp_g = Image.open(os.path.join(HERE, '..', 'build', 'NFUA', 'xfwm4', 'maximize-toggled-active.png')).convert('RGB')
check('maximized: restore glyph shown', same(blk, exp_g))
check('maximized: close button ends at the screen edge', same(s.crop((x + w - 92, y, x + w, y + 62)), Image.open(os.path.join(HERE, '..', 'build', 'NFUA', 'xfwm4', 'close-active.png')).convert('RGB')))
print('%d ok, %d failed' % (ok, bad) + (', %d not tested (no reference snips)' % untested if untested else ''))
sys.exit(1 if bad else 0)
