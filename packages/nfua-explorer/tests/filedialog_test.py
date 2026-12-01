"""Every "choose a folder / file" of the Explorer and the Desktop goes to the shell's own dialog
(nfua_common.qt.filedialog: the portal = nfua-filedialog in its own process; Qt only as its
fallback), never straight to Qt's generic QFileDialog (2026-11-20: unreadable white panels).
The library's calls are replaced by recorders here (no real portal, no dialog on screen); Qt's
static dialogs are trapped.  Offscreen, throwaway HOME.   python3 tests/filedialog_test.py"""
import os, sys, re, json, tempfile, shutil, pwd, time, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10fd-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files', 'dest'):
    os.makedirs(H + '/' + d)
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
open(H + '/files/a.txt', 'w').write('x')
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESK = os.path.join(os.path.dirname(ROOT), 'nfua-desktop-dev' if ROOT.endswith('-dev') else 'nfua-desktop')
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/server.sock')
json.dump({"pins": [H], "view": "details"}, open(SB + '/cfg.json', 'w'))
sys.path.insert(0, ROOT)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


# ---- the source: no direct Qt dialog anywhere (the Explorer, and the Desktop next to it)
direct = []
for base in (ROOT, DESK):
    if not os.path.isdir(base):
        continue
    for f in sorted(os.listdir(base)):
        if f.endswith('.py') and not f.startswith('test'):
            for i, line in enumerate(open(os.path.join(base, f), encoding='utf-8'), 1):
                if re.search(r'QFileDialog\.get(Existing|Open|Save)', line) and 'except ImportError' not in line:
                    direct.append('%s:%d' % (os.path.relpath(os.path.join(base, f), os.path.dirname(ROOT)), i))
check('no QFileDialog.get... call in the Explorer or the Desktop (only core.pick_* keeps one for an old library)',
      [d for d in direct if not d.startswith(os.path.basename(ROOT) + '/core.py')] == [], direct)

import core, explorer as X, panels as P
from nfua_common.qt import filedialog as FD
from PyQt6.QtWidgets import QApplication, QFileDialog
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
CALLS, QT = [], []
FD.folder = lambda parent=None, title='', folder=None, **kw: (CALLS.append(('folder', title, folder)), H + '/dest')[1]
FD.open = lambda parent=None, title='', folder=None, filters=None, **kw: (CALLS.append(('open', title, folder)), H + '/files/a.txt')[1]
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: (QT.append(a[1:2]), '')[1])
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (QT.append(a[1:2]), ('', ''))[1])
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


check('core.pick_folder goes to the library', core.pick_folder(None, 'T', H) == H + '/dest' and CALLS[-1] == ('folder', 'T', H))
check('core.pick_file goes to the library', core.pick_file(None, 'F', H, 'Text (*.txt)') == H + '/files/a.txt'
      and CALLS[-1] == ('open', 'F', H))
w = X.open_window(cfg, ('dir', H + '/files')); w.resize(900, 600); pump(1, lambda: w.model.rowCount() == 1)
w.select_paths([H + '/files/a.txt'])
w.transfer_to('copy'); pump(3, lambda: os.path.exists(H + '/dest/a.txt'))
check('Copy to > Choose location...: the shell dialog, then the copy', CALLS[-1][0] == 'folder' and CALLS[-1][1] == 'Copy Items'
      and os.path.exists(H + '/dest/a.txt'), CALLS[-1:])
d = P.ExtractDialog(H + '/files/x.zip'); d._browse()
check('Extract dialog Browse...: the shell dialog', CALLS[-1][:2] == ('folder', 'Select a destination') and d.dest() == H + '/dest', CALLS[-1:])
md = P.MapDriveDialog(['Z']); md._browse()
check('Map network drive Browse...: the shell dialog', CALLS[-1][:2] == ('folder', 'Browse For Folder')
      and md.folder.currentText() == H + '/dest')
check('Qt\'s own dialog never opened', QT == [], QT)
check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
