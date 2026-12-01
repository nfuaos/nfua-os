"""Send to > Phone (2026-11-20): Phone Link's nfua-phonelink, only while installed, files only, one
entry per phone when several are connected, its error shown.  A stand-in nfua-phonelink writes
down its argv; throwaway HOME and config, PATH without the real ~/.local/bin; offscreen.
    python3 tests/phonesend_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10phs-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files/album'):
    os.makedirs(H + '/' + d)
os.makedirs(SB + '/bin'); os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
for n in ('a.jpg', 'b.pdf'):
    open(H + '/files/' + n, 'w').write('x')
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE, LOG = SB + '/phones.json', SB + '/phonelink.log'
PL = SB + '/bin/nfua-phonelink'
open(PL, 'w').write(f'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open({LOG!r}, "a").write(json.dumps(a) + "\\n")
devs = json.load(open({STATE!r}))
if a[:1] == ["--status"]:
    print(json.dumps({{"devices": devs}}) if "--json" in a else "ok"); sys.exit(0)
if a[:1] == ["--send"]:
    up = [d for d in devs if d["paired"] and d["reachable"]]
    if "--to" in a:
        sys.exit(0)
    if len(up) != 1:
        print("no connected phone" if not up else "several phones are connected: name one with --to", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
sys.exit(2)
''')
os.chmod(PL, 0o755)
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details"}, open(CFGF, 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', PATH=SB + '/bin:/usr/bin:/bin')
sys.path.insert(0, ROOT)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


import core, explorer as X, explorer_features as EF
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


def calls():
    try:
        return [json.loads(l) for l in open(LOG)]
    except OSError:
        return []


def phones(*devs):
    json.dump([{"id": i, "name": n, "paired": True, "reachable": r} for i, n, r in devs], open(STATE, 'w'))


def send_menu(names):
    w.select_paths([F + '/' + n for n in names]); pump(0.1)
    MENUS.clear()
    v = w.file_view()
    idx = w.model.index(w.model.row_of(F + '/' + names[0]), 0)
    w._view_context(v, v.visualRect(idx).center()); m = MENUS[-1]
    s = next((a.menu() for a in m.actions() if a.menu() and EF.menu_key(a) == 'Send to'), None)
    return s


def entry(menu, text):
    return next((a for a in menu.actions() if a.text().replace('&', '') == text), None) if menu else None


F = H + '/files'
w = X.open_window(cfg, ('dir', F)); w.resize(1000, 600); pump(1, lambda: w.model.rowCount() == 3)
MSG = []
w.message = lambda title, text, kind='warning', buttons=None: MSG.append((title, text))

phones(('p1', 'Pixel 7', True))
s = send_menu(['a.jpg', 'b.pdf'])
check('files: Send to > Phone', entry(s, 'Phone') is not None and entry(s, 'Phone').menu() is None, [a.text() for a in s.actions()] if s else None)
entry(s, 'Phone').trigger(); pump(3, lambda: any(c[:1] == ['--send'] for c in calls()))
check('... runs nfua-phonelink --send FILE... (the one connected phone)',
      ['--send', F + '/a.jpg', F + '/b.pdf'] in calls() and not MSG, (calls(), MSG))
s = send_menu(['album'])
check('a folder: no Phone entry', s is not None and entry(s, 'Phone') is None)
s = send_menu(['a.jpg', 'album'])
check('files and a folder together: no Phone entry', s is not None and entry(s, 'Phone') is None)

phones(('p1', 'Pixel 7', True), ('p2', 'Galaxy S24', True), ('p3', 'Old phone', False))
s = send_menu(['a.jpg'])
sub = entry(s, 'Phone').menu() if entry(s, 'Phone') else None
check('two phones connected: Phone > one entry per connected phone', sub is not None
      and [a.text() for a in sub.actions()] == ['Pixel 7', 'Galaxy S24'], [a.text() for a in sub.actions()] if sub else None)
entry(sub, 'Galaxy S24').trigger(); pump(3, lambda: ['--send', F + '/a.jpg', '--to', 'p2'] in calls())
check('... the chosen phone: --to its id', ['--send', F + '/a.jpg', '--to', 'p2'] in calls(), calls()[-1:])

phones(('p3', 'Old phone', False))
MSG.clear()
s = send_menu(['a.jpg'])
entry(s, 'Phone').trigger(); pump(3, lambda: MSG)
check('no phone connected: Phone Link\'s own message is shown', MSG and MSG[-1][1] == 'no connected phone', MSG)

os.remove(PL)
s = send_menu(['a.jpg'])
check('nfua-phonelink not installed: no Phone entry', s is not None and entry(s, 'Phone') is None)

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
