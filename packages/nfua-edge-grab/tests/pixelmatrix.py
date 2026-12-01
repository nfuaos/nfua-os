#!/usr/bin/env python3
"""pixelmatrix.py KIND FRAME [quick]: every pixel across each edge and corner of the KIND window
(chrome | canary | qt), from FRAME+3 px outside to FRAME+3 px inside its visible edge: press, drag
60 px outward, look at what moved; and the cursor shape over that pixel before the press.
Expected (the reference desktop's sizing frame, FRAME px from the visible edge):
  outside, 1..FRAME px: resize in that direction; further out: nothing
  inside the top, 0..FRAME-1 px: resize; deeper: no resize (move / tab drag / nothing)
  inside left / right / bottom: xfwm4's own border resizes (framed windows), else nothing
Cursor: every pixel whose press resizes shows a cursor never seen over a non-resizing pixel, and
one cursor shape never resizes along two different axes."""
import ctypes, ctypes.util, sys, time
from chromelib import *
kind, FRAME = sys.argv[1], int(sys.argv[2])
quick = len(sys.argv) > 3

xl = ctypes.CDLL(ctypes.util.find_library('X11')); xf = ctypes.CDLL(ctypes.util.find_library('Xfixes'))
xl.XOpenDisplay.restype = ctypes.c_void_p


class CI(ctypes.Structure):
    _fields_ = [('x', ctypes.c_short), ('y', ctypes.c_short), ('width', ctypes.c_ushort), ('height', ctypes.c_ushort),
                ('xhot', ctypes.c_ushort), ('yhot', ctypes.c_ushort), ('serial', ctypes.c_ulong),
                ('pixels', ctypes.POINTER(ctypes.c_ulong)), ('atom', ctypes.c_ulong), ('name', ctypes.c_char_p)]


xf.XFixesGetCursorImage.restype = ctypes.POINTER(CI); xf.XFixesGetCursorImage.argtypes = [ctypes.c_void_p]
dpy = xl.XOpenDisplay(D.encode())


def cursor():
    xl.XSync(ctypes.c_void_p(dpy), 0)
    p = xf.XFixesGetCursorImage(ctypes.c_void_p(dpy))
    if not p:
        return None
    c = p.contents
    n = c.width * c.height
    key = (c.width, c.height, c.xhot, c.yhot, hash(tuple(c.pixels[i] & 0xffffffff for i in range(n))))
    xl.XFree(p)
    return key


def find():
    if kind == 'qt':
        return int(sh(X, 'search', '--name', '^Qt window$').split()[-1])
    cls = 'google-chrome' if kind == 'chrome' else 'google-chrome-canary'
    for wid in sh(X, 'search', '--classname', '^' + cls).split():
        if 'IsViewable' in sh('xwininfo', '-id', wid) and sh('xprop', '-id', wid, 'WM_CLASS').split('"')[3].lower() == cls:
            return int(wid)


w = find()
if not w:
    print(f'FAIL no {kind} window'); sys.exit(1)
nfe = cardinals(w, '_NET_FRAME_EXTENTS') or [0, 0, 0, 0]
framed = any(nfe)


def vis(w):
    """the visible rectangle: frame minus GTK shadow (CSD) or the xfwm4 frame (framed)"""
    f, v = geo(w)
    if framed:
        return (v[0] - nfe[0], v[1] - nfe[2], v[2] + nfe[0] + nfe[1], v[3] + nfe[2] + nfe[3])
    return v


X0, Y0, WW, HH = 900, 500, 1600, 1000
reset(w, X0, Y0, WW, HH)
v = vis(w)
print(f'# {kind}: visible {v} framed={framed} extents {nfe} gtk {cardinals(w, "_GTK_FRAME_EXTENTS")} zone {FRAME}')
border = nfe[0]
# plain cursors: desktop, window middle, title / tab strip middle
plain = set()
for (px, py) in ((60, 60), (v[0] + v[2] // 2, v[1] + v[3] // 2), (v[0] + v[2] // 2, v[1] + 30)):
    x('mousemove', px, py); x('mousemove_relative', 0, 1); x('mousemove_relative', '--', 0, -1); time.sleep(0.25)
    plain.add(cursor())

# directions: name -> (unit outward normal dx, dy)
SIDES = {'T': (0, -1), 'B': (0, 1), 'L': (-1, 0), 'R': (1, 0)}
CORNERS = {'TL': (-1, -1), 'TR': (1, -1), 'BL': (-1, 1), 'BR': (1, 1)}


def point(name, o):
    """pixel at offset o from the visible edge (o < 0 outside, 0 = first pixel inside)"""
    vx, vy, vw, vh = v
    mx, my = vx + vw // 2 + 37, vy + vh // 2
    xin = {'L': vx + o, 'R': vx + vw - 1 - o}
    yin = {'T': vy + o, 'B': vy + vh - 1 - o}
    if name in SIDES:
        return (mx, yin[name]) if name in 'TB' else (xin[name], my)
    return xin[name[1]], yin[name[0]]


def expected(name, o):
    if o < 0:
        return name if o >= -FRAME else None
    if name == 'T':
        return 'T' if o < FRAME else None
    if name in ('TL', 'TR'):
        return name if o < FRAME else None
    if framed and o < border:
        return name
    if not framed:
        return 'app'          # inside a CSD window's side / bottom: the app's own (Chrome without a shadow resizes there)
    return None


def moved(a, b):
    """which edges moved between visible rects a and b -> direction name, 'move', or None"""
    l, t = b[0] != a[0], b[1] != a[1]
    r, bt = b[0] + b[2] != a[0] + a[2], b[1] + b[3] != a[1] + a[3]
    if not (l or t or r or bt):
        return None
    if l and r and b[2] == a[2] or t and bt and b[3] == a[3]:
        return 'move'
    return ('T' if t else 'B' if bt else '') + ('L' if l else 'R' if r else '')


P = F = 0
seen = {}            # cursor -> set of outcomes
results = []
names = list(SIDES) + list(CORNERS)
offs = range(-FRAME - 3, FRAME + 3)
if quick:
    names = ['T', 'L', 'TR']
for name in names:
    dx, dy = SIDES.get(name) or CORNERS[name]
    for o in offs:
        reset(w, X0, Y0, WW, HH)
        a = vis(w)
        px, py = point(name, o)
        x('mousemove', px, py); x('mousemove_relative', 0, 1); x('mousemove_relative', '--', 0, -1); time.sleep(0.2)
        cur = cursor()
        x('mousedown', 1); time.sleep(0.1)
        for i in range(1, 5):
            x('mousemove', px + dx * 15 * i, py + dy * 15 * i); time.sleep(0.03)
        time.sleep(0.1); x('mouseup', 1); time.sleep(0.35)
        b = vis(w)
        got = moved(a, b)
        exp = expected(name, o)
        res = got if got in (None, 'move') else got
        good = exp == 'app' or (res == exp) or (exp is None and res in (None, 'move'))
        if exp != 'app':
            seen.setdefault(cur, set()).add(res if res not in ('move',) else None)
        results.append((name, o, exp, res, cur))
        P, F = P + good, F + (not good)
        if not good or o in (-FRAME - 1, -FRAME, -1, 0, FRAME - 1, FRAME):
            print(('ok   ' if good else 'FAIL ') + f'{kind} {name} {o:+d}: expected {exp or "no resize"}, got {res or "nothing"}', flush=True)
# cursor consistency
for name, o, exp, res, cur in results:
    if exp == 'app':
        continue              # the app sets its own cursor there
    if res not in (None, 'move') and cur in plain:
        F += 1; print(f'FAIL {kind} {name} {o:+d}: resizes ({res}) under a plain cursor')
    if res in (None, 'move') and cur not in plain and any(r not in (None, 'move') for r in seen.get(cur, ())):
        F += 1; print(f'FAIL {kind} {name} {o:+d}: resize cursor over a pixel that does not resize')
AXIS = {'T': 'ns', 'B': 'ns', 'L': 'ew', 'R': 'ew', 'TL': 'nwse', 'BR': 'nwse', 'TR': 'nesw', 'BL': 'nesw'}
for cur, outs in seen.items():   # one cursor per axis (the reference draws one double arrow for T and B)
    dirs = {AXIS.get(r, r) for r in outs if r not in (None, 'move')}
    if len(dirs) > 1:
        F += 1; print(f'FAIL {kind}: one cursor shape for {sorted(dirs)}')
P += 1
print(f'{P} passed, {F} failed')
