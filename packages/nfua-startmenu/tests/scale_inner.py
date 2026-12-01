"""Runs inside nfua_hidden at one screen scale (tests/sandbox.sh, once per scale: 1.25, 1.5, 1.75, 2):
the menu opens flush against the taskbar on every edge at fractional scales too (Wave B, 2026-11-26).

The taskbar writes its geometry file in screen px; at 125 / 150 / 175 % Qt runs at that factor
(QT_SCREEN_SCALE_FACTORS from the sign-in step) and the bar is round(46 x S) screen px thick. The menu's
real X window (xwininfo, not only --status) must touch the bar without covering it and without a gap,
line up with Start, and be W x H logical px x S; --status `rect` must be that same X rectangle.
   scale_inner.py MENU.py"""
import importlib.util, json, os, re, subprocess, sys, time

F = sys.argv[1]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
S = float(os.environ['QT_SCREEN_SCALE_FACTORS'])
W = os.environ.get('W', HOME)
GEO = os.path.join(W, 'geometry-scale.json')
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + 'scale %g: %s' % (S, name) + ('' if cond else '  ' + str(info)), flush=True)


def qround(v):
    """Qt's qRound (halves away from zero), what Qt uses for logical -> screen px."""
    return int(v + 0.5) if v >= 0 else -int(-v + 0.5)


spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
SW, SH = 3840, 2160
T = int(round(46 * S))                  # the classic bar at the normal size (92 at 2, 69 at 1.5)
SB = int(round(52 * S))                 # its Start button
MW, MH = qround(w7.W * S), qround(w7.H * S)


def geo(edge):
    rect = {'bottom': [0, SH - T, SW, T], 'top': [0, 0, SW, T],
            'left': [0, 0, T, SH], 'right': [SW - T, 0, T, SH]}[edge]
    work = {'bottom': [0, 0, SW, SH - T], 'top': [0, T, SW, SH - T],
            'left': [T, 0, SW - T, SH], 'right': [0, 0, SW - T, SH]}[edge]
    start = [rect[0], rect[1], SB, T] if edge in ('bottom', 'top') else [rect[0], rect[1], T, SB]
    sc = int(S) if S == int(S) else S
    return {'version': 1, 'pid': 1, 'scale': sc, 'gtk_scale': int(S), 'monitor': [0, 0, SW, SH], 'edge': edge,
            'look': 'classic', 'alignment': 'left', 'rect': rect, 'shown_rect': rect,
            'autohide': {'on': False, 'shown': True}, 'workarea': work, 'parts': {'start': start}}


def menu(*a, timeout=10, env=None):
    return subprocess.run([sys.executable, F, *a], capture_output=True, text=True, timeout=timeout, env=env)


def status():
    return json.loads(menu('--status').stdout)


def wait_for(fn, secs=5):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def xrect(pid):
    """The menu's mapped top-level X window [x, y, w, h] in screen px, or None."""
    ids = subprocess.run(['xdotool', 'search', '--onlyvisible', '--pid', str(pid)], capture_output=True,
                         text=True, timeout=5).stdout.split()
    best = None
    for wid in ids:
        out = subprocess.run(['xwininfo', '-id', wid], capture_output=True, text=True, timeout=5).stdout
        v = {k: int(n) for k, n in re.findall(r'(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)', out)}
        if len(v) == 4 and v['Width'] > 200 and v['Height'] > 200:
            best = [v['Absolute upper-left X'], v['Absolute upper-left Y'], v['Width'], v['Height']]
    return best


env = dict(os.environ, NFUA_STARTMENU_DRYRUN='1', XDG_CURRENT_DESKTOP='XFCE', NFUA_TASKBAR_GEOMETRY_FILE=GEO)
env.pop('QT_SCALE_FACTOR', None)
log = open(W + '/scale-%g.log' % S, 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT, env=env)
check('menu answers', wait_for(lambda: status()['running'], 15))
time.sleep(1)
for edge in ('bottom', 'top', 'left', 'right'):
    g = geo(edge)
    tmp = GEO + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(g, f)
    os.replace(tmp, GEO)
    menu()
    opened = wait_for(lambda: status()['open'], 3)
    time.sleep(0.5)
    st = status()
    r = xrect(st.get('pid') or mp.pid)
    check('%s bar: menu opens' % edge, opened and r is not None, (opened, r))
    if r:
        x, y, w, h = r
        bx, by, bw, bh = g['rect']
        # the gap between the menu and the bar in screen px (< 0 = the menu covers the bar)
        gap = {'bottom': by - (y + h), 'top': y - (by + bh), 'left': x - (bx + bw), 'right': bx - (x + w)}[edge]
        corner = {'bottom': by - h, 'top': by + bh, 'left': bx + bw, 'right': bx - w}[edge]
        reachable = corner in {qround(L * S) for L in range(0, int(SW / S) + 2)}   # Qt: logical L -> qRound(L x S)
        check('%s bar: the menu never covers the bar (gap %d px; bar %s, menu %s)' % (edge, gap, g['rect'], r),
              gap >= 0, r)
        check('%s bar: flush against the bar (%s)' % (edge, 'exact: that px is reachable' if reachable
                                                        else 'that px is not reachable at this scale: 1 px gap'),
              gap == (0 if reachable else 1), (gap, r))
        lined = {'bottom': x == 0, 'top': x == 0, 'left': y == 0, 'right': y == 0}[edge]
        check('%s bar: lined up with Start' % edge, lined, r)
        check('%s bar: size = %d x %d logical x %g = %d x %d' % (edge, w7.W, w7.H, S, MW, MH), [w, h] == [MW, MH], r)
        check('%s bar: --status rect is the real X window' % edge, st.get('rect') == r, (st.get('rect'), r))
    menu(); wait_for(lambda: not status()['open'], 3); time.sleep(0.3)
menu('--quit'); mp.wait(10)
text = open(W + '/scale-%g.log' % S).read()
check('no tracebacks', 'Traceback' not in text, text[-800:])
print(f'{ok} passed, {bad} failed')
sys.exit(1 if bad else 0)
