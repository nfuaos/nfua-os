"""Drive letters from outside: `run.py --letters [--json]` and `run.py --set-letter TARGET
LETTER|none` (Disk Management), the socket lines PROPS:LETTERS / PROPS:LETTER, and a drive
without a letter (left out of This PC, as Windows does).  Fake drives through
NFUA_EXPLORER_FAKE_DRIVES (no lsblk, mount table or share is read); throwaway HOME, config and
socket; offscreen.  Part 1 in this process, part 2 with real run.py / Explorer processes.
    python3 tests/letters_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, subprocess, atexit, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10let-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'mnt/dawn', 'mnt/data1', 'mnt/data2', 'mnt/usb', 'mnt/share'):
    os.makedirs((H if not d.startswith('mnt') else SB) + '/' + d)
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
def drive(key, label, mount, dev, kind='fixed', network=False, **k):
    d = {"key": key, "label": label, "mount": mount, "dev": dev, "parent": None, "fstype": "NTFS", "kind": kind,
         "total": 10**12, "free": 10**11, "mounted": bool(mount), "network": network}
    d.update(k); return d
FAKE = {"local": [drive('/', 'Disk', '/', '/dev/fake1', 'os'),
                  drive('Disk2', 'Disk2', SB + '/mnt/dawn', '/dev/fake2'),
                  drive('Data', 'Data', SB + '/mnt/data1', '/dev/fake3'),
                  drive('Data', 'Data', SB + '/mnt/data2', '/dev/fake4'),
                  drive('STICK', 'STICK', SB + '/mnt/usb', '/dev/fake5', 'usb')],
        "network": [drive('//nas/music', 'music', SB + '/mnt/share', '//nas/music', 'net', True, host='NAS')]}
json.dump(FAKE, open(SB + '/drives.json', 'w'))
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details", "letters": {"/": "C", "Disk2": "D", "OldUSB": "K"}}, open(CFGF, 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
import core
def fresh():
    return {"letters": {"/": "C", "Disk2": "D", "OldUSB": "K"}, "hosts": {}, "features": {}}

# ---------------------------------------------------------------- part 1: core
t = core.letter_table(fresh())
L = {(d['key'], d['dev']): d['letter'] for d in t['drives']}
check('letters: C system, D configured, the rest automatic (local from D up, network from Z down)',
      L[('/', '/dev/fake1')] == 'C' and L[('Disk2', '/dev/fake2')] == 'D' and L[('//nas/music', '//nas/music')] == 'Z'
      and L[('Data', '/dev/fake3')] == 'E' and L[('Data', '/dev/fake4')] == 'F' and L[('STICK', '/dev/fake5')] == 'G', L)
check('"configured" says whether the letter was stored before', {d['key']: d['configured'] for d in t['drives']}
      == {'/': True, 'Disk2': True, 'Data': False, 'STICK': False, '//nas/music': False}, [(d['key'], d['configured']) for d in t['drives']])
check('free letters: none in use, never C', 'C' not in t['free'] and 'D' not in t['free'] and 'Z' not in t['free'] and 'A' in t['free'], t['free'])
check('parse_letter: D, d:, none, NONE', [core.parse_letter(x) for x in ('D', 'd:', 'none', 'NONE')] == ['D', 'D', None, None])
bad = 0
for x in ('AB', '1', '', 'Ä', 'D::'):
    try: core.parse_letter(x)
    except ValueError: bad += 1
check('parse_letter refuses AB, 1, "", Ä, D::', bad == 5, bad)

def setl(target, letter, cfg=None):
    cfg = cfg or fresh(); e, err = core.set_drive_letter(cfg, target, letter); return cfg, e, err
cfg, e, err = setl(SB + '/mnt/dawn', 'M')
check('by mount point: Disk2 gets M, stored under its key', err is None and e['letter'] == 'M' and cfg['letters']['Disk2'] == 'M', (e, err))
cfg, e, err = setl('/dev/fake5', 'S'); check('by device: the stick gets S', err is None and e['key'] == 'STICK' and e['letter'] == 'S', (e, err))
cfg, e, err = setl('Disk2', 'N'); check('by label', err is None and e['letter'] == 'N')
cfg, e, err = setl('D:', 'P'); check('by its current letter "D:"', err is None and e['key'] == 'Disk2' and e['letter'] == 'P')
cfg, e, err = setl('//nas/music', 'Q'); check('a network share by its source', err is None and e['network'] and e['letter'] == 'Q')
cfg, e, err = setl('Disk2', 'K')
check('a letter an ABSENT drive had: taken, the absent one gets a new one when it is back', err is None and e['letter'] == 'K'
      and 'OldUSB' not in cfg['letters'], cfg['letters'])
for target, letter, why in (('/', 'H', 'C: is the system drive and keeps its letter'), ('Disk2', 'C', "C: is the system drive's letter"),
                            ('Disk2', 'Z', 'The drive letter Z: is in use by music'), ('Data', 'H', 'matches more than one drive'),
                            ('/nowhere', 'H', 'no drive matches')):
    cfg, e, err = setl(target, letter)
    # listing stores automatic letters (as the Explorer does); a refusal changes no drive's letter
    check('refused: %s -> %s (%s)' % (target, letter, why), e is None and err and why in err
          and cfg['letters']['/'] == 'C' and cfg['letters']['Disk2'] == 'D', (err, cfg['letters']))
cfg, e, err = setl('/', 'C'); check('the system drive "set" to C: nothing to do, fine', err is None and e['letter'] == 'C')
cfg, e, err = setl(SB + '/mnt/data2', 'R'); check('two volumes with one label: by mount point it works', err is None and e['dev'] == '/dev/fake4', (e, err))

cfg, e, err = setl('Disk2', None)
check('none: the drive has no letter (stored as "-")', err is None and e['letter'] is None and cfg['letters']['Disk2'] == core.NO_LETTER, (e, err))
loc, net = core.list_drives(cfg)
check('... and This PC / the navigation pane do not list it', 'Disk2' not in [d['key'] for d in loc])
loc, net = core.list_drives(cfg, unlettered=True)
dd = next(d for d in loc if d['key'] == 'Disk2')
check('... the interface still sees it, named without a letter', dd['letter'] is None and dd['name'] == 'Disk2')
check('... its letter D is no longer Disk2\'s', 'D' not in [d['letter'] for d in core.letter_table(cfg)['drives'] if d['key'] == 'Disk2'])
back = core.letter_table(cfg)['free'][-1]
e, err = core.set_drive_letter(cfg, SB + '/mnt/dawn', back)
check('a free letter brings it back (%s)' % back, err is None and e['letter'] == back and 'Disk2' in [d['key'] for d in core.list_drives(cfg)[0]], (e, err))

# ---------------------------------------------------------------- part 1b: the running Explorer's socket lines
import widgets as W, explorer as X
from PyQt6.QtWidgets import QApplication
app = QApplication([]); core.init_async(); xcfg = core.load_config(); X.__dict__['CFG'] = xcfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.005)
w = X.ExplorerWindow(xcfg, X.PC); w.resize(1000, 600); w.show(); X.WINDOWS.append(w); pump(0.5)
w._refreshing = False; w.refresh_drives(); pump(1.0)
check('window: Disk2 (D:) is on This PC', 'Disk2 (D:)' in [d['name'] for d in w.all_drives()], [d['name'] for d in w.all_drives()])
r = X.letters_command(xcfg, 'PROPS:LETTER', 'Disk2\tnone'); pump(1.0)
check('socket: PROPS:LETTER Disk2 none -> OK LETTER <json>', r.startswith('OK LETTER ') and json.loads(r[10:])['letter'] is None, r)
check('... saved, and the open window dropped the drive at once', json.load(open(CFGF))['letters'].get('Disk2') == '-'
      and 'Disk2' not in [d['key'] for d in w.all_drives()], [d['name'] for d in w.all_drives()])
r = X.letters_command(xcfg, 'PROPS:LETTER', 'Disk2\tT'); pump(1.0)
check('... and a letter brings it back as Disk2 (T:)', r.startswith('OK LETTER ') and 'Disk2 (T:)' in [d['name'] for d in w.all_drives()])
r = X.letters_command(xcfg, 'PROPS:LETTER', 'Disk2\tC')
check('socket: a refusal is "ERR <reason>"', r == "ERR C: is the system drive's letter", r)
r = X.letters_command(xcfg, 'PROPS:LETTERS', '')
check('socket: PROPS:LETTERS -> OK LETTERS <json table>', r.startswith('OK LETTERS ') and 'drives' in json.loads(r[11:]))
w.close(); X.WINDOWS.remove(w) if w in X.WINDOWS else None; pump(0.2)
check('no exception in part 1', not errs, errs[:1])
json.dump({"pins": [H], "view": "details", "letters": {"/": "C", "Disk2": "D"}}, open(CFGF, 'w'))

# ---------------------------------------------------------------- part 2: run.py, with and without a running Explorer
RUN = [sys.executable, ROOT + '/run.py']
PROCS = []
def start(*a):
    p = subprocess.Popen(RUN + list(a), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True); PROCS.append(p); return p
def run(*a, t=40):
    p = subprocess.run(RUN + list(a), capture_output=True, text=True, timeout=t); return p.returncode, p.stdout.strip(), p.stderr.strip()
def wait(cond, t=20):
    end = time.time() + t
    while time.time() < end:
        try:
            if cond(): return True
        except Exception: pass
        time.sleep(0.1)
    return False
def cleanup():
    for p in PROCS:
        if p.poll() is None:
            try: p.kill()
            except OSError: pass
    shutil.rmtree(SB, ignore_errors=True)
atexit.register(cleanup)
for args in (['--letters', '--xml'], ['--set-letter', 'Disk2'], ['--set-letter', 'Disk2', 'AB'], ['--set-letter', 'Disk2', '7']):
    rc, out, err = run(*args)
    check('usage error %s: exit 2, one line, nothing changed' % args[1:], rc == 2 and err.startswith('nfua-explorer:')
          and json.load(open(CFGF))['letters'] == {"/": "C", "Disk2": "D"}, (rc, err))
rc, out, err = run('--letters', '--json')
check('no Explorer: --letters --json prints the table, exit 0', rc == 0 and [d['letter'] for d in json.loads(out)['drives'] if d['key'] == 'Disk2'] == ['D'], (rc, err))
free = json.loads(out)['free']; L1, L2, L3 = free[-1], free[-2], free[-3]
before = json.load(open(CFGF))
rc, out, err = run('--set-letter', SB + '/mnt/dawn', L1)
after = json.load(open(CFGF))
check('no Explorer: --set-letter writes the letters key only, prints the drive, exit 0', rc == 0 and json.loads(out)['letter'] == L1
      and after['letters']['Disk2'] == L1 and {k: v for k, v in after.items() if k != 'letters'} == {k: v for k, v in before.items() if k != 'letters'}, (rc, out, err))
rc, out, err = run('--set-letter', 'Disk2', 'C')
check('no Explorer: a refusal exits 1 with the reason', rc == 1 and "C: is the system drive's letter" in err, (rc, err))
b = start('--background')
check('a background Explorer comes up', wait(lambda: run('--status')[0] == 0 and json.loads(run('--status')[1]).get('running') is True))
rc, out, err = run('--set-letter', L3, L2)                  # nobody has L3
check('running Explorer: a letter no drive has is "no drive matches", exit 1', rc == 1 and 'no drive matches' in err, (rc, err))
rc, out, err = run('--set-letter', L1 + ':', L2)
check('running Explorer: --set-letter %s: %s answered by it, exit 0, saved' % (L1, L2), rc == 0 and json.loads(out)['letter'] == L2
      and json.load(open(CFGF))['letters']['Disk2'] == L2, (rc, out, err))
rc, out, err = run('--letters')
check('running Explorer: --letters is its own table (Disk2 now %s)' % L2, rc == 0 and [d['letter'] for d in json.loads(out)['drives'] if d['key'] == 'Disk2'] == [L2], (rc, err))
rc, out, err = run('--set-letter', 'Data', 'H')
check('running Explorer: an ambiguous label is refused, exit 1', rc == 1 and 'more than one drive' in err, (rc, err))
run('--quit'); wait(lambda: b.poll() is not None)

for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
cleanup()
testing.qt_exit(0 if ok else 1)
