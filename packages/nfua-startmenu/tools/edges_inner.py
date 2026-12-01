"""Runs inside nfua_hidden (tools/exercise.sh): the menu opens next to the taskbar on every screen edge
(contract: the shell notes' taskbar-geometry.md, section 3). A stand-in geometry file through
NFUA_TASKBAR_GEOMETRY_FILE for bottom / top / left / right / the centred modern look, plus no file (= the old
place, bottom left of the free area). Checks the menu's rectangle from --status; a stand-in bar window
is drawn for the pictures (OUTDIR/edge-<case>.png).   (2026-11-16)
   edges_inner.py MENU.py OUTDIR"""
import importlib.util, json, os, subprocess, sys, time

F, OUT = sys.argv[1], sys.argv[2]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
W = os.environ.get('W', HOME)
HIDDEN = os.path.join(os.environ['NFUA_COMMON'], 'nfua_common', 'testing', 'hidden.sh')
GEO = os.path.join(W, 'geometry.json')
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


# ---- the pure placement, with stand-in dicts (no Qt window needed)
spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
SW, SH = 3840, 2160
MW, MH = 814, 886                       # the menu in screen px at scale 2 (W x H logical)


def geo(edge, look='classic', start=None, rect=None, work=None, align=None):
    thick = 92 if edge in ('bottom', 'top') else 124
    rect = rect or {'bottom': [0, SH - thick, SW, thick], 'top': [0, 0, SW, thick],
                    'left': [0, 0, thick, SH], 'right': [SW - thick, 0, thick, SH]}[edge]
    work = work or {'bottom': [0, 0, SW, SH - thick], 'top': [0, thick, SW, SH - thick],
                    'left': [thick, 0, SW - thick, SH], 'right': [0, 0, SW - thick, SH]}[edge]
    if start is None:
        start = [rect[0], rect[1], 104, 92] if edge in ('bottom', 'top') else [rect[0], rect[1], thick, 92]
    # the keys today's taskbar writes (look + alignment; no "style" since H-21)
    return {'version': 1, 'pid': 1, 'scale': 2, 'gtk_scale': 2, 'monitor': [0, 0, SW, SH], 'edge': edge, 'look': look,
            'alignment': align or ('center' if look == 'modern' else 'left'), 'rect': rect, 'shown_rect': rect,
            'autohide': {'on': False, 'shown': True}, 'workarea': work, 'parts': {'start': start}}


CASES = {
    'bottom': (geo('bottom'), (0, SH - 92 - MH)),
    'top': (geo('top'), (0, 92)),
    'left': (geo('left'), (124, 0)),
    'right': (geo('right'), (SW - 124 - MW, 0)),
    'centred-bottom': (geo('bottom', 'modern', start=[1868, SH - 92, 104, 92]), (1920 - MW // 2, SH - 92 - MH)),
}
for name, (g, want) in CASES.items():
    got = w7.menu_origin(g, MW, MH)
    check(f'menu_origin {name} = {want}', got == want, got)
# a Start button low on a left bar: the menu stays inside the work area
g = geo('left', start=[0, 2000, 124, 92])
check('left bar, Start near the bottom: kept inside the work area',
      w7.menu_origin(g, MW, MH) == (124, SH - MH), w7.menu_origin(g, MW, MH))
check('broken geometry = None (old place)', w7.menu_origin({'edge': 'left'}, MW, MH) is None)
check('unknown edge = None (old place)', w7.menu_origin(dict(geo('bottom'), edge='diagonal'), MW, MH) is None)
check('auto-hidden bar: placed against the shown bar',
      w7.menu_origin(dict(geo('bottom'), rect=[0, SH - 2, SW, 2]), MW, MH) == (0, SH - 92 - MH))


# ---- the real menu on the hidden screen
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


def shot(path):
    subprocess.run(['bash', '-c', '. "$1"; nfua_shot "$2"', '_', HIDDEN, path], capture_output=True, timeout=20)


BAR = r'''
import sys
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtGui import QPainter, QColor
from PyQt6.QtCore import Qt
app = QApplication(sys.argv[:1])
x, y, w, h, sx, sy, sw, sh = (int(v) // 2 for v in sys.argv[1:9])
win = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.X11BypassWindowManagerHint
              | Qt.WindowType.WindowDoesNotAcceptFocus)
def paint(_e):
    p = QPainter(win); p.fillRect(win.rect(), QColor('#101010'))
    p.fillRect(sx - x, sy - y, sw, sh, QColor('#3a6ea5')); p.end()
win.paintEvent = paint
win.setGeometry(x, y, w, h); win.show()
app.exec()
'''

env = dict(os.environ, NFUA_STARTMENU_DRYRUN='1', XDG_CURRENT_DESKTOP='XFCE', NFUA_TASKBAR_GEOMETRY_FILE=GEO)
env.pop('QT_SCALE_FACTOR', None)
log = open(W + '/edges.log', 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT, env=env)
check('menu answers', wait_for(lambda: status()['running'], 15))
time.sleep(1)


def run_case(name, g, want):
    bar = None
    if g is None:
        try:
            os.remove(GEO)
        except OSError:
            pass
    else:
        tmp = GEO + '.tmp'
        json.dump(g, open(tmp, 'w')); os.replace(tmp, GEO)
        st = g['parts']['start']
        bar = subprocess.Popen([sys.executable, '-c', BAR, *map(str, g['rect'] + st)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        time.sleep(1.2)
    menu()
    opened = wait_for(lambda: status()['open'], 3)
    time.sleep(0.5)
    rect = status().get('rect')
    shot(os.path.join(OUT, f'edge-{name}.png'))
    check(f'{name}: menu opens', opened)
    # the window sits on whole logical px (2 screen px): a centred spot at an odd screen px lands 1 px off
    near = rect is not None and all(abs(a - b) <= 1 for a, b in zip(rect[:2], want))
    check(f'{name}: menu at {want}', near and rect[2:] == [MW, MH], rect)
    menu(); wait_for(lambda: not status()['open'], 3); time.sleep(0.3)
    if bar is not None:
        bar.terminate(); bar.wait(5)


run_case('nofile', None, (0, SH - MH))         # no taskbar: bottom left of the free area (the whole screen here)
for name, (g, want) in CASES.items():
    run_case(name, g, want)
# a broken file behaves like no file
open(GEO, 'w').write('{not json')
menu(); wait_for(lambda: status()['open'], 3); time.sleep(0.3)
check('broken file: old place', tuple(status()['rect'][:2]) == (0, SH - MH), status()['rect'])
menu(); time.sleep(0.3)

menu('--quit'); mp.wait(10)
check('no tracebacks', 'Traceback' not in open(W + '/edges.log').read(), open(W + '/edges.log').read()[-800:])
print(f'{ok} passed, {bad} failed')
sys.exit(1 if bad else 0)
