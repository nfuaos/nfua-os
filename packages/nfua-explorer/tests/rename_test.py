"""Rename does something everywhere (2026-11-20, user: "in explorer right click - rename does
nothing", seen in search results): right-click > Rename and F2 in a folder in every view, in search
results, Recent, Quick access, the navigation pane, This PC; greyed in a zip.  Each case checks the
file really got the new name and the view shows it.  Fenced: every file operation stays in the
sandbox.  A private hidden screen: bash tests/rename_test.sh"""
import os, sys, time, json, tempfile, shutil, traceback
if os.environ.get('DISPLAY') in (None, '', ':0', ':0.0') or os.environ.get('RENAME_PRIVATE') != '1':
    sys.exit('run it through tests/rename_test.sh (private hidden screen), never on :0')
SB = tempfile.mkdtemp(prefix='w10ren-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
F = H + '/work'
for d in ('.local/share', '.config', '.cache', 'work/sub', 'pinned'):
    os.makedirs(H + '/' + d)
for n in ('a.txt', 'b.txt', 'c.txt', 'd.txt', 'e.txt', 'f.txt', 'g.txt', 'find-me.txt', 'recent-one.txt'):
    open(F + '/' + n, 'w').write('x')
import zipfile
with zipfile.ZipFile(F + '/pack.zip', 'w') as z:
    z.writestr('inside.txt', 'x')
json.dump({"pins": [H + '/pinned'], "view": "details", "features": {"recent": True, "sidebar_edit": True}},
          open(SB + '/cfg.json', 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/s.sock')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, widgets as W, explorer as X, explorer_features as EF
from nfua_common import testing
_fj = core.FileJob.__init__


def fenced(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not os.path.realpath(p).startswith(os.path.realpath(SB) + os.sep):
            raise RuntimeError('outside the fence: ' + p)
    _fj(self, mode, sources, dest, parent)


core.FileJob.__init__ = fenced
_rename = os.rename


def fenced_rename(a, b, *k, **kw):
    for p in (a, b):
        if not os.path.realpath(p).startswith(os.path.realpath(SB) + os.sep):
            raise RuntimeError('outside the fence: ' + p)
    return _rename(a, b, *k, **kw)


os.rename = fenced_rename
from PyQt6.QtWidgets import QApplication, QMenu, QInputDialog, QLineEdit, QAbstractItemView
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
X.ExplorerWindow.message = lambda self, *a, **k: X.QMessageBox.StandardButton.No
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
ANSWER = []
QInputDialog.getText = staticmethod(lambda *a, **k: (ANSWER.pop(0), True) if ANSWER else ('', False))
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


def menu_item(text):
    m = MENUS[-1]
    return next((a for a in m.actions() if not a.isSeparator() and EF.menu_key(a) == text), None)


def inline(new):
    """Type a new name into the open inline editor and press Enter."""
    ed = QApplication.focusWidget()
    if not isinstance(ed, QLineEdit):
        return False
    ed.selectAll(); QTest.keyClicks(ed, new); QTest.keyClick(ed, Qt.Key.Key_Return)
    return True


def names():
    return [e.name for e in w.model.rows]


w = X.open_window(cfg, ('dir', F)); w.setGeometry(30, 30, 1100, 700); w.show(); w.activateWindow(); pump(1, lambda: 'a.txt' in names())
# ---- (a) a folder, every view: right-click > Rename and F2
cases = [('details', 'a.txt'), ('list', 'b.txt'), ('small', 'c.txt'), ('medium', 'd.txt'), ('large', 'e.txt'), ('xlarge', 'f.txt')]
for i, (mode, old) in enumerate(cases):
    w.set_view(mode, save=False); pump(0.5)
    v = w.file_view()
    w.select_paths([F + '/' + old]); pump(0.1)
    new = 'renamed-%s.txt' % mode
    if i % 2 == 0:                                   # right-click > Rename
        MENUS.clear(); w._view_context(v, v.visualRect(w.model.index(w.model.row_of(F + '/' + old), 0)).center())
        a = menu_item('Rename')
        check('%s view: Rename in the menu, enabled' % mode, a is not None and a.isEnabled())
        if a is not None:
            a.trigger()
    else:                                            # F2
        v.setFocus(); QTest.keyClick(v, Qt.Key.Key_F2)
    pump(0.3)
    typed = inline(new)
    pump(1, lambda: os.path.exists(F + '/' + new) and new in names())
    check('%s view, %s: the inline editor opens, the file gets the new name, the view shows it' %
          (mode, 'menu' if i % 2 == 0 else 'F2'), typed and os.path.exists(F + '/' + new) and not os.path.exists(F + '/' + old)
          and new in names(), (typed, os.listdir(F)))
w.set_view('details', save=False); pump(0.3)

# ---- (b) search results
w.navigate(('search', F, 'find')); pump(5, lambda: 'find-me.txt' in names())
v = w.file_view()
w.select_paths([F + '/find-me.txt']); pump(0.1)
MENUS.clear(); w._view_context(v, v.visualRect(w.model.index(w.model.row_of(F + '/find-me.txt'), 0)).center())
a = menu_item('Rename')
check('search results: Rename in the menu, enabled', a is not None and a.isEnabled())
if a is not None:
    a.trigger()
pump(0.3); typed = inline('found.txt')
pump(1, lambda: os.path.exists(F + '/found.txt'))
check('search results: renamed on disk, the row shows the new name', typed and os.path.exists(F + '/found.txt')
      and 'found.txt' in names() and 'find-me.txt' not in names(), (typed, names()))
w.select_paths([F + '/found.txt']); v.setFocus(); QTest.keyClick(v, Qt.Key.Key_F2); pump(0.3)
typed = inline('found-again.txt'); pump(1, lambda: os.path.exists(F + '/found-again.txt'))
check('search results: F2 too', typed and os.path.exists(F + '/found-again.txt') and 'found-again.txt' in names(), names())

# ---- (c) Recent
EF.X.record_recent(cfg, F + '/recent-one.txt') if hasattr(EF.X, 'record_recent') else None
w.navigate(('recent',)); pump(3, lambda: 'recent-one.txt' in names())
if 'recent-one.txt' in names():
    w.select_paths([F + '/recent-one.txt']); v = w.file_view(); v.setFocus(); QTest.keyClick(v, Qt.Key.Key_F2); pump(0.3)
    typed = inline('recent-two.txt'); pump(1, lambda: os.path.exists(F + '/recent-two.txt'))
    check('Recent: F2 renames the file, the row shows it', typed and os.path.exists(F + '/recent-two.txt')
          and 'recent-two.txt' in names(), names())
else:
    check('Recent lists the file', False, names())

# ---- (d) Quick access page: the pinned folder itself
w.navigate(('qa',)); pump(1, lambda: 'pinned' in names())
w.select_paths([H + '/pinned']); v = w.file_view(); v.setFocus(); QTest.keyClick(v, Qt.Key.Key_F2); pump(0.3)
typed = inline('pinned2'); pump(1.5, lambda: os.path.isdir(H + '/pinned2'))
check('Quick access: F2 renames the folder, the pin follows it', typed and os.path.isdir(H + '/pinned2')
      and H + '/pinned2' in cfg['pins'] and 'pinned2' in names(), (typed, cfg['pins'], names()))

# ---- (e) the navigation pane: a folder in the tree (a dialog), a pinned row (its nav name)
w.navigate(('dir', F)); pump(1)
ANSWER[:] = ['sub-renamed']
MENUS.clear(); w._nav_context({"kind": "dir", "path": F + '/sub'}, QPoint(5, 5))
a = menu_item('Rename')
check('navigation pane folder: Rename in its menu', a is not None and a.isEnabled())
if a is not None:
    a.trigger()
pump(1, lambda: os.path.isdir(F + '/sub-renamed'))
check('... renames the folder itself', os.path.isdir(F + '/sub-renamed') and not os.path.exists(F + '/sub'), os.listdir(F))
ANSWER[:] = ['My pin']
MENUS.clear(); w._nav_context({"kind": "dir", "path": H + '/pinned2', "pinned": True}, QPoint(5, 5))
a = menu_item('Rename')
if a is not None:
    a.trigger()
pump(0.5)
check('navigation pane pinned row: Rename... gives it a name of its own', cfg.get('pin_names', {}).get(H + '/pinned2') == 'My pin',
      (cfg.get('pin_names'), [EF.menu_key(x) for x in MENUS[-1].actions()] if MENUS else None, w.feat('sidebar_edit')))

# ---- This PC: a drive's name (a dialog)
w.navigate(('pc',)); pump(1, lambda: w.local)
d = w.local[0] if w.local else None
if d:
    ANSWER[:] = ['Renamed drive']
    w.pc.canvas.select(d['key']); w.rename_selected(); pump(1)
    check('This PC: F2 / Rename names the drive', cfg.get('drive_names', {}).get(d['key']) == 'Renamed drive', cfg.get('drive_names'))

# ---- (f) inside a zip: greyed, F2 does nothing
w.navigate(('zip', F + '/pack.zip', '')); pump(3, lambda: 'inside.txt' in names())
w.select_paths([F + '/pack.zip/inside.txt']); pump(0.1)
check('zip: no rename (nothing editable, F2 changes nothing)', not w.can_rename(w.selected_entries()))
v = w.file_view(); v.setFocus(); QTest.keyClick(v, Qt.Key.Key_F2); pump(0.3)
check('... and no editor opened', v.state() != QAbstractItemView.State.EditingState)
MENUS.clear(); w.tab_menu('Home', QPoint(0, 0)) if hasattr(w, 'tab_menu') else None
a = menu_item('Rename') if MENUS else None
check('... the Home tab\'s Rename is grey there', a is None or not a.isEnabled())

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
os.rename = _rename
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
