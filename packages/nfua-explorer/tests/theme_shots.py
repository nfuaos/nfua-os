"""Pictures of every part of the Explorer, offscreen in a throwaway HOME, for the dark / light
Not run by `win10shell --test`: a picture tool for before / after comparison, no pass / fail of its own.
work (contract the shell notes' theme-mode.md).  Nothing is copied, moved or deleted: the script
only opens windows, menus and dialogs and saves what they look like.

    python3 tests/theme_shots.py <outdir>           the look the harness pins (dark)
    SHOTS_LOOK=light python3 tests/theme_shots.py <outdir>
    python3 tests/theme_shots.py --compare <dirA> <dirB>     exit 1 when a picture differs

Everything shown is fixed (file times, drives, free space), so two runs of the same code give
the same pixels; `--compare` is the proof that a change did not move the dark look."""
import os, sys, time, json, tempfile, shutil, traceback

if len(sys.argv) >= 2 and sys.argv[1] == '--compare':
    for k in ('DISPLAY', 'QT_SCREEN_SCALE_FACTORS', 'SESSION_MANAGER'): os.environ.pop(k, None)
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    from PyQt6.QtGui import QImage, QGuiApplication
    _app = QGuiApplication([])
    a, b = sys.argv[2], sys.argv[3]
    names = sorted(set(os.listdir(a)) | set(os.listdir(b)))
    bad = 0
    for n in names:
        if not n.endswith('.png'): continue
        pa, pb = os.path.join(a, n), os.path.join(b, n)
        if not (os.path.exists(pa) and os.path.exists(pb)):
            print('ONLY IN ONE', n); bad += 1; continue
        ia, ib = QImage(pa).convertToFormat(QImage.Format.Format_ARGB32), QImage(pb).convertToFormat(QImage.Format.Format_ARGB32)
        if ia.size() != ib.size():
            print('SIZE DIFFERS', n, ia.width(), ia.height(), ib.width(), ib.height()); bad += 1; continue
        if ia == ib: continue
        ba, bb = bytes(ia.constBits().asarray(ia.sizeInBytes())), bytes(ib.constBits().asarray(ib.sizeInBytes()))
        w = ia.width(); diff = [i for i in range(0, len(ba), 4) if ba[i:i + 4] != bb[i:i + 4]]
        xs = [(i // 4) % w for i in diff]; ys = [(i // 4) // w for i in diff]
        i0 = diff[0]
        print('DIFFERS %s: %d pixels in x %d..%d y %d..%d, first #%02x%02x%02x -> #%02x%02x%02x' % (
            n, len(diff), min(xs), max(xs), min(ys), max(ys), ba[i0 + 2], ba[i0 + 1], ba[i0], bb[i0 + 2], bb[i0 + 1], bb[i0]))
        bad += 1
    print('%d pictures compared, %d differ' % (len([n for n in names if n.endswith('.png')]), bad))
    sys.exit(1 if bad else 0)

OUT = os.path.abspath(sys.argv[1]); os.makedirs(OUT, exist_ok=True)
SB = os.path.expanduser('~/.cache/w10shots-fixed')      # a fixed name: paths are shown in the pictures
if os.path.isdir(SB): shutil.rmtree(SB)
os.makedirs(SB); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
WANT = os.environ.get('NFUA_SHELL_THEME')
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
if WANT: os.environ['NFUA_SHELL_THEME'] = WANT          # the harness pins dark; a light run says so
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-shots')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files'); os.makedirs(T)
WHEN = 1700000000
def put(path, size=0, d=False):
    if d: os.makedirs(path)
    else:
        with open(path, 'wb') as f: f.write(b'x' * size)
names = [('Documents', 0, True), ('Pictures', 0, True), ('Work', 0, True), ('notes.txt', 1200, False), ('report.pdf', 48000, False),
         ('photo.jpg', 0, False), ('song.mp3', 300000, False), ('archive.zip', 0, False), ('script.py', 800, False),
         ('.hidden', 10, False), ('long name of a file that does not fit in the column.txt', 5, False)]
for n, s, d in names: put(T + '/' + n, s, d)
import zipfile
with zipfile.ZipFile(T + '/archive.zip', 'w') as z:
    z.writestr(zipfile.ZipInfo('inside/a.txt', (2023, 11, 14, 12, 0, 0)), 'aaa')
    z.writestr(zipfile.ZipInfo('b.txt', (2023, 11, 14, 12, 0, 0)), 'bbb')
for i in range(30): put(T + '/Work/item%02d.dat' % i, 100 * i)
for root, ds, fs in os.walk(T, topdown=False):
    for n in fs + ds: os.utime(os.path.join(root, n), (WHEN, WHEN))
os.utime(T, (WHEN, WHEN))

import core, widgets as W, explorer as X, features as F, panels as P, copydialog as CD
def no_jobs(*a, **k): raise RuntimeError('file job in a picture-only script')
REAL_JOB_INIT = core.FileJob.__init__
core.FileJob.__init__ = no_jobs
from PyQt6.QtWidgets import QApplication, QMenu, QDialog, QMessageBox
from PyQt6.QtCore import QPoint, QPointF, Qt, QEvent, QTimer
from PyQt6.QtGui import QCursor, QImage, QColor

DRIVES = ([{"name": "System", "mount": "/", "kind": "disk", "total": 500 * 10**9, "free": 200 * 10**9, "dev": "/dev/x1", "key": "x1", "fstype": "ext4", "device": "/dev/x1", "used": 300 * 10**9, "label": "System", "letter": "C", "mounted": True, "network": False},
           {"name": "Data", "mount": T, "kind": "disk", "total": 900 * 10**9, "free": 40 * 10**9, "dev": "/dev/x2", "key": "x2", "fstype": "ntfs", "device": "/dev/x2", "used": 860 * 10**9, "label": "Data", "letter": "D", "mounted": True, "network": False}], [])
core.list_drives = lambda cfg: DRIVES
os.statvfs_real = os.statvfs
shutil.disk_usage = lambda p: shutil._ntuple_diskusage(500 * 10**9, 300 * 10**9, 200 * 10**9)
# every time shown is the fixed one (a file's change time is the moment the script ran)
_fmt_date = core.fmt_date
core.fmt_date = lambda t, *a, **k: _fmt_date(WHEN if t and t > WHEN + 1000 else t, *a, **k)
cfg0 = {"pins": [T + '/Documents', T + '/Pictures', T + '/Work'], "view": "details", "drive_cache": [DRIVES[0], DRIVES[1]],
        "native_frame": os.environ.get('SHOTS_NATIVE') == '1'}
json.dump(cfg0, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion')
app.setCursorFlashTime(0)                            # a text cursor that does not blink
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
F.set_all(cfg, True)
cfg['terminal'] = False
X.start_look(app)
if os.environ.get('SHOTS_LOOK'):                          # a look by hand, whatever the mode file says
    import look; look.apply(os.environ['SHOTS_LOOK'], app)
W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.002)
count = [0]
def save(widget, name):
    pump(0.25)
    widget.grab().save(os.path.join(OUT, name + '.png')); count[0] += 1
    print('shot', name, flush=True)
SCENE = ['none']; seen = {}
def _name():
    seen[SCENE[0]] = seen.get(SCENE[0], 0) + 1
    return SCENE[0] + ('' if seen[SCENE[0]] == 1 else '-%d' % seen[SCENE[0]])
def menu_exec(self, *a, **k):
    pos = a[0] if a and isinstance(a[0], QPoint) else QPoint(100, 100)
    self.popup(pos); name = _name(); save(self, name)
    for act in self.actions():                                 # one level of sub-menus
        sub = act.menu()
        if sub is not None and sub.actions() and act.isEnabled() and len(seen) < 400:
            sub.popup(pos + QPoint(300, 0)); save(sub, name + '.' + ''.join(c for c in act.text() if c.isalnum())[:16]); sub.close()
    self.close()
    return None
def dialog_exec(self, *a, **k):
    self.show(); pump(1.2); save(self, _name()); self.close()
    return 0
QMenu.exec = menu_exec; QDialog.exec = dialog_exec; QMessageBox.exec = dialog_exec
def scene(name, fn):
    SCENE[0] = name
    try: fn()
    except Exception: print('SCENE FAILED', name, traceback.format_exc(), flush=True); errs.append(name)

w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); w.show(); w.activateWindow(); pump(1.5)
w.drive_timer.stop()
G = QPoint(300, 300)
def view_of(): return w.view()
def select(names_):
    w.select_paths([T + '/' + n for n in names_]); pump(0.2)

for mode in ('details', 'list', 'small', 'medium', 'large', 'xlarge', 'tiles', 'content'):
    def one(mode=mode):
        w.set_view(mode, save=False); pump(0.4); select(['notes.txt', 'Work'])
        save(w, 'window-' + mode)
    scene('view-' + mode, one)
scene('details', lambda: (w.set_view('details', save=False), pump(0.3)))
scene('window-none-selected', lambda: (w.select_none(), save(w, 'window-nothing-selected')))
def hidden_on():
    was = cfg.get('show_hidden'); cfg['show_hidden'] = True; w.reload(); pump(0.6); save(w, 'window-hidden-items')
    cfg['show_hidden'] = was; w.reload(); pump(0.6)
scene('hidden', hidden_on)
for tab in ('File', 'Home', 'Share', 'View', 'edition', '?'):
    scene('tabmenu-' + tab.replace('?', 'about'), lambda tab=tab: (select(['notes.txt']), w.tab_menu(tab, G)))
def ctx_file():
    select(['notes.txt']); v = view_of(); idx = v.currentIndex()
    w._view_context(v, v.visualRect(idx).center())
scene('context-file', ctx_file)
def ctx_folder():
    select(['Work']); v = view_of(); w._view_context(v, v.visualRect(v.currentIndex()).center())
scene('context-folder', ctx_folder)
scene('context-background', lambda: (w.select_none(), w._view_context(view_of(), QPoint(900, 500))))
def nav_ctx():
    for node_kind in ('pin', 'pc', 'drive', 'quick'):
        it = None
        def walk(item):
            nonlocal it
            for i in range(item.childCount()):
                c = item.child(i); d = c.data(0, Qt.ItemDataRole.UserRole)
                if it is None and isinstance(d, dict) and d.get('kind') == node_kind: it = d
                walk(c)
        walk(w.nav.invisibleRootItem())
        if it is not None:
            SCENE[0] = 'context-nav-' + node_kind; w._nav_context(it, G)
scene('context-nav', nav_ctx)
scene('recent-menu', lambda: w._recent_menu())
scene('address-history', lambda: w._address_history_menu(G))
scene('crumb-menu', lambda: w._crumb_menu(('dir', os.path.dirname(T)), G))
def addr_edit():
    w.addr.start_edit() if hasattr(w.addr, 'start_edit') else w.addr.edit()
    pump(0.2); w.addr.line.setCursorPosition(0); w.addr.line.deselect(); w.addr.line.setCursorPosition(0); pump(0.7); w.addr.line.selectAll()
    save(w.addr, 'address-editing'); save(w, 'window-address-editing')
    w.addr.line.setText('/ho'); pump(0.4)
    pop = w.addr.line.completer().popup() if w.addr.line.completer() else None
    if pop is not None and pop.isVisible(): save(pop, 'address-completer')
    w.addr.line.hide(); w.addr.update()
scene('address', addr_edit)
def search_typed():
    w.search.blockSignals(True)                      # the look of the box only: no search is started
    w.search.setFocus(); w.search.setText('item'); pump(0.2); save(w.search, 'search-typed')
    w.search.setText(''); view_of().setFocus(); pump(0.2); save(w.search, 'search-empty')
    w.search.blockSignals(False)
scene('search', search_typed)
def rename():
    select(['notes.txt']); pump(0.8); w.rename_selected(); pump(1.0); save(w, 'window-rename')
    ed = QApplication.focusWidget()
    if ed is not None:
        from PyQt6.QtGui import QKeyEvent
        app.sendEvent(ed, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    pump(0.2)
scene('rename', rename)
def pc():
    w.navigate(X.PC); pump(0.8); save(w, 'window-this-pc')
    d = DRIVES[0][1]
    w.pc.canvas.select_drive(d) if hasattr(w.pc.canvas, 'select_drive') else None
    pump(0.2); save(w, 'window-this-pc-selected')
    SCENE[0] = 'context-pc-drive'; w._pc_context(d, G)
    SCENE[0] = 'context-pc-empty'; w._pc_context(None, G)
    SCENE[0] = 'properties-drive'; w.show_properties(drive=d)
scene('this-pc', pc)
def zipview():
    w.navigate(('zip', T + '/archive.zip', '')); pump(0.8); save(w, 'window-zip')
    w.navigate(('dir', T)); pump(0.8)
scene('zip', zipview)
def searching():
    w.navigate(('dir', T)); pump(0.5); w.search.setText('item'); w.do_search(); pump(3.0); save(w, 'window-search-results')
    w.search.setText(''); w.navigate(('dir', T)); pump(0.8)
scene('search-results', searching)
def tabs():
    w.new_tab(('dir', T + '/Work'), switch=False); w.new_tab(X.PC, switch=False); pump(0.6); save(w, 'window-tabs')
    while len(w.tabs) > 1: w.close_tab(len(w.tabs) - 1)
    pump(0.3)
scene('tabs', tabs)
def split():
    w.toggle_split(); pump(0.6); save(w, 'window-split'); w.toggle_split(); pump(0.4)
scene('split', split)
def info():
    if w.info is None: return
    w.info.setVisible(True); select(['notes.txt']); w._update_info(); pump(0.8); save(w, 'window-info-panel')
    select(['Work']); w._update_info(); pump(0.8); save(w, 'window-info-panel-folder'); w.info.setVisible(False)
scene('info', info)
def selbar():
    if w.selbar is None: return
    w.toggle_selection_mode() if hasattr(w, 'toggle_selection_mode') else w.selbar.show()
    select(['notes.txt', 'report.pdf']); pump(0.3); save(w, 'window-selection-mode')
    w.toggle_selection_mode() if hasattr(w, 'toggle_selection_mode') else w.selbar.hide()
scene('selection-mode', selbar)
scene('properties-file', lambda: (select(['notes.txt']), w.show_properties()))
scene('properties-folder', lambda: (select(['Work']), w.show_properties()))
scene('properties-many', lambda: (select(['notes.txt', 'report.pdf', 'Work']), w.show_properties()))
def prop_edit():
    d = W.PropertiesDialog([T + '/notes.txt'], None, w, w.properties_extra); d.show(); pump(0.5)
    if d.arranger is not None: d.arranger.set_editing(True)
    save(d, 'properties-edit-mode'); d.close()
scene('properties-edit', prop_edit)
scene('features-dialog', lambda: w.choose_features())
def options_dialog(tab):
    d = X.show_options(cfg, tab, w); d.show(); pump(0.8); save(d, _name()); d.reject(); pump(0.1)
for _tab in ('general', 'view', 'search'):
    scene('options-' + _tab, lambda _tab=_tab: options_dialog(_tab))
scene('about', lambda: w.message('Title of a message', 'Text of a message box.\nSecond line.', 'warning',
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No))
scene('batch-rename', lambda: P.BatchRenameDialog([T + '/notes.txt', T + '/report.pdf'], w).exec())
scene('menu-order', lambda: P.MenuOrderDialog('File menu', ['Open', P.MenuOrderDialog.SEP, 'Cut', 'Copy'], ['Open', 'Cut', 'Copy'], w).exec())
scene('extract-dialog', lambda: P.ExtractDialog(T + '/archive.zip', w).exec())
scene('conflict-classic', lambda: W.ConflictDialog(T + '/notes.txt', T + '/report.pdf', w).exec())

# the copy window, fed by hand: a job object that never runs
def copy_window():
    core.FileJob.__init__ = REAL_JOB_INIT
    job = core.FileJob('copy', [T + '/song.mp3'], T + '/Work')
    job.total, job.done, job.items_total, job.items_done, job.cur_name, job.measured = 3 * 10**9, 10**9, 120, 40, 'song.mp3', True
    dlg = CD.CopyDialog(job)
    dlg.set_more(False); dlg.show(); pump(0.4)
    for p_ in dlg.findChildren(CD.SpeedGraph): p_.samples = getattr(p_, 'samples', None) or p_.__dict__.get('samples')
    for t_ in dlg.findChildren(QTimer): t_.stop()
    save(dlg, 'copy-fewer'); dlg.set_more(True); pump(0.3); save(dlg, 'copy-more')
    r = CD.ReplaceDialog(T + '/notes.txt', T + '/report.pdf', dlg, job=job); r.show(); save(r, 'copy-replace'); r.close()
    dlg.close(); core.FileJob.__init__ = no_jobs
scene('copy-window', copy_window)
def progress_classic():
    core.FileJob.__init__ = REAL_JOB_INIT
    job = core.FileJob('copy', [T + '/song.mp3'], T + '/Work'); core.FileJob.__init__ = no_jobs
    d = W.ProgressDialog(job, w); d.show(); save(d, 'progress-classic'); d.close()
scene('progress-classic', progress_classic)
def autoscroll():
    pm = W._autoscroll_pixmap(True, True, True, True)
    pm.save(os.path.join(OUT, 'autoscroll-sign.png')); count[0] += 1
scene('autoscroll', autoscroll)

w.close(); pump(0.3)
shutil.rmtree(SB, ignore_errors=True)
print('%d pictures in %s, %d scene errors' % (count[0], OUT, len(errs)), flush=True)
os._exit(1 if errs else 0)
