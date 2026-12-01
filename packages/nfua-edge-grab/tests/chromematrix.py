#!/usr/bin/env python3
"""chromematrix.py LOG KIND [quick]: top-edge drags to the top of the work area on the window of KIND
(chrome | canary | xfwm4), each must end vertically maximized; tab-strip / title drags must not be
maximized by edge-grab. Prints one line per case and 'N passed, M failed'."""
import sys, time
from chromelib import *
log, kind = sys.argv[1], sys.argv[2]
quick = len(sys.argv) > 3
cls = {'chrome': 'google-chrome', 'canary': 'google-chrome-canary', 'xfwm4': None}[kind]
if cls:
    w = None
    for wid in sh(X, 'search', '--classname', '^' + cls).split() + sh(X, 'search', '--class', cls).split():
        if 'IsViewable' in sh('xwininfo', '-id', wid) and sh('xprop', '-id', wid, 'WM_CLASS').split('"')[3].lower() == cls:
            w = int(wid); break
else:
    w = int(sh(X, 'search', '--name', '^Plain window$').split()[-1])
if not w:
    print(f'FAIL no {kind} window'); sys.exit(1)
def egcount():
    try: return open(log).read().count('vertical maximize 1')
    except OSError: return 0
P = F = 0
def ok(name, good):
    global P, F
    P, F = P + good, F + (not good)
    print(('ok   ' if good else 'FAIL ') + name, flush=True)
reset(w)
f, v = geo(w)
ext = v[1] - f[1]
# _NET_FRAME_EXTENTS top (xfwm4 title bar) for the framed control window
nfe = cardinals(w, '_NET_FRAME_EXTENTS') or [0, 0, 0, 0]
top = v[1] - nfe[2]            # the top of what the user sees
print(f'# {kind}: frame {f} visible {v} gtk-top {ext} wm-top {nfe[2]}')
# offsets from the visible top: the 13 px zone (200 %) outside and inside (0-8 outside, 0-10 inside asked)
offs = [-13, -8, -5, -3, -1, 0, 2, 4, 6, 8, 10, 12]
xs = {'left': 200, 'middle': None, 'right': -400}
speeds = {'slow': (16, 0.03), 'fast': (2, 0.0)}
ends = {'exact': 0, 'overshoot': -200}
if quick:
    xs = {'middle': None}; speeds = {'slow': (16, 0.03)}
for o in offs:
    for xn, xo in xs.items():
        for sn, (st, dl) in speeds.items():
            for en, ty in ends.items():
                reset(w); f, v = geo(w); top = v[1] - nfe[2]
                px = v[0] + (v[2] // 2 if xo is None else (xo if xo > 0 else v[2] + xo))
                drag(px, top + o, ty, steps=st, delay=dl)
                f2, v2 = geo(w)
                hz = 'MAXIMIZED_HORZ' in sh('xprop', '-id', str(w), '_NET_WM_STATE')
                good = vmax(w) and not hz and v2[0] == v[0] and v2[2] == v[2]
                ok(f'{kind} top{o:+d} {xn} {sn} {en}: vmax={vmax(w)} horz={hz} visible {v[1]},{v[3]} -> {v2[1]},{v2[3]}', good)
# tab strip / title bar drags to the top: edge-grab must not maximize
for yo in (30, 50):
    for sn, (st, dl) in speeds.items():
        reset(w); f, v = geo(w); top = v[1] - nfe[2]
        before = egcount()
        drag(v[0] + v[2] // 2 - 300, top + yo, 0, steps=st, delay=dl)
        ok(f'{kind} title/tab-strip +{yo} {sn} drag to top: edge-grab did not maximize', egcount() == before)
reset(w)
print(f'{P} passed, {F} failed')
