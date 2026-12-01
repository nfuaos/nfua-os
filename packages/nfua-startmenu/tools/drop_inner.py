"""Runs inside nfua_hidden (tools/exercise.sh): real drags onto the start menu, opened the way the
taskbar opens it for a drag (--open-for-drag). Throwaway HOME, sandbox config, dry run.
   drop_inner.py MENU.py OUTDIR"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.environ['NFUA_COMMON'])
from nfua_common.testing import mouse

F, OUT = sys.argv[1], sys.argv[2]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
CONF = os.path.join(os.environ.get('XDG_CONFIG_HOME', HOME + '/.config'), 'nfua', 'startmenu', 'config.json')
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


def pins():
    return json.load(open(CONF)).get('pinned')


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


# sandbox: launchers (copies), three pins, things to drop
os.makedirs(HOME + '/.local/share/applications', exist_ok=True)
subprocess.run(['cp', '-r', REAL + '/.local/share/applications/.', HOME + '/.local/share/applications/'])
os.makedirs(os.path.dirname(CONF), exist_ok=True)
BASE = ['nfua-calc.desktop', 'win10settings.desktop', 'twincmd.desktop']   # real launchers (copied): Settings has no nfua-* launcher yet
os.makedirs(HOME + '/Projects', exist_ok=True)
open(HOME + '/notes.txt', 'w').write('hello\n')
open(HOME + '/tool.sh', 'w').write('#!/bin/sh\nexit 0\n'); os.chmod(HOME + '/tool.sh', 0o755)
os.makedirs(HOME + '/Desktop', exist_ok=True)
open(HOME + '/Desktop/custom.desktop', 'w').write('[Desktop Entry]\nType=Application\nName=My Custom Tool\nExec=/bin/true\nIcon=utilities-terminal\n')


def reset():
    tmp = CONF + '.tmp'
    json.dump({'pinned': BASE, 'hidden': []}, open(tmp, 'w')); os.replace(tmp, CONF)


reset()
env = dict(os.environ, NFUA_STARTMENU_DRYRUN='1', NFUA_STARTMENU_SAVE='1', XDG_CURRENT_DESKTOP='XFCE')
log = open(W + '/menu.log', 'w')
mp = subprocess.Popen([sys.executable, F, '--daemon'], stdout=log, stderr=subprocess.STDOUT, env=env)
check('menu answers', wait_for(lambda: status()['running'], 15))
payload, rect = W + '/payload', W + '/rect'
open(payload, 'w').write('')
sp = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'drag_source.py'),
                       payload, rect], stdout=log, stderr=subprocess.STDOUT)
check('drag source shown', wait_for(lambda: os.path.getsize(rect) > 0, 10))
time.sleep(0.5)
sx, sy, sw, sh = map(int, open(rect).read().split())
SRC = (sx + sw // 2, sy + sh // 2)

# pinned rows on the 3840x2160 screen at scale 2 (device px): centres 1315, 1375, 1435 for three pins
START, MIDDLE, END, RIGHT = (300, 1290), (300, 1350), (300, 1460), (600, 1800)


def drag_to(paths, target, shot=None, hold=0.8, release=True, away=None):
    open(payload, 'w').write('\n'.join(paths) + '\n')
    mouse.move(*SRC); time.sleep(0.2)
    mouse.down(1); time.sleep(0.1)
    mouse.glide(SRC[0] + 30, SRC[1] + 30, steps=6); time.sleep(0.3)     # the drag starts here
    r = menu('--open-for-drag')
    opened = wait_for(lambda: status()['open'], 3)
    mouse.glide(target[0] + 10, target[1] + 10, steps=12); time.sleep(0.2)
    mouse.glide(*target, steps=4); time.sleep(hold)
    still = status()['open']
    if shot:
        subprocess.run(['python3', os.path.join(os.environ['NFUA_COMMON'], 'nfua_common/testing/hidden.py'), '--shot', shot], capture_output=True)
    if away:
        mouse.glide(*away, steps=12); time.sleep(0.3)
    mouse.up(1)
    return r.returncode, opened, still


def pinned_after(want, secs=4):
    return wait_for(lambda: pins() == want, secs)


def closed():
    return wait_for(lambda: not status()['open'], 3)


H = HOME
cases = [
    ('program launcher at the start', [H + '/.local/share/applications/nfua-notepad.desktop'], START,
     ['nfua-notepad.desktop'] + BASE),
    ('folder in the middle', [H + '/Projects'], MIDDLE, None),
    ('document at the end of the pins', [H + '/notes.txt'], END, None),
    ('program file on the right column (end)', [H + '/tool.sh'], RIGHT, None),
    ('not installed .desktop file in the middle', [H + '/Desktop/custom.desktop'], MIDDLE, None),
]
for i, (name, paths, where, want) in enumerate(cases):
    reset(); time.sleep(0.8)
    shot = os.path.join(OUT, 'drop-insertion-mark.png') if i == 1 else None
    rc, opened, still = drag_to(paths, where, shot=shot, hold=2.0 if i == 0 else 0.8)
    check('%s: --open-for-drag exit 0 and the menu shows during the drag' % name, rc == 0 and opened, (rc, opened))
    if i == 0:
        check('the menu stays open while the drag hovers 2 s', still)
    if want is None:
        import hashlib
        pid = 'pin-%s.desktop' % hashlib.sha1(os.path.realpath(paths[0]).encode()).hexdigest()[:12]
        pos = {'folder in the middle': 1, 'document at the end of the pins': 3,
               'program file on the right column (end)': 3, 'not installed .desktop file in the middle': 1}[name]
        want = BASE[:pos] + [pid] + BASE[pos:]
    check('%s: pinned at the drop position' % name, pinned_after(want), (pins(), want))
    check('%s: the menu closes after the drop' % name, closed())
pinfiles = os.listdir(os.path.join(H, '.local/share/nfua/startmenu/pins'))
check('pins for the folder, document, program and custom launcher made', len(pinfiles) == 4, pinfiles)
custom = [open(os.path.join(H, '.local/share/nfua/startmenu/pins', f)).read() for f in pinfiles]
check('the custom launcher pins with its own name', any('Name=My Custom Tool' in c for c in custom))

# the insertion mark: a line in the drag-line colour across the pinned area in the picture
try:
    from PIL import Image
    im = Image.open(os.path.join(OUT, 'drop-insertion-mark.png')).convert('RGB')
    blue = sum(1 for x in range(40, 480) for y in range(1330, 1380) if im.getpixel((x, y)) == (0x3a, 0x7b, 0xd5))
    check('insertion mark drawn between the 1st and 2nd pin', blue > 300, blue)
except Exception as e:
    check('insertion mark picture', False, e)

# duplicate: an already pinned launcher stays where it is (and blinks)
reset(); time.sleep(0.8)
drag_to([H + '/.local/share/applications/twincmd.desktop'], START)
check('duplicate: not added twice, order kept', pinned_after(BASE, 2) and pins() == BASE, pins())
check('duplicate: the existing pin flashes', wait_for(lambda: 'FLASH twincmd.desktop' in open(W + '/menu.log').read(), 3))
closed()

# a drag that leaves the menu and ends elsewhere: nothing pinned, the menu closes
reset(); time.sleep(0.8)
drag_to([H + '/notes.txt'], MIDDLE, away=SRC)
check('drag ended elsewhere: menu closes', closed())
check('drag ended elsewhere: nothing pinned', pins() == BASE, pins())

# the normal menu still works after drag mode (Popup again: Escape closes it)
time.sleep(0.5); r = menu(); check('normal open after drag mode', wait_for(lambda: status()['open'], 3), (r.returncode, r.stderr, status()))
from nfua_common.testing import keys
keys.press('Escape'); check('Escape closes it (popup again)', closed())

menu('--quit'); mp.wait(10); sp.terminate(); sp.wait(5)
txt = open(W + '/menu.log').read()
check('no tracebacks', 'Traceback' not in txt, txt[-2000:])
print('%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
