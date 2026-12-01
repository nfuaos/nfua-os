"""Wave B2 fixes (2026-11-27), each with the case that failed before:
M-51 more than 15 items opened at once ask first; the address bar's root menu shows a line for a
separator among the pins (no "---" folder); File > Close closes the tab like its Ctrl+W; Drive
Tools on a mapped folder says Disconnect; the Properties drag line / shade sit on the dragged
block also with a Sharing tab; the details pane stops the folder size count of the previous
selection and reads ratings / tags (extended attributes) off the UI thread; "7z archive" never
writes a .zip; a pasted Cut that did not move everything keeps the rest cut; Open with rows and
the batch rename table follow a Dark <-> Light switch; a "&" in a name stays a "&" (tabs, menu
entries, Always use this app); no font family and no vendor device names in the code.
Offscreen, throwaway HOME, every file job fenced to it.
    python3 tests/b2fixes_test.py      (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, traceback, threading, re
SB = tempfile.mkdtemp(prefix='nfx-b2fixes-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='1', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-b2fixes')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
T = os.path.realpath(H + '/files')
for d in ('a', 'b', 'R&D', 'moved'):
    os.makedirs(T + '/' + d)
for i in range(20):
    open(T + '/n%02d.txt' % i, 'w').write('x')
open(T + '/cut1.txt', 'w').write('1'); open(T + '/cut2.txt', 'w').write('2')
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep)
import core, widgets as W, explorer as X, explorer_features as EF, panels as PN, extras as XT, openwith as OW, look
import sharinghook
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise RuntimeError('outside the test folder: %s' % p)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
from PyQt6.QtWidgets import QApplication, QWidget, QMessageBox
from PyQt6.QtCore import QPoint, QPointF, Qt, QEvent
from PyQt6.QtGui import QMouseEvent
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.style_sheet())
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
MENUS = []
W.ContextMenu.exec = lambda self, *a: MENUS.append(self)
ASKED = []
ANSWER = [QMessageBox.StandardButton.No]
def _msg(self, title, text='', kind='warning', buttons=None):
    ASKED.append((title, text, kind))
    return ANSWER[0] if buttons else QMessageBox.StandardButton.Ok
X.ExplorerWindow.message = _msg
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond(): break
ok, count = True, 0
def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c or os.environ.get('V'):
        print(('ok   ' if c else 'FAIL ') + n + (('  ' + str(x)) if x and not c else ''), flush=True)
def texts(m):
    return [a.text() for a in m.actions() if not a.isSeparator()]

w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)

# ---- M-51: more than 15 items opened at once
opened = []
_oe = X.ExplorerWindow.open_entry
X.ExplorerWindow.open_entry = lambda self, e: opened.append(e.path)
w.select_paths([T + '/n%02d.txt' % i for i in range(20)]); pump(0.1)
ASKED.clear(); ANSWER[0] = QMessageBox.StandardButton.No
w.open_selected()
check('M-51: 20 files + Enter: asked first', len(ASKED) == 1 and '20 items' in ASKED[0][1], ASKED)
check('M-51: No opens nothing (never silently the first 15)', opened == [], len(opened))
ANSWER[0] = QMessageBox.StandardButton.Yes; ASKED.clear()
w.open_selected()
check('M-51: Yes opens all 20', len(opened) == 20, len(opened))
opened.clear(); ASKED.clear()
w.select_paths([T + '/n%02d.txt' % i for i in range(15)]); pump(0.1)
w.open_selected()
check('M-51: 15 files open without a question', len(opened) == 15 and not ASKED, (len(opened), ASKED))
X.ExplorerWindow.open_entry = _oe
ANSWER[0] = QMessageBox.StandardButton.No

# ---- breadcrumb root menu: a separator among the pins is a line
cfg['pins'] = [T, W.SEPARATOR, T + '/a']
MENUS.clear(); w._crumb_menu(None, QPoint(10, 10))
m = MENUS[-1]
check('address bar root menu: no "---" folder entry', '---' not in texts(m), texts(m))
check('... a line between the pins instead', [a.isSeparator() for a in m.actions()].count(True) >= 2, texts(m))
cfg['pins'] = [T]

# ---- File > Close = Ctrl+W = close the tab
w.new_tab(('dir', T + '/a'), switch=True); pump(0.4)
n = len(w.tabs)
MENUS.clear(); w.tab_menu('File', QPoint(10, 10))
close = next(a for a in MENUS[-1].actions() if a.text() == 'Close')
check('File > Close shows Ctrl+W', close.shortcut().toString() == 'Ctrl+W')
close.trigger(); pump(0.3)
from PyQt6 import sip
alive = not sip.isdeleted(w) and w in X.WINDOWS and w.isVisible()
check('File > Close closes the tab, the window stays', alive and len(w.tabs) == n - 1, (n, alive and len(w.tabs)))
if not alive:                                   # (older code closed the window: go on with a new one)
    w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)

# ---- Drive Tools on a mapped folder: Disconnect, not Eject
mapped = {"key": "map:Z", "name": "Data (Z:)", "label": "Data", "mount": T + '/b', "mounted": True, "kind": "fixed",
          "network": False, "mapped": True, "dev": None, "parent": None, "letter": "Z:", "fstype": "ext4",
          "total": 1 << 30, "free": 1 << 29}
w.navigate(('dir', T + '/b')); pump(0.4)
w.local.append(mapped)
MENUS.clear(); w.tab_menu('Drive Tools', QPoint(10, 10))
t = texts(MENUS[-1])
check('Drive Tools on a mapped folder: Disconnect', 'Disconnect' in t, t)
check('... and no Eject / Mount there', 'Eject' not in t and 'Mount' not in t, t)
MENUS.clear(); w._drive_actions(w.menu(), mapped)
w.local.remove(mapped)
w.navigate(('dir', T)); pump(0.4)

# ---- Properties drag line with a Sharing tab
_sp = sharinghook.sharing_page
sharinghook.sharing_page = lambda path, parent=None: QWidget()
d = W.PropertiesDialog([T + '/a'], None, w, w.properties_extra)
d.show(); pump(0.3)
sharinghook.sharing_page = _sp
arr = d.arranger
check('Properties with a Sharing tab: tabs and the block arranger are there', d.tabs is not None and arr is not None)
vis = arr.visible() if arr else []
if len(vis) >= 3:
    src, dst = vis[0], vis[2]
    g0 = src.mapToGlobal(QPoint(5, 5))
    g1 = dst.mapToGlobal(QPoint(5, 2))
    def ev(t, g, buttons):
        return QMouseEvent(t, QPointF(src.mapFromGlobal(g)), QPointF(g), Qt.MouseButton.LeftButton, buttons,
                           Qt.KeyboardModifier.NoModifier)
    arr.press(src, ev(QEvent.Type.MouseButtonPress, g0, Qt.MouseButton.LeftButton))
    arr.move(src, ev(QEvent.Type.MouseMove, g1, Qt.MouseButton.LeftButton))
    want_line = dst.mapTo(d, QPoint(0, 0)).y() - 4
    want_shade = src.mapTo(d, QPoint(0, 0)).y()
    check('the drop line is drawn at the block under the pointer (dialog coordinates)',
          arr.target == 2 and abs(arr.line.geometry().top() - want_line) <= 1, (arr.target, arr.line.geometry().top(), want_line))
    check('the shade lies on the dragged block', abs(arr.shade.geometry().top() - want_shade) <= 1,
          (arr.shade.geometry().top(), want_shade))
    arr.release(src, ev(QEvent.Type.MouseButtonRelease, g1, Qt.MouseButton.NoButton))
else:
    check('Properties: at least three movable blocks to drag between', False, len(vis))
d.close()

# ---- details pane: previous folder count stopped, tags read off the UI thread
walks, xattr_threads = [], []
_fs = core.folder_stats
def slow_stats(paths, stop):
    walks.append(stop)
    end = time.time() + 5
    while not stop and time.time() < end:
        time.sleep(0.01)
    return (0, 0, 0)
core.folder_stats = slow_stats
_gt, _gr = XT.get_tags, XT.get_rating
XT.get_tags = lambda p: (xattr_threads.append(threading.current_thread() is threading.main_thread()), [])[1]
XT.get_rating = lambda p: (xattr_threads.append(threading.current_thread() is threading.main_thread()), 0)[1]
panel = PN.InfoPanel(cfg, lambda k: True)
ent = lambda p: next(e for e in w.model.rows if e.path == p)
panel.show_items([ent(T + '/a')]); pump(0.2)
panel.show_items([ent(T + '/b')]); pump(0.2)
check('details pane: the first folder\'s size count is told to stop when another is selected',
      len(walks) == 2 and walks[0] and not walks[1], [bool(s) for s in walks])
panel.show_items([ent(T + '/n00.txt')]); pump(0.5, lambda: not panel.tag_row.isHidden())
check('details pane: ratings / tags read on a worker, never on the UI thread', xattr_threads and not any(xattr_threads), xattr_threads)
check('details pane: the rating / tags row shows when they arrive', not panel.tag_row.isHidden())
panel.stop(); pump(0.1)
check('details pane: stop() ends the running count too', all(walks))
core.folder_stats, XT.get_tags, XT.get_rating = _fs, _gt, _gr

# ---- 7z without 7-Zip: no .zip in its place
_7 = XT.SEVENZIP
XT.SEVENZIP = None
before = set(os.listdir(T))
w.select_paths([T + '/cut1.txt']); pump(0.1)
ASKED.clear()
r = w.compress('7z'); pump(0.5)
check('7z archive without 7-Zip: nothing written', set(os.listdir(T)) == before, set(os.listdir(T)) - before)
check('... and it says why', ASKED and '7-Zip' in ASKED[-1][1], ASKED)
MENUS.clear(); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(
    next(i for i, e in enumerate(w.model.rows) if e.name == 'cut1.txt'), 0)).center())
send = next(a.menu() for a in MENUS[-1].actions() if a.menu() is not None and a.text() == 'Send to')
check('... Send to has no "7z archive" entry then', '7z archive' not in texts(send), texts(send))
XT.SEVENZIP = _7

# ---- a pasted Cut that did not move everything keeps the rest cut
cuts = [T + '/cut1.txt', T + '/cut2.txt']
_rj = X.ExplorerWindow.run_job
def fake_job(self, mode, sources, dest=None, after=None):
    for p in sources[:MOVE_N[0]]:
        os.rename(p, os.path.join(dest, os.path.basename(p)))
    if after:
        after()
MOVE_N = [0]
X.ExplorerWindow.run_job = fake_job
w.set_clipboard(cuts, True)
w.paste(T + '/moved')                      # the move "failed": nothing arrived
got, cut = w.clipboard_files()
check('Cut + Paste that moved nothing: both stay cut on the clipboard', cut and sorted(got) == sorted(cuts), (got, cut))
MOVE_N[0] = 1
w.paste(T + '/moved')                      # one moved, one was skipped / failed
got, cut = w.clipboard_files()
check('... after a partial move only the item left behind stays cut', cut and got == [T + '/cut2.txt'], (got, cut))
check('... and only it is drawn as cut', set(w.model.cut) <= {T + '/cut2.txt'}, w.model.cut)
MOVE_N[0] = 5
w.paste(T + '/moved')
got, cut = w.clipboard_files()
check('... everything moved: the clipboard is cleared', not got, got)
w.set_clipboard([T + '/n01.txt'], True)
QApplication.clipboard().setText('something else')         # the user copied text meanwhile
w._cut_done([T + '/n01.txt'])
check('a clipboard that holds something else by then is left alone', QApplication.clipboard().text() == 'something else')
X.ExplorerWindow.run_job = _rj

# ---- Dark <-> Light: Open with rows, batch rename table
look.apply('dark')
dlg = OW.ChooseAppDialog(T + '/n00.txt', parent=w)
fake = OW.App('stand-in.desktop', SB + '/stand-in.desktop', {"Name": "Stand-in", "Exec": "true"})
it = dlg._app_item(fake)
look.apply('light')
check('Open with: an app row takes the light text colour after a live switch', it.foreground().color() == look.K.text,
      it.foreground().color().name())
dlg.close()
look.apply('dark')
br = PN.BatchRenameDialog([T + '/n00.txt', T + '/n01.txt'], w)
br.base.setText('renamed'); br.update_preview()
look.apply('light')
cell = br.table.item(0, 1)
check('batch rename: changed names take the light colour after a live switch', cell.foreground().color() == look.K.changed,
      cell.foreground().color().name())
br.close()
look.apply('dark')

# ---- X3: a "&" in a name is shown as it is
w.navigate(('dir', T + '/R&D')); pump(0.4)
i = w.tabs.index(w.tab_of(w.active))
check('tab text of folder "R&D" keeps its "&" (no mnemonic)', w.tabbar.tabText(i) == 'R&&D', w.tabbar.tabText(i))
a = w.act(w.menu(), 'R&D')
check('menu entry "R&D" is drawn as "R&D"', a.text() == 'R&&D' and EF.menu_key(a) == 'R&D', (a.text(), EF.menu_key(a)))
open(T + '/R&D/x.a&b', 'w').write('x')
dlg = OW.ChooseAppDialog(T + '/R&D/x.a&b', parent=w)
check('Always use this app to open .a&b files: the "&" stays', '.a&&b files' in dlg.always_box.text(), dlg.always_box.text())
dlg.close()
w.navigate(('dir', T)); pump(0.3)

# ---- X2: no font family, no vendor device names in the program's own code
src = [os.path.join(ROOT, f) for f in os.listdir(ROOT) if f.endswith('.py')]
fam = [(os.path.basename(p), i + 1) for p in src for i, ln in enumerate(open(p, encoding='utf-8'))
       if re.search(r'''["']Ari''' + r'''al["']''', ln)]
check('no source names a font family in a string (fonts come by role)', not fam, fam)
dev = [(os.path.basename(p), i + 1) for p in src for i, ln in enumerate(open(p, encoding='utf-8'))
       if re.search(r'''["'][^"'\n]*\b(i''' + r'''Phone|i''' + r'''Pad|Ap''' + r'''ple)\b''', ln)]
check('no user-visible text names a vendor\'s phone (generic "Phone", "Phone / tablet")', not dev, dev)

check('no exceptions', not errs, errs[:1])
for x in list(X.WINDOWS): x.close()
pump(0.2)
import shutil; shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
os._exit(0 if ok and not errs else 1)
