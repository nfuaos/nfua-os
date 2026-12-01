#!/usr/bin/env python3
"""resize.py: drag every edge and corner of a test window on the private display and check the size
changes. Run twice by tests/resize.sh: on xfwm4's own border, and through edge-grab's outside zone."""
import os, subprocess, sys, time
assert os.environ['DISPLAY'].split('.')[0] != ':0', 'never on :0'
X = '/usr/bin/xdotool'; OUTSIDE = int(sys.argv[1])      # 0 = on the border itself, N = N px outside
bad = 0
def sh(*a): return subprocess.run(a, capture_output=True, text=True).stdout
wid = sh(X, 'search', '--name', '^Resize me$').split()[-1]
def frame():
    info = sh('xwininfo', '-id', wid)
    g = {l.split(':')[0].strip(): int(l.split(':')[1]) for l in info.splitlines()
         if any(k in l for k in ('Absolute upper-left', 'Width:', 'Height:'))}
    l, r, t, b = [int(v) for v in sh('xprop', '-id', wid, '_NET_FRAME_EXTENTS').split('=')[1].split(',')]
    return g['Absolute upper-left X'] - l, g['Absolute upper-left Y'] - t, g['Width'] + l + r, g['Height'] + t + b, (l, r, t, b)
def drag(px, py, dx, dy):
    subprocess.run([X, 'mousemove', str(px), str(py)]); time.sleep(0.1)
    subprocess.run([X, 'mousemove_relative', '--', '1', '0']); subprocess.run([X, 'mousemove_relative', '--', '-1', '0']); time.sleep(0.25)
    subprocess.run([X, 'mousedown', '1']); time.sleep(0.2)
    for _ in range(8):
        subprocess.run([X, 'mousemove_relative', '--', str(dx // 8), str(dy // 8)]); time.sleep(0.04)
    time.sleep(0.2); subprocess.run([X, 'mouseup', '1']); time.sleep(0.4)
x, y, w, h, ext = frame(); print('frame', x, y, w, h, 'extents', ext, 'outside', OUTSIDE)
o = OUTSIDE
cases = {   # name: (pointer x, pointer y, dx, dy, expected dw, expected dh)
    'left':         (lambda: (x - o if o else x, y + h // 2), -80, 0, 80, 0),
    'right':        (lambda: (x + w - 1 + o, y + h // 2), 80, 0, 80, 0),
    'bottom':       (lambda: (x + w // 2, y + h - 1 + o), 0, 80, 0, 80),
    'top':          (lambda: (x + w // 2, y - o if o else y + 1), 0, -80, 0, 80),
    'bottom-right': (lambda: (x + w - 1 + o, y + h - 1 + o), 80, 80, 80, 80),
    'bottom-left':  (lambda: (x - o if o else x, y + h - 1 + o), -80, 80, 80, 80),
    'top-left':     (lambda: (x - o if o else x, y - o if o else y), -80, -80, 80, 80),
    'top-right':    (lambda: (x + w - 1 + o, y - o if o else y), 80, -80, 80, 80),
}
for name, (pos, dx, dy, ew, eh) in cases.items():
    x, y, w, h, ext = frame(); px, py = pos()
    drag(px, py, dx, dy)
    x2, y2, w2, h2, _ = frame()
    good = abs((w2 - w) - ew) <= 4 and abs((h2 - h) - eh) <= 4
    bad += not good
    print(('ok   ' if good else 'FAIL ') + '%s edge %s: size %dx%d -> %dx%d' % (name, 'zone' if o else 'border', w, h, w2, h2))
    if not good and (x2, y2) != (x, y) and (w2, h2) == (w, h): print('     (the window moved instead)')
sys.exit(1 if bad else 0)
