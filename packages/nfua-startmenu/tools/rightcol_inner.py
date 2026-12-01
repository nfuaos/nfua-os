"""Runs inside nfua_hidden (tools/exercise.sh): the right column used the way a hand does it — glide
through rows, rest on a row with a flyout (Recent Items, Control Panel) so its list opens, move on to
another row and click. Each click must start that row's program once and close the menu; the menu must
then open again and answer. Throwaway HOME, dry run.  (2026-11-16, "menu interface stuck" report)
   rightcol_inner.py MENU.py OUTDIR"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.environ['NFUA_COMMON'])
from nfua_common.testing import mouse

F, OUT = sys.argv[1], sys.argv[2]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
W = os.environ.get('W', HOME)
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


def menu(*a, timeout=10):
    return subprocess.run([sys.executable, F, *a], capture_output=True, text=True, timeout=timeout)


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


HIDDEN = os.path.join(os.environ['NFUA_COMMON'], 'nfua_common', 'testing', 'hidden.sh')


def shot(name):
    path = os.path.join(OUT, name)
    subprocess.run(['bash', '-c', '. "$1"; nfua_shot "$2"', '_', HIDDEN, path], capture_output=True, timeout=20)
    return path


HOT, BG = (0x11, 0x11, 0x11), (0x22, 0x22, 0x22)      # dark right pane: hovered row fill / background


def row_fill(path, y):
    """Most common colour of a strip inside a right-column row (left of its text)."""
    from collections import Counter
    from PIL import Image
    im = Image.open(path).convert('RGB')
    return Counter(im.getpixel((x, yy)) for x in range(530, 560) for yy in range(y - 8, y + 8)).most_common(1)[0][0]


os.makedirs(HOME + '/.local/share/applications', exist_ok=True)
subprocess.run(['cp', '-r', REAL + '/.local/share/applications/.', HOME + '/.local/share/applications/'])
os.makedirs(HOME + '/.local/bin', exist_ok=True)
for prog in ('nfua-settings', 'nfua-programs'):
    p = HOME + '/.local/bin/' + prog
    open(p, 'w').write('#!/bin/sh\nexit 0\n'); os.chmod(p, 0o755)
env = dict(os.environ, NFUA_STARTMENU_DRYRUN='1', XDG_CURRENT_DESKTOP='XFCE', QT_SCALE_FACTOR='1')
LOG = W + '/rightcol.log'
log = open(LOG, 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT, env=env)
check('menu answers', wait_for(lambda: status()['running'], 15))
time.sleep(1)

X = 600
ROW = {'Recent Items': 1578, 'This PC': 1640, 'Control Panel': 1712, 'Settings': 1776,
       'Uninstall a program': 1847, 'Run...': 1911}
WANT = {'This PC': 'explorer', 'Control Panel': "'--control'", 'Settings': "nfua-settings']",
        'Uninstall a program': "nfua-programs']", 'Run...': 'run'}


def runs():
    return [l for l in open(LOG).read().splitlines() if l.startswith('RUN')]


def open_menu():
    mouse.move(300, 1300); time.sleep(0.2)
    if not status()['open']:
        menu()
    return wait_for(lambda: status()['open'], 3)


def path(via, target, rest=0.6, tag=''):
    """Open, rest on each row of `via` (flyouts open), glide onto `target`, click once."""
    name = f'{" > ".join(via + [target])}{tag}'
    if not open_menu():
        check(f'{name}: menu opens', False, status()); return
    n0 = len(runs())
    mouse.glide(X - 40, ROW[(via or [target])[0]], steps=6); time.sleep(0.1)
    for v in via:
        mouse.glide(X, ROW[v], steps=6); time.sleep(rest)
    mouse.glide(X, ROW[target], steps=10); time.sleep(0.15)
    mouse.click(); time.sleep(0.8)
    new = runs()[n0:]
    closed = wait_for(lambda: not status()['open'], 2)
    check(f'{name}: one click runs it once ({new})', len(new) == 1 and WANT[target] in new[0], new)
    if not closed:
        shot('stuck-' + target.replace(' ', '_').replace('.', '') + '.png')
    check(f'{name}: menu closed after the click', closed, status())
    mouse.move(300, 1300); time.sleep(0.2)
    if status()['open']:
        menu(); time.sleep(0.3)           # leave the next case a closed menu


path([], 'Uninstall a program')
path(['Control Panel'], 'Uninstall a program')
path(['Control Panel'], 'Settings')
path(['Recent Items'], 'This PC')
path(['Recent Items', 'Control Panel'], 'Uninstall a program')
path(['Control Panel'], 'Run...')
path([], 'Control Panel')
path([], 'Control Panel', tag=' (again)')
path(['Control Panel'], 'Control Panel', tag=' (list open)')
path(['Control Panel'], 'Uninstall a program', rest=1.5, tag=' (long rest)')

# the row clicked last must not look hovered when the menu opens again with the pointer elsewhere
# (2026-11-16 snip: Uninstall a program drawn hovered, white frame, pointer not on it)
for target in ('Uninstall a program', 'Settings', 'Control Panel'):
    path([], target, tag=' (highlight)')
    mouse.move(300, 1300); time.sleep(0.2)
    open_menu(); time.sleep(0.4)
    pic = shot('reopen-after-' + target.replace(' ', '_') + '.png')
    fill = row_fill(pic, ROW[target])
    check(f'{target}: not drawn hovered after reopening (fill {fill})', fill == BG, fill)
    menu(); time.sleep(0.3)

# ...but a row under the pointer still lights up (fresh Enter after the open, then a small move)
mouse.move(300, 1300); time.sleep(0.2)
open_menu(); time.sleep(0.3)
mouse.glide(X, ROW['Settings'], steps=6); time.sleep(0.4)
fill = row_fill(shot('hover-Settings.png'), ROW['Settings'])
check(f'Settings drawn hovered under the pointer (fill {fill})', fill == HOT, fill)
menu(); time.sleep(0.3)

# after all that the menu must still open, take typing and close on Escape
check('menu opens again at the end', open_menu())
check('menu still answers', status()['running'])
menu(); time.sleep(0.3)
menu('--quit'); mp.wait(10)
check('no tracebacks', 'Traceback' not in open(LOG).read(), open(LOG).read()[-800:])
print(f'{ok} passed, {bad} failed')
sys.exit(1 if bad else 0)
